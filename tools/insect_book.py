"""Compile the 101 insect-book text planes, preserving illustrations and containers."""
from project_paths import font_path
from pathlib import Path
import argparse
import json
import re

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from texture import Texture

ROOT = Path(__file__).resolve().parents[1]
TEXTURE_OFFSET = 0xc460


def load_source():
    source = json.loads((ROOT / 'sources/encyclopedia-insects.json').read_text(encoding='utf-8'))
    if source['format'] != 1 or [e['number'] for e in source['entries']] != list(range(1, 102)):
        raise ValueError('Insect book must contain pages 001..101 exactly once')
    if any(not e['ru'].strip() for e in source['entries']):
        raise ValueError('Empty Russian insect description')
    if source['font'] != 'arial.ttf' or source['text_width'] > 224:
        raise ValueError('Unsupported insect-book layout')
    return source


def wrap_pixels(text, font, width):
    lines = []
    for paragraph in text.split('\n'):
        line = ''
        for word in paragraph.split():
            if font.getlength(word) > width:
                raise ValueError('Insect book has an overlong word: ' + word)
            proposed = (line + ' ' + word).strip()
            if line and font.getlength(proposed) > width:
                lines.append(line)
                line = word
            else:
                line = proposed
        lines.append(line)
    return lines


def curve_plane(image):
    """Compensate for the existing book mesh using the measured Hilltop curve."""
    height, width = image.height, image.width
    scale = width / 256
    x = np.arange(width, dtype=float)
    source_x = np.rint(x / (0.96 + 0.05 * x / width)).astype(int)
    native_x = x / scale
    source_y = np.arange(height)[:, None] + np.rint(
        (0.109375 * native_x - 0.0004672461 * native_x ** 2) * scale).astype(int)[None, :]
    valid = ((source_x[None, :] >= 0) & (source_x[None, :] < width)
             & (source_y >= 0) & (source_y < height))
    source = np.asarray(image)
    result = source[np.clip(source_y, 0, height - 1), np.clip(source_x, 0, width - 1)[None, :]].copy()
    result[~valid] = 0
    return Image.fromarray(result).rotate(-2.5, Image.Resampling.BICUBIC,
                                          expand=False, center=(0, 0))


def render_page(title, description, source):
    scale = 4
    left, top = source['text_origin']
    for size in range(source['font_size'], 13, -1):
        font = ImageFont.truetype(font_path(source['font']), size)
        title_lines = wrap_pixels(title, font, source['text_width'])
        body_lines = wrap_pixels(description, font, source['text_width'])
        lines = title_lines + body_lines
        line_height = size + source['line_spacing']
        if top + len(lines) * line_height <= 232:
            break
    else:
        raise ValueError('Insect-book page does not fit: ' + title)
    plane = Image.new('RGBA', (256 * scale, 256 * scale))
    draw = ImageDraw.Draw(plane)
    high_font = ImageFont.truetype(font_path(source['font']), size * scale)
    for index, line in enumerate(lines):
        draw.text((left * scale, (top + index * line_height) * scale), line,
                  font=high_font, fill=(0, 0, 0, 255), anchor='lt')
    plane = curve_plane(plane).resize((256, 256), Image.Resampling.LANCZOS)
    bounds = plane.getbbox()
    if bounds is None or bounds[0] < 4 or bounds[1] < 2 or bounds[2] > 253 or bounds[3] > 248:
        raise ValueError('Insect-book curved text crosses safe bounds: ' + title)
    return plane, dict(font_size=size, lines=len(lines), bounds=list(bounds),
                       max_line_pixels=max(font.getlength(line) for line in lines))


def compile_insect_book(read_img):
    from prepare import read_catalog
    from localize import apply_translations
    catalog, _ = read_catalog()
    apply_translations(catalog)
    names = {e['id']: re.sub(r'\{[^}]+\}', '', e['ru']).strip() for e in catalog if e['ru']}
    source = load_source()
    changes, previews, metrics = {}, {}, []
    for entry in source['entries']:
        title = names.get(entry['name_id'])
        if not title:
            raise ValueError('Missing translated insect-book title: ' + entry['name_id'])
        name = f"system/submenu/img/book{entry['number']:03}.dat"
        original = read_img(name)
        texture = Texture(original, TEXTURE_OFFSET)
        if texture.image.size != (256, 256) or texture.format != 4:
            raise ValueError('Unexpected insect-book texture: ' + name)
        pixels = np.asarray(texture.image)
        if np.any(pixels[:, :, :3][pixels[:, :, 3] > 0] > 48):
            raise ValueError('Insect-book text plane contains a coloured illustration: ' + name)
        image, layout = render_page(title, entry['ru'], source)
        encoded = texture.encode(image)
        end = texture.start + texture.pixel_size
        if (encoded[:texture.start] != original[:texture.start]
                or encoded[end:] != original[end:]):
            raise ValueError('Insect-book illustration, header or palette changed: ' + name)
        decoded = Texture(encoded, TEXTURE_OFFSET).image
        if not decoded.getbbox():
            raise ValueError('Insect-book quantization erased all text: ' + name)
        background = Image.new('RGBA', decoded.size, 'white')
        background.alpha_composite(decoded)
        changes[name] = encoded
        previews[f"insect_book_{entry['number']:03}"] = background.convert('RGB')
        metrics.append(dict(number=entry['number'], name=title, **layout))
    report = dict(translated_pages=len(changes), original_illustrations_preserved=True,
                  texture_offset=TEXTURE_OFFSET, min_font_size=min(m['font_size'] for m in metrics),
                  max_line_pixels=max(m['max_line_pixels'] for m in metrics), pages=metrics)
    return changes, previews, report


def main(iso):
    from disc import Disc, img_entries, SECTOR
    disc = Disc(iso)
    try:
        entries = {e['path']: e for e in img_entries(disc.read('boku2.idx'))}
        start = disc.entries['boku2.img']['lba'] * SECTOR
        read_img = lambda name: disc.read_at(start + entries[name]['offset'], entries[name]['size'])
        _, previews, report = compile_insect_book(read_img)
    finally:
        disc.file.close()
    destination = ROOT / 'reports/insect-book'
    destination.mkdir(exist_ok=True)
    for name, preview in previews.items():
        preview.save(destination / (name + '.png'))
    sheet = Image.new('RGB', (8 * 256, 13 * 280), '#dddddd')
    draw = ImageDraw.Draw(sheet)
    for index, (name, preview) in enumerate(previews.items()):
        x, y = index % 8 * 256, index // 8 * 280
        draw.text((x + 8, y + 4), name, fill='black')
        sheet.paste(preview, (x, y + 24))
    sheet.save(destination / 'contact-sheet.jpg', quality=90)
    (destination / 'verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: v for k, v in report.items() if k != 'pages'}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--iso', type=Path, required=True)
    main(parser.parse_args().iso)
