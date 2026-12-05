import unittest
import _bootstrap
import importlib.util
from pathlib import Path
from unittest.mock import Mock

from cutscene_description import Description, DescriptionTimeline, DescriptionPlayback


class AuthoredTrackTests(unittest.TestCase):
    def test_tracks_have_verified_movie_bounds_and_speakable_windows(self):
        from cutscene_tracks import TRACKS
        from duckstation_movie import MOVIE_MAX_FRAMES
        DescriptionTimeline(TRACKS)  # Also validates ordering and overlap.
        self.assertTrue(set(TRACKS).issubset(MOVIE_MAX_FRAMES))
        for movie, cues in TRACKS.items():
            for cue in cues:
                with self.subTest(movie=movie, frame=cue.start):
                    self.assertLess(cue.end, MOVIE_MAX_FRAMES[movie])
                    # User-approved faster authoring budget (220 wpm), not a
                    # change to their screen reader or a guarantee of voice rate.
                    self.assertLessEqual(len(cue.text.split()) / ((cue.end - cue.start) / 15), 220 / 60)


class DescriptionPlaybackTests(unittest.TestCase):
    def test_dispatch_and_subtitle_cancellation(self):
        sampler = Mock(dialogue_active=False)
        sampler.poll.return_value = ('intro', 15)
        speech = Mock()
        player = DescriptionPlayback(sampler, speech,
                    {'intro': (Description(15, 45, 'A car pulls up.'),)})
        player.poll(0)
        speech.say_description.assert_called_once_with('A car pulls up.', 1)
        sampler.dialogue_active = True
        sampler.poll.return_value = ('intro', 16)
        player.poll(.06)
        speech.stop_description.assert_called_once_with(1)
        player.close()
        self.assertEqual(speech.stop_description.call_count, 1)


class DescriptionSpeechOwnershipTests(unittest.TestCase):
    def test_expired_description_cannot_stop_new_menu_or_result(self):
        spec = importlib.util.spec_from_file_location('description_test_menu',
            Path(__file__).resolve().parents[1] / 'scripts' / 'accessible-menu.py')
        menu = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(menu)
        speech = menu.Speech(enabled=False)
        speech.backend = Mock()
        speech.say_description('A car pulls up.', 1)
        speech.say('Stage 1 cleared. Score 159.')
        speech.stop_description(1)
        speech.backend.stop.assert_not_called()
        speech.say_description('The curtain falls.', 2)
        speech.stop_description(1)
        speech.backend.stop.assert_not_called()
        speech.stop_description(2)
        speech.backend.stop.assert_called_once_with()


class DescriptionTimelineTests(unittest.TestCase):
    def make(self):
        return DescriptionTimeline({'intro': (
            Description(15, 45, 'A car pulls up.'),
            Description(90, 120, 'PaRappa looks away.'),
        ), 'ending': (Description(0, 30, 'The curtain falls.'),)})

    def test_progress_speaks_once_and_stops_before_dialogue(self):
        timeline = self.make()
        self.assertEqual(timeline.poll('intro', 14, 0), [])
        self.assertEqual(timeline.poll('intro', 15, .06), [('start', 1, 'A car pulls up.')])
        self.assertEqual(timeline.poll('intro', 15, .08), [])
        self.assertEqual(timeline.poll('intro', 44, .2), [])
        self.assertEqual(timeline.poll('intro', 45, .3), [('stop', 1, '')])

    def test_attach_midline_is_silent(self):
        self.assertEqual(self.make().poll('intro', 24, 0), [])

    def test_dialogue_immediately_cancels_and_drops_due_lines(self):
        timeline = self.make()
        timeline.poll('intro', 15, 0)
        self.assertEqual(timeline.poll('intro', 16, .06, blocked=True), [('stop', 1, '')])
        self.assertEqual(timeline.poll('intro', 90, .1, blocked=True), [])
        self.assertEqual(timeline.poll('intro', 91, .2), [])

    def test_verified_held_text_window_never_covers_new_subtitle(self):
        track = {'intro': (Description(15, 45, 'A car pulls up.', allow_held_subtitle=True),)}
        for changed in ((0, 999), None):
            timeline = DescriptionTimeline(track)
            timeline.poll('intro', 0, -.1, blocked=True, dialogue_key=(0, 123))
            timeline.poll('intro', 14, -.01, blocked=True, dialogue_key=(0, 123))
            self.assertEqual(timeline.poll('intro', 15, 0, blocked=True, dialogue_key=(0, 123)),
                             [('start', 1, 'A car pulls up.')])
            self.assertEqual(timeline.poll('intro', 16, .07, blocked=True, dialogue_key=(0, 123)), [])
            self.assertEqual(timeline.poll('intro', 17, .14, blocked=True, dialogue_key=changed),
                             [('stop', 1, '')])
        self.assertEqual(DescriptionTimeline(track).poll('intro', 15, 0, blocked=True), [])

    def test_held_text_permission_ends_when_subtitle_clears(self):
        timeline = DescriptionTimeline({'intro': (
            Description(15, 45, 'A car pulls up.', allow_held_subtitle=True),)})
        timeline.poll('intro', 0, -.1, blocked=True, dialogue_key=(0, 123))
        timeline.poll('intro', 14, -.01, blocked=True, dialogue_key=(0, 123))
        timeline.poll('intro', 15, 0, blocked=True, dialogue_key=(0, 123))
        timeline.poll('intro', 16, .07)
        self.assertEqual(timeline.poll('intro', 17, .14, blocked=True, dialogue_key=(0, 123)),
                         [('stop', 1, '')])

    def test_skipping_drops_backlog_including_near_landing_window(self):
        timeline = self.make()
        timeline.poll('intro', 15, 0)
        self.assertEqual(timeline.poll('intro', 92, .1), [('stop', 1, '')])

    def test_missing_samples_and_pause_cancel_without_repeating(self):
        for movie, frame in ((None, None), ('intro', 15)):
            with self.subTest(movie=movie):
                timeline = self.make()
                timeline.poll('intro', 15, 0)
                self.assertEqual(timeline.poll(movie, frame, .1), [])
                self.assertEqual(timeline.poll(movie, frame, .31), [('stop', 1, '')])
                self.assertEqual(timeline.poll('intro', 16, .4), [])

    def test_new_movie_replaces_owned_line(self):
        timeline = self.make()
        timeline.poll('intro', 15, 0)
        self.assertEqual(timeline.poll('ending', 0, .1),
                         [('stop', 1, ''), ('start', 2, 'The curtain falls.')])

    def test_replay_rearms_and_gameplay_clear_cancels(self):
        timeline = self.make()
        timeline.poll('intro', 15, 0)
        self.assertEqual(timeline.clear(), [('stop', 1, '')])
        self.assertEqual(timeline.poll('intro', 15, .1), [('start', 2, 'A car pulls up.')])
        timeline.poll('intro', 100, .2)
        timeline.poll('intro', 0, .3)
        timeline.poll('intro', 14, .4)
        self.assertEqual(timeline.poll('intro', 15, .5), [('start', 3, 'A car pulls up.')])

    def test_invalid_or_overlapping_windows_rejected(self):
        with self.assertRaises(ValueError):
            Description(10, 10, 'Invalid')
        with self.assertRaises(ValueError):
            DescriptionTimeline({'intro': (Description(0, 20, 'One'), Description(19, 30, 'Two'))})


if __name__ == '__main__':
    unittest.main()
