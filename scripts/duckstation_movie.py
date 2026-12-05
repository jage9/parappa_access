"""Read-only identity and frame sampling for the retail STR movie player.

The CD player leaves its active-file sector set after a movie ends, so a
valid sample also needs a progressing decoder frame.  This module performs
no RAM writes and returns only ``(movie_key, frame)`` to the caller.
"""
from __future__ import annotations

import struct
import time


RAM_START = 0x80000000
RAM_END = 0x80200000
CD_START = 0x800493FC
CD_ACTIVE = 0x80049410
MOVIE_GLOBALS = 0x8006ED78
MOVIE_FRAME = 0x8006ED88
DIALOGUE_STATE = 0x801C3748
STALL_SECONDS = 0.30

# ISO extents from the pinned US image.  The source directories omit some
# gameplay numbers; the public-facing keys follow the six-stage story order.
MOVIES = {
    282907: ("opening", 1283),
    280924: ("title_animation", 196),
    262813: ("stage1_intro", 1809),
    241038: ("stage2_intro", 2175),
    216792: ("stage3_intro", 2422),
    188232: ("stage4_intro", 2853),
    161081: ("stage5_intro", 2712),
    140042: ("stage6_intro", 2101),
    13982: ("ending", 1653),
    136138: ("stage1_outro", 245),
    121976: ("stage2_outro", 81),
    107825: ("stage3_outro", 180),
    89566: ("stage4_outro", 309),
}
MOVIE_LBAS = {lba: key for lba, (key, _frames) in MOVIES.items()}
MOVIE_MAX_FRAMES = {key: frames for key, frames in MOVIES.values()}

# Main-executable signatures, independent of whichever scene overlay is live.
CODE_GUARDS = (
    (0x800273A4, 0x27BDFFD0),
    (0x80027414, 0xAF820348),
    (0x8001A534, 0xAC2293FC),
    (0x8001A614, 0xAC239410),
    (0x8002756C, 0x8F820348),
)


def _word(data: bytes) -> int:
    return struct.unpack_from("<I", data, 0)[0]


def _in_ram(address: int, size: int = 4) -> bool:
    return address % 4 == 0 and RAM_START <= address <= RAM_END - size


def _code_valid(ram) -> bool:
    try:
        return all(_word(ram.read(address, 4)) == value
                   for address, value in CODE_GUARDS)
    except (OSError, ValueError, struct.error):
        return False


def _read_movie(ram):
    """Read identity/frame twice, tolerating one real frame advancing."""
    try:
        cd_a = ram.read(CD_START, CD_ACTIVE + 4 - CD_START)
        movie_a = ram.read(MOVIE_GLOBALS, MOVIE_FRAME + 4 - MOVIE_GLOBALS)
        cd_b = ram.read(CD_START, CD_ACTIVE + 4 - CD_START)
        movie_b = ram.read(MOVIE_GLOBALS, MOVIE_FRAME + 4 - MOVIE_GLOBALS)
        start_a, active_a = _word(cd_a), _word(cd_a[CD_ACTIVE - CD_START:])
        start_b, active_b = _word(cd_b), _word(cd_b[CD_ACTIVE - CD_START:])
        pointer_a, frame_a = _word(movie_a), _word(movie_a[MOVIE_FRAME - MOVIE_GLOBALS:])
        pointer_b, frame_b = _word(movie_b), _word(movie_b[MOVIE_FRAME - MOVIE_GLOBALS:])
        if (start_a, active_a, pointer_a) != (start_b, active_b, pointer_b):
            return None
        if frame_b < frame_a or frame_b - frame_a > 1:
            return None
        return start_b, active_b, pointer_b, frame_b
    except (OSError, ValueError, struct.error):
        return None


def _read_dialogue(ram):
    """A torn dialogue pointer read is treated conservatively as active."""
    try:
        first = ram.read(DIALOGUE_STATE, 8)
        second = ram.read(DIALOGUE_STATE, 8)
        if first != second:
            return None
        return (_word(first), _word(first[4:]))
    except (OSError, ValueError, struct.error):
        return None


class MovieContext:
    """Stateful sampler suitable for the existing description worker."""

    def __init__(self, ram, *, clock=time.monotonic, stall_seconds=STALL_SECONDS):
        self.ram = ram
        self.clock = clock
        self.stall_seconds = stall_seconds
        self.movie = None
        self.frame = None
        self.progress_at = None
        self.pending = None
        self.dialogue_active = False
        self.dialogue_key = None
        self.valid_code = _code_valid(ram)

    def poll(self):
        self.dialogue_key = None
        if not self.valid_code:
            self.dialogue_active = False
            return None
        sample = _read_movie(self.ram)
        if sample is None:
            self.dialogue_active = False
            return None
        start, active, pointer, frame = sample
        self.dialogue_key = _read_dialogue(self.ram)
        self.dialogue_active = self.dialogue_key is None or any(self.dialogue_key)
        if (active != 1 or start not in MOVIES or not _in_ram(pointer, 0x24)):
            self.dialogue_active = False
            return None
        key, max_frames = MOVIES[start]
        if frame >= max_frames:
            self.dialogue_active = False
            return None
        now = self.clock()
        if self.movie != key or self.frame is None or frame < self.frame:
            # Require one observed advancing frame before handing a new or
            # rewound identity to the timeline; this prevents a paused/stale
            # decoder count from starting a cue at its landing frame.
            self.movie, self.frame, self.progress_at = key, frame, now
            self.pending = (key, frame)
            return None
        if self.pending is not None:
            pending_key, pending_frame = self.pending
            if key != pending_key:
                self.movie, self.frame, self.progress_at = key, frame, now
                self.pending = (key, frame)
                return None
            if frame <= pending_frame:
                return None
            self.pending = None
            self.frame, self.progress_at = frame, now
            return key, frame
        if frame > self.frame:
            self.frame, self.progress_at = frame, now
            return key, frame
        if self.progress_at is None:
            self.progress_at = now
        if now - self.progress_at >= self.stall_seconds:
            self.dialogue_active = False
            return None
        return key, frame
