"""Consistent Cyrillic/Latin menu grids and native one-byte name glyph atlas.

Names are not stored as Unicode or main-font glyph IDs. The original game
stores one byte per chosen name cell, and later draws it from name4bit.tm2.
Keep that ABI, its eight-letter limit, and the four inaccessible Japanese cells.
"""
import argparse
import json
from project_paths import font_path
from pathlib import Path
import struct

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from texture import Texture
from cyrillic import ALIASES

ROOT = Path(__file__).resolve().parents[1]
HOLES = {(row, column) for row in (3, 4) for column in (6, 8)}
EXECUTABLE_BASE = 0xff000
NATIVE_GUARDS = {
    0x1b45a4: 0x2402000a,  # Draw saved glyph: ten atlas columns.
    0x1b45a8: 0x24080012,  # Eighteen-pixel cells.
    0x1b63fc: 0x2407006f,  # Page 9 starts at byte code 111.
    0x1b6400: 0x24030015,  # Page 8 starts at byte code 21.
    0x1b6408: 0x38420008,  # Select page-8 bank with xor 8.
    0x1b6410: 0x0062380a,
    0x1b645c: 0x2406000a,  # Ten key columns.
    0x1b6474: 0x00621821,
    0x1b6478: 0x00671821,
    0x1b647c: 0xa0830001,  # Store chosen glyph in one byte.
}


def verify_executable(executable):
    if executable[:4] != b'\x7fELF':
        raise ValueError('Keyboard requires the known ELF executable')
    for address, expected in NATIVE_GUARDS.items():
        offset = address - EXECUTABLE_BASE
        if offset + 4 > len(executable) or struct.unpack_from('<I', executable, offset)[0] != expected:
            raise ValueError(f'Keyboard native ABI changed at {address:#x}')
    return len(NATIVE_GUARDS)


def native_code(page, row, column):
    if not 0 <= row < 9 or not 0 <= column < 10 or (row, column) in HOLES:
        raise ValueError('Inaccessible keyboard cell')
    adjustment = (1 if column == 7 else 2 if column == 9 else 0) if row in (3, 4) else 0
    return page['native_base'] + row * 10 + column - adjustment


def load_source():
    source = json.loads((ROOT / 'sources/keyboard.json').read_text(encoding='utf-8'))
    if source['format'] != 1 or (source['rows'], source['columns'], source['cell_width'], source['cell_height']) != (9, 10, 18, 18):
        raise ValueError('Keyboard native dimensions changed')
    if [page['native_base'] for page in source['pages']] != [21, 111]:
        raise ValueError('Keyboard byte banks changed')
    if [page['native_message'] for page in source['pages']] != [8, 9]:
        raise ValueError('Keyboard message banks changed')
    for page in source['pages']:
        if len(page['characters']) > 86 or '\n' in page['characters']:
            raise ValueError('Keyboard bank exceeds accessible cells')
    return source


def cells(page):
    characters = iter(page['characters'].ljust(86))
    result = []
    for row in range(9):
        for column in range(10):
            if (row, column) not in HOLES:
                result.append(dict(row=row, column=column, code=native_code(page, row, column),
                                   char=next(characters)))
    return result


def page_text(page):
    grid = [[' '] * 10 for _ in range(9)]
    for cell in cells(page):
        grid[cell['row']][cell['column']] = cell['char']
    # Native message drawing uses an 11 px advance. Inter-key spaces make
    # a 22 px pitch; three spaces at the centre match the original group gap.
    return '\n'.join(' '.join(row[:5]) + '   ' + ' '.join(row[5:]) for row in grid)


def source_translations(source):
    result = {}
    for page in source['pages']:
        result[page['label_id']] = ' ' + page['name'] + '{STOP}'
        result[page['message_id']] = page_text(page)
    return result


def prepare_sources():
    source = load_source()
    rows = ['# Согласованные таблицы выбора русского и латинского имени.']
    rows += [key + '\t' + value.replace('\n', '\\n') for key, value in source_translations(source).items()]
    (ROOT / 'sources/dialogue/keyboard.tsv').write_text('\n'.join(rows) + '\n', encoding='utf-8')


def compile_saved_name_atlas(data, source, offset, dimensions):
    """Fill the shared 18px name cells, retaining each container's stride.

    The diary uses 180x360; save/load uses a separate 256x384 copy. Their
    glyph codes match, but copying the entire packed image between them
    would corrupt the row stride and the save/load padding columns.
    """
    texture = Texture(data, offset)
    if texture.format != 4 or texture.image.size != dimensions:
        raise ValueError('Unexpected diary/save name glyph atlas')
    indices = texture.indices.copy()
    records = [cell for page in source['pages'] for cell in cells(page)]
    by_char = {cell['char']: cell['code'] for cell in records}
    face = ImageFont.truetype(font_path(source['diary_font']), source['diary_font_size'] * 4)
    for cell in records:
        code, char = cell['code'], cell['char']
        if 21 <= code <= 46:
            continue  # Existing Latin A-Z, including names in older saves.
        x, y = (code - 1) % 10 * 18, (code - 1) // 10 * 18
        if char in ALIASES and ALIASES[char] in by_char:
            alias = by_char[ALIASES[char]]
            ax, ay = (alias - 1) % 10 * 18, (alias - 1) // 10 * 18
            indices[y:y+18, x:x+18] = indices[ay:ay+18, ax:ax+18]
            continue
        mask = Image.new('L', (72, 72))
        if char != ' ':
            glyph = Image.new('L', (144,144))
            draw = ImageDraw.Draw(glyph)
            box = draw.textbbox((0, 0), char, font=face)
            draw.text((4-box[0],4-box[1]),char,font=face,fill=255)
            glyph=glyph.crop(glyph.getbbox())
            glyph.thumbnail((64,64),Image.Resampling.LANCZOS)
            mask.paste(glyph,((72-glyph.width)//2,(72-glyph.height)//2))
        alpha = np.asarray(mask.resize((18,18), Image.Resampling.LANCZOS)).astype(int)
        indices[y:y+18, x:x+18] = np.argmin(np.abs(alpha[:,:,None]-texture.palette[None,None,:,3].astype(int)),axis=2)
    used = {cell['code'] for cell in records}
    for code in set(range(21,201))-used:
        x,y=(code-1)%10*18,(code-1)//10*18
        indices[y:y+18,x:x+18]=int(np.argmin(texture.palette[:,3]))
    if not np.array_equal(indices[:,180:],texture.indices[:,180:]) or not np.array_equal(indices[360:],texture.indices[360:]):
        raise ValueError('Saved-name atlas padding or other glyphs changed')
    if not np.array_equal(indices[:36],texture.indices[:36]) or not np.array_equal(indices[36:72],texture.indices[36:72]):
        raise ValueError('Diary class digits or Latin A-T changed')
    # Include the last six original Latin cells U-Z in the preservation check.
    if not np.array_equal(indices[72:90,:108],texture.indices[72:90,:108]):
        raise ValueError('Diary Latin U-Z changed')
    flat=indices.ravel()
    encoded=(flat[::2] | flat[1::2]<<4).tobytes()
    result=bytearray(data)
    result[texture.start:texture.start+len(encoded)]=encoded
    if result[:texture.start]!=data[:texture.start] or result[texture.start+len(encoded):]!=data[texture.start+len(encoded):]:
        raise ValueError('Diary name atlas changed other data or palette')
    return bytes(result)


def compile_diary_names(data, source):
    # 0x1b8ee0 copies 18 rows of 9 bytes, source stride 90, into model tiles.
    return compile_saved_name_atlas(data,source,0xc9780,(180,360)), dict(
        resource='diary.bin',texture_offset=0xc9780,native_byte_codes_preserved=True,
        legacy_latin_preserved=True,class_glyphs_preserved=True,cyrillic_glyphs=66)


def compile_keyboard(read_img, catalog=None, executable=None):
    source = load_source()
    guarded_instructions = verify_executable(executable) if executable is not None else 0
    if catalog is not None:
        catalog = {entry['id']: entry for entry in catalog}
        for key, value in source_translations(source).items():
            if catalog[key]['ru'] != value:
                raise ValueError('Keyboard selection grid and glyph atlas differ: ' + key)
    path = 'system/namemsg/name4bit.tm2'
    data = read_img(path)
    # This CLUT is the white ramp used by draw-name glyphs. The cyan class
    # glyph CLUT and all decorative icons are retained unchanged.
    texture = Texture(data, 0, 1)
    if texture.format != 4 or texture.image.size != (256, 512):
        raise ValueError('Unexpected name glyph atlas')
    indices = texture.indices.copy()
    old_indices = indices.copy()
    face = ImageFont.truetype(font_path(source['font']), source['font_size'] * 4)
    records = []
    for page in source['pages']:
        for cell in cells(page):
            code = cell['code']
            x, y = (code - 1) % 10 * 18, (code - 1) // 10 * 18
            image = Image.new('L', (72, 72))
            draw = ImageDraw.Draw(image)
            if cell['char'] != ' ':
                box = draw.textbbox((0, 0), cell['char'], font=face)
                draw.text(((72 - (box[2] - box[0])) // 2 - box[0],
                           (72 - (box[3] - box[1])) // 2 - box[1]),
                          cell['char'], font=face, fill=255)
            image = image.resize((18, 18), Image.Resampling.LANCZOS)
            alpha = np.asarray(image).astype(int)
            palette_alpha = texture.palette[:, 3].astype(int)
            indices[y:y+18, x:x+18] = np.argmin(np.abs(alpha[:, :, None] - palette_alpha), axis=2)
            records.append(dict(page=page['name'], **cell, atlas=[x, y, 18, 18]))
    # Clear inaccessible holes in both sprite banks too; all old Latin ink
    # must disappear even where the cursor cannot select it.
    used = {cell['code'] for cell in records}
    transparent = int(np.argmin(texture.palette[:, 3]))
    for code in set(range(21, 201)) - used:
        x, y = (code - 1) % 10 * 18, (code - 1) // 10 * 18
        indices[y:y+18, x:x+18] = transparent
    if not np.array_equal(indices[:36], old_indices[:36]) or not np.array_equal(indices[360:], old_indices[360:]) or not np.array_equal(indices[36:360, 180:], old_indices[36:360, 180:]):
        raise ValueError('Keyboard changed class digits or decorative glyphs')
    flat = indices.ravel()
    packed = (flat[::2] | flat[1::2] << 4).tobytes()
    result = bytearray(data)
    result[texture.start:texture.start + len(packed)] = packed
    if result[:texture.start] != data[:texture.start] or result[texture.start + len(packed):] != data[texture.start + len(packed):]:
        raise ValueError('Keyboard changed palette, header or trailing data')
    output = ROOT / 'reports/keyboard'
    output.mkdir(parents=True, exist_ok=True)
    decoded = Texture(bytes(result), 0, 1).image
    background = Image.new('RGBA', decoded.size, (38, 46, 54, 255))
    background.alpha_composite(decoded)
    background.convert('RGB').save(output / 'name-glyph-atlas.png')
    report = dict(format=1, pages=[page['name'] for page in source['pages']],
                  maximum_name_length=8, native_one_byte_storage=True,
                  class_glyphs_preserved=True, header_and_palettes_preserved=True,
                  executable_modified=False, verified_native_instructions=guarded_instructions,
                  emulator_tested=False, glyph_cells=records)
    diary_data, diary_report = compile_diary_names(read_img('diary.bin'), source)
    report['diary_names'] = diary_report
    save_data=compile_saved_name_atlas(read_img('system/saveload.bin'),source,0x69300,(256,384))
    report['save_load_names']=dict(resource='system/saveload.bin',texture_offset=0x69300,
                                 cyrillic_glyphs=66,class_glyphs_preserved=True,
                                 legacy_latin_preserved=True,native_byte_codes_preserved=True)
    report['saved_name_renderers']=['name4bit.tm2','diary.bin','system/saveload.bin']
    diary_preview=Texture(diary_data,0xc9780).image
    diary_preview.save(output / 'diary-name-glyphs.png')
    Texture(save_data,0x69300).image.save(output/'save-load-name-glyphs.png')
    (output / 'verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return {path: bytes(result),'diary.bin':diary_data,'system/saveload.bin':save_data}, report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepare-sources', action='store_true')
    args = parser.parse_args()
    if args.prepare_sources:
        prepare_sources()
