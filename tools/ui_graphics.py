"""Compile translated UI text into existing TIM2 atlases, preserving UV layouts."""
from project_paths import font_path
from pathlib import Path
import json
import struct

from PIL import Image, ImageDraw, ImageFont, ImageFilter
import numpy as np

from texture import Texture

ROOT = Path(__file__).resolve().parents[1]


def text_tile(size, text, font_size=20, color='white', stroke=0, stroke_color='black', font_name='arial.ttf', scale=1):
    font = ImageFont.truetype(font_path(font_name), font_size * scale)
    image = Image.new('RGBA', (max(1024, size[0] * 3) * scale, max(128, size[1] * 3) * scale))
    draw = ImageDraw.Draw(image)
    draw.multiline_text(((stroke + 2) * scale, (stroke + 2) * scale), text, font=font, fill=color,
                        stroke_width=stroke * scale, stroke_fill=stroke_color, spacing=0, align='center')
    bounds = image.getbbox()
    if bounds is None:
        return Image.new('RGBA', size)
    image = image.crop(bounds)
    ratio = min(1 / scale, size[0] / image.width, size[1] / image.height)
    if ratio < 1:
        image = image.resize((max(1, round(image.width * ratio)), max(1, round(image.height * ratio))), Image.Resampling.LANCZOS)
    result = Image.new('RGBA', size)
    result.alpha_composite(image, ((size[0] - image.width) // 2, (size[1] - image.height) // 2))
    return result


def place(image, rect, text, font_size=20, **kwargs):
    left, top, right, bottom = rect
    tile = text_tile((right - left, bottom - top), text, font_size, **kwargs)
    image.alpha_composite(tile, (left, top))


def buv(data):
    count = struct.unpack_from('<I', data)[0]
    if 4 + count * 12 > len(data):
        raise ValueError('Invalid BUV')
    return [struct.unpack_from('<6H', data, 4 + 12 * i) for i in range(count)]


def compile_dialog_mode(data, label):
    """Replace Voice inside its existing 48x24 sprite; retain frame and UVs."""
    texture = Texture(data)
    if texture.image.size != (128, 192):
        raise ValueError('Unexpected dialogue mode atlas dimensions')
    image = texture.image.copy()
    alpha = image.getchannel('A')
    original = np.asarray(image)
    red = ((original[:, :, 0].astype(int) > 40)
           & (original[:, :, 0].astype(int) > original[:, :, 1].astype(int) * 2)
           & (original[:, :, 3] > 100))
    draw = ImageDraw.Draw(image)
    # Follow both curved frame edges, instead of clearing a rectangle through
    # the right side and the bottom-right corner of the frame.
    for row in range(140, 155):
        left = np.flatnonzero(red[row, 80:88])
        right = np.flatnonzero(red[row, 114:123])
        if not len(left) or not len(right):
            raise ValueError('Dialogue mode frame is already open')
        draw.line((80 + int(left[-1]) + 1, row, 114 + int(right[0]) - 1, row), fill=(0, 0, 0, 255))
    # Leave a visible margin even when the game's texture filtering expands
    # the glyph edges towards the red frame.
    place(image, (88, 143, 117, 152), label, 10, scale=4)
    image.putalpha(alpha)
    encoded = texture.encode(image, preserve_alpha=True)
    if not np.array_equal(np.asarray(Texture(encoded).image.getchannel('A')), np.asarray(alpha)):
        raise ValueError('Dialogue mode icon alpha silhouette changed')
    frame = red.copy()
    frame[:136] = False
    frame[160:] = False
    frame[:, :80] = False
    if not np.array_equal(np.asarray(Texture(encoded).image)[frame], original[frame]):
        raise ValueError('Dialogue mode red frame changed')
    return encoded


def compile_field_menu(data, offset, labels):
    """Translate all seven bubble sprites in palette 2, keeping their outlines."""
    texture = Texture(data, offset, 2)
    if texture.image.size != (384, 198) or len(labels) != 7:
        raise ValueError('Unexpected field menu atlas')
    image = texture.image.copy()
    alpha = image.getchannel('A')
    draw = ImageDraw.Draw(image)
    for (x, y), label in zip([(0, 0), (96, 0), (192, 0), (288, 0), (0, 80), (96, 80), (192, 80)], labels):
        paper = image.getpixel((x + 48, y + 16))
        # Find the grey interior on each scanline so erasing long labels cannot
        # paint over the curved black outline at the sides of a bubble.
        for row in range(y + 21, y + 52):
            pixels = np.asarray(image)[row, x:x + 96]
            inside = np.flatnonzero((pixels[:, :3].min(axis=1) > 150) & (pixels[:, 3] > 200))
            if not len(inside):
                raise ValueError('Missing field menu bubble interior')
            draw.line((x + int(inside[0]), row, x + int(inside[-1]), row), fill=paper)
        place(image, (x + 10, y + 25, x + 86, y + 49), label, 20,
              color=(0, 0, 0), scale=4)
    image.putalpha(alpha)
    return texture.encode(image, preserve_alpha=True)


def compile_calendar(data, weekday, month):
    """Keep the date digit and original weekday colour; replace rotated labels."""
    texture = Texture(data)
    if texture.image.size != (128, 128):
        raise ValueError('Unexpected calendar atlas')
    image = texture.image.copy()
    original = np.asarray(image)
    # Components extending below row 42 are the date digits. Remove only the
    # disconnected header glyphs; rectangles can clip the top of two-digit dates.
    remaining = original[:, :, 3] > 0
    labels = np.zeros(remaining.shape, dtype=bool)
    while remaining.any():
        row, col = np.argwhere(remaining)[0]
        stack, component = [(int(row), int(col))], []
        remaining[row, col] = False
        while stack:
            py, px = stack.pop()
            component.append((py, px))
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    ny, nx = py + dy, px + dx
                    if 0 <= ny < 128 and 0 <= nx < 128 and remaining[ny, nx]:
                        remaining[ny, nx] = False
                        stack.append((ny, nx))
        if max(p[0] for p in component) < 43:
            for py, px in component:
                labels[py, px] = True
    opaque = labels & (original[:, :, 3] > 240)
    opaque[:, 49:] = False
    if not opaque.any():
        raise ValueError('Calendar weekday has no opaque ink')
    colors, counts = np.unique(original[opaque, :3], axis=0, return_counts=True)
    color = tuple(int(v) for v in colors[counts.argmax()])
    cleared = original.copy()
    cleared[labels] = (165, 165, 165, 0)
    image = Image.fromarray(cleared)
    for rect, text, ink in [((4, 18, 47, 40), weekday, color), ((49, 0, 103, 32), month, (0, 0, 0))]:
        tile = text_tile((320, 128), text, 72, color=ink, font_name='ARIALNB.TTF')
        tile = tile.crop(tile.getbbox()).rotate(23, resample=Image.Resampling.BICUBIC, expand=True)
        ratio = min((rect[2] - rect[0]) / tile.width, (rect[3] - rect[1]) / tile.height)
        tile = tile.resize((max(1, round(tile.width * ratio)), max(1, round(tile.height * ratio))), Image.Resampling.LANCZOS)
        image.alpha_composite(tile, (rect[0] + (rect[2] - rect[0] - tile.width) // 2,
                                     rect[1] + (rect[3] - rect[1] - tile.height) // 2))
    digits = (original[:, :, 3] > 0) & ~labels
    # Very faint edge pixels of a date digit can reach into the header's area.
    # Restore those pixels too, so translation never clips or recolours a date.
    pixels = np.array(image)
    pixels[digits] = original[digits]
    image = Image.fromarray(pixels)
    encoded = texture.encode(image)
    if not np.array_equal(np.asarray(Texture(encoded).image)[digits], original[digits]):
        raise ValueError('Calendar translation overlaps a date digit')
    return encoded


def restore_wood(image, rect):
    """Remove dark lettering inside a sign without changing its alpha silhouette."""
    patch = np.array(image.crop(rect))
    mask = (patch[:, :, :3].mean(axis=2) < 112) & (patch[:, :, 3] > 180)
    mask = np.array(Image.fromarray(mask.astype(np.uint8) * 255).filter(ImageFilter.MaxFilter(3))) > 0
    mask &= patch[:, :, 3] > 180
    rgb = patch[:, :, :3].astype(float)
    valid = ~mask & (patch[:, :, 3] > 180)
    if not valid.any():
        raise ValueError('No clean wood in sign')
    rgb[mask] = np.median(rgb[valid], axis=0)
    for _ in range(100):
        padded = np.pad(rgb, ((1, 1), (1, 1), (0, 0)), mode='edge')
        average = (padded[:-2, 1:-1] + padded[2:, 1:-1] + padded[1:-1, :-2] + padded[1:-1, 2:]) / 4
        rgb[mask] = average[mask]
    patch[:, :, :3] = np.clip(rgb, 0, 255).astype(np.uint8)
    image.paste(Image.fromarray(patch), rect[:2])


def loading_cards(image, lines):
    """Replace ink in all twelve pre-rendered page-turn frames, retaining ruling.

    The median paper colour retains fold shading; cyan rules stay intact.
    Only the two writing rows are changed.
    """
    for row in range(4):
        for col in range(3):
            x, y = 6 + col * 144, 24 + row * 128
            panel = np.array(image.crop((x, y + 59, x + 132, y + 94)))
            # Every column includes blank paper, cyan rules, and dark handwriting.
            paper = np.median(panel, axis=0).astype(np.uint8)
            source = panel.copy()
            cyan = ((source[:, :, 1].astype(int) > source[:, :, 0].astype(int) + 4)
                    & (source[:, :, 2].astype(int) > source[:, :, 0].astype(int) + 4)
                    & (source[:, :, :3].mean(axis=2) > paper[None, :, :3].mean(axis=2) * .82))
            # The top four rows can still contain the bottom edge of a drawing.
            panel[4:] = paper[None, :, :]
            panel[4:][cyan[4:]] = source[4:][cyan[4:]]
            clean = Image.fromarray(panel)
            text = Image.new('RGBA', (132, 35))
            for i, line in enumerate(lines):
                place(text, (3, 10 + i * 10, 129, 18 + i * 10), line, 8,
                      font_name='arialbi.ttf', color=(35, 38, 36), scale=4)
            # Smooth, bounded bends follow the pre-rendered sheet, without
            # letting ink or a crossing rule jitter individual text columns.
            bends = [(0, 0, 0), (53, 76, 2), (10, 64, 6),
                     (0, 0, 0), (64, 101, 5), (26, 64, 6),
                     (10, 64, 6), (0, 0, 0), (53, 76, 2),
                     (26, 64, 6), (0, 0, 0), (64, 101, 5)]
            left, right, height = bends[row * 3 + col]
            for px in range(132):
                shift = -round(height * np.sin(np.pi * (px - left) / (right - left))) if left < px < right else 0
                strip = text.crop((px, 0, px + 1, 35))
                clean.alpha_composite(strip, (px, shift))
            image.paste(clean, (x, y + 59))


def compile_ui(read):
    spec = json.loads((ROOT / 'sources/ui.json').read_text(encoding='utf-8'))
    changes, preview = {}, {}
    labels = 0
    def save(name, data, image, offset=0, palette=0, preserve_alpha=False):
        texture = Texture(data, offset, palette)
        changes[name] = texture.encode(image, preserve_alpha=preserve_alpha)
        preview[name.replace('/', '_') + '_' + hex(offset)] = Texture(changes[name], offset, palette).image

    name = 'system/title.tms'
    data = read(name)
    original = Texture(data, 0x150100).image
    image = Image.new('RGBA', original.size)
    # Palette contains black and light ramps with equal alpha: preserve RGB too.
    face = original.crop((78, 53, 158, 105))
    # These corners belong to the former title letters above the mascot.
    face.paste((0, 0, 0, 0), (0, 0, 6, 8))
    face.paste((0, 0, 0, 0), (69, 0, 77, 8))
    image.alpha_composite(face, (78, 53))
    place(image, (5, 5, 535, 63), spec['title'], 40, font_name='segoepr.ttf',
          color=(226, 228, 231), scale=4)
    place(image, (160, 66, 535, 104), spec['subtitle'], 28, font_name='segoepr.ttf',
          color=(226, 228, 231), scale=4)
    data = Texture(data, 0x150100).encode(image)
    logo = Texture(data, 0x150100).image
    light = (np.asarray(image)[:, :, :3].min(axis=2) > 200) & (np.asarray(image)[:, :, 3] > 240)
    if np.any(np.asarray(logo)[light, :3] < 200) or np.any(np.asarray(logo)[light, 3] < 240):
        raise ValueError('Title palette turned light foreground pixels dark or transparent')
    preview['title_logo'] = logo
    shadow = Image.new('RGBA', image.size, (0, 0, 0, 0))
    shadow.putalpha(image.getchannel('A').filter(ImageFilter.MaxFilter(3)).point(lambda a: round(a * .58)))
    data = Texture(data, 0x164580).encode(shadow)
    encoded_shadow = Texture(data, 0x164580).image
    preview['title_shadow'] = encoded_shadow
    composite = Image.new('RGBA', image.size, (73, 112, 145, 255))
    composite.alpha_composite(encoded_shadow, (1, 1))
    composite.alpha_composite(logo)
    preview['title_composite'] = composite
    prompt = Image.new('RGBA', (384, 64))
    place(prompt, (0, 0, 286, 29), spec['start'], 24, color=(122, 160, 194), stroke=1, stroke_color=(220, 232, 245))
    data = Texture(data, 0x180e80).encode(prompt)
    preview['title_prompt'] = Texture(data, 0x180e80).image
    menu = Image.new('RGBA', (256, 192))
    for i, label in enumerate(spec['main_menu']):
        place(menu, (5, i * 34, 155, i * 34 + 34), label, 31,
              color=(25, 58, 84), stroke=2, stroke_color=(225, 235, 242), font_name='ARIALN.TTF')
    data = Texture(data, 0x18b780).encode(menu)
    changes[name] = data
    preview['title_menu'] = Texture(data, 0x18b780).image
    labels += 7

    name = 'system/submenu/img/config.tm2'
    data = read(name)
    texture = Texture(data)
    image = texture.image.copy()
    original = image.copy()
    rectangles = buv(read('system/submenu/img/config.buv'))[:13]
    # All 13 cards share the same woven cloth. Fill text areas with a clean sample;
    # leave the wood frame, borders and all non-card artwork untouched.
    tile = original.crop((8, 204, 24, 220))
    for i, (x, y, w, h, pal, _) in enumerate(rectangles):
        if pal != 0:
            raise ValueError('Unexpected settings card palette')
        for ty in range(y + 3, y + h - 3, 16):
            for tx in range(x + 3, x + w - 3, 16):
                image.paste(tile.crop((0, 0, min(16, x + w - 3 - tx), min(16, y + h - 3 - ty))), (tx, ty))
        if i in (0, 1, 2):
            texts, selected = spec['dialog_options'], i
            centers, cx = [y + 33, y + 80, y + 127], x + 120
        elif i in (3, 4):
            texts, selected = spec['sound_options'], i - 3
            centers, cx = [y + 58, y + 105], x + 120
        elif i in (5, 6, 7):
            texts, selected = spec['pressure_options'], i - 5
            place(image, (x + 7, y + 18, x + 117, y + 65), spec['pressure_title'], 18, stroke=1)
            labels += 1
            centers, cx = [y + 36, y + 80, y + 124], x + 176
        elif i in (8, 9):
            texts, selected = spec['vibration_options'], i - 8
            centers, cx = [y + 58, y + 105], x + 120
        else:
            texts, selected = spec['speed_options'], i - 10
            centers, cx = [y + 36, y + 80, y + 124], x + 120
        for j, (text, cy) in enumerate(zip(texts, centers)):
            width = 105 if i in (5, 6, 7) else 220
            place(image, (cx - width // 2, cy - 20, cx + width // 2, cy + 20), text,
                  30 if j == selected else 20, stroke=1)
            labels += 1
    save(name, data, image)

    name = 'system/submenu/img/msg.tm2'
    data = read(name)
    image = Image.new('RGBA', Texture(data).image.size)
    records = buv(read('system/submenu/img/msg.buv'))
    buv_data = bytearray(read('system/submenu/img/msg.buv'))
    for i, ((x, y, w, h, _, _), label) in enumerate(zip(records, spec['hints'])):
        if i == 0:
            w = 64
            struct.pack_into('<H', buv_data, 4 + i * 12 + 4, w)
        place(image, (x, y, x + w, y + h), label, 18)
        labels += 1
    save(name, data, image)
    changes['system/submenu/img/msg.buv'] = bytes(buv_data)

    name = 'system/submenu/img/a_kicon.tm2'
    data = read(name)
    image = Texture(data).image.copy()
    original_alpha = image.getchannel('A')
    # Explicit interior bounds avoid changing arrow silhouettes and UV coordinates.
    signs = [(3, 148, 71, 179), (2, 94, 76, 134), (17, 34, 79, 68),
             (154, 1, 222, 32), (126, 138, 194, 169), (138, 58, 208, 88)]
    text_bounds = [(13, 151, 62, 171), (8, 101, 70, 125), (19, 37, 77, 65),
                   (156, 4, 220, 29), (128, 141, 192, 166), (140, 61, 206, 85)]
    for label, rect, text_rect in zip(spec['wood_signs'], signs, text_bounds):
        restore_wood(image, rect)
        place(image, text_rect, label, 24,
              color=(25, 23, 21), font_name='ARIALNB.TTF')
        labels += 1
    image.putalpha(original_alpha)
    save(name, data, image, preserve_alpha=True)
    if not np.array_equal(np.asarray(Texture(changes[name]).image.getchannel('A')), np.asarray(original_alpha)):
        raise ValueError('Wood sign alpha silhouette changed')

    name = 'system/submenu/img/a_kasol.tm2'
    changes[name] = compile_dialog_mode(read(name), spec['dialog_mode_voice'])
    preview['dialog_mode_voice'] = Texture(changes[name]).image.crop((80, 136, 128, 160))
    labels += 1

    # The same atlas exists embedded in root.bin and as a standalone TIM2.
    for name, offset in [('system/submenu/img/root.bin', 0xe6330),
                         ('system/submenu/img/4bit.tm2', 0)]:
        changes[name] = compile_field_menu(read(name), offset, spec['field_menu'])
        preview['field_menu_' + Path(name).stem] = Texture(changes[name], offset, 2).image
        labels += len(spec['field_menu'])
    for day in range(1, 32):
        name = f'system/submenu/img/a_cal{day}.tm2'
        changes[name] = compile_calendar(read(name), spec['calendar']['weekdays'][(day - 1) % 7], spec['calendar']['month'])
        preview[f'calendar_{day:02}'] = Texture(changes[name]).image
        labels += 2

    name = 'system/namemsg/name8bit.tm2'
    data = read(name)
    image = Texture(data).image.copy()
    cover = spec['cover']
    draw = ImageDraw.Draw(image)
    draw.rectangle((12, 18, 194, 65), fill=(37, 49, 51, 255))
    place(image, (19, 19, 192, 30), cover['series'], 9, color=(48, 104, 128))
    place(image, (19, 30, 191, 50), cover['brand'], 24, color=(134, 130, 74), font_name='timesbd.ttf')
    place(image, (17, 50, 193, 65), cover['study'], 15, color=(134, 130, 74), font_name='arialbd.ttf')
    draw.rectangle((20, 259, 227, 289), fill=image.getpixel((225, 291)))
    place(image, (21, 263, 226, 287), cover['diary'], 20, color=(23, 32, 36), font_name='timesbd.ttf')
    draw.rectangle((21, 329, 145, 342), fill=image.getpixel((140, 339)))
    place(image, (21, 330, 135, 341), cover['footer'], 10, color=(23, 32, 36), font_name='timesi.ttf')
    labels += len(cover)
    save(name, data, image)

    name = 'system/saveload.bin'
    data = read(name)
    loading = spec['loading']
    image = Texture(data, 0x2f00).image.copy()
    draw = ImageDraw.Draw(image)
    paper = image.getpixel((221, 113))
    draw.rectangle((23, 70, 225, 97), fill=paper)
    draw.rounded_rectangle((24, 73, 68, 88), radius=2, outline=(56, 58, 55), width=1)
    place(image, (26, 75, 66, 86), loading['lined'], 9, color=(24, 30, 30), font_name='times.ttf', scale=4)
    place(image, (72, 71, 225, 92), loading['diary'], 18, color=(24, 35, 40), font_name='timesbd.ttf', scale=4)
    draw.rectangle((23, 135, 160, 145), fill=paper)
    place(image, (24, 135, 140, 145), loading['fields'], 9, color=(24, 30, 30), font_name='timesi.ttf', scale=4)
    data = Texture(data, 0x2f00).encode(image)
    preview['loading_cover'] = Texture(data, 0x2f00).image
    labels += 3

    image = Texture(data, 0x28e80).image.copy()
    loading_cards(image, loading['card'])
    data = Texture(data, 0x28e80).encode(image)
    preview['loading_cards'] = Texture(data, 0x28e80).image
    labels += 2

    image = Texture(data, 0xa00, 2).image.copy()
    draw = ImageDraw.Draw(image)
    # Keep arrow, digits, and the separate cursor glyphs untouched.
    for rect, text in [((76, 0, 116, 20), loading['ok']),
                       ((0, 70, 96, 92), loading['playtime']),
                       ((0, 92, 96, 112), loading['cancel'])]:
        draw.rectangle((rect[0], rect[1], rect[2] - 1, rect[3] - 1), fill=(0, 0, 0, 0))
        place(image, rect, text, 20, scale=4)
        labels += 1
    data = Texture(data, 0xa00, 2).encode(image)
    preview['loading_symbols'] = Texture(data, 0xa00, 2).image

    image = Texture(data, 0x22100, 1).image.copy()
    alpha = image.getchannel('A')
    restore_wood(image, (9, 3, 64, 27))
    place(image, (10, 4, 64, 25), spec['wood_signs'][0], 21,
          color=(25, 23, 21), font_name='ARIALNB.TTF', scale=4)
    image.putalpha(alpha)
    data = Texture(data, 0x22100, 1).encode(image, preserve_alpha=True)
    preview['loading_back'] = Texture(data, 0x22100, 1).image
    if not np.array_equal(np.asarray(preview['loading_back'].getchannel('A')), np.asarray(alpha)):
        raise ValueError('Save/load Back sign alpha silhouette changed')
    labels += 1
    changes[name] = data
    return changes, preview, labels


def save_previews(previews):
    folder = ROOT / 'reports/ui-ru'
    folder.mkdir(parents=True, exist_ok=True)
    for name, image in previews.items():
        background = Image.new('RGBA', image.size, (40, 50, 62, 255))
        background.alpha_composite(image)
        background.convert('RGB').save(folder / (name + '.png'))
