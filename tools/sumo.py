"""Replace Hilltop battle subtitles in CRC slots without moving code or pointers."""
import json
from pathlib import Path
import struct

from game_text import encode, split_messages

ROOT = Path(__file__).resolve().parents[1]
TABLE_OFFSET = 0x16798
STRIDE = 17
COUNT = 6 * STRIDE


def compile_sumo(crc, alphabet):
    source = json.loads((ROOT / 'sources/sumo.json').read_text(encoding='utf-8'))
    if struct.unpack_from('<II', crc, TABLE_OFFSET) != (COUNT, 4 + COUNT * 8):
        raise ValueError('Unexpected battle subtitle table')
    result = bytearray(crc)
    changed = []
    for key, lines in source.items():
        index = int(key[0]) * STRIDE + int(key[1:])
        if index >= COUNT or any(len(line) > 25 for line in lines):
            raise ValueError('Battle subtitle exceeds its native line: ' + key)
        text = '{BREAK}\n'.join(line.rjust(25) if line else ' ' for line in lines) + '{STOP}'
        raw = encode(text, alphabet, alternate=True)
        offset, size = struct.unpack_from('<II', crc, TABLE_OFFSET + 4 + index * 8)
        if len(raw) > size or offset < 4 + COUNT * 8:
            raise ValueError('Battle subtitle exceeds its original slot: ' + key)
        start = TABLE_OFFSET + offset
        result[start:start + size] = raw + b'\xcd' * (size - len(raw))
        changed.append((start, start + size))
    # Everything outside the existing translated slots includes the table,
    # pointers, hook code and font widths and must retain its original bytes.
    cursor = 0
    for start, end in sorted(changed):
        if result[cursor:start] != crc[cursor:start]:
            raise ValueError('Battle subtitle modified code or pointers')
        cursor = end
    if result[cursor:] != crc[cursor:]:
        raise ValueError('Battle subtitle modified trailing code')
    return bytes(result), dict(translated_cues=len(source), table_offset=TABLE_OFFSET,
                              fixed_slot_sizes=True)
