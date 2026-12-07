"""Regression checks for alpha holes and native collection-panel seams."""
import json
import unittest
import numpy as np
from PIL import Image, ImageDraw
from ui_fixes import ROOT, clear_gradient, render_take, unchanged_outside


class UIFixesTests(unittest.TestCase):
    def test_take_preserves_native_silhouette_and_transparent_corners(self):
        spec = json.loads((ROOT / 'sources/ui-fixes.json').read_text(encoding='utf-8'))['take_button']
        image = Image.new('RGBA', (256, 192), (0, 0, 0, 0))
        ImageDraw.Draw(image).ellipse((20, 20, 80, 70), fill=(190, 170, 140, 255))
        label = json.loads((ROOT / 'sources/ui.json').read_text(encoding='utf-8'))['wood_signs'][2]
        result = np.asarray(render_take(image, spec, label, image))
        expected = Image.new('RGBA', (88,80))
        expected.paste(image.crop(tuple(spec['source_crop'])).resize((86,80), Image.Resampling.LANCZOS),(1,0))
        np.testing.assert_array_equal(result[:80,:88,3],np.asarray(expected)[:,:,3])
        self.assertEqual(int(result[35,17,3]), 0)
        self.assertTrue(unchanged_outside(np.asarray(image), result, [spec['sprite']]))
        ink = result[40:59, 27:75, :3].mean(axis=2)
        self.assertGreater(float(ink.max() - ink.min()), 120)

    def test_erasure_preserves_horizontal_panel_seam(self):
        original = np.zeros((24, 30, 4), dtype=np.uint8)
        original[:] = (60, 100, 150, 255)
        original[9] = (70, 150, 190, 255)
        image = Image.fromarray(original)
        image.paste((255, 255, 255, 255), (5, 5, 25, 8))
        image.paste((0, 0, 0, 255), (5, 11, 25, 15))
        clear_gradient(image, (4, 4, 26, 18))
        np.testing.assert_array_equal(np.asarray(image), original)


if __name__ == '__main__':
    unittest.main()
