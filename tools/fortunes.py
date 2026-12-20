"""Localize four Jizo fortune cards, retaining Japanese art and native frames."""
from pathlib import Path
import hashlib
import json
import struct
import numpy as np
from PIL import Image, ImageDraw
from game_text import split_map
from texture import Texture
from ui_graphics import place

ROOT = Path(__file__).resolve().parents[1]


def load_source():
    source = json.loads((ROOT/'sources/fortunes.json').read_text(encoding='utf-8'))
    if source['format'] != 1 or not source['preserve_japanese'] or len(source['cards']) != 4:
        raise ValueError('Unknown fortune source format')
    if len({card['id'] for card in source['cards']}) != 4:
        raise ValueError('Duplicate fortune card')
    left, top, right, bottom = source['erase_rect']
    tl, tt, tr, tb = source['text_rect']
    if not (3 <= left <= tl < tr <= right <= 125 and 55 <= top <= tt < tb <= bottom <= 125):
        raise ValueError('Fortune text would overwrite Japanese art or frame')
    return source


def compile_card(data, card, source):
    offset = int(card['offset'], 0)
    texture = Texture(data, offset)
    if (texture.width, texture.height, texture.format) != (128, 128, 4):
        raise ValueError('Unknown fortune texture dimensions')
    pixels = data[texture.start:texture.start+texture.pixel_size]
    if hashlib.sha256(pixels).hexdigest() != card['expected_pixel_sha256']:
        raise ValueError('Unknown original fortune pixels: ' + card['id'])
    image = texture.image.copy()
    left, top, right, bottom = source['erase_rect']
    ImageDraw.Draw(image).rectangle((left, top, right-1, bottom-1), fill=(255,255,255,0))
    place(image, tuple(source['text_rect']), card['ru'], source['font_size'],
          font_name=source['font'], color='white', scale=4)
    result = texture.encode(image, alpha_only=True)
    after = Texture(result, offset)
    outside = np.ones((128,128), dtype=bool)
    outside[top:bottom,left:right] = False
    if not np.array_equal(texture.indices[outside], after.indices[outside]):
        raise ValueError('Fortune Japanese art or frame changed')
    return result, after.image


def compile_fortunes(read_map, source=None, previews=False):
    source = source or load_source()
    changes = {}
    sheet = Image.new('RGBA', (4*272, 280), (28,36,44,255)) if previews else None
    for map_index, name in enumerate(source['maps']):
        original = read_map(name)
        _, parts = split_map(original)
        component = source['component']
        if len(parts) != 14 or parts[component] is None:
            raise ValueError('Unknown fortune map layout: ' + name)
        data = parts[component]
        for index, card in enumerate(source['cards']):
            data, image = compile_card(data, card, source)
            if sheet is not None and map_index == 0:
                sheet.alpha_composite(image.resize((256,256), Image.Resampling.NEAREST), (8+index*272,12))
        offset, size = struct.unpack_from('<II', original, 4+component*8)
        if len(data) != size:
            raise ValueError('Fortune component size changed')
        result = bytearray(original)
        result[offset:offset+size] = data
        changes[name] = bytes(result)
    report = dict(source='sources/fortunes.json', unique_cards=len(source['cards']),
                  card_copies=len(source['cards'])*len(changes), maps=list(changes),
                  japanese_and_frames_preserved=True, emulator_tested=False)
    if sheet is not None:
        folder = ROOT/'reports/fortunes'
        folder.mkdir(exist_ok=True, parents=True)
        sheet.convert('RGB').save(folder/'review.png')
        (folder/'cards.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return changes, report
