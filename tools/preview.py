"""Render a QA sheet from the actual patched atlas; this is not an emulator capture."""
from project_paths import font_path
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from cyrillic import generate, atlas, CYRILLIC

ROOT = Path(__file__).resolve().parents[1]


def main():
    font = (ROOT / 'resources/templates/bk_font.tms').read_bytes()
    widths = (ROOT / 'resources/templates/font-widths.bin').read_bytes()
    raw, crc, alphabets, _ = generate(font, bytes(0x16374) + widths)
    _, indices, palette = atlas(raw)
    rgba = palette[indices].copy()
    rgba[:, :, 3] = np.minimum(rgba[:, :, 3].astype(int) * 2, 255)
    texture = Image.fromarray(rgba)
    sheet = Image.new('RGBA', (1000, 680), (25, 32, 39, 255))
    draw = ImageDraw.Draw(sheet)
    label_font = ImageFont.truetype(font_path('arial.ttf'), 18)
    draw.text((28, 18), 'Проверка русских букв из собранной текстуры. Не снимок из эмулятора.', font=label_font, fill='white')
    samples = [
        ('Алфавит', CYRILLIC[:33] + '\n' + CYRILLIC[33:], 'base'),
        ('Диалог', 'Боку:\n«На столе стоит коробка\nсо сборной моделью».', 'base'),
        ('Меню', 'Дневник\nНасекомые\nРыбалка\nМои вещи\nНастройки', 'menu'),
        ('Подсказка', 'Хикари:\n«Захочешь погадать —\nприходи ко мне!»', 'base'),
    ]
    for (label, text, style), (left, top) in zip(samples, [(28, 70), (28, 200), (570, 200), (28, 450)]):
        draw.text((left, top), label, font=label_font, fill=(176, 201, 157))
        x, y = left, top + 32
        alphabet = alphabets[style]
        for char in text:
            if char == '\n':
                x, y = left, y + 30
                continue
            slot = alphabet[char]
            width = crc[0x16374 + slot] if style != 'menu' else 10
            u, v = slot % 23 * 22, slot // 23 * 22
            tile = texture.crop((u, v, u + min(width + 1, 22), v + 22))
            sheet.alpha_composite(tile, (x, y))
            x += width + (2 if style != 'menu' else 0)
    (ROOT / 'reports').mkdir(exist_ok=True)
    sheet.convert('RGB').save(ROOT / 'reports/text-preview.png')
    print('reports/text-preview.png')


if __name__ == '__main__':
    main()
