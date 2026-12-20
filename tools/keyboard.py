"""Cyrillic-only input with both legacy byte banks for saved names.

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


# Keep the native frame, arrow, back button and sliding-panel offsets.
# The tab renderer interleaves sprite draws with setup for the lower buttons.
# Branch around draws only, retaining the coordinate stores in delay slots.
INPUT_PATCH = {
    0x1b4f28: (0x8e050004, 0x10000022),  # skip to 4fb4 (Back coordinates)
    0x1b4fc0: (0x0260282d, 0x10000003),  # skip to 4fd0
    0x1b4ff8: (0x8fa50020, 0x10000005),  # skip to 5010, keep sw at 4ffc
    0x1b5044: (0x02c0282d, 0x27c50154),  # x = panel x + 340
    0x1b5048: (0x0240302d, 0x26e60050),  # y = panel y + 80
    0x1b5050: (0x2408004f, 0x240800ea),  # 8 px sprite + 234 = 582 - 340
    0x1b5070: (0x0c04c088, 0x1000006b),  # skip remaining tabs to 5220
    0x1b5360: (0x2404000b, 0x24040005),  # continuous top-left corner
    0x1b5388: (0x0c04c3c0, 0x00000000),  # no separator between tabs

    # Message 9 stores byte codes from 111. Never select the old Latin bank.
    0x1b577c: (0x24050008, 0x24050009),  # initial page
    0x1b5d20: (0x24040008, 0x24040009),  # slide in
    0x1b6b88: (0x24040008, 0x24040009),  # slide out
    # Omit labels 6 and 5, resume at message 4 (Back) in each path.
    0x1b5d3c: (0x96050012, 0x1000000f),
    0x1b68fc: (0x86050012, 0x10000009),
    0x1b6ba4: (0x96050012, 0x1000000f),
    # Keep Up on row zero in the grid. Dispatch any stale tab focus to it.
    0x1b627c: (0x10a00010, 0x10a00048),  # beq a1,zero,1b63a0
    0x1b5f08: (0x10600009, 0x10600077),  # beq v1,zero,1b60e8
}


def patch_name_input(executable):
    verify_executable(executable)
    result = bytearray(executable)
    for address, (expected, replacement) in INPUT_PATCH.items():
        offset = address - EXECUTABLE_BASE
        if offset + 4 > len(executable) or struct.unpack_from('<I', executable, offset)[0] != expected:
            raise ValueError(f'Unexpected name input instruction at {address:#x}')
        struct.pack_into('<I', result, offset, replacement)
    return bytes(result)


def native_code(page, row, column):
    if not 0 <= row < 9 or not 0 <= column < 10 or (row, column) in HOLES:
        raise ValueError('Inaccessible keyboard cell')
    adjustment = (1 if column == 7 else 2 if column == 9 else 0) if row in (3, 4) else 0
    return page['native_base'] + row * 10 + column - adjustment


def load_source():
    source = json.loads((ROOT / 'sources/keyboard.json').read_text(encoding='utf-8'))
    if source['format'] != 3 or (source['rows'], source['columns'], source['cell_width'], source['cell_height']) != (9, 10, 18, 18):
        raise ValueError('Keyboard native dimensions changed')
    if [page['native_base'] for page in source['pages']] != [21, 111]:
        raise ValueError('Keyboard byte banks changed')
    if [page['native_message'] for page in source['pages']] != [8, 9]:
        raise ValueError('Keyboard message banks changed')
    for page in source['pages']:
        if len(page['characters']) > 86 or '\n' in page['characters']:
            raise ValueError('Keyboard bank exceeds accessible cells')
    grid = page_text(source['pages'][1]).splitlines()
    if (source['input_message'] != 9 or grid[0][0] != 'А' or grid[3][6] != 'а'
            or any(c.isascii() and c.isalpha() for c in source['pages'][1]['characters'])):
        raise ValueError('Unexpected Cyrillic input grid or input message')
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
    # Keep native message indices stable. Only the Russian grid is rendered.
    legacy, russian = source['pages']
    return {legacy['label_id']: '{STOP}', legacy['message_id']: '\n',
            russian['label_id']: '{STOP}', russian['message_id']: page_text(russian)}


def prepare_sources():
    source = load_source()
    rows = ['# Одна русская сетка. Слоты вкладок и второй сетки оставлены пустыми.']
    rows += [key + '\t' + value.replace('\n', '\\n') for key, value in source_translations(source).items()]
    (ROOT / 'sources/dialogue/keyboard.tsv').write_text('\n'.join(rows) + '\n', encoding='utf-8')


def name_glyph(char, face, baseline):
    """Render at 4x resolution on a common baseline, preserving descenders."""
    if char == ' ':
        return np.zeros((18, 18), dtype=int)
    glyph = Image.new('L', (144, 144))
    ImageDraw.Draw(glyph).text((12, 84), char, font=face, fill=255, anchor='ls')
    left, top, right, bottom = glyph.getbbox()
    # Centre the ink horizontally only. Reserve room above for Ё/Й and
    # below for р/у/ф, reducing just the overflowing part when necessary.
    mask = Image.new('L', (72, 72))
    width = min(right - left, 64)
    for y0, y1, room in ((top, min(84, bottom), baseline * 4),
                         (max(84, top), bottom, (18 - baseline) * 4)):
        if y1 <= y0:
            continue
        height = min(y1 - y0, room)
        part = glyph.crop((left, y0, right, y1)).resize((width, height), Image.Resampling.LANCZOS)
        y = baseline * 4 + y0 - 84 if y0 >= 84 else baseline * 4 + y1 - 84 - height
        mask.paste(part, ((72 - width) // 2, y))
    return np.asarray(mask.resize((18, 18), Image.Resampling.LANCZOS), dtype=int)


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
    face = ImageFont.truetype(font_path(source['diary_font']), source['diary_font_size'] * 4)
    for cell in records:
        code, char = cell['code'], cell['char']
        if 21 <= code <= 46:
            continue  # Existing Latin A-Z, including names in older saves.
        x, y = (code - 1) % 10 * 18, (code - 1) // 10 * 18
        alpha = name_glyph(char, face, baseline=13)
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


def copy_name_cells(target, saved):
    """Copy only codes 21-200, leaving class symbols and UI sprites alone."""
    if (target.format != 4 or target.image.size != (256, 512)
            or saved.format != 4 or saved.image.size != (256, 384)
            or not np.array_equal(target.palette[:, 3], saved.palette[:, 3])):
        raise ValueError('Incompatible name-entry and save/load atlases')
    indices = target.indices.copy()
    indices[36:360, :180] = saved.indices[36:360, :180]
    return indices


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
    save_data = compile_saved_name_atlas(read_img('system/saveload.bin'), source, 0x69300, (256, 384))
    saved = Texture(save_data, 0x69300)
    indices = copy_name_cells(texture, saved)
    records = []
    for page in source['pages']:
        for cell in cells(page):
            code = cell['code']
            x, y = (code - 1) % 10 * 18, (code - 1) // 10 * 18
            records.append(dict(page=page['name'], **cell, atlas=[x, y, 18, 18]))
    flat = indices.ravel()
    packed = (flat[::2] | flat[1::2] << 4).tobytes()
    result = bytearray(data)
    result[texture.start:texture.start + len(packed)] = packed
    if result[:texture.start] != data[:texture.start] or result[texture.start + len(packed):] != data[texture.start + len(packed):]:
        raise ValueError('Keyboard changed palette, header or trailing data')
    output = ROOT / 'reports/keyboard'
    output.mkdir(parents=True, exist_ok=True)
    rendered = Texture(bytes(result), 0, 1)
    if not np.array_equal(rendered.indices, indices):
        raise ValueError('Name-entry glyphs changed during packing')
    decoded = rendered.image
    background = Image.new('RGBA', decoded.size, (38, 46, 54, 255))
    background.alpha_composite(decoded)
    background.convert('RGB').save(output / 'name-glyph-atlas.png')
    report = dict(format=3, pages=['Русский'], tabs=0, input_message=source['input_message'],
                  patched_instructions=len(INPUT_PATCH),
                  maximum_name_length=8, native_one_byte_storage=True,
                  class_glyphs_preserved=True, header_and_palettes_preserved=True,
                  executable_modified=True, verified_native_instructions=guarded_instructions,
                  emulator_tested=False, glyph_cells=records)
    diary_data, diary_report = compile_diary_names(read_img('diary.bin'), source)
    report['diary_names'] = diary_report
    report['save_load_names']=dict(resource='system/saveload.bin',texture_offset=0x69300,
                                 cyrillic_glyphs=66,class_glyphs_preserved=True,
                                 legacy_latin_preserved=True,native_byte_codes_preserved=True)
    report['saved_name_renderers']=['name4bit.tm2','diary.bin','system/saveload.bin']
    diary_preview=Texture(diary_data,0xc9780).image
    diary_preview.save(output / 'diary-name-glyphs.png')
    saved.image.save(output/'save-load-name-glyphs.png')
    (output / 'verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return {path: bytes(result),'diary.bin':diary_data,'system/saveload.bin':save_data}, report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepare-sources', action='store_true')
    args = parser.parse_args()
    if args.prepare_sources:
        prepare_sources()
