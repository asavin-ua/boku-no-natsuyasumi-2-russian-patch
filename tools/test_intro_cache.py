"""Cache behavior checks: unchanged movies never invoke the expensive renderer."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import intro_video
import pss


SUBTITLES = json.loads(intro_video.SOURCE.read_text(encoding='utf-8'))


class IntroCacheTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = copy.deepcopy(SUBTITLES)
        self.japanese = b'Japanese source movie'
        self.english = b'English source movie'
        self.sequence = 0
        self.runtime = {'encoder': 'fixed-test-encoder', 'recipe': 'first'}
        self._patch(intro_video, 'ROOT', self.root)
        self._patch(intro_video, 'load_subtitles', side_effect=lambda: copy.deepcopy(self.source))
        self.fingerprint = self._patch(intro_video, 'runtime_fingerprint', side_effect=lambda: copy.deepcopy(self.runtime))
        self._patch(pss, 'audio_digest', return_value=(11465, 'a' * 64))
        self.renderer = self._patch(intro_video, '_render_intro', side_effect=self.render)
        self.ffmpeg = self._patch(intro_video, 'run_ffmpeg', side_effect=AssertionError('Cache must not run FFmpeg'))

    def _patch(self, target, name, *args, **kwargs):
        replacement = patch.object(target, name, *args, **kwargs)
        result = replacement.start()
        self.addCleanup(replacement.stop)
        return result

    def render(self, japanese, english, source):
        self.sequence += 1
        output = b'Compiled Russian movie ' + str(self.sequence).encode()
        report = dict(movie=source['movie'], frames=source['frame_count'], fps=source['fps'],
                      subtitle_cues=len(source['cues']), english_credits_from_frame=source['credits_start_frame'],
                      decoded_frames_verified=source['frame_count'],
                      source_sha256=hashlib.sha256(japanese).hexdigest(),
                      english_reference_sha256=hashlib.sha256(english).hexdigest(),
                      output_sha256=hashlib.sha256(output).hexdigest(), audio_packets=11465,
                      original_audio_sha256='a' * 64, original_audio_preserved=True,
                      mux={}, emulator_tested=False)
        return output, report

    def compile(self):
        return intro_video.compile_intro(self.japanese, self.english, 4172)

    def movie_path(self):
        paths = list((self.root / 'work').rglob('*.pss'))
        self.assertEqual(len(paths), 1, 'Keep one current cached movie')
        return paths[0]

    def manifest_path(self):
        paths = list(self.movie_path().parent.glob('*.json'))
        self.assertEqual(len(paths), 1, 'Keep one current cache manifest')
        return paths[0]

    def test_crt_margin_moves_dialogue_only_and_invalidates_old_video(self):
        styles = [line for line in intro_video.ass_document(self.source).splitlines()
                  if line.startswith('Style: ')]
        self.assertEqual([int(line.split(',')[-2]) for line in styles], [56, 0])
        with patch.object(intro_video, 'subtitle_margin', return_value=40):
            self.compile()
        self.compile()
        self.assertEqual(self.renderer.call_count, 2)

    def test_cache_hit_skips_renderer_and_ffmpeg(self):
        first, first_report = self.compile()
        second, second_report = self.compile()
        self.assertEqual(first, second)
        self.assertEqual(first_report['output_sha256'], second_report['output_sha256'])
        self.renderer.assert_called_once()
        self.ffmpeg.assert_not_called()

    def test_unreadable_cache_is_not_replaced(self):
        with patch.object(Path, 'open', side_effect=PermissionError), \
                patch.object(intro_video, '_write_cache') as writer, \
                self.assertWarnsRegex(RuntimeWarning, 'Cache access denied'):
            data, report = self.compile()
        writer.assert_not_called()
        self.assertFalse(report['cache_written'])
        self.assertFalse(report['cache_hit'])
        self.assertEqual(hashlib.sha256(data).hexdigest(), report['output_sha256'])

    def test_denied_cache_write_can_use_render_but_render_failure_is_fatal(self):
        with patch.object(intro_video, '_write_cache', side_effect=PermissionError), \
                self.assertWarnsRegex(RuntimeWarning, 'Cache access denied'):
            _, report = self.compile()
        self.assertFalse(report['cache_written'])
        self.renderer.side_effect = PermissionError('render failed')
        with self.assertRaisesRegex(PermissionError, 'render failed'):
            self.compile()

    def test_other_cache_errors_are_not_silenced(self):
        with patch.object(intro_video, '_write_cache', side_effect=OSError('disk full')):
            with self.assertRaisesRegex(OSError, 'disk full'):
                self.compile()

    def test_other_translations_and_reference_notes_do_not_invalidate(self):
        first, _ = self.compile()
        (self.root / 'sources').mkdir(exist_ok=True)
        (self.root / 'sources/ru.tsv').write_text('Edited unrelated dialogue', encoding='utf-8')
        (self.root / 'project.json').write_text('{"version":"another-alpha"}', encoding='utf-8')
        self.source['notes'] = ['New editorial note']
        self.source['cues'][0]['en'] = 'Revised reference transcription'
        second, _ = self.compile()
        self.assertEqual(first, second)
        self.renderer.assert_called_once()

    def test_changed_russian_text_is_rendered_once_then_reused(self):
        first, _ = self.compile()
        self.source['cues'][0]['text'] = 'Новый перевод облаков.'
        changed, _ = self.compile()
        repeated, _ = self.compile()
        self.assertNotEqual(first, changed)
        self.assertEqual(changed, repeated)
        self.assertEqual(self.renderer.call_count, 2)

    def test_changed_subtitle_timing_invalidates(self):
        self.compile()
        self.source['cues'][0]['start_frame'] += 1
        self.compile()
        self.assertEqual(self.renderer.call_count, 2)

    def test_date_text_change_is_rendered_once_then_reused(self):
        original, _ = self.compile()
        self.source['date_card']['text'] = '2 августа 1975 года'
        changed, _ = self.compile()
        repeated, _ = self.compile()
        self.assertNotEqual(original, changed)
        self.assertEqual(changed, repeated)
        self.assertEqual(self.renderer.call_count, 2)

    def test_date_start_and_end_changes_invalidate(self):
        self.compile()
        self.source['date_card']['start_frame'] += 1
        self.compile()
        self.source['date_card']['end_frame'] -= 1
        self.compile()
        self.assertEqual(self.renderer.call_count, 3)

    def test_date_style_changes_invalidate(self):
        self.compile()
        card = self.source['date_card']
        changes = [('font_size', card['font_size'] + 1),
                   ('position', [card['position'][0] + 1, card['position'][1]]),
                   ('fade_in_frames', card['fade_in_frames'] + 1),
                   ('fade_out_frames', card['fade_out_frames'] + 1)]
        for index, (field, value) in enumerate(changes, start=2):
            with self.subTest(field=field):
                card[field] = value
                self.compile()
                self.assertEqual(self.renderer.call_count, index)

    def test_date_erasure_bounds_invalidate(self):
        self.compile()
        self.source['date_card']['erase_start_frame'] += 1
        self.compile()
        self.source['date_card']['erase_end_frame'] += 1
        self.compile()
        self.assertEqual(self.renderer.call_count, 3)

    def test_date_ass_event_preserves_all_twenty_spoken_subtitles(self):
        events = [line.split(',', 9) for line in intro_video.ass_document(self.source).splitlines()
                  if line.startswith('Dialogue:')]
        dates = [event for event in events if event[3] == 'Date']
        spoken = [event for event in events if event[3] == 'Dialogue']
        self.assertEqual(len(dates), 1)
        self.assertEqual(len(spoken), 20)
        self.assertIn(self.source['date_card']['text'], dates[0][9])
        self.assertEqual([event[9] for event in spoken],
                         [cue['text'].replace('\n', '\\N') for cue in self.source['cues']])

    def test_changed_japanese_source_invalidates(self):
        self.compile()
        self.japanese += b' revised'
        self.compile()
        self.assertEqual(self.renderer.call_count, 2)

    def test_clipped_opening_uses_relative_cut_and_invalidates_cache(self):
        graph = intro_video.filter_graph(dict(self.source, credit_first_frame=4172),
                                         self.root / 'intro.ass')
        self.assertIn('[0:v]trim=end_frame=4200', graph)
        self.assertIn('[1:v]trim=start_frame=28', graph)
        self.compile()
        intro_video.compile_intro(self.japanese, self.english, 4171)
        self.assertEqual(self.renderer.call_count, 2)

    def test_changed_english_credits_source_invalidates(self):
        self.compile()
        self.english += b' revised'
        self.compile()
        self.assertEqual(self.renderer.call_count, 2)

    def test_recipe_change_replaces_one_cache_without_version_directories(self):
        self.compile()
        path = self.movie_path()
        self.runtime['recipe'] = 'changed encoder or processing code'
        self.compile()
        self.assertEqual(self.renderer.call_count, 2)
        self.assertEqual(self.movie_path(), path)
        self.assertFalse(any(item.is_dir() for item in path.parent.iterdir()))

    def test_same_length_movie_corruption_forces_rebuild(self):
        original, _ = self.compile()
        self.movie_path().write_bytes(b'X' * len(original))
        rebuilt, _ = self.compile()
        self.assertEqual(self.renderer.call_count, 2)
        self.assertNotEqual(rebuilt, b'X' * len(original))

    def test_broken_manifest_forces_rebuild(self):
        self.compile()
        self.manifest_path().write_text('{broken JSON', encoding='utf-8')
        self.compile()
        self.assertEqual(self.renderer.call_count, 2)

    def test_failed_render_keeps_previous_valid_cache(self):
        original, _ = self.compile()
        old_text = self.source['cues'][0]['text']
        self.source['cues'][0]['text'] = 'A changed subtitle'
        self.renderer.side_effect = RuntimeError('Encoding failed')
        with self.assertRaisesRegex(RuntimeError, 'Encoding failed'):
            self.compile()
        self.source['cues'][0]['text'] = old_text
        restored, _ = self.compile()
        self.assertEqual(restored, original)
        self.assertEqual(self.renderer.call_count, 2)


if __name__ == '__main__':
    unittest.main()
