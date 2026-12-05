"""Bounded, read-only DuckStation capture for cutscene description research.

This is a developer tool.  It records small PS1-RAM/CPU snapshots and
DuckStation's own GPU screenshots so a later description pass can correlate
visible changes with the game clock.  It does not add gameplay cues,
controller overrides, card configuration, or RAM writes; optional
``--describe`` playback speaks only the authored cutscene tracks through the
existing Speech wrapper.

The tool is intentionally standalone instead of importing the large normal
play launcher.  Importing this module performs no process or settings I/O;
the emulator is started only from :func:`main`.
"""
from __future__ import annotations

import argparse
import configparser
import ctypes
import datetime
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from typing import Iterable, Mapping, Sequence


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from duckstation_identity import ENTRY_POINT, LOAD_ADDRESS, verify_loaded_game
from duckstation_memory import ReadOnlyRAM
from duckstation_paths import EXECUTABLE_NAME, SETTINGS_NAME, duckstation_directory
from launcher_setup import configured_bios_path, game_image


RAM_START = 0x80000000
RAM_END = 0x80200000
SCENE_STATE = 0x801C3640
SCENE_STATE_SIZE = 0xB0
COMMON_CONTEXT = 0x800916D0
COMMON_CONTEXT_SIZE = 0x40
HEARTBEAT_CLOCK = (0x80057034, 4)
DEFAULT_CLOCKS = (HEARTBEAT_CLOCK, (0x801C364C, 4))
MAX_DURATION_SECONDS = 240.0
RESUME_PROGRESS_SECONDS = 3.0
MAX_POLL_MS = 1000.0
MIN_POLL_MS = 10.0
MAX_READ_SIZE = 0x4000
MAX_READ_TOTAL = 0x20000
GDB_PORT = 23456
SCREENSHOT_VK = 0x79  # F10, DuckStation's configured GPU screenshot hotkey.
WM_CLOSE = 0x0010
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
POSTWIN_NO_VK = 0x4C  # Stock keyboard Circle/No in the verified post-win flow.
NEXT_INTRO_MAX_STAGE = 5

# Stable common-code words used when a saved state has already mutated the
# loaded RAM payload. The checkpoint manifest supplies state identity; these
# words ensure that the observer is attached to the expected executable
# family before recording.
COMMON_CODE_GUARDS = (
    (0x80018FB0, 0x27BDFFC8),
    (0x800190EC, 0x0C00D558),
    (0x80035570, 0x27BDFFE0),
    (0x800356A8, 0x27BDFFE0),
    (0x80035614, 0x0C00D5AA),
    (0x80026B94, 0x27BDFFC8),
    (0x80026DC0, 0x0C00D558),
)


class ProbeError(RuntimeError):
    """A bounded probe setup or capture operation failed."""


class _DescriptionEventWriter:
    """Write only this probe's description callbacks to a fresh JSONL file."""

    def __init__(self, path: Path):
        self.path = path
        self.stream = path.open("x", encoding="utf-8", newline="\n")
        self.started = None
        self.sequence = 0

    def start(self, started: float) -> None:
        self.started = started

    def __call__(self, event: str, **fields) -> None:
        started = self.started if self.started is not None else time.monotonic()
        record = {
            "sequence": self.sequence,
            "elapsed_seconds": time.monotonic() - started,
            "host_monotonic_ns": time.perf_counter_ns(),
            "event": event,
            **fields,
        }
        self.stream.write(json.dumps(record, ensure_ascii=True, separators=(",", ":")) + "\n")
        self.stream.flush()
        self.sequence += 1

    def close(self) -> None:
        self.stream.close()


def _create_description_playback(ram, events: _DescriptionEventWriter):
    """Load the existing NVDA Speech wrapper and bind the authored tracks."""
    menu_path = SCRIPTS / "accessible-menu.py"
    spec = importlib.util.spec_from_file_location(
        "duckstation_description_accessible_menu", menu_path,
    )
    if spec is None or spec.loader is None:
        raise ProbeError(f"Could not load speech wrapper: {menu_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    from cutscene_description import DescriptionPlayback
    from cutscene_tracks import TRACKS
    from duckstation_movie import MovieContext

    # Speech(enabled=True) selects the existing Prism/NVDA backend when it is
    # available and keeps the established console fallback for diagnostics.
    speech = module.Speech(enabled=True)
    return DescriptionPlayback(MovieContext(ram), speech, TRACKS, record=events)


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _parse_number(value: str, label: str) -> int:
    text = str(value).strip()
    if not text:
        raise argparse.ArgumentTypeError(f"{label} must not be empty")
    try:
        # Address/range arguments are normally written as hexadecimal, with
        # or without 0x.  A leading minus is rejected below rather than being
        # accepted by int(..., 16).
        number = int(text, 16)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"{label} must be hexadecimal: {value!r}") from exc
    if number < 0:
        raise argparse.ArgumentTypeError(f"{label} must be non-negative")
    return number


def parse_ram_spec(value: str, *, default_size: int | None = None,
                   label: str = "RAM range", max_size: int = MAX_READ_SIZE) -> tuple[int, int]:
    """Parse a bounded ``ADDRESS[:SIZE]`` PS1-RAM range.

    Both components use hexadecimal notation.  A bare ``--clock`` address
    uses ``default_size`` (four bytes in the CLI); ``--read`` requires an
    explicit size so accidental large dumps are harder to request.
    """
    if not isinstance(value, str):
        raise argparse.ArgumentTypeError(f"{label} must be ADDRESS[:SIZE]")
    parts = value.strip().split(":")
    if len(parts) not in (1, 2) or not parts[0]:
        raise argparse.ArgumentTypeError(f"{label} must be ADDRESS[:SIZE]")
    address = _parse_number(parts[0], f"{label} address")
    if len(parts) == 1:
        if default_size is None:
            raise argparse.ArgumentTypeError(f"{label} requires an explicit size")
        size = default_size
    else:
        size = _parse_number(parts[1], f"{label} size")
    if size <= 0:
        raise argparse.ArgumentTypeError(f"{label} size must be positive")
    if size > max_size:
        raise argparse.ArgumentTypeError(
            f"{label} size {size:#x} exceeds the {max_size:#x} bound"
        )
    if address < RAM_START or address >= RAM_END or address + size > RAM_END:
        raise argparse.ArgumentTypeError(
            f"{label} must stay inside PS1 RAM {RAM_START:#x}-{RAM_END:#x}"
        )
    return address, size


def parse_read_spec(value: str) -> tuple[int, int]:
    """Argparse adapter for a required-size bounded code/data read."""
    return parse_ram_spec(value, label="--read", max_size=MAX_READ_SIZE)


def parse_clock_spec(value: str) -> tuple[int, int]:
    """Argparse adapter for a configurable clock range."""
    return parse_ram_spec(value, default_size=4, label="--clock", max_size=0x400)


def _range_list(values: Iterable[tuple[int, int]], *, total_limit: int) -> tuple[tuple[int, int], ...]:
    ranges = tuple(values)
    total = sum(size for _, size in ranges)
    if total > total_limit:
        raise ProbeError(f"Requested RAM ranges total {total:#x}, above {total_limit:#x} bound")
    return ranges


def _u32(data: bytes, offset: int) -> int:
    return int.from_bytes(data[offset:offset + 4], "little")


def stack_range(registers: bytes, size: int = 0x100) -> tuple[int, int] | None:
    """Return a valid PS1 stack address/size from a GPR block, if present."""
    if not isinstance(registers, (bytes, bytearray, memoryview)) or len(registers) < 120:
        return None
    if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
        raise ValueError("stack size must be a positive integer")
    sp = _u32(registers, 29 * 4)
    if sp & 3 or sp < RAM_START or sp >= RAM_END:
        return None
    # The game's stack commonly starts close to the top of RAM. Keep the
    # requested 0x100-byte bound while clipping the final read to RAM_END;
    # never ask ReadOnlyRAM to read beyond the verified PS1 address space.
    return sp, min(size, RAM_END - sp)


def _register_sample(ram) -> tuple[bytes, int]:
    """Read the anchored raw GPR block and pinned program-counter word."""
    registers = ram.read_registers()
    program_counter = ram.read_program_counter()
    if len(registers) != 128:
        raise ProbeError(f"Expected 128 register bytes, got {len(registers)}")
    return registers, program_counter


def read_snapshot(ram, *, clocks: Sequence[tuple[int, int]],
                  common_context: Sequence[tuple[int, int]] = ((COMMON_CONTEXT, COMMON_CONTEXT_SIZE),)) -> dict:
    """Read one bounded observation using only the verified RAM adapter.

    A stack is read only when GPR29 is aligned and inside the 2 MiB PS1
    address range; the requested 0x100-byte window is clipped at the end.
    ``cpu_stable`` is a
    diagnostic hint: a running core may change between two host reads, so the
    raw second register sample is retained without pretending the whole
    snapshot was atomic.
    """
    state = ram.read(SCENE_STATE, SCENE_STATE_SIZE)
    common = {f"{address:#x}": ram.read(address, size).hex()
              for address, size in common_context}
    clock_values = {f"{address:#x}": {
        "size": size,
        "hex": ram.read(address, size).hex(),
    } for address, size in clocks}
    first_registers, first_pc = _register_sample(ram)
    second_registers, second_pc = _register_sample(ram)
    registers = second_registers
    pc = second_pc
    stack = stack_range(registers)
    stack_hex = None
    stack_address = None
    if stack is not None:
        stack_address, stack_size = stack
        stack_hex = ram.read(stack_address, stack_size).hex()

    return {
        "state_hex": state.hex(),
        "common_context": common,
        "clocks": clock_values,
        "registers_hex": registers.hex(),
        "pc": pc,
        "stack_address": stack_address,
        "stack_hex": stack_hex,
        "stack_valid": stack is not None,
        "cpu_stable": first_registers == second_registers and first_pc == second_pc,
    }


def snapshot_change_key(snapshot: Mapping) -> tuple:
    """Return the bounded state fields used to suppress unchanged samples."""
    return (
        snapshot.get("state_hex"),
        json.dumps(snapshot.get("common_context", {}), sort_keys=True, separators=(",", ":")),
        json.dumps(snapshot.get("clocks", {}), sort_keys=True, separators=(",", ":")),
        snapshot.get("registers_hex"),
        snapshot.get("pc"),
        snapshot.get("stack_address"),
        snapshot.get("stack_hex"),
        snapshot.get("stack_valid"),
        snapshot.get("cpu_stable"),
    )


def _decode_save_question(snapshot: Mapping):
    """Return the verified post-win Save? context from one CPU snapshot.

    The card manager's generic wait is a transient CPU/stack context.  Do not
    infer it from cached RAM mode words: those can remain stale after the
    question closes.  This decoder reuses the exact read-only guard already
    used by the normal DuckStation card observer.
    """
    if not snapshot.get("stack_valid"):
        return None
    try:
        registers = bytes.fromhex(snapshot.get("registers_hex", ""))
        stack = bytes.fromhex(snapshot.get("stack_hex") or "")
        pc = snapshot.get("pc")
        from duckstation_ui_context import decode_card_wait
        return decode_card_wait(pc, registers, stack)
    except (ValueError, TypeError, ImportError):
        return None


class GDBClient:
    """Small synchronous GDB-remote client for the verified local server."""

    def __init__(self, connection: socket.socket):
        self.socket = connection
        self.socket.settimeout(30.0)
        self.closed = False

    def _send_packet(self, payload: str) -> None:
        raw = payload.encode("ascii")
        packet = b"$" + raw + b"#" + f"{sum(raw) % 256:02x}".encode("ascii")
        self.socket.sendall(packet)

    def _response(self, timeout: float = 30.0) -> str:
        self.socket.settimeout(timeout)
        while True:
            first = self.socket.recv(1)
            if not first:
                raise ProbeError("DuckStation closed the GDB connection")
            if first == b"$":
                break
            # The remote protocol may send an acknowledgement before the
            # actual response.  Ignore only protocol acknowledgements.
            if first not in (b"+", b"-"):
                raise ProbeError(f"Unexpected GDB response byte: {first!r}")
        body = bytearray()
        while True:
            byte = self.socket.recv(1)
            if not byte:
                raise ProbeError("Truncated GDB response")
            if byte == b"#":
                break
            body.extend(byte)
        checksum = self.socket.recv(2)
        if len(checksum) != 2:
            raise ProbeError("Truncated GDB checksum")
        try:
            expected = int(checksum.decode("ascii"), 16)
        except ValueError as exc:
            raise ProbeError("Invalid GDB checksum") from exc
        if expected != sum(body) % 256:
            raise ProbeError("GDB checksum mismatch")
        self.socket.sendall(b"+")
        return body.decode("ascii")

    def command(self, payload: str, *, timeout: float = 30.0) -> str:
        if self.closed:
            raise ProbeError("GDB client is closed")
        self._send_packet(payload)
        return self._response(timeout)

    def memory(self, address: int, size: int) -> bytes:
        response = self.command(f"m{address:x},{size:x}")
        if response.startswith("E"):
            raise ProbeError(f"GDB memory read failed at {address:#x}: {response}")
        try:
            data = bytes.fromhex(response)
        except ValueError as exc:
            raise ProbeError(f"Invalid GDB memory response at {address:#x}") from exc
        if len(data) != size:
            raise ProbeError(f"GDB memory read at {address:#x} returned {len(data)} bytes, expected {size}")
        return data

    def registers(self) -> bytes:
        response = self.command("g")
        try:
            data = bytes.fromhex(response[:256])
        except ValueError as exc:
            raise ProbeError("Invalid GDB register response") from exc
        if len(data) != 128:
            raise ProbeError(f"GDB register response is {len(data)} bytes, expected 128")
        return data

    def pc(self) -> int:
        response = self.command("p25")
        try:
            data = bytes.fromhex(response)
        except ValueError as exc:
            raise ProbeError("Invalid GDB program-counter response") from exc
        if len(data) != 4:
            raise ProbeError(f"GDB program-counter response is {len(data)} bytes")
        return int.from_bytes(data, "little")

    def continue_until(self, addresses: Sequence[int], *, timeout: float = 65.0,
                       key=None, delay: float = 0.0) -> int:
        """Continue to an execution marker, optionally sending one key."""
        addresses = tuple(addresses)
        if not addresses:
            raise ValueError("at least one execution marker is required")
        for address in addresses:
            response = self.command(f"Z1,{address:x},4")
            if response != "OK":
                raise ProbeError(f"Could not set GDB breakpoint at {address:#x}: {response}")
        try:
            self._send_packet("c")
            if key is not None:
                if delay > 0:
                    time.sleep(delay)
                key()
            reply = self._response(timeout)
            if not reply.startswith(("T", "S")):
                raise ProbeError(f"Unexpected GDB stop reply: {reply}")
            pc = self.pc()
            if pc not in addresses:
                raise ProbeError(f"GDB stopped at {pc:#x}, expected {[hex(a) for a in addresses]}")
            return pc
        finally:
            for address in addresses:
                try:
                    self.command(f"z1,{address:x},4")
                except (OSError, ProbeError):
                    # Cleanup is attempted for each marker; the caller will
                    # still close the connection and owned process in finally.
                    pass

    def detach(self) -> str:
        """Detach the debugger and let DuckStation resume the emulation."""
        if self.closed:
            return "already_closed"
        try:
            return self.command("D")
        finally:
            self.close()

    def resume(self) -> str:
        """Continue with an acknowledged command; retain the idle connection.

        Immediate disconnect can race the emulator's queued resume. No further
        debugger commands are sent during capture, and cleanup closes the socket.
        """
        if self.closed:
            return "already_closed"
        self._send_packet("c")
        self.socket.settimeout(2)
        if self.socket.recv(1) != b'+':
            raise ProbeError('Continue command was not acknowledged')
        return "continue_acknowledged"

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        try:
            self.socket.close()
        except OSError:
            pass


class WindowTarget:
    """Post ordinary key messages only to the owned DuckStation window."""

    def __init__(self, pid: int):
        if os.name != "nt" or not hasattr(ctypes, "windll"):
            raise ProbeError("Window-targeted DuckStation input requires Windows")
        self.pid = int(pid)
        self.user32 = ctypes.windll.user32
        self.user32.EnumWindows.argtypes = [ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p), ctypes.c_void_p]
        self.user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
        self.user32.IsWindowVisible.argtypes = [ctypes.c_void_p]
        self.user32.IsWindow.argtypes = [ctypes.c_void_p]
        self.user32.MapVirtualKeyW.argtypes = [ctypes.c_uint, ctypes.c_uint]
        self.user32.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
        self.user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
        self.hwnd = self._find()

    def _find(self):
        matches = []
        callback_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        @callback_type
        def visit(hwnd, _):
            pid = ctypes.c_ulong()
            self.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if (pid.value == self.pid and self.user32.IsWindow(hwnd)
                    and self.user32.IsWindowVisible(hwnd)):
                matches.append(hwnd)
            return True

        self.user32.EnumWindows(visit, None)
        if len(matches) != 1:
            raise ProbeError(f"Expected one visible DuckStation window for PID {self.pid}; found {len(matches)}")
        return matches[0]

    def _post(self, message: int, vk: int, *, up: bool = False) -> None:
        if not self.user32.IsWindow(self.hwnd):
            raise ProbeError("DuckStation window closed during input")
        scan = int(self.user32.MapVirtualKeyW(vk, 0))
        if not 0 < scan <= 0xFF:
            raise ProbeError(f"Could not map virtual key {vk:#x}")
        lparam = 1 | scan << 16
        if up:
            lparam |= 3 << 30
        if not self.user32.PostMessageW(self.hwnd, message, vk, lparam):
            raise ProbeError(f"Could not post key {vk:#x} to DuckStation")

    def key(self, vk: int, hold: float = 0.12) -> None:
        self._post(WM_KEYDOWN, vk)
        try:
            if hold > 0:
                time.sleep(hold)
        finally:
            self._post(WM_KEYUP, vk, up=True)

    def close(self) -> None:
        if self.user32.IsWindow(self.hwnd):
            self.user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)

    def focus(self) -> None:
        if self.user32.IsWindow(self.hwnd):
            self.user32.SetForegroundWindow(self.hwnd)


def _running_duckstation_count() -> int:
    """Return the current DuckStation process count without broad cleanup."""
    if os.name != "nt":
        return 0
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command",
         "@(Get-Process duckstation* -ErrorAction SilentlyContinue).Count"],
        capture_output=True, text=True, check=True,
    )
    try:
        return int(result.stdout.strip() or "0")
    except ValueError as exc:
        raise ProbeError(f"Could not determine running DuckStation count: {result.stdout!r}") from exc


def _write_json(path: Path, value: Mapping, *, exclusive: bool = False) -> None:
    mode = "x" if exclusive else "w"
    with path.open(mode, encoding="utf-8", newline="\n") as stream:
        json.dump(value, stream, indent=2, ensure_ascii=True, allow_nan=False)
        stream.write("\n")


def _settings_with_probe_overrides(original: bytes, *, screenshot_dir: Path,
                                   gdb_port: int, start_paused: bool) -> bytes:
    settings = configparser.ConfigParser(interpolation=None)
    settings.optionxform = str
    settings.read_string(original.decode("utf-8"))
    from duckstation_cards import configure_test_cards
    configure_test_cards(settings)

    # Preserve the user's actual settings byte-for-byte on exit.  These
    # temporary values make the probe deterministic and enable only the
    # read-only debugger/screenshot facilities it needs.
    if not settings.has_section("Debug"):
        settings.add_section("Debug")
    settings.set("Debug", "EnableGDBServer", "true")
    settings.set("Debug", "GDBServerPort", str(gdb_port))
    if not settings.has_section("Logging"):
        settings.add_section("Logging")
    settings.set("Logging", "LogToFile", "false")
    if not settings.has_section("Folders"):
        settings.add_section("Folders")
    settings.set("Folders", "Screenshots", str(screenshot_dir))
    if not settings.has_section("Hotkeys"):
        settings.add_section("Hotkeys")
    settings.set("Hotkeys", "Screenshot", "Keyboard/F10")
    if not settings.has_section("Main"):
        settings.add_section("Main")
    settings.set("Main", "ConfirmPowerOff", "false")
    settings.set("Main", "StartPaused", "true" if start_paused else "false")
    if not settings.has_section("AutoUpdater"):
        settings.add_section("AutoUpdater")
    settings.set("AutoUpdater", "CheckAtStartup", "false")
    if not settings.has_section("MemoryCards"):
        settings.add_section("MemoryCards")
    # The probe never exercises save/load.  Disable both slots in this
    # temporary configuration so a cutscene run cannot touch an existing card.
    settings.set("MemoryCards", "Card1Type", "None")
    settings.set("MemoryCards", "Card2Type", "None")
    from duckstation_keyboard import apply_stock_keyboard
    apply_stock_keyboard(settings)
    output = __import__("io").StringIO()
    settings.write(output)
    return output.getvalue().encode("utf-8")


def _launch(executable: Path, portable: Path, disc: Path, *, checkpoint: Mapping | None,
            stdout_path: Path) -> subprocess.Popen:
    args = [str(executable), "-batch", "-nofullscreen"]
    if checkpoint is not None:
        args.extend(["-statefile", str(checkpoint["path"])])
    args.extend(["--", str(disc)])
    stdout = stdout_path.open("x", encoding="utf-8", newline="\n")
    try:
        process = subprocess.Popen(
            args, cwd=portable, stdout=stdout, stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except BaseException:
        stdout.close()
        raise
    # Keep the file descriptor alive for the child, but let the parent close
    # its copy immediately; the child has inherited the handle.
    stdout.close()
    return process


def _connect_gdb(port: int, process: subprocess.Popen) -> GDBClient:
    deadline = time.monotonic() + 20.0
    last_error = None
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise ProbeError(f"DuckStation exited before GDB connection (code {process.returncode})")
        try:
            return GDBClient(socket.create_connection(("127.0.0.1", port), timeout=0.5))
        except OSError as exc:
            last_error = exc
            time.sleep(0.1)
    raise ProbeError(f"DuckStation GDB server was unavailable: {last_error}")


def _identity_anchors(gdb: GDBClient) -> list[tuple[int, bytes]]:
    return [(address - RAM_START, gdb.memory(address, 0x20))
            for address in (LOAD_ADDRESS, ENTRY_POINT)]


def _validate_register_anchor(gdb: GDBClient, ram: ReadOnlyRAM) -> dict:
    first = gdb.registers()
    location = ram.discover_registers(first)
    if ram.read_registers() != first:
        raise ProbeError("Read-only RAM register anchor did not match GDB")
    if ram.read_program_counter() != gdb.pc():
        raise ProbeError("Read-only RAM program-counter layout did not match GDB")
    for _ in range(5):
        reply = gdb.command("s")
        if not reply.startswith(("T", "S")):
            raise ProbeError(f"Unexpected single-step reply: {reply}")
    second = gdb.registers()
    second_pc = gdb.pc()
    if first == second:
        raise ProbeError("GDB register anchor did not change after five steps")
    if ram.read_registers() != second or ram.read_program_counter() != second_pc:
        raise ProbeError("Read-only RAM register anchor failed its second GDB check")
    ram.cpu_context_verified = True
    return {
        "host_address": location,
        "samples": 2,
        "single_steps_between_samples": 5,
        "program_counter_matches": True,
    }


def _navigate_stage1_intro(gdb: GDBClient, window: WindowTarget) -> dict:
    """Reach the tested Stage 1 intro/card boundary with ordinary keys.

    The sequence is the existing nonvisual developer navigation path.  The
    final marker is the Stage 1 intro/card call, so the subsequent detached
    poll includes the card and the scene that follows it.
    """
    markers = []

    def reach(addresses, vk=None, delay=0.0, timeout=65.0):
        if isinstance(addresses, int):
            addresses = (addresses,)
        pc = gdb.continue_until(tuple(addresses), timeout=timeout,
                                key=(lambda: window.key(vk)) if vk is not None else None,
                                delay=delay)
        markers.append(pc)
        return pc

    reach(0x801C4260)
    reach(0x801C455C)
    branch = reach((0x801C4B50, 0x801C4CD4), vk=0x0D, delay=2.0, timeout=240.0)
    if branch == 0x801C4B50:
        reach(0x801C4CD4, vk=0x0D, delay=0.2, timeout=180.0)
    reach(0x801C7284, vk=0x4B, delay=0.2)
    reach(0x801C77C0)
    return {"markers": [f"{value:#x}" for value in markers], "final_marker": f"{markers[-1]:#x}"}


def _wait_for_screenshot(screenshot_dir: Path, before: set[Path], timeout: float = 3.0) -> list[str]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        added = sorted(set(screenshot_dir.glob("*.png")) - before)
        if added:
            return [str(path) for path in added]
        time.sleep(0.025)
    return []


def _capture(process: subprocess.Popen, ram: ReadOnlyRAM, window: WindowTarget | None,
             *, session: Path, screenshot_dir: Path, duration: float, poll_ms: float,
             screenshot_seconds: float | None, clocks: Sequence[tuple[int, int]],
             common_context: Sequence[tuple[int, int]],
             samples_path: Path, next_stage: int | None = None,
             description_playback=None,
             description_events: _DescriptionEventWriter | None = None) -> dict:
    started = time.monotonic()
    if description_events is not None:
        description_events.start(started)
    deadline = started + duration
    next_screenshot = started + screenshot_seconds if screenshot_seconds is not None else None
    previous_key = None
    samples = 0
    unchanged = 0
    screenshots = 0
    read_errors = 0
    sequence = 0
    postwin_declined = False
    progress_guard_seconds = min(RESUME_PROGRESS_SECONDS, duration)
    progress_deadline = started + progress_guard_seconds
    progress_baseline = None
    progress_observed = False
    progress_elapsed = None

    def note_progress(key, observed_at: float) -> None:
        nonlocal progress_baseline, progress_observed, progress_elapsed
        if progress_baseline is None:
            progress_baseline = key
        elif not progress_observed and key != progress_baseline:
            progress_observed = True
            progress_elapsed = observed_at - started

    def enforce_progress(observed_at: float) -> None:
        if not progress_observed and observed_at >= progress_deadline:
            raise ProbeError(
                "DuckStation did not show live RAM/CPU progress within "
                f"{progress_guard_seconds:g} seconds after resume; the "
                "probe also samples the VBlank heartbeat at 0x80057034"
            )

    with samples_path.open("x", encoding="utf-8", newline="\n") as stream:
        while time.monotonic() < deadline:
            if process.poll() is not None:
                break
            now = time.monotonic()
            try:
                snapshot = read_snapshot(
                    ram, clocks=clocks, common_context=common_context,
                )
            except (OSError, ProbeError, ValueError) as exc:
                read_errors += 1
                record = {
                    "sequence": sequence,
                    "elapsed_seconds": now - started,
                    "host_monotonic_ns": time.perf_counter_ns(),
                    "event": "read_error",
                    "error": f"{type(exc).__name__}: {exc}",
                }
                stream.write(json.dumps(record, ensure_ascii=True, separators=(",", ":")) + "\n")
                stream.flush()
                sequence += 1
                # Keep the description lease alive/cancellable even when the
                # general snapshot read is transiently unavailable.  The
                # movie sampler performs its own conservative read; any
                # failure there is treated as a missing sample by the
                # timeline, rather than being hidden from the caller.
                if description_playback is not None:
                    description_playback.poll(now)
                enforce_progress(time.monotonic())
                time.sleep(poll_ms / 1000.0)
                continue

            # Description polling is deliberately synchronous with the
            # bounded RAM loop.  It runs once for every successfully read
            # snapshot, including unchanged snapshots.  Exceptions propagate
            # to the owning run() so its finally block can stop any active
            # speech.
            if description_playback is not None:
                description_playback.poll(time.monotonic())

            key = snapshot_change_key(snapshot)
            progress_now = time.monotonic()
            note_progress(key, progress_now)
            enforce_progress(progress_now)
            if key == previous_key:
                unchanged += 1
            else:
                record = {
                    "sequence": sequence,
                    "elapsed_seconds": now - started,
                    "host_monotonic_ns": time.perf_counter_ns(),
                    "event": "snapshot",
                    **snapshot,
                }
                stream.write(json.dumps(record, ensure_ascii=True, separators=(",", ":")) + "\n")
                stream.flush()
                previous_key = key
                samples += 1
                sequence += 1

            # A clear checkpoint resumes in the ordinary post-win flow.  The
            # only automatic input permitted here is Circle/No, and it is
            # posted once only after the exact card-manager Save? wait guard
            # is present in the sampled CPU/stack context.  This keeps a
            # stale RAM mode or an unrelated gameplay frame from consuming a
            # key.  The event is written even when the preceding snapshot was
            # unchanged, so the handoff has a precise host timestamp.
            if next_stage is not None and not postwin_declined:
                card = _decode_save_question(snapshot)
                if card is not None and card[0] == 2:
                    if window is None:
                        raise ProbeError("--next-intro needs a visible DuckStation window")
                    window.key(POSTWIN_NO_VK)
                    postwin_declined = True
                    event = {
                        "sequence": sequence,
                        "elapsed_seconds": time.monotonic() - started,
                        "host_monotonic_ns": time.perf_counter_ns(),
                        "event": "postwin_save_declined",
                        "source_stage": next_stage - 1,
                        "target_stage": next_stage,
                        "card_mode": card[0],
                        "state_pointer": card[1],
                        "vk_code": POSTWIN_NO_VK,
                        "method": "ordinary DuckStation window key",
                    }
                    stream.write(json.dumps(event, ensure_ascii=True, separators=(",", ":")) + "\n")
                    stream.flush()
                    sequence += 1

            if next_screenshot is not None and now >= next_screenshot:
                if window is None:
                    # This is an explicit limitation of headless sessions;
                    # no desktop capture API is used as a fallback.
                    next_screenshot = now + screenshot_seconds
                else:
                    before = set(screenshot_dir.glob("*.png"))
                    try:
                        window.key(SCREENSHOT_VK)
                        paths = _wait_for_screenshot(screenshot_dir, before)
                    except (OSError, ProbeError) as exc:
                        paths = []
                        read_errors += 1
                        error = {
                            "sequence": sequence,
                            "elapsed_seconds": time.monotonic() - started,
                            "host_monotonic_ns": time.perf_counter_ns(),
                            "event": "screenshot_error",
                            "error": f"{type(exc).__name__}: {exc}",
                        }
                        stream.write(json.dumps(error, ensure_ascii=True, separators=(",", ":")) + "\n")
                        stream.flush()
                        sequence += 1
                    if paths:
                        screenshots += len(paths)
                        event = {
                            "sequence": sequence,
                            "elapsed_seconds": time.monotonic() - started,
                            "host_monotonic_ns": time.perf_counter_ns(),
                            "event": "gpu_screenshot",
                            "method": "DuckStation GPU screenshot hotkey F10",
                            "paths": paths,
                        }
                        stream.write(json.dumps(event, ensure_ascii=True, separators=(",", ":")) + "\n")
                        stream.flush()
                        sequence += 1
                    next_screenshot = now + screenshot_seconds
            time.sleep(poll_ms / 1000.0)

    # A short capture can leave the loop exactly at its guard deadline before
    # another poll gets a chance to enforce it.  Apply the same check once at
    # loop exit; an early owned-process exit remains reported in the result.
    enforce_progress(time.monotonic())

    return {
        "elapsed_seconds": min(duration, max(0.0, time.monotonic() - started)),
        "snapshot_records": samples,
        "unchanged_polls": unchanged,
        "screenshots": screenshots,
        "read_errors": read_errors,
        "process_exit_code": process.poll(),
        "postwin_save_question_declined": postwin_declined,
        "next_stage": next_stage,
        "progress_guard_seconds": progress_guard_seconds,
        "progress_observed": progress_observed,
        "progress_elapsed_seconds": progress_elapsed,
    }


def _close_owned_process(process: subprocess.Popen, window: WindowTarget | None) -> dict:
    if process is None:
        return {"closed": True, "exit_code": None, "forced": False}
    forced = False
    if process.poll() is None and window is not None:
        try:
            window.close()
        except (OSError, ProbeError):
            pass
    if process.poll() is None:
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            forced = True
            # This is the process started by this probe, retained by object
            # identity; no broad name-based termination is attempted.
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
    return {"closed": process.poll() is not None, "exit_code": process.returncode, "forced": forced}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Bounded read-only DuckStation cutscene state and GPU screenshot probe."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--from-boot", action="store_true",
        help="capture from the verified executable entry point (default)",
    )
    mode.add_argument(
        "--stage1-intro", action="store_true",
        help="use the tested ordinary-key path to the Stage 1 intro/card boundary",
    )
    mode.add_argument(
        "--checkpoint", type=Path,
        help="load an existing verified logs/duck-checkpoints manifest",
    )
    parser.add_argument(
        "--next-intro", action="store_true",
        help="from a stage-clear checkpoint, decline the verified Save? prompt once and capture the next stage intro",
    )
    parser.add_argument(
        "--duration", type=float, default=MAX_DURATION_SECONDS, metavar="SECONDS",
        help=f"capture duration, 0<value<={MAX_DURATION_SECONDS:g} (default: {MAX_DURATION_SECONDS:g})",
    )
    parser.add_argument(
        "--poll-ms", type=float, default=50.0, metavar="MILLISECONDS",
        help="RAM snapshot period (default: 50; bounded to 10-1000)",
    )
    parser.add_argument(
        "--screenshot-seconds", type=float, default=3.0, metavar="SECONDS",
        help="GPU F10 screenshot period; 0 disables screenshots (default: 3)",
    )
    parser.add_argument("--no-screenshots", action="store_true", help="disable emulator GPU screenshots")
    parser.add_argument(
        "--clock", "--clock-address", dest="clock_specs", action="append", default=[],
        type=parse_clock_spec, metavar="ADDRESS[:SIZE]",
        help="extra scene-clock RAM range; repeatable hexadecimal; 80057034:4 VBlank heartbeat is always included",
    )
    parser.add_argument(
        "--common-context", dest="common_specs", action="append", default=[],
        type=lambda value: parse_ram_spec(value, label="--common-context", max_size=0x400),
        metavar="ADDRESS:SIZE",
        help="replace the default common-context range; repeatable hexadecimal",
    )
    parser.add_argument(
        "--read", dest="read_specs", action="append", default=[], type=parse_read_spec,
        metavar="ADDRESS:SIZE",
        help="bounded code/data slice to save in code-reads.json; repeatable hexadecimal",
    )
    parser.add_argument("--gdb-port", type=int, default=GDB_PORT, metavar="PORT")
    parser.add_argument("--emulator-dir", type=Path, help="developer DuckStation portable directory")
    parser.add_argument(
        "--record-audio", action="store_true",
        help="optional developer loopback capture using DuckStationCapture (off by default)",
    )
    parser.add_argument(
        "--loopback-name", default="ProFX 1-2 (ProFX) [Loopback]",
        help="exact loopback endpoint for --record-audio",
    )
    parser.add_argument(
        "--describe", action="store_true",
        help="speak the authored cutscene descriptions through the existing NVDA Speech wrapper",
    )
    parser.add_argument(
        "--output-root", type=Path,
        help="developer override; must remain inside logs/description-probes",
    )
    return parser


def _validate_args(args: argparse.Namespace) -> None:
    if args.describe and not all((SCRIPTS / name).is_file() for name in (
            "cutscene_description.py", "cutscene_tracks.py", "duckstation_movie.py")):
        raise ProbeError("--describe requires the separate audio-description feature; capture remains available without it")
    if not 0 < args.duration <= MAX_DURATION_SECONDS:
        raise ProbeError(f"--duration must be between 0 and {MAX_DURATION_SECONDS:g} seconds")
    if not MIN_POLL_MS <= args.poll_ms <= MAX_POLL_MS:
        raise ProbeError(f"--poll-ms must be between {MIN_POLL_MS:g} and {MAX_POLL_MS:g}")
    if args.no_screenshots:
        args.screenshot_seconds = None
    elif args.screenshot_seconds == 0:
        args.screenshot_seconds = None
    elif not 0 < args.screenshot_seconds <= args.duration:
        raise ProbeError("--screenshot-seconds must be 0 or positive and no greater than --duration")
    if not 1024 <= args.gdb_port <= 65535:
        raise ProbeError("--gdb-port must be between 1024 and 65535")
    if args.checkpoint is not None and args.stage1_intro:
        raise ProbeError("--checkpoint and --stage1-intro are separate startup modes")
    if args.next_intro and args.checkpoint is None:
        raise ProbeError("--next-intro requires a stage-clear --checkpoint")
    _range_list(args.read_specs, total_limit=MAX_READ_TOTAL)


def _session_root(args: argparse.Namespace, stamp: str) -> Path:
    allowed = (ROOT / "logs" / "description-probes").resolve()
    requested = allowed if args.output_root is None else Path(args.output_root).resolve()
    if not requested.is_relative_to(allowed):
        raise ProbeError(f"--output-root must stay under {allowed}")
    session = requested / stamp
    session.mkdir(parents=True, exist_ok=False)
    (session / "screenshots").mkdir(exist_ok=False)
    return session


def run(args: argparse.Namespace) -> int:
    """Run one bounded capture.  This function owns and cleans up one process."""
    _validate_args(args)
    portable = (args.emulator_dir or duckstation_directory(ROOT)).resolve()
    executable = portable / EXECUTABLE_NAME
    settings_path = portable / SETTINGS_NAME
    disc = Path(game_image(ROOT)).resolve()
    if not executable.is_file() or not settings_path.is_file():
        raise ProbeError(f"DuckStation executable/settings are missing under {portable}")
    if not disc.is_file():
        raise ProbeError(f"Selected game image is missing: {disc}")
    checkpoint = None
    if args.checkpoint is not None:
        from duckstation_checkpoint_catalog import load_checkpoint
        checkpoint = load_checkpoint(args.checkpoint, ROOT)
    if args.next_intro:
        if checkpoint is None or checkpoint.get("kind") != "clear":
            raise ProbeError("--next-intro requires a verified stage-clear checkpoint")
        source_stage = checkpoint.get("stage")
        if source_stage not in range(1, NEXT_INTRO_MAX_STAGE + 1):
            raise ProbeError(
                "--next-intro supports stage-clear checkpoints for stages 1 through "
                f"{NEXT_INTRO_MAX_STAGE} (use the Stage 6 ending checkpoint directly)"
            )
        next_stage = source_stage + 1
    else:
        next_stage = None

    if _running_duckstation_count():
        raise ProbeError("A DuckStation process is already running; close it before starting the probe")

    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    session = _session_root(args, stamp)
    screenshot_dir = session / "screenshots"
    samples_path = session / "samples.jsonl"
    code_path = session / "code-reads.json"
    stdout_path = session / "duckstation.stdout.log"
    manifest_path = session / "manifest.json"
    description_events_path = session / "description-events.jsonl"
    clocks = tuple(args.clock_specs) if args.clock_specs else DEFAULT_CLOCKS
    if not any(address <= HEARTBEAT_CLOCK[0]
               and address + size >= HEARTBEAT_CLOCK[0] + HEARTBEAT_CLOCK[1]
               for address, size in clocks):
        clocks = (HEARTBEAT_CLOCK, *clocks)
    common_context = tuple(args.common_specs) if args.common_specs else ((COMMON_CONTEXT, COMMON_CONTEXT_SIZE),)
    extra_reads = tuple(args.read_specs)
    _range_list(clocks, total_limit=MAX_READ_TOTAL)
    _range_list(common_context, total_limit=MAX_READ_TOTAL)

    original_settings = settings_path.read_bytes()
    settings = configparser.ConfigParser(interpolation=None)
    settings.optionxform = str
    settings.read_string(original_settings.decode("utf-8"))
    bios = configured_bios_path(portable, settings)
    manifest = {
        "schema_version": 1,
        "capture_type": "duckstation_description_probe",
        "status": "starting",
        "created_utc": _utc_now(),
        "mode": (
            "checkpoint_next_intro" if args.next_intro else
            "checkpoint" if checkpoint else
            "stage1_intro" if args.stage1_intro else "from_boot"
        ),
        "duration_seconds": args.duration,
        "poll_ms": args.poll_ms,
        "screenshot_seconds": args.screenshot_seconds,
        "addresses": {
            "scene_state": {"address": SCENE_STATE, "size": SCENE_STATE_SIZE},
            "common_context": [{"address": a, "size": s} for a, s in common_context],
            "clocks": [{"address": a, "size": s} for a, s in clocks],
            "extra_reads": [{"address": a, "size": s} for a, s in extra_reads],
        },
        "outputs": {
            "samples": samples_path.name,
            "code_reads": code_path.name,
            "screenshots": screenshot_dir.name,
            "stdout": stdout_path.name,
            "description_events": description_events_path.name if args.describe else None,
        },
        "description": {
            "enabled": args.describe,
            "source": "scripts/cutscene_tracks.py" if args.describe else None,
        },
        "gdb": {"port": args.gdb_port, "detached_before_capture": False},
        "settings_restored": False,
        "checkpoint": checkpoint,
        "navigation": ({
            "kind": "postwin_next_intro",
            "source_stage": next_stage - 1,
            "target_stage": next_stage,
            "save_question": {"mode": 2, "no_vk": POSTWIN_NO_VK},
        } if next_stage is not None else None),
        "provenance": {
            "disc_file": disc.name,
            "disc_sha256": _sha256(disc),
            "emulator_file": executable.name,
            "emulator_sha256": _sha256(executable),
            "bios_file": bios.name if bios is not None else None,
            "bios_sha256": _sha256(bios) if bios is not None and bios.is_file() else None,
            "script_sha256": _sha256(Path(__file__).resolve()),
        },
    }
    _write_json(manifest_path, manifest, exclusive=True)
    _write_json(code_path, {
        "schema_version": 1,
        "description": "Bounded paused RAM slices requested with --read; hexadecimal bytes are local ignored research output.",
        "reads": [],
    }, exclusive=True)

    process = None
    gdb = None
    ram = None
    window = None
    audio_capture = None
    description_events = None
    description_playback = None
    status = "error"
    error_text = None
    try:
        settings_path.write_bytes(_settings_with_probe_overrides(
            original_settings,
            screenshot_dir=screenshot_dir,
            gdb_port=args.gdb_port,
            start_paused=checkpoint is not None,
        ))
        process = _launch(executable, portable, disc, checkpoint=checkpoint, stdout_path=stdout_path)
        gdb = _connect_gdb(args.gdb_port, process)
        connected = gdb.command("?")
        manifest["gdb"]["initial_stop"] = connected

        if checkpoint is None:
            gdb.continue_until((ENTRY_POINT,), timeout=45.0)
            identity_mode = "entry_breakpoint"
        else:
            identity_mode = "checkpoint_loaded_bytes"
        anchors = _identity_anchors(gdb)
        ram = ReadOnlyRAM(process.pid, anchors, executable)
        if checkpoint is None:
            verify_loaded_game(ram.read)
            manifest["identity"] = {
                "serial": "SCUS-94183", "mode": identity_mode, "verified": True,
            }
        else:
            guard_failures = []
            for address, expected in COMMON_CODE_GUARDS:
                observed = int.from_bytes(ram.read(address, 4), "little")
                if observed != expected:
                    guard_failures.append({
                        "address": address,
                        "expected": expected,
                        "observed": observed,
                    })
            if guard_failures:
                raise ProbeError(
                    "Checkpoint common-code guard mismatch: "
                    + json.dumps(guard_failures, separators=(",", ":"))
                )
            manifest["identity"] = {
                "serial": "SCUS-94183", "mode": "checkpoint_manifest",
                "manifest_path": checkpoint.get("manifest_path"),
                "verified": True, "common_code_guards": len(COMMON_CODE_GUARDS),
            }

        register_info = _validate_register_anchor(gdb, ram)
        manifest["gdb"]["register_validation"] = register_info

        navigation = None
        if args.stage1_intro:
            window = WindowTarget(process.pid)
            navigation = _navigate_stage1_intro(gdb, window)
            manifest["navigation"] = navigation

        # Read slices only after optional navigation.  This lets a Stage 1
        # invocation request overlay code while it is actually loaded, while
        # from-boot mode still reads the common executable at its entry stop.
        if args.read_specs:
            code_reads = []
            for address, size in args.read_specs:
                code_reads.append({
                    "address": address,
                    "size": size,
                    "hex": ram.read(address, size).hex(),
                })
            _write_json(code_path, {
                "schema_version": 1,
                "description": "Bounded paused RAM slices requested with --read; hexadecimal bytes are local ignored research output.",
                "reads": code_reads,
            })

        if window is None:
            try:
                window = WindowTarget(process.pid)
            except ProbeError:
                # A debugger-only/headless run can still retain textual RAM
                # observations; screenshots will be recorded as unavailable.
                window = None

        if args.describe:
            # Open this output exclusively so a description run can never
            # append to another run's speech record.  The sampler and the
            # existing Speech/NVDA wrapper are created while GDB still owns a
            # paused, identity-validated target; no emulator-side state is
            # changed by either component.
            description_events = _DescriptionEventWriter(description_events_path)
            description_playback = _create_description_playback(ram, description_events)

        if args.record_audio:
            from duckstation_capture import DuckStationCapture
            audio_capture = DuckStationCapture(
                session / "audio", process.pid, args.loopback_name,
                event_cap=12000, queue_size=1024,
                audio_seconds=min(900, args.duration + 5),
                session_metadata={"capture_type": "description_probe_loopback"},
            )
            audio_capture.start()

        # Start optional loopback recording while the target is still paused,
        # so the first resumed movie frame is within the capture window.  A
        # raw continue packet is required for checkpoint states: DuckStation
        # can leave ``StartPaused`` states stopped after a GDB ``D`` detach.
        if window is not None:
            window.focus()
        resume_reply = gdb.resume()
        manifest["gdb"]["resume_reply"] = resume_reply
        manifest["gdb"]["resume_method"] = "continue_ack_idle_connection"
        manifest["gdb"]["detached_before_capture"] = False
        manifest["gdb"]["capture_commands"] = "none; idle connection retained until cleanup"

        manifest["status"] = "running"
        manifest["started_capture_utc"] = _utc_now()
        _write_json(manifest_path, manifest)
        capture_result = _capture(
            process, ram, window,
            session=session, screenshot_dir=screenshot_dir,
            duration=args.duration, poll_ms=args.poll_ms,
            screenshot_seconds=args.screenshot_seconds, clocks=clocks,
            common_context=common_context,
            samples_path=samples_path, next_stage=next_stage,
            description_playback=description_playback,
            description_events=description_events,
        )
        manifest["capture"] = capture_result
        if next_stage is not None and not capture_result["postwin_save_question_declined"]:
            raise ProbeError(
                f"Stage {next_stage - 1} clear checkpoint did not reach its verified Save? prompt"
            )
        status = "completed"
    except BaseException as exc:
        error_text = f"{type(exc).__name__}: {exc}"
        manifest["error"] = error_text
        raise
    finally:
        if description_playback is not None:
            try:
                # This emits a scoped stop event for any line still active and
                # prevents speech from surviving the bounded probe.
                description_playback.close()
            except BaseException as exc:
                manifest.setdefault("cleanup_errors", []).append(
                    f"description: {type(exc).__name__}: {exc}"
                )
        if description_events is not None:
            try:
                description_events.close()
            except BaseException as exc:
                manifest.setdefault("cleanup_errors", []).append(
                    f"description_events: {type(exc).__name__}: {exc}"
                )
        if audio_capture is not None:
            try:
                audio_capture.stop()
            except BaseException as exc:
                manifest.setdefault("cleanup_errors", []).append(f"audio: {type(exc).__name__}: {exc}")
        if gdb is not None:
            try:
                gdb.close()
            except BaseException as exc:
                manifest.setdefault("cleanup_errors", []).append(f"gdb: {type(exc).__name__}: {exc}")
        process_result = _close_owned_process(process, window)
        manifest["process"] = process_result
        if ram is not None:
            ram.close()
        try:
            settings_path.write_bytes(original_settings)
            manifest["settings_restored"] = settings_path.read_bytes() == original_settings
        except BaseException as exc:
            manifest.setdefault("cleanup_errors", []).append(f"settings: {type(exc).__name__}: {exc}")
            manifest["settings_restored"] = False
        manifest["status"] = status
        manifest["stopped_utc"] = _utc_now()
        if error_text is not None:
            manifest["error"] = error_text
        _write_json(manifest_path, manifest)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return run(args)
    except (ProbeError, OSError, ValueError) as exc:
        print(f"DESCRIPTION_PROBE_ERROR {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
