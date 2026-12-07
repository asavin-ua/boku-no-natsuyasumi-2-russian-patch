"""Supplemental catalogue collisions, timed pages and native badge boundaries."""
import copy
import hashlib
import json
from pathlib import Path
import re
import struct
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw

import prepare
from game_text import resource_location
from localize import apply_translations
from remaining_ui import compile_paper_badge
from texture import Texture


class AdditionalTextTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / 'reference').mkdir()
        (self.root / 'sources').mkdir()
        self.base = self.entry('base', 1)
        self.extra = self.entry('extra', 4)
        self.extra['expected_source_sha256'] = ['a' * 64]

    def entry(self, text, line):
        return dict(id=hashlib.sha256(('\0' + text).encode()).hexdigest()[:16],
                    ja='', en=text, ru='stale', status='done',
                    occurrences=[dict(file='additional/MAP/en/m_a11000.po',
                                      comment=f'Table:1-Line:{line}')])

    def read(self):
        (self.root / 'reference/text-catalog.json').write_text(
            json.dumps(dict(entries=[self.base])), encoding='utf-8')
        (self.root / 'sources/additional-text.json').write_text(
            json.dumps(dict(format=1, entries=[self.extra])), encoding='utf-8')
        with patch.object(prepare, 'ROOT', self.root):
            return prepare.read_catalog()

    def test_merge_keeps_hash_guard_and_recomputes_statistics(self):
        entries, stats = self.read()
        self.assertEqual(stats['unique_pairs'], 2)
        self.assertEqual(stats['occurrences'], 2)
        self.assertEqual(entries[1]['expected_source_sha256'], ['a' * 64])
        self.assertEqual(entries[1]['ru'], '')
        self.assertEqual(entries[1]['status'], 'todo')
        self.assertEqual(resource_location(entries[1]['occurrences'][0]),
                         ('map/m_a11000.bin', (1, 4)))

    def test_rejects_collision_with_existing_physical_position(self):
        self.extra['occurrences'] = copy.deepcopy(self.base['occurrences'])
        with self.assertRaisesRegex(ValueError, 'position already registered'):
            self.read()

    def test_rejects_duplicate_id(self):
        self.extra.update(id=self.base['id'], en=self.base['en'])
        with self.assertRaisesRegex(ValueError, 'Duplicate text catalog ID'):
            self.read()

    def test_rejects_missing_or_invalid_source_hash(self):
        for hashes in [None, [], ['not-a-hash']]:
            with self.subTest(hashes=hashes):
                if hashes is None:
                    self.extra.pop('expected_source_sha256', None)
                else:
                    self.extra['expected_source_sha256'] = hashes
                with self.assertRaisesRegex(ValueError, 'source hashes'):
                    self.read()

    def test_live_supplement_preserves_all_timing_and_four_line_pages(self):
        entries, _ = prepare.read_catalog()
        apply_translations(entries)
        extra = [e for e in entries if 'expected_source_sha256' in e]
        self.assertEqual(len(extra), 12)
        positions = [resource_location(o) for e in extra for o in e['occurrences']]
        self.assertEqual(len(positions), 192)
        self.assertEqual(len(set(positions)), 192)
        for entry in extra:
            self.assertTrue(entry['ru'])
            self.assertEqual(re.findall(r'\{WAIT=[^}]+\}', entry['en']),
                             re.findall(r'\{WAIT=[^}]+\}', entry['ru']))
            for page in re.split(r'\{WAIT=[^}]+\}', entry['ru']):
                self.assertLessEqual(len(page.strip('\n').splitlines()), 4)


class PaperBadgeTests(unittest.TestCase):
    def fixture(self):
        # The original grey ink has alpha 254, without a matching paper CLUT entry.
        indices = Image.new('L', (100, 80))
        draw = ImageDraw.Draw(indices)
        draw.rounded_rectangle((8, 8, 90, 65), radius=8, fill=2, outline=1, width=2)
        draw.rectangle((25, 18, 35, 48), fill=3)
        draw.line((24, 18, 24, 48), fill=1)
        pixels = np.asarray(indices).reshape(-1)
        packed = (pixels[::2] | pixels[1::2] << 4).tobytes()
        palette = bytes((0,0,0,0, 0,0,0,128, 222,222,222,128, 87,87,87,127)) + bytes(48)
        header = b'TIM2\x04\x00\x01\x00' + bytes(8)
        picture = struct.pack('<IIIHHBBBBHH', 48+len(packed)+64, 64, len(packed),
                              48, 16, 0, 1, 3, 4, 100, 80) + bytes(24)
        return header + picture + packed + palette

    def test_erases_old_254_alpha_ink_without_ghosts_or_frame_changes(self):
        raw = self.fixture()
        region = dict(rect=[0,0,100,72], text_rect=[45,25,80,45], text='Да', size=16)
        encoded = compile_paper_badge(raw, region)
        before, after = np.asarray(Texture(raw).image), np.asarray(Texture(encoded).image)
        np.testing.assert_array_equal(after[18:49,24:36,:3], 222)
        mask = before[:,:,3] < 250
        np.testing.assert_array_equal(before[mask], after[mask])
        np.testing.assert_array_equal(before[72:], after[72:])
        self.assertEqual(raw[:64], encoded[:64])
        self.assertEqual(raw[-64:], encoded[-64:])

    def test_rejects_lettering_on_native_outline(self):
        with self.assertRaisesRegex(ValueError, 'overlaps native outline'):
            compile_paper_badge(self.fixture(),
                dict(rect=[0,0,100,72], text_rect=[0,0,10,10], text='Д', size=16))


if __name__ == '__main__':
    unittest.main()
