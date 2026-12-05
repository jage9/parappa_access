"""Hardware-free tests for the verified STR identity/frame sampler."""
import _bootstrap

import struct
import unittest

from duckstation_movie import (
    CD_ACTIVE,
    CD_START,
    CODE_GUARDS,
    DIALOGUE_STATE,
    MOVIE_FRAME,
    MOVIE_GLOBALS,
    MovieContext,
)


RAM_BASE = 0x80000000
RAM_SIZE = 0x200000
STAGE1_LBA = 262813
DECODER = 0x80150178


class FakeRAM:
    def __init__(self, *, lba=STAGE1_LBA, active=1, frame=0,
                 decoder=DECODER, dialogue=(0, 0)):
        self.data = bytearray(RAM_SIZE)
        self.word(CD_START, lba)
        self.word(CD_ACTIVE, active)
        self.word(MOVIE_GLOBALS, decoder)
        self.word(MOVIE_FRAME, frame)
        self.word(DIALOGUE_STATE, dialogue[0])
        self.word(DIALOGUE_STATE + 4, dialogue[1])
        for address, value in CODE_GUARDS:
            self.word(address, value)

    def read(self, address, size):
        offset = address - RAM_BASE
        if not 0 <= offset <= RAM_SIZE - size:
            raise ValueError("read outside fake RAM")
        return bytes(self.data[offset:offset + size])

    def word(self, address, value):
        offset = address - RAM_BASE
        self.data[offset:offset + 4] = struct.pack("<I", value)


class TornRAM(FakeRAM):
    def __init__(self, *, address, first, second):
        super().__init__()
        self.address, self.first, self.second, self.calls = address, first, second, 0

    def read(self, address, size):
        if address == CD_START and size == CD_ACTIVE + 4 - CD_START and self.address == CD_START:
            self.calls += 1
            block = bytearray(super().read(address, size))
            struct.pack_into("<I", block, 0, self.first if self.calls == 1 else self.second)
            return bytes(block)
        if address == MOVIE_GLOBALS and size == MOVIE_FRAME + 4 - MOVIE_GLOBALS and self.address == MOVIE_FRAME:
            self.calls += 1
            block = bytearray(super().read(address, size))
            struct.pack_into("<I", block, MOVIE_FRAME - MOVIE_GLOBALS,
                             self.first if self.calls == 1 else self.second)
            return bytes(block)
        return super().read(address, size)


class MovieContextTests(unittest.TestCase):
    def test_returns_story_key_and_frame_for_verified_movie(self):
        ram = FakeRAM(frame=69)
        context = MovieContext(ram)

        self.assertIsNone(context.poll())
        ram.word(MOVIE_FRAME, 70)
        self.assertEqual(context.poll(), ("stage1_intro", 70))
        self.assertFalse(context.dialogue_active)

    def test_maps_opening_and_title_extents(self):
        for lba, expected in ((282907, "opening"), (280924, "title_animation")):
            with self.subTest(lba=lba):
                ram = FakeRAM(lba=lba)
                context = MovieContext(ram)
                self.assertIsNone(context.poll())
                ram.word(MOVIE_FRAME, 1)
                self.assertEqual(context.poll(), (expected, 1))

    def test_rejects_unknown_inactive_bad_decoder_and_out_of_range_frame(self):
        cases = (
            FakeRAM(lba=1234),
            FakeRAM(active=0),
            FakeRAM(decoder=0x80200000),
            FakeRAM(frame=1809),
        )
        for ram in cases:
            with self.subTest():
                self.assertIsNone(MovieContext(ram).poll())

    def test_rejects_torn_identity_or_large_frame_change(self):
        cases = (
            TornRAM(address=CD_START, first=STAGE1_LBA, second=282907),
            TornRAM(address=MOVIE_FRAME, first=0, second=99),
        )
        for ram in cases:
            with self.subTest(address=hex(ram.address)):
                self.assertIsNone(MovieContext(ram).poll())

    def test_dialogue_pointer_is_exposed_and_torn_read_is_conservative(self):
        active_ram = FakeRAM(dialogue=(1, 0))
        active = MovieContext(active_ram)
        self.assertIsNone(active.poll())
        active_ram.word(MOVIE_FRAME, 1)
        self.assertEqual(active.poll(), ("stage1_intro", 1))
        self.assertTrue(active.dialogue_active)

        torn = FakeRAM()
        original = torn.read
        calls = [0]

        def changing(address, size):
            if address == DIALOGUE_STATE and size == 8:
                calls[0] += 1
                if calls[0] == 2:
                    torn.word(DIALOGUE_STATE, 1)
            return original(address, size)

        torn.read = changing
        context = MovieContext(torn)
        self.assertIsNone(context.poll())
        torn.word(MOVIE_FRAME, 1)
        self.assertEqual(context.poll(), ("stage1_intro", 1))
        self.assertTrue(context.dialogue_active)

    def test_stalled_active_cd_stream_expires(self):
        now = [10.0]
        ram = FakeRAM(frame=4)
        context = MovieContext(ram, clock=lambda: now[0])
        self.assertIsNone(context.poll())
        ram.word(MOVIE_FRAME, 5)
        self.assertEqual(context.poll(), ("stage1_intro", 5))
        now[0] += 0.31
        self.assertIsNone(context.poll())

    def test_frame_progress_refreshes_stall_lease(self):
        now = [20.0]
        ram = FakeRAM(frame=10)
        context = MovieContext(ram, clock=lambda: now[0])
        self.assertIsNone(context.poll())
        ram.word(MOVIE_FRAME, 11)
        self.assertEqual(context.poll(), ("stage1_intro", 11))
        for frame in range(12, 61):
            now[0] += 1.0 / 15.0
            ram.word(MOVIE_FRAME, frame)
            self.assertEqual(context.poll(), ("stage1_intro", frame))
        now[0] += 0.31
        self.assertIsNone(context.poll())


if __name__ == "__main__":
    unittest.main(verbosity=2)
