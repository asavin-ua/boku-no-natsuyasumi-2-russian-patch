"""Add Cyrillic in blank atlas cells, preserving the English patch's ligatures."""
from project_paths import font_path
from pathlib import Path
import json
import struct

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
FONT_TABLES = ROOT / 'reference/fonts'
CYRILLIC = 'АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯабвгдеёжзийклмнопрстуфхцчшщъыьэюя'
ALIASES = dict(zip('АВЕКМНОРСТХаеорсху', 'ABEKMHOPCTXaeopcxy'))


def atlas(data):
    offset = data.index(b'TIM2')
    picture = offset + (128 if data[offset + 5] == 1 else 16)
    _, palette_size, pixels_size, header_size, colors = struct.unpack_from('<IIIHH', data, picture)
    fmt = data[picture + 19]
    width, height = struct.unpack_from('<HH', data, picture + 20)
    if (fmt, colors, width, height) != (4, 16, 512, 1024):
        raise ValueError('Unsupported font atlas')
    start = picture + header_size
    packed = np.frombuffer(data[start:start + pixels_size], dtype=np.uint8)
    indices = np.stack((packed & 15, packed >> 4), axis=1).reshape(height, width).copy()
    palette = np.frombuffer(data[start + pixels_size:start + pixels_size + colors * 4], dtype=np.uint8).reshape(colors, 4).copy()
    return start, indices, palette


def generate(data, crc):
    start, indices, palette = atlas(data)
    slots = list(range(216, 230)) + list(range(326, 345)) + list(range(1035, 1058))
    for slot in slots:
        x, y = slot % 23 * 22, slot // 23 * 22
        if np.any(palette[indices[y:y + 22, x:x + 22], 3]):
            raise ValueError(f'Font cell {slot} is occupied')
    needed = [c for c in CYRILLIC + '«»№' if c not in ALIASES]
    if len(needed) > len(slots):
        raise ValueError('Not enough blank cells')
    # A system font is a local build input; no proprietary font file is redistributed.
    # Match the existing Latin capitals (15 px) and lowercase (11 px).
    # At 20 px the accents of Ё and Й extend beyond the 17 px above the baseline.
    font = ImageFont.truetype(font_path('arial.ttf'), 20)
    accented = ImageFont.truetype(font_path('arial.ttf'), 19)
    # Compensate for thin strokes after horizontal compression to menu width.
    coverage = np.rint(255 * (np.arange(256) / 255) ** 0.65).astype(np.int16)
    mapping = dict(zip(needed, slots))
    # Menu aliases also appear in the Japanese class selector (1-9, A-I).
    # Give that entire grid one face without drawing shared slots twice.
    table = (FONT_TABLES / 'font-inject-menus.txt').read_text(encoding='utf-8').replace('\n', '')
    menu = {c: i for i, c in enumerate(table)}
    shared = {c: menu[latin] for c, latin in ALIASES.items()}
    shared.update({c: menu[c] for c in '0123456789ABCDEFGHI' if c not in ALIASES.values()})
    if len(set(shared.values())) != len(shared) or set(shared.values()).intersection(slots):
        raise ValueError('Unexpected shared menu font layout')
    crc = bytearray(crc)
    width_offset = 0x16374
    for char, slot in (mapping | shared).items():
        tile = Image.new('L', (32, 22))
        draw = ImageDraw.Draw(tile)
        face = accented if char in 'ЁЙ' else font
        top, bottom = face.getbbox(char, anchor='ls')[1::2]
        if top < -17 or bottom > 5:
            raise ValueError('Glyph exceeds vertical bounds: ' + char)
        draw.text((2, 17), char, fill=255, font=face, anchor='ls')
        bounds = tile.getbbox()
        if bounds is None:
            raise ValueError('Empty glyph: ' + char)
        tile = tile.crop((bounds[0], 0, bounds[2], 22))
        # Native menus advance by 10 px even for narrow letters. Leave a clear
        # right column, and centre narrow glyphs so e.g. г has bearings on both
        # sides instead of touching the preceding letter and leaving a big gap.
        if tile.width > 9:
            tile = tile.resize((9, 22), Image.Resampling.LANCZOS)
        bearing = (10 - tile.width) // 2
        mask = coverage[np.asarray(tile)]
        # Retain the original palette, including PS2's half-range alpha.
        alpha = np.minimum(palette[:, 3].astype(np.int16) * 2, 255)
        closest = np.argmin(np.abs(mask[:, :, None] - alpha), axis=2).astype(np.uint8)
        x, y = slot % 23 * 22, slot // 23 * 22
        indices[y:y + 22, x:x + 22] = np.argmin(alpha)
        indices[y:y + 22, x + bearing:x + bearing + tile.width] = closest
        # Dialogue uses proportional advances; include the new left bearing in
        # its sampled width so the right edge is not clipped.
        if char in mapping:
            crc[width_offset + slot] = bearing + tile.width
    flat = indices.reshape(-1)
    packed = (flat[::2] | (flat[1::2] << 4)).tobytes()
    result = bytearray(data)
    result[start:start + len(packed)] = packed
    alphabets = {}
    for style, filename in [('base', 'font-inject.txt'), ('menu', 'font-inject-menus.txt'), ('simon', 'font-inject-simon.txt')]:
        alphabet = {c: i for i, c in enumerate((FONT_TABLES / filename).read_text(encoding='utf-8').replace('\n', ''))}
        alphabet.update(mapping)
        for c, latin in ALIASES.items():
            alphabet[c] = alphabet[latin]
        alphabet['–'] = alphabet['-']
        alphabet['…'] = alphabet.get('…', alphabet['.'])
        alphabet['—'] = alphabet.get('—', alphabet['-'])
        alphabets[style] = alphabet
    rgba = palette[indices].copy()
    rgba[:, :, 3] = np.minimum(rgba[:, :, 3].astype(int) * 2, 255)
    preview = Image.fromarray(rgba)
    return bytes(result), bytes(crc), alphabets, preview
