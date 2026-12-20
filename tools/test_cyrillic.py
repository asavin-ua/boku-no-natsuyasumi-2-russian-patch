"""Menu bearings, proportional bounds, and the fishing hint's real UV crop."""
import json
import unittest
from pathlib import Path
import numpy as np
from PIL import Image
from cyrillic import generate, atlas, CYRILLIC, ALIASES
from ui_graphics import place
from game_text import font_style, resource_location, ON_MEM_EVENT

ROOT = Path(__file__).resolve().parents[1]


class CyrillicSpacingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = (ROOT / 'resources/templates/bk_font.tms').read_bytes()
        cls.crc_original = bytes(0x16374) + (ROOT / 'resources/templates/font-widths.bin').read_bytes()
        cls.raw, cls.crc, cls.alphabets, _ = generate(cls.original, cls.crc_original)
        _, indices, palette = atlas(cls.raw)
        cls.alpha = palette[indices, 3]

    def glyph(self, char):
        slot = self.alphabets['menu'][char]
        x, y = slot % 23 * 22, slot // 23 * 22
        return self.alpha[y:y + 22, x:x + 22]

    def test_cyrillic_ink_fits_fixed_menu_advance_and_proportional_sample(self):
        for char in CYRILLIC + '«»№':
            if char in ALIASES:
                continue
            glyph = self.glyph(char)
            self.assertTrue(glyph.any(), char)
            # Column 9 is the separation before the next 10px menu cell.
            self.assertFalse(glyph[:, 9:].any(), char)
            width = self.crc[0x16374 + self.alphabets['menu'][char]]
            self.assertFalse(glyph[:, width:].any(), char)

    def test_menu_capitals_and_digits_share_cap_height_and_baseline(self):
        for char in 'АБВГЕЖЗИКЛМНОПРСТУФХЧШЪЫЬЭЮЯ0123456789':
            with self.subTest(char=char):
                rows = np.nonzero(self.glyph(char) >= 32)[0]
                self.assertEqual((rows.min(), rows.max()), (2, 16))
                self.assertFalse(self.glyph(char)[:, 9:].any())

    def test_class_selector_matches_japanese_labels_and_keeps_fixed_width(self):
        from prepare import read_catalog
        entry = next(e for e in read_catalog()[0] if e['id'] == 'ffe5829996c71399')
        self.assertEqual(entry['ja'], '123456789\nABCDEFGHI')
        for char in entry['ja'].replace('\n', ''):
            with self.subTest(char=char):
                rows, columns = np.nonzero(self.glyph(char) >= 32)
                self.assertEqual((rows.min(), rows.max()), (2, 16))
                self.assertLess(columns.max(), 9)
                self.assertEqual(self.crc[0x16374 + self.alphabets['menu'][char]], 10)

    def test_motyl_keeps_a_clear_column_and_narrow_g_is_centered(self):
        for char in 'Мотыль':
            self.assertFalse(self.glyph(char)[:, 9:].any(), char)
        ys, xs = np.nonzero(self.glyph('г'))
        self.assertGreaterEqual(xs.min(), 1)
        self.assertLessEqual(xs.max(), 8)
        self.assertLessEqual(abs(int(xs.min()) - (9 - int(xs.max()))), 1)

    def test_capitals_and_lowercase_match_dialogue_height_and_keep_accents(self):
        for char, alias in [('Б', 'В'), ('в', 'о')]:
            slot = self.alphabets['base'][alias]
            x, y = slot % 23 * 22, slot // 23 * 22
            rows = np.nonzero(self.alpha[y:y + 22, x:x + 22])[0]
            ink = np.nonzero(self.glyph(char))[0]
            self.assertEqual((ink.min(), ink.max()), (rows.min(), rows.max()))
        for char in 'ЁЙёй':
            with self.subTest(char=char):
                rows = self.glyph(char).any(axis=1)
                self.assertGreaterEqual(np.count_nonzero(rows[1:] & ~rows[:-1]) + int(rows[0]), 2)

    def test_fish_description_alias_uses_narrow_menu_glyphs_not_dialogue_glyphs(self):
        entry = dict(en='Do not rush.', ru='Не спеши.')
        for filename in ('root/fish_info-msg/en.po',
                         'root/fishing-msg/IMG/en/system/submenu/fish/fish_info.msg.po'):
            target, _ = resource_location(dict(file=filename, comment='Table:0-Line:0'))
            self.assertEqual(font_style(entry, target), 'menu')
        for char in 'Не':
            self.assertNotEqual(self.alphabets['menu'][char], self.alphabets['base'][char])
            self.assertFalse(self.glyph(char)[:, 9:].any(), char)
        # Keep the existing dialogue, event, meal, and Simon font choices.
        for target in ('map/m_a01000.bin', ON_MEM_EVENT, 'img/system/eat.msg'):
            self.assertEqual(font_style(entry, target), 'base')
        self.assertEqual(font_style(entry, 'map/m_z01000.bin'), 'menu')
        self.assertEqual(font_style(dict(en='Simon:', ru='Саймон:'), 'map/m_a01000.bin'), 'simon')

    def test_only_russian_and_shared_menu_shapes_redrawn_and_widths_preserved(self):
        _, original_indices, original_palette = atlas(self.original)
        _, new_indices, new_palette = atlas(self.raw)
        edited = {self.alphabets['menu'][c] for c in CYRILLIC + '«»№' if c not in ALIASES}
        shared = {self.alphabets['menu'][c] for c in ''.join(ALIASES) + '0123456789ABCDEFGHI'}
        self.assertEqual(len(shared), 32)
        outside = np.ones(original_indices.shape, dtype=bool)
        for slot in edited | shared:
            x, y = slot % 23 * 22, slot // 23 * 22
            outside[y:y + 22, x:x + 22] = False
        np.testing.assert_array_equal(original_indices[outside], new_indices[outside])
        np.testing.assert_array_equal(original_palette, new_palette)
        for i, (before, after) in enumerate(zip(self.crc_original, self.crc)):
            if before != after:
                self.assertIn(i - 0x16374, edited)
        for style in self.alphabets.values():
            for char, latin in ALIASES.items():
                self.assertEqual(style[char], style[latin])

    def test_entire_fishing_hint_is_inside_native_buv_with_vertical_margin(self):
        spec = json.loads((ROOT / 'sources/remaining-ui.json').read_text(encoding='utf-8'))
        region, = [r for r in spec['regions'] if r['text'].startswith('*Одной')]
        canvas = Image.new('RGBA', (384, 64))
        place(canvas, tuple(region.get('text_rect', region['rect'])), region['text'], region['size'], scale=4)
        # Retail/Hilltop BUV: (x=0, y=44, w=372, h=18).
        left, top, right, bottom = canvas.getbbox()
        self.assertGreaterEqual(top, 46)
        self.assertLessEqual(bottom, 60)
        self.assertGreaterEqual(left, 2)
        self.assertLessEqual(right, 370)
        self.assertTrue(canvas.getchannel('A').crop((0, 0, 384, 44)).getbbox() is None)


if __name__ == '__main__':
    unittest.main()
