import _bootstrap
import unittest
import queue
import threading
from unittest.mock import Mock
from duckstation_monitor import STATE,CUE_POLL_GAP_NS,Stage1Monitor,completed_scene_reset,cue_suppression_reason,read_monitor_sample


class DescriptionFailureTests(unittest.TestCase):
    def test_description_cleanup_failure_does_not_stop_menu_speech(self):
        monitor=Stage1Monitor.__new__(Stage1Monitor)
        monitor.stop_event=threading.Event()
        monitor.spoken=Mock()
        monitor.spoken.get.side_effect=[queue.Empty, 'Start.']
        monitor.speech=Mock()
        monitor.speech.say.side_effect=lambda text:monitor.stop_event.set()
        monitor.capture=Mock()
        monitor.capture.record_event.side_effect=OSError('Recorder unavailable')
        failed=Mock()
        failed.poll.side_effect=OSError('Description sampler unavailable')
        failed.close.side_effect=OSError('Description cleanup unavailable')
        monitor.description=failed
        monitor._speech()
        self.assertIsNone(monitor.description)
        failed.close.assert_called_once_with()
        monitor.speech.say.assert_called_once_with('Start.')


class SceneResetTests(unittest.TestCase):
    def test_stage3_entry_does_not_announce_a_final_score(self):
        self.assertFalse(completed_scene_reset(False, 4134, 0, False))

    def test_preroll_and_retry_are_not_completed_rounds(self):
        self.assertFalse(completed_scene_reset(True, 0xFFFFFF70, 0, False))
        self.assertFalse(completed_scene_reset(True, 26153, 0, True))

    def test_observed_round_end_can_announce(self):
        self.assertTrue(completed_scene_reset(True, 26153, 0, False))


class CueSuppressionTests(unittest.TestCase):
    ENABLED={'cue_emission_enabled':True}
    def test_cues_play_on_good_bad_and_awful(self):
        self.assertIsNone(cue_suppression_reason(self.ENABLED,1_000_000,False))

    def test_cool_freestyle_mutes_note_cues(self):
        self.assertEqual(cue_suppression_reason(self.ENABLED,1_000_000,True),'cool_freestyle')

    def test_unvalidated_stage_wins_over_freestyle(self):
        self.assertEqual(cue_suppression_reason({'cue_emission_enabled':False},1_000_000,True),'pending_stage_validation')

    def test_poll_gap_still_suppresses_when_not_freestyling(self):
        self.assertEqual(cue_suppression_reason(self.ENABLED,CUE_POLL_GAP_NS+1,False),'poll_gap')
        self.assertIsNone(cue_suppression_reason(self.ENABLED,CUE_POLL_GAP_NS,False))


class DiagnosticReadTests(unittest.TestCase):
    class FakeRAM:
        def __init__(self):
            self.reads=[]

        def read(self,address,size):
            self.reads.append((address,size))
            return bytes(size)

    def test_off_mode_keeps_required_gameplay_state_but_skips_log_snapshots(self):
        ram=self.FakeRAM()
        a,common,result,roots,b=read_monitor_sample(ram,False)
        self.assertEqual(len(a),0xb0)
        self.assertEqual(len(b),0xb0)
        self.assertEqual(len(common),0x148)  # Still contains score at offset 0x146.
        self.assertEqual(len(result[0]),4)   # Retry/dialog latch remains monitored.
        self.assertEqual(result[1],b'')
        self.assertEqual(ram.reads,[(STATE,0xb0),(0x800916d0,0x148),(0x8006ed74,4),
                                    (0x800943d0,8),(STATE,0xb0)])

    def test_diagnostics_mode_retains_full_event_snapshots(self):
        ram=self.FakeRAM()
        _,common,result,_,_=read_monitor_sample(ram,True)
        self.assertEqual(len(common),0x170)
        self.assertEqual(len(result[1]),64)
        self.assertIn((0x80092f10,64),ram.reads)
