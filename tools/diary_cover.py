"""Translate the diary model's embedded cover and printed page textures."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from diary_graphics import compile_telescope, load_source as load_diary, translate_margin
from texture import Texture
from ui_graphics import place

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'sources/diary-cover.json'
COVER_BOXES = [(12, 18, 191, 64), (22, 264, 221, 292), (20, 328, 147, 341)]


def load_source():
    source = json.loads(SOURCE.read_text(encoding='utf-8'))
    if source['format'] != 1 or set(source['labels']) != {
            'series', 'brand', 'study', 'lined', 'diary', 'fields'}:
        raise ValueError('Unexpected diary cover source format')
    return source


def compile_cover(data, offset, labels):
    texture = Texture(data, offset)
    if texture.format != 3 or texture.image.size != (256, 384):
        raise ValueError('Unexpected diary model cover texture')
    image = texture.image.copy()
    draw = ImageDraw.Draw(image)
    dark = image.getpixel((20, 30))
    paper = image.getpixel((225, 291))
    for box, background in zip(COVER_BOXES, [dark, paper, paper]):
        x, y, right, bottom = box
        draw.rectangle((x, y, right - 1, bottom - 1), fill=background)
    place(image, (22, 20, 184, 29), labels['series'], 7,
          color=(48, 84, 101), font_name='ARIALNB.TTF', scale=4)
    place(image, (27, 30, 177, 47), labels['brand'], 24,
          color=(116, 116, 78), font_name='timesbd.ttf', scale=4)
    place(image, (13, 48, 190, 62), labels['study'], 16,
          color=(116, 116, 78), font_name='arialbd.ttf', scale=4)
    # Keep the small Lined caption's original rounded frame.
    original = np.asarray(texture.image)
    framed = np.asarray(image).copy()
    framed[266:284, 22:68] = original[266:284, 22:68]
    image.paste(Image.fromarray(framed))
    ImageDraw.Draw(image).rectangle((25, 269, 64, 280), fill=paper)
    ink = (27, 39, 44)
    place(image, (25, 269, 64, 280), labels['lined'], 8,
          color=ink, font_name='timesbd.ttf', scale=4)
    place(image, (72, 265, 220, 285), labels['diary'], 18,
          color=ink, font_name='timesbd.ttf', scale=4)
    place(image, (21, 329, 146, 340), labels['fields'], 10,
          color=ink, font_name='timesi.ttf', scale=4)
    result = texture.encode(image, preserve_alpha=True)
    decoded = Texture(result, offset).image
    outside = np.ones((384, 256), dtype=bool)
    for x, y, right, bottom in COVER_BOXES:
        outside[y:bottom, x:right] = False
    if not np.array_equal(original[outside], np.asarray(decoded)[outside]):
        raise ValueError('Diary cover illustration, class field or price changed')
    return result, decoded


def compile_diary_cover(read_img, previews=False):
    source = load_source()
    diary, _ = load_diary()
    path = source['resource']
    original = read_img(path)
    cover_offset = int(source['cover_offset'], 0)
    telescope_offset = int(source['telescope_offset'], 0)
    blank_offset = int(source['blank_page_offset'], 0)
    result, cover = compile_cover(original, cover_offset, source['labels'])
    # These pages are part of the 3D notebook model, independent of nik120/150
    # and nik000. Reuse their translators against the model's original pixels
    # so its different paper rules, alpha, and telescope illustration survive.
    tail, telescope = compile_telescope(result[telescope_offset:], diary)
    result = result[:telescope_offset] + tail
    blank = Texture(result, blank_offset)
    if blank.format != 3 or blank.image.size != (512, 352):
        raise ValueError('Unexpected diary model blank page')
    image = blank.image.copy()
    translate_margin(image, diary)
    result = blank.encode(image, preserve_alpha=True)
    # Headers, geometry and every unrelated embedded texture must stay exact.
    allowed = np.zeros(len(original), dtype=bool)
    for offset in [cover_offset, telescope_offset, blank_offset]:
        texture = Texture(original, offset)
        allowed[texture.start:texture.start + texture.pixel_size] = True
    before, after = np.frombuffer(original, dtype=np.uint8), np.frombuffer(result, dtype=np.uint8)
    if len(result) != len(original) or not np.array_equal(before[~allowed], after[~allowed]):
        raise ValueError('Diary model geometry or texture headers changed')
    report = dict(source='sources/diary-cover.json', changed_resources=1,
                  cover_copies=1, cover_labels=len(source['labels']),
                  telescope_copies=1, telescope_labels=5 + len(diary['telescope']['labels']),
                  blank_templates=1, margin_labels=6, illustrations_preserved=True,
                  model_geometry_preserved=True, palette_and_headers_preserved=True,
                  class_and_price_preserved=True,
                  resources=[dict(path=path, bytes=len(result),
                                  sha256=hashlib.sha256(result).hexdigest())])
    if previews:
        out = ROOT / 'reports/diary-model'
        out.mkdir(parents=True, exist_ok=True)
        cover.save(out / 'diary-cover.png')
        cover.resize((512, 768)).save(out / 'diary-cover-large.png')
        telescope.save(out / 'diary-model-telescope.png')
        Texture(result, blank_offset).image.save(out / 'diary-model-blank.png')
        (out / 'diary-cover-verification.json').write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return {path: result}, report


if __name__ == '__main__':
    from disc import Disc, img_entries, SECTOR
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--iso', type=Path, required=True)
    args = parser.parse_args()
    disc = Disc(args.iso)
    try:
        entries = {entry['path']: entry for entry in img_entries(disc.read('boku2.idx'))}
        def read(path):
            entry = entries[path]
            return disc.read_at(disc.entries['boku2.img']['lba'] * SECTOR + entry['offset'], entry['size'])
        _, report = compile_diary_cover(read, previews=True)
        print(json.dumps(report))
    finally:
        disc.file.close()
