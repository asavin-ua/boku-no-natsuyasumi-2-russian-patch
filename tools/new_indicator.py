"""Compile repeated NEW/BIG sprites as native animation frames, not atlas strips.

The capture screen samples two 64x56 NEW frames from one 128x56 BUV strip.
BIG has two 48x24 and two 32x16 frames. The adjacent 128x24 strip is four
crowns, not lettering. All non-lettering indices and both BUV files stay exact.
"""
import argparse
import hashlib
import json
from project_paths import font_path
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from texture import Texture
from ui_graphics import buv, text_tile

ROOT = Path(__file__).resolve().parents[1]
CICON = 'system/submenu/img/insect_cicon'
KICON = 'system/submenu/img/a_kicon'
CICON_BOUNDS = [(0, 56, 64, 32, 0), (64, 80, 128, 16, 1),
               (64, 56, 128, 24, 0), (172, 24, 64, 16, 1),
               (128, 0, 96, 24, 0), (0, 0, 128, 56, 0),
               (128, 24, 22, 22, 2), (150, 24, 22, 22, 2)]


def load_source():
    source = json.loads((ROOT / 'sources/new-indicator.json').read_text(encoding='utf-8'))
    if source['format'] != 1 or any(not source[key].strip() for key in ['new', 'new_short', 'big', 'big_small']):
        raise ValueError('Invalid native indicator source')
    return source


def frame_tile(size, label, font_size, font_name):
    """Centre one label on one frame, leaving at least two empty edge pixels."""
    if font_size < 8:
        raise ValueError('Native indicator font is too small')
    tile = text_tile((size[0] - 6, size[1] - 4), label, font_size,
                     color=(255, 225, 74), stroke=1, stroke_color=(60, 35, 18),
                     font_name=font_name, scale=4)
    result = Image.new('RGBA', size)
    result.alpha_composite(tile, (3, 2))
    box = result.getbbox()
    if box is None or min(box[0], box[1]) < 2 or box[2] > size[0] - 2 or box[3] > size[1] - 2:
        raise ValueError('Native indicator ink reaches its frame edge')
    return result


def compile_groups(data, dimensions, groups, source):
    original_texture = Texture(data)
    if original_texture.image.size != dimensions:
        raise ValueError('Unexpected native indicator atlas size')
    original_indices = original_texture.indices.copy()
    allowed = np.zeros(original_indices.shape, dtype=bool)
    output = data
    metrics = []
    for name, positions, size, palette, label_key, font_key in groups:
        tile = frame_tile(size, source[label_key], source[font_key], source['font'])
        frames = []
        for x, y in positions:
            texture = Texture(output, 0, palette)
            image = texture.image.copy()
            image.paste(tile, (x, y))
            output = texture.encode(image)
            allowed[y:y + size[1], x:x + size[0]] = True
            decoded = Texture(output, 0, palette).image.crop((x, y, x + size[0], y + size[1]))
            frames.append(decoded)
        if any(frame.tobytes() != frames[0].tobytes() for frame in frames[1:]):
            raise ValueError('Repeated indicator animation frames differ: ' + name)
        box = frames[0].getbbox()
        if box is None or box[0] < 2 or box[1] < 2 or box[2] > size[0] - 2 or box[3] > size[1] - 2:
            raise ValueError('Quantized indicator clips at frame edge: ' + name)
        metrics.append(dict(group=name, label=source[label_key], frame_size=list(size),
                            frames=[list(p) for p in positions], palette=palette,
                            identical_frames=True, alpha_bbox=list(box),
                            rgba_sha256=hashlib.sha256(frames[0].tobytes()).hexdigest()))
    decoded = Texture(output)
    if not np.array_equal(decoded.indices[~allowed], original_indices[~allowed]):
        raise ValueError('Indicator changed a star, crown, control mark or adjacent sprite')
    end = decoded.start + decoded.pixel_size
    if output[:decoded.start] != data[:decoded.start] or output[end:] != data[end:]:
        raise ValueError('Indicator changed TIM2 header, CLUTs or trailing data')
    return output, metrics, allowed


def compile_new_indicators(read):
    """read(path) must supply clean cicon and already-localized wooden kicon.

    Normal builds supply their Hilltop baseline for cicon, retaining the crowns.
    To diagnose beta1, replace that one read with the original Japanese cicon;
    beta1's old blanket paint erased crowns and cannot reconstruct them itself.
    """
    source = load_source()
    records = buv(read(CICON + '.buv'))
    if [tuple(record[:5]) for record in records] != CICON_BOUNDS:
        raise ValueError('Native NEW/BIG sprite strips changed')
    kicon_records = buv(read(KICON + '.buv'))
    if tuple(kicon_records[17][:5]) != (74, 144, 48, 40, 5) or tuple(kicon_records[18][:5]) != (88, 56, 48, 40, 5):
        raise ValueError('Native wooden-menu NEW sprites changed')
    definitions = [
        (CICON, (320, 96), [
            ('new_capture', [(0, 0), (64, 0)], (64, 56), 0, 'new', 'new_font_size'),
            ('big_large', [(128, 0), (176, 0)], (48, 24), 0, 'big', 'big_font_size'),
            ('big_small', [(172, 24), (204, 24)], (32, 16), 1, 'big_small', 'big_small_font_size')]),
        (KICON, (256, 192), [
            ('new_menu', [(88, 56), (74, 144)], (48, 40), 5, 'new_short', 'new_short_font_size')])]
    changes, resources = {}, []
    destination = ROOT / 'reports/indicators'
    destination.mkdir(parents=True, exist_ok=True)
    sheet = Image.new('RGB', (640, 520), '#28323c')
    draw = ImageDraw.Draw(sheet)
    label_font = ImageFont.truetype(font_path('arial.ttf'), 13)
    row = 0
    for stem, dimensions, groups in definitions:
        original = read(stem + '.tm2')
        output, metrics, allowed = compile_groups(original, dimensions, groups, source)
        changes[stem + '.tm2'] = output
        resources.append(dict(path=stem + '.tm2', frame_groups=metrics,
                              non_text_indices_preserved=True, header_and_palettes_preserved=True))
        for metric in metrics:
            x, y = metric['frames'][0]
            width, height = metric['frame_size']
            picture = Texture(output, 0, metric['palette']).image
            draw.text((8, row * 128 + 3), metric['group'] + ' / ' + metric['label'], font=label_font, fill='white')
            for frame_number, (x, y) in enumerate(metric['frames']):
                tile = picture.crop((x, y, x + width, y + height))
                background = Image.new('RGBA', tile.size, '#28323c')
                background.alpha_composite(tile)
                background.convert('RGB').save(destination / f"{metric['group']}-{frame_number}.png")
                sheet.paste(background.resize((width * 2, height * 2)), (250 + frame_number * 160, row * 128 + 2))
            row += 1
        # Native non-text crown strips are explicitly included in the proof.
        if stem == CICON:
            before, after = Texture(original), Texture(output)
            assert np.array_equal(before.indices[56:96], after.indices[56:96])
            resources[-1]['native_rows_56_95_sha256'] = hashlib.sha256(after.indices[56:96].tobytes()).hexdigest()
            crown = Texture(output).image.crop((64, 56, 192, 80))
            background = Image.new('RGBA', crown.size, '#28323c')
            background.alpha_composite(crown)
            background.convert('RGB').save(destination / 'preserved-crowns.png')
    sheet.save(destination / 'frames.png')
    report = dict(source='sources/new-indicator.json', resources=resources,
                  frame_count=8, frame_groups=4, labels=8,
                  buv_unchanged=True, crowns_preserved=True,
                  animation_frame_ink_identical=True, emulator_tested=False)
    (destination / 'verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return changes, report


if __name__ == '__main__':
    from disc import Disc, img_entries, SECTOR
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--iso', type=Path, required=True)
    parser.add_argument('--native-iso', type=Path, help='Clean cicon source when inspecting damaged beta1')
    arguments = parser.parse_args()
    disc = Disc(arguments.iso)
    native = Disc(arguments.native_iso) if arguments.native_iso else None
    try:
        def reader(d):
            entries = {entry['path']: entry for entry in img_entries(d.read('boku2.idx'))}
            return lambda name: d.read_at(d.entries['boku2.img']['lba'] * SECTOR + entries[name]['offset'], entries[name]['size'])
        read = reader(disc)
        clean = reader(native) if native else read
        def selected(name):
            return clean(name) if name == CICON + '.tm2' else read(name)
        _, report = compile_new_indicators(selected)
        print(json.dumps({k:v for k,v in report.items() if k != 'resources'}))
    finally:
        disc.file.close()
        if native:
            native.file.close()
