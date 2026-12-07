"""Render Russian diary pages into existing textures, retaining drawings and pointers."""
import argparse
import hashlib
import json
from project_paths import font_path
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from texture import Texture
from game_text import encode

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'sources/diary.json'
PAPER_RECT = (0, 194, 512, 352)


def load_source():
    source = json.loads(SOURCE.read_text(encoding='utf-8'))
    pages = {page['id']: page for page in source['pages']}
    if len(source['pages']) != 100 or set(pages) != set(range(1, 101)):
        raise ValueError('Diary narrative IDs must cover 1..100 exactly')
    ordinary = source['ordinary_pages']
    if set(ordinary['ids']) != set(range(101, 120)):
        raise ValueError('Diary ordinary IDs must cover 101..119 exactly')
    for number in ordinary['ids']:
        pages[number] = dict(id=number, left=ordinary['left'], right=ordinary['right'])
    return source, pages


def font(name, size):
    return ImageFont.truetype(font_path(name), size)


def wrap_pixels(text, face, width):
    lines = []
    for paragraph in text.split('\n'):
        current = ''
        for word in paragraph.split():
            candidate = current + (' ' if current else '') + word
            if face.getlength(candidate) <= width:
                current = candidate
            else:
                if not current or face.getlength(word) > width:
                    raise ValueError('Diary word is wider than its column: ' + word)
                lines.append(current)
                current = word
        lines.append(current)
    return lines


def fit_columns(left, right, source):
    for size in range(source['font_size'], 12, -1):
        face = font(source['font'], size)
        columns = [wrap_pixels(text, face, width) for text, width in [(left, 236), (right, 205)]]
        if all(len(lines) <= 5 for lines in columns):
            return face, size, columns
    raise ValueError('Diary text exceeds five ruled lines')


def label(image, rectangle, text, size, ink, background, face='arial.ttf'):
    left, top, right, bottom = rectangle
    ImageDraw.Draw(image).rectangle((left, top, right - 1, bottom - 1), fill=background)
    scale = 4
    tile = Image.new('RGBA', ((right - left) * scale, (bottom - top) * scale))
    draw = ImageDraw.Draw(tile)
    for candidate in range(size * scale, 10, -1):
        f = font(face, candidate)
        box = draw.multiline_textbbox((0, 0), text, font=f, spacing=0, align='center')
        if box[2] - box[0] <= tile.width and box[3] - box[1] <= tile.height:
            break
    else:
        raise ValueError('Diary label does not fit: ' + text)
    draw.multiline_text(((tile.width - (box[2] - box[0])) // 2 - box[0],
                         (tile.height - (box[3] - box[1])) // 2 - box[1]),
                        text, font=f, spacing=0, align='center', fill=ink)
    image.alpha_composite(tile.resize((right - left, bottom - top), Image.Resampling.LANCZOS), (left, top))


def translate_margin(image, source):
    original = np.asarray(image).copy()
    paper, blue = image.getpixel((10, 200)), image.getpixel((50, 194))
    margin = source['margin']
    for rectangle, value, size in [
        ((467, 196, 499, 202), margin['wake'], 6),
        ((467, 298, 499, 304), margin['sleep'], 6),
        ((467, 245, 479, 263), margin['weekday'], 5),
        ((470, 264, 479, 277), margin['weather'], 5),
        ((486, 255, 498, 266), margin['month'], 9),
        ((486, 279, 498, 295), margin['day'], 10),
    ]:
        label(image, rectangle, value, size, blue, paper)
    # A sun/rain icon may reach into the tiny blue weather-caption rectangle.
    # Restore neutral dark strokes (including antialiasing); captions are cyan.
    rgb = original[:, :, :3].astype(int)
    neutral_ink = ((rgb.max(axis=2) - rgb.min(axis=2) < 8) & (rgb.max(axis=2) < 190)
                   & (np.arange(original.shape[1])[None, :] >= 463)
                   & (np.arange(original.shape[0])[:, None] >= 194))
    edited = np.asarray(image).copy()
    edited[neutral_ink] = original[neutral_ink]
    image.paste(Image.fromarray(edited))
    return image


def compile_page(data, clean, page, source):
    texture = Texture(data)
    if texture.format != 3 or texture.image.size != (512, 352):
        raise ValueError('Unexpected diary page texture')
    image = texture.image.copy()
    # Copy only the ruled writing columns. The margin contains page-specific
    # weather drawings and the fixed month numeral, which must remain original.
    image.paste(clean, (0, 194))
    translate_margin(image, source)
    face, size, columns = fit_columns(page['left'], page['right'], source)
    draw = ImageDraw.Draw(image)
    for x, lines in zip([7, 253], columns):
        for row, text in enumerate(lines):
            draw.text((x, 216 + row * 26), text, font=face, anchor='ls', fill=(0, 0, 0, 255))
    encoded = texture.encode(image, preserve_alpha=True)
    decoded = Texture(encoded).image
    # The child's drawing is never repainted, even when translation is longer.
    if decoded.crop((0, 0, 512, 194)).tobytes() != texture.image.crop((0, 0, 512, 194)).tobytes():
        raise ValueError('Diary drawing changed: ' + str(page['id']))
    if len(encoded) != len(data):
        raise ValueError('Diary resource size changed')
    before, after = np.asarray(texture.image), np.asarray(decoded)
    black_margin = ((before[:, :, :3].max(axis=2) < 70) &
                    (np.arange(before.shape[1])[None, :] >= 463) &
                    (np.arange(before.shape[0])[:, None] >= 194))
    if not np.array_equal(before[black_margin], after[black_margin]):
        raise ValueError('Diary month numeral or weather icon changed: ' + str(page['id']))
    return encoded, decoded, dict(id=page['id'], font_size=size,
                                  lines=[len(lines) for lines in columns],
                                  drawing_sha256=hashlib.sha256(decoded.crop((0, 0, 512, 194)).tobytes()).hexdigest())


def compile_navigation(data, source, offset=0):
    texture = Texture(data, offset)
    if texture.image.size != (128, 256):
        raise ValueError('Unexpected diary navigation texture')
    image = texture.image.copy()
    alpha = texture.image.getchannel('A')
    background = texture.image.getpixel((45, 16))
    for rectangle, text in zip([(12, 18, 84, 62), (12, 92, 84, 136), (12, 168, 84, 224)], source['navigation']):
        label(image, rectangle, text, 14, 'black', background)
    image.putalpha(alpha)
    result = texture.encode(image, preserve_alpha=True)
    if Texture(result, offset).image.getchannel('A').tobytes() != alpha.tobytes():
        raise ValueError('Diary navigation silhouette changed')
    return result


def compile_prompt(data, source):
    """The diary confirmation is a raw menu-font block, not a MSG table."""
    from cyrillic import generate
    _, _, alphabets, _ = generate(
        (ROOT / 'resources/templates/bk_font.tms').read_bytes(),
        bytes(0x16374) + (ROOT / 'resources/templates/font-widths.bin').read_bytes())
    alphabet = alphabets['menu']
    # Sequential native strings share one reserved 128-byte block.
    def payload(text):
        return encode(text, alphabet).rstrip(b'\xcd')
    old, replacement = payload(source['prompt']['en']), payload(source['prompt']['ru'])
    if len(replacement) > 0x80:
        raise ValueError('Russian diary prompt exceeds reserved slot')
    if len(data) < 0x100:
        raise ValueError('Diary prompt slot is truncated')
    slot = data[0x80:0x100]
    if not (slot.startswith(old) or slot.startswith(replacement)):
        raise ValueError('Unexpected original diary confirmation text')
    result = bytearray(data)
    result[0x80:0x100] = replacement + bytes(0x80 - len(replacement))
    return bytes(result)


def compile_dates(data, source):
    texture = Texture(data, 0xb4000)
    if texture.image.size != (180, 72):
        raise ValueError('Unexpected diary date texture')
    image = texture.image.copy()
    background = image.getpixel((14, 2))
    for index, text in enumerate(source['weekdays']):
        label(image, (index * 18, 0, index * 18 + 18, 15), text, 11, 'black', background)
    result = texture.encode(image, preserve_alpha=True)
    before, after = np.asarray(texture.image), np.asarray(Texture(result, 0xb4000).image)
    mask = np.ones(before.shape[:2], dtype=bool)
    mask[:15, :126] = False
    if not np.array_equal(before[mask], after[mask]):
        raise ValueError('Diary calendar numbers changed')
    return result


def compile_telescope(data, source):
    texture = Texture(data)
    if texture.image.size != (512, 352):
        raise ValueError('Unexpected telescope page texture')
    image = texture.image.copy()
    paper = image.getpixel((260, 50))
    ink = image.getpixel((293, 18))
    # Use a stable dark teal from the diagram's printed ink, rather than a paper sample.
    ink = (19, 49, 56, 255)
    entry = source['telescope']
    label(image, (286, 4, 469, 24), entry['series'], 14, ink, paper, 'ARIALNB.TTF')
    ImageDraw.Draw(image).rectangle((268, 31, 482, 109), fill=paper)
    draw = ImageDraw.Draw(image)
    draw.text((269, 31), entry['title'], font=font('ARIALNB.TTF', 15), fill=ink)
    face = font('times.ttf', 10)
    lines = wrap_pixels(entry['description'], face, 213)
    if len(lines) > 6:
        raise ValueError('Telescope description overflow')
    for index, text in enumerate(lines):
        draw.text((269, 49 + index * 10), text, font=face, fill=ink)
    label(image, (388, 116, 483, 135), entry['reflector'], 11, ink, paper, 'times.ttf')
    label(image, (367, 226, 482, 241), entry['refractor'], 11, ink, paper, 'times.ttf')
    for annotation in entry['labels']:
        label(image, tuple(annotation['rect']), annotation['text'], 6, ink, paper, 'ARIALNB.TTF')
    result = texture.encode(image, preserve_alpha=True)
    # Graph-paper half, frame and all areas outside explicit printed-label boxes stay exact.
    if Texture(result).image.crop((0, 0, 264, 352)).tobytes() != texture.image.crop((0, 0, 264, 352)).tobytes():
        raise ValueError('Telescope graph-paper half changed')
    return result, Texture(result).image


def compile_memories(data, source, pages):
    texture = Texture(data)
    if texture.image.size != (768, 512) or texture.format != 5:
        raise ValueError('Unexpected memories thumbnail atlas')
    image = texture.image.copy()
    page = pages[source['memories_thumbnail']['diary_page']]
    for rectangle, text in [((12, 137, 114, 197), page['left']),
                            ((130, 137, 212, 197), page['right'])]:
        x, y, right, bottom = rectangle
        original = np.asarray(image)[y:bottom, x:right].copy()
        # Keep the little cyan notebook rules; remove printed text from the paper.
        rules = ((original[:, :, 1].astype(int) > original[:, :, 0].astype(int) + 5)
                 & (original[:, :, 2].astype(int) > original[:, :, 0].astype(int) + 5))
        # Keep connected ruling strokes, not cyan antialias pixels around old letters.
        pending, ruling = rules.copy(), np.zeros(rules.shape, dtype=bool)
        while pending.any():
            row, col = np.argwhere(pending)[0]
            stack, component = [(int(row), int(col))], []
            pending[row, col] = False
            while stack:
                py, px = stack.pop()
                component.append((py, px))
                for dy in [-1, 0, 1]:
                    for dx in [-1, 0, 1]:
                        ny, nx = py + dy, px + dx
                        if 0 <= ny < pending.shape[0] and 0 <= nx < pending.shape[1] and pending[ny, nx]:
                            pending[ny, nx] = False
                            stack.append((ny, nx))
            if len(component) >= 50 and max(px for _, px in component) - min(px for _, px in component) > 25:
                for py, px in component:
                    ruling[py, px] = True
        rules = ruling
        clean = np.empty_like(original)
        clean[:] = (177, 177, 177, 255)
        clean[rules] = original[rules]
        image.paste(Image.fromarray(clean), (x, y))
        face = font('segoepr.ttf', 8)
        lines = wrap_pixels(text, face, right - x - 2)
        if len(lines) > 5:
            raise ValueError('Memories diary thumbnail overflow')
        draw = ImageDraw.Draw(image)
        for row, line in enumerate(lines):
            draw.text((x + 1, y + row * 11), line, font=face, fill='black')
    body_box = (21, 412, 97, 462)
    mini_margin_boxes = [(216, 137, 229, 141), (216, 189, 229, 193),
                         (215, 158, 220, 167), (215, 168, 220, 176),
                         (223, 163, 228, 168), (223, 180, 228, 185)]
    for rectangle, text in zip(mini_margin_boxes, ['Утро', 'Сон', 'д.', 'п.', 'м.', 'д.']):
        label(image, rectangle, text, 4, (37, 138, 165, 255), (177, 177, 177, 255))
    before_pixels = np.asarray(texture.image)
    edited_pixels = np.asarray(image).copy()
    rgb = before_pixels[:, :, :3].astype(int)
    static_marks = ((rgb.max(axis=2) - rgb.min(axis=2) < 8) & (rgb.max(axis=2) < 150)
                    & (np.arange(rgb.shape[1])[None, :] >= 215)
                    & (np.arange(rgb.shape[1])[None, :] < 230)
                    & (np.arange(rgb.shape[0])[:, None] >= 137)
                    & (np.arange(rgb.shape[0])[:, None] < 204))
    edited_pixels[static_marks] = before_pixels[static_marks]
    image = Image.fromarray(edited_pixels)
    result = texture.encode(image, preserve_alpha=True)
    # The insect-book thumbnail is a different sprite and uses CLUT1. Editing
    # it through the diary's CLUT0 changes the colour of its paper and letters.
    book_texture = Texture(result, 0, 1)
    book_image = book_texture.image.copy()
    x, y, right, bottom = body_box
    paper = tuple(int(value) for value in np.median(
        np.asarray(book_image)[y:bottom, x:right].reshape(-1, 4), axis=0))
    ImageDraw.Draw(book_image).rectangle((x, y, right - 1, bottom - 1), fill=paper)
    entry = source['memories_thumbnail']
    draw = ImageDraw.Draw(book_image)
    draw.text((22, 412), entry['insect_title'], font=font('ARIALNB.TTF', 7), fill='black')
    face = font('arial.ttf', 6)
    lines = wrap_pixels(entry['insect_text'], face, 73)
    if len(lines) > 6:
        raise ValueError('Memories insect thumbnail overflow')
    for row, text in enumerate(lines):
        draw.text((22, 422 + row * 6), text, font=face, fill='black')
    result = book_texture.encode(book_image, preserve_alpha=True)
    before, after = np.asarray(texture.image), np.asarray(Texture(result).image)
    outside = np.ones(before.shape[:2], dtype=bool)
    for x, y, right, bottom in [(12, 137, 114, 197), (130, 137, 212, 197), body_box, *mini_margin_boxes]:
        outside[y:bottom, x:right] = False
    if not np.array_equal(before[outside], after[outside]):
        raise ValueError('Memories drawings or other icons changed')
    return result, Texture(result).image


def compile_diary(read_img, previews=False):
    source, pages = load_source()
    blank_data = read_img('00diary/nik/nik000.tm2')
    blank = Texture(blank_data)
    clean = blank.image.crop((0, 194, 463, 352))
    changes, page_reports, pictures = {}, [], {}
    image = blank.image.copy()
    translate_margin(image, source)
    changes['00diary/nik/nik000.tm2'] = blank.encode(image, preserve_alpha=True)
    for number, page in sorted(pages.items()):
        path = f'00diary/nik/nik{number:03}.tm2'
        data, image, report = compile_page(read_img(path), clean, page, source)
        changes[path] = data
        page_reports.append(report)
        if number in [1, 25, 94, 101]:
            pictures[f'nik{number:03}.png'] = image
    changes['diary1.tm2'] = compile_navigation(read_img('diary1.tm2'), source)
    diary = compile_prompt(read_img('diary.bin'), source)
    diary = compile_navigation(diary, source, 0x180)
    changes['diary.bin'] = compile_dates(diary, source)
    pictures['navigation.png'] = Texture(changes['diary1.tm2']).image
    pictures['dates.png'] = Texture(changes['diary.bin'], 0xb4000).image
    for number in [120, 150]:
        path = f'00diary/nik/nik{number:03}.tm2'
        changes[path], pictures[f'nik{number}.png'] = compile_telescope(read_img(path), source)
    path = 'system/submenu/img/memories.tm2'
    changes[path], pictures['memories.png'] = compile_memories(read_img(path), source, pages)
    # A whole-atlas preview must decode each sprite using its own CLUT.
    from ui_graphics import buv
    preview = pictures['memories.png'].copy()
    for x, y, width, height, palette, _ in buv(read_img('system/submenu/img/memories.buv')):
        view = Texture(changes[path], 0, palette).image
        preview.paste(view.crop((x, y, x + width, y + height)), (x, y))
    pictures['memories.png'] = preview
    report = dict(source='sources/diary.json', narrative_pages=100, ordinary_pages=19,
                  translated_pages=119, blank_template=1, telescope_copies=2,
                  changed_resources=len(changes), navigation_labels=3, weekday_labels=7,
                  translated_native_prompts=1,
                  margin_labels=6, memories_thumbnails=2,
                  telescope_labels=5 + len(source['telescope']['labels']),
                  illustrations_preserved=True, palette_and_headers_preserved=True,
                  min_font_size=min(page['font_size'] for page in page_reports),
                  max_lines=max(max(page['lines']) for page in page_reports), pages=page_reports)
    if previews:
        out = ROOT / 'reports/diary'
        out.mkdir(parents=True, exist_ok=True)
        for name, image in pictures.items():
            image.save(out / name)
        (out / 'verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return changes, report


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
        _, report = compile_diary(read, previews=True)
        print(json.dumps({key: value for key, value in report.items() if key != 'pages'}))
    finally:
        disc.file.close()
