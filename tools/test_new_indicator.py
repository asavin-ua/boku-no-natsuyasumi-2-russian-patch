"""Regressions for splitting native indicator strips without erasing crowns."""
import struct
import unittest

import numpy as np

from new_indicator import compile_groups, load_source
from texture import Texture


class NewIndicatorTests(unittest.TestCase):
    def native_atlas(self):
        width, height = 160, 80
        # Different original frame contents expose accidental reuse of atlas pixels.
        indices = np.arange(width * height, dtype=np.uint8).reshape(height, width) % 16
        flat = indices.reshape(-1)
        pixels = (flat[::2] | flat[1::2] << 4).tobytes()
        palette = b''.join(bytes((i * 17, i * 17, i * 17, 0 if i == 0 else 128))
                           for i in range(16))
        header = b'TIM2\x04\x00\x01\x00' + bytes(8)
        picture = struct.pack('<IIIHHBBBBHH', 48 + len(pixels) + len(palette),
                              len(palette), len(pixels), 48, 16, 0, 1, 3, 4,
                              width, height) + bytes(24)
        return header + picture + pixels + palette

    def test_repeated_frames_are_identical_and_crowns_are_untouched(self):
        original = self.native_atlas()
        groups = [('new', [(0, 0), (64, 0)], (64, 56), 0, 'new', 'new_font_size')]
        output, metrics, allowed = compile_groups(original, (160, 80), groups, load_source())
        before, after = Texture(original), Texture(output)
        self.assertEqual(after.image.crop((0, 0, 64, 56)).tobytes(),
                         after.image.crop((64, 0, 128, 56)).tobytes())
        self.assertTrue(np.array_equal(before.indices[~allowed], after.indices[~allowed]))
        self.assertTrue(np.array_equal(before.indices[56:], after.indices[56:]))
        end = after.start + after.pixel_size
        self.assertEqual(original[:after.start], output[:after.start])
        self.assertEqual(original[end:], output[end:])
        self.assertTrue(metrics[0]['identical_frames'])
        left, top, right, bottom = metrics[0]['alpha_bbox']
        self.assertGreaterEqual(min(left, top, 64 - right, 56 - bottom), 2)

    def test_unexpected_atlas_size_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'atlas size'):
            compile_groups(self.native_atlas(), (128, 80), [], load_source())


if __name__ == '__main__':
    unittest.main()
