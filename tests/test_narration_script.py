import _bootstrap
from pathlib import Path
import unittest

from cutscene_tracks import TRACKS


class NarrationReviewTests(unittest.TestCase):
    def test_review_copy_contains_every_authored_id_and_exact_text(self):
        path = Path(__file__).resolve().parents[1] / "NARRATION.md"
        narration = path.read_text(encoding="utf-8")
        for movie, cues in TRACKS.items():
            for cue in cues:
                with self.subTest(movie=movie, frame=cue.start):
                    self.assertIn(f"`{movie}:{cue.start}`", narration)
                    self.assertIn(f"`{cue.text}`", narration)


if __name__ == "__main__":
    unittest.main(verbosity=2)
