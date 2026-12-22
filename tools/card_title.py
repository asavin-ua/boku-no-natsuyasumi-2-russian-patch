"""SCPS-15026 writes eight Shift-JIS pairs from sv_sjis.txt to icon.sys."""
import struct

from cyrillic import CYRILLIC
from keyboard import cells, load_source, EXECUTABLE_BASE

TABLE = 0x700
TABLE_BYTES = 0x200
NAME_BYTES = 8
SPACE = b'\x81\x40'
SYMBOLS = dict(zip("0123456789 -.!?'()+:", "０１２３４５６７８９　−．！？’（）＋：", strict=True))


def name_pairs():
    source = load_source()
    page = source['pages'][1]
    if (source['maximum_name_length'] != NAME_BYTES or len(page['characters']) != 86
            or set(page['characters']) != set(CYRILLIC) | SYMBOLS.keys()):
        raise ValueError('Unexpected memory card keyboard or name length')
    pairs = {}
    for cell in cells(page):
        code, char = cell['code'], cell['char']
        glyph = SYMBOLS.get(char, char)
        pair = glyph.encode('shift_jis')
        if (not 111 <= code <= 200 or code in pairs or len(pair) != 2
                or b'\0' in pair or pair.decode('shift_jis') != glyph):
            raise ValueError(f'Invalid Shift-JIS name cell {code} ({char!r})')
        pairs[code] = pair
    if len(set(pairs.values())) != 86:
        raise ValueError('Missing or duplicate memory card characters')
    return pairs


def table(data):
    # Record 2 of the type-0 container. The loader indexes by unsigned byte.
    if len(data) < TABLE + TABLE_BYTES:
        raise ValueError('Truncated save/load container')
    start, size, label = struct.unpack_from('<III', data, 4 + 2 * 12)
    if ((start, size) != (TABLE, TABLE_BYTES) or data[label:label+12] != b'sv_sjis.txt\0'
            or data[start:start+2] != SPACE):
        raise ValueError('Unexpected sv_sjis.txt layout or padding')
    return data[start:start+size]


def patch_titles(data):
    original = table(data)
    result = bytearray(data)
    for code, pair in name_pairs().items():
        offset = 2 * code
        if original[offset:offset+2] != SPACE:
            raise ValueError(f'Occupied sv_sjis.txt cell {code}')
        # Keep Shift-JIS stream byte order even though the EE copies halfwords.
        result[TABLE+offset:TABLE+offset+2] = pair
    return bytes(result)


def verify_layout(jp, ru):
    # Compare the card routines including serialization and the checksum loop.
    # Hilltop moved the two digits of the day by four bytes to fit the month.
    begin, end = 0xa1000, 0xa8764
    expected = bytearray(jp[begin:end])
    for pos in (0xa14b0, 0xa14b8, 0xa14d0, 0xa14e0):
        expected[pos - begin] += 4
    if ru[begin:end] != expected:
        raise ValueError('Memory card code or checksum algorithm changed')
    for start, stop in ((0x3b000, 0x3e000), (0x195520, 0x195c60), (0x19b090, 0x19b198),
                        (0x16e810, 0x16e8b0), (0xb73d4, 0xb748c)):
        if ru[start:stop] != jp[start:stop]:
            raise ValueError(f'Memory card identifiers or name handling changed at {start:#x}')
    # Linked descriptors: address, byte count, next. Last node is a sentinel.
    node, total = 0x16f630, 40
    for _ in range(43):
        if ru[node:node+24] != jp[node:node+24]:
            raise ValueError(f'Save block descriptor changed at {node:#x}')
        _, size, link = struct.unpack_from('<QQI', jp, node)
        total += size
        node = link - EXECUTABLE_BASE
    if (ru[node:node+24] != jp[node:node+24] or struct.unpack_from('<I', ru, node+16)[0]
            or total != 0xb796):
        raise ValueError('Unexpected save block count or size')


def verify_titles(jp, ru, data):
    verify_layout(jp, ru)
    lookup = table(data)
    pairs = name_pairs()
    for code, pair in pairs.items():
        if lookup[2*code:2*code+2] != pair:
            raise ValueError(f'Incorrect Shift-JIS name cell {code}')
    # The native template has 17 leading glyphs (title, slot, date), then
    # eight spaces overwritten by the name, then NUL. nlOffset counts bytes.
    template = ru[0x19b058:0x19b090].split(b'\0', 1)[0]
    prefix = ('Ｂｏｋｕ　２' + '　'*5 + '）８／' + '　'*3).encode('shift_jis')
    if (template != prefix + SPACE * NAME_BYTES or len(template) + 2 > 68
            or len(prefix[:18].decode('shift_jis')) != 9):
        raise ValueError('Unexpected icon.sys title size, line break or name offset')
    return dict(shift_jis_cells=len(pairs), title_bytes=len(template), nl_offset=18,
                save_blocks=43, save_bytes=47000, checksum_code_verified=True)
