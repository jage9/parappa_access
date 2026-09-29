"""Regression checks that run without Windows APIs or a game image."""
import _bootstrap
import ast
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import launcher_settings
from duckstation_subtitles import ECHO, LYRIC, SCENE, TITLE, SubtitleReader
from test_duckstation_subtitles import FakeRAM, LINE_A, CALL_LINE, ANSWER_LINE, EN_TABLE

ROOT = Path(__file__).resolve().parents[1]


def load_function(path, name, namespace, class_name=None):
	"""Load the real function body without importing Windows-only entry points."""
	tree = ast.parse((ROOT / path).read_text(encoding='utf-8'))
	body = tree.body
	if class_name:
		body = next(node for node in body if isinstance(node, ast.ClassDef) and node.name == class_name).body
	function = next(node for node in body if isinstance(node, ast.FunctionDef) and node.name == name)
	exec(compile(ast.Module(body=[function], type_ignores=[]), str(ROOT / path), 'exec'), namespace)
	return namespace[name]


class SubtitleRegressionTests(unittest.TestCase):
	def test_table_replacement_at_same_address_invalidates_membership(self):
		ram = FakeRAM()
		reader = SubtitleReader(ram)
		ram.show(LINE_A, 82)
		self.assertEqual(reader.poll()[1], SCENE)
		ram.show(0, 0)
		reader.poll()
		ram.store(EN_TABLE, struct.pack('<3I', 0, CALL_LINE, CALL_LINE))
		ram.show(LINE_A, 82)
		self.assertEqual(reader.poll()[1], LYRIC)

	def test_timing_replacement_at_same_address_refreshes_title(self):
		ram = FakeRAM()
		reader = SubtitleReader(ram)
		ram.show(LINE_A, 82)
		self.assertEqual(reader.poll()[1], SCENE)
		ram.show(0, 0)
		reader.poll()
		ram.time_first_line(0, 0)
		ram.show(LINE_A, 82)
		self.assertEqual(reader.poll()[1], TITLE)

	def test_blank_interval_preserves_echo_but_round_reset_forgets_it(self):
		ram = FakeRAM()
		reader = SubtitleReader(ram)
		ram.show(CALL_LINE, 120)
		self.assertEqual(reader.poll()[1], LYRIC)
		ram.show(0, 0)
		reader.poll()
		ram.show(ANSWER_LINE, 120)
		self.assertEqual(reader.poll()[1], ECHO)
		ram.show(CALL_LINE, 120)
		self.assertEqual(reader.poll()[1], LYRIC)
		reader.reset()
		self.assertEqual(reader.poll()[1], LYRIC)

	def test_launcher_reloads_child_toggles_before_unrelated_save(self):
		with TemporaryDirectory() as folder:
			path = Path(folder) / 'settings.json'
			launcher_settings.save_settings(launcher_settings.default_settings(), path)
			def child_run(*args, **kwargs):
				launcher_settings.update_settings({'subtitles': True, 'lyrics': True}, path)
				return SimpleNamespace(returncode=0)
			namespace = {
				'ROOT': ROOT, 'LOGS': Path(folder), 'sys': SimpleNamespace(executable='python'),
				'subprocess': SimpleNamespace(run=child_run), 'launcher_settings': launcher_settings,
			}
			play = load_function('scripts/accessible-menu.py', 'play_duckstation', namespace, 'Menu')
			save = load_function('scripts/accessible-menu.py', 'save_settings', namespace, 'Menu')
			menu = SimpleNamespace(
				_close_practice_audio=Mock(), speech=Mock(), windowed=False,
				panned_cues=True, audio_output=None, cue_volume=100, diagnostics=False,
				handoff_sound=True, game_speech_enabled=True, subtitles=False, lyrics=False,
				preferences_path=path, legacy_panning_path=Path(folder) / 'legacy.txt',
			)
			play(menu, audio_output='USB Headphones')
			self.assertTrue(menu.subtitles)
			self.assertTrue(menu.lyrics)
			menu.cue_volume = 130
			save(menu)
			settings = launcher_settings.load_settings(path)
			self.assertTrue(settings['subtitles'])
			self.assertTrue(settings['lyrics'])
			self.assertEqual(settings['cue_volume'], 130)

	def test_boot_worker_closes_handle_on_read_failure(self):
		worker = load_function('scripts/duckstation-compare.py', 'speak_boot_subtitles', {})
		reader = Mock()
		reader.poll.side_effect = OSError('emulator closed')
		stop = Mock()
		stop.wait.return_value = False
		worker(reader, stop)
		reader.ram.close.assert_called_once_with()

	def test_boot_worker_keeps_handle_open_during_speech_and_closes_afterward(self):
		reader = Mock()
		reader.poll.return_value = ('Dialogue', SCENE)
		stop = Mock()
		stop.wait.side_effect = [False, True]
		speech = Mock()
		speech.say.side_effect = lambda *args, **kwargs: reader.ram.close.assert_not_called()
		worker = load_function('scripts/duckstation-compare.py', 'speak_boot_subtitles', {
			'preferences': {'subtitles': True}, 'speech': speech,
		})
		worker(reader, stop)
		speech.say.assert_called_once_with('Dialogue', interrupt=False)
		reader.ram.close.assert_called_once_with()
