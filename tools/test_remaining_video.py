"""Protect remaining movie timelines, policy, and checked cache reuse."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import remaining_video as video


class RemainingMovieTests(unittest.TestCase):
    def setUp(self):
        self.source = json.loads(video.SOURCE.read_text(encoding='utf-8'))
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.path = self.folder / 'source.json'
        self.write_source()
        override = patch.object(video, 'SOURCE', self.path)
        override.start()
        self.addCleanup(override.stop)

    def write_source(self):
        self.path.write_text(json.dumps(self.source, ensure_ascii=False), encoding='utf-8')

    def test_crt_margin_scales_with_movie_height(self):
        for movie in video.load_source()['movies']:
            style = next(line for line in video.ass_document(movie).splitlines()
                         if line.startswith('Style: Dialogue,'))
            self.assertEqual(int(style.split(',')[-2]), {240: 28, 480: 56}[movie['height']])

    def test_wrong_frame_profile_is_rejected(self):
        self.source['movies'][0]['fps'] = 29
        self.write_source()
        with self.assertRaisesRegex(ValueError, 'frame profile'):
            video.load_source()

    def test_segment_gap_cannot_change_frame_alignment(self):
        self.source['movies'][2]['segments'][1]['start_frame'] += 1
        self.write_source()
        with self.assertRaisesRegex(ValueError, 'Discontinuous'):
            video.load_source()

    def test_overlapping_cues_are_rejected(self):
        self.source['cue_sets']['ending'][1]['start_frame'] -= 1
        self.write_source()
        with self.assertRaisesRegex(ValueError, 'Overlapping'):
            video.load_source()

    def test_ass_override_cannot_enter_translation(self):
        self.source['cue_sets']['ferry'][0]['text'] = '{\\pos(0,0)}Text'
        self.write_source()
        with self.assertRaisesRegex(ValueError, 'text/ID'):
            video.load_source()

    def test_english_plot_subtitles_cannot_survive_under_russian_overlay(self):
        self.source['movies'][2]['segments'][2]['source'] = 'english'
        self.write_source()
        with self.assertRaisesRegex(ValueError, 'clean Japanese'):
            video.load_source()

    def test_clipped_credits_keep_original_cuts_and_ferry_uses_only_japanese(self):
        movies = video.load_source()['movies']
        for movie in movies[:2]:
            self.assertNotIn('[1:v]', video.filter_graph(movie, 'cues.ass'))
        for movie in movies[2:]:
            movie['credit_first_frame'] = 2927
            graph = video.filter_graph(movie, 'cues.ass')
            self.assertIn('trim=start_frame=33:', graph)
            self.assertIn('end_frame=6212,', graph)
            if movie['movie'] == 'movie/m15.pss':
                self.assertIn('trim=start_frame=8765:end_frame=9018', graph)
                self.assertIn('trim=start_frame=6091:end_frame=6212', graph)
            movie['credit_first_frame'] = 2961
            with self.assertRaisesRegex(ValueError, 'too late'):
                video.filter_graph(movie, 'cues.ass')

    def test_cache_inputs_ignore_english_notes_but_track_visible_text_and_timing(self):
        movie = video.load_source()['movies'][0]
        before = video.render_inputs(b'japanese', b'english', movie, {'runtime': 'fixed'})
        changed = copy.deepcopy(movie)
        changed['cues'][0]['en'] += ' editor note'
        self.assertEqual(before, video.render_inputs(b'japanese', b'english', changed, {'runtime': 'fixed'}))
        changed['cues'][0]['text'] += '!'
        self.assertNotEqual(before, video.render_inputs(b'japanese', b'english', changed, {'runtime': 'fixed'}))
        changed = copy.deepcopy(movie)
        changed['cues'][0]['end_frame'] -= 1
        self.assertNotEqual(before, video.render_inputs(b'japanese', b'english', changed, {'runtime': 'fixed'}))

    def test_cache_reuse_checks_hash_verified_frames_and_original_audio(self):
        movie = video.load_source()['movies'][0]
        payload = b'checked movie payload'
        inputs = {'source': 'fixed'}
        digest = hashlib.sha256(payload).hexdigest()
        report = dict(output_sha256=digest, decoded_frames_verified=movie['frame_count'],
                      original_audio=[1, 'audio'])
        video.write_cache(self.folder, 'key', inputs, payload, report)
        with patch.object(video, 'audio_digest', return_value=(1, 'audio')):
            cached = video.read_cache(self.folder, 'key', inputs, b'japanese', movie)
            self.assertEqual(cached[0], payload)
            self.assertTrue(cached[1]['cache_hit'])
            (self.folder / 'movie.pss').write_bytes(b'corrupt movie payload')
            self.assertIsNone(video.read_cache(self.folder, 'key', inputs, b'japanese', movie))


if __name__ == '__main__':
    unittest.main()
