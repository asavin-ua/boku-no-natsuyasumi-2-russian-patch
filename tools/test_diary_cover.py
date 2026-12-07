"""Preserve diary-model illustration, user fields, price and geometry."""
import struct
import unittest

from PIL import Image, ImageDraw

from diary_cover import compile_cover, load_source
from texture import Texture


class DiaryCoverTests(unittest.TestCase):
    def fixture(self):
        image = Image.new('RGBA', (256, 384), (28, 41, 46, 128))
        draw = ImageDraw.Draw(image)
        draw.rectangle((18, 72, 225, 254), fill=(197, 130, 21, 128))
        draw.rectangle((20, 259, 225, 346), fill=(177, 177, 177, 128))
        draw.text((25, 305), '3-A', fill=(0, 0, 0, 128))
        draw.text((193, 330), '50', fill=(0, 0, 0, 128))
        pixels = image.tobytes()
        header = b'TIM2\x04\x00\x01\x00' + bytes(8)
        picture = struct.pack('<IIIHHBBBBHH', 48 + len(pixels), 0, len(pixels),
                              48, 0, 0, 1, 0, 3, 256, 384) + bytes(24)
        return b'MODEL-GEOMETRY' + header + picture + pixels + b'OTHER-TEXTURE'

    def test_cover_keeps_flower_class_price_and_model_bytes(self):
        raw = self.fixture()
        offset = len(b'MODEL-GEOMETRY')
        before = Texture(raw, offset)
        encoded, after = compile_cover(raw, offset, load_source()['labels'])
        self.assertNotEqual(encoded, raw)
        self.assertEqual(encoded[:before.start], raw[:before.start])
        self.assertEqual(encoded[before.start + before.pixel_size:],
                         raw[before.start + before.pixel_size:])
        for rectangle in [(18, 72, 225, 254), (20, 296, 225, 327), (185, 327, 225, 346)]:
            self.assertEqual(before.image.crop(rectangle).tobytes(), after.crop(rectangle).tobytes())
        self.assertEqual(before.image.getchannel('A').tobytes(), after.getchannel('A').tobytes())

    def test_model_with_unexpected_dimensions_is_rejected(self):
        raw = bytearray(self.fixture())
        struct.pack_into('<H', raw, len(b'MODEL-GEOMETRY') + 16 + 20, 128)
        with self.assertRaisesRegex(ValueError, 'Unexpected diary model cover'):
            compile_cover(raw, len(b'MODEL-GEOMETRY'), load_source()['labels'])


if __name__ == '__main__':
    unittest.main()
