"""Diary column overflow and preservation of drawings/date/weather controls."""
import struct
import unittest

from PIL import Image, ImageDraw

from diary_graphics import compile_page, fit_columns, load_source
from texture import Texture


class DiaryTests(unittest.TestCase):
    def fixture(self):
        image = Image.new('RGBA', (512, 352), (199, 199, 199, 128))
        draw = ImageDraw.Draw(image)
        draw.rectangle((10, 20, 400, 180), fill=(15, 80, 120, 128))
        draw.text((487, 238), '8', fill=(0, 0, 0, 128))
        draw.ellipse((464, 280, 479, 294), outline=(0, 0, 0, 128))
        draw.line((472, 275, 472, 279), fill=(0, 0, 0, 128))
        pixels = image.tobytes()
        header = b'TIM2\x04\x00\x01\x00' + bytes(8)
        picture = struct.pack('<IIIHHBBBBHH', 48 + len(pixels), 0, len(pixels),
                              48, 0, 0, 1, 0, 3, 512, 352) + bytes(24)
        return header + picture + pixels

    def test_all_119_pages_fit_five_lines_without_truncation(self):
        source, pages = load_source()
        for page in pages.values():
            _, _, columns = fit_columns(page['left'], page['right'], source)
            self.assertLessEqual(max(map(len, columns)), 5)
            for original, lines in zip([page['left'], page['right']], columns):
                self.assertEqual(original.split(), ' '.join(lines).split())

    def test_long_text_is_rejected_instead_of_clipped(self):
        source, _ = load_source()
        with self.assertRaisesRegex(ValueError, 'exceeds five'):
            fit_columns('Текст ' * 1000, 'Коротко.', source)

    def test_drawings_weather_month_and_headers_survive(self):
        raw = self.fixture()
        source, pages = load_source()
        before = Texture(raw)
        clean = before.image.crop((0, 194, 463, 352))
        encoded, after, _ = compile_page(raw, clean, pages[1], source)
        self.assertEqual(encoded[:before.start], raw[:before.start])
        self.assertEqual(after.crop((0, 0, 512, 194)).tobytes(),
                         before.image.crop((0, 0, 512, 194)).tobytes())
        self.assertEqual(after.getpixel((472, 275)), before.image.getpixel((472, 275)))
        self.assertEqual(after.crop((463, 278, 481, 297)).tobytes(),
                         before.image.crop((463, 278, 481, 297)).tobytes())
        self.assertEqual(after.crop((486, 236, 499, 252)).tobytes(),
                         before.image.crop((486, 236, 499, 252)).tobytes())


if __name__ == '__main__':
    unittest.main()
