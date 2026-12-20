"""Translate the two sequential native-font blocks inside system/saveload.bin."""
import json
import struct
from pathlib import Path

from game_text import encode

ROOT = Path(__file__).resolve().parents[1]


def load_source():
    source = json.loads((ROOT / 'sources/saveload.json').read_text(encoding='utf-8'))
    if len(source['labels']) != 5 or len(source['messages']) != 29:
        raise ValueError('Unexpected save/load string count')
    if source['label_max_chars'] != 6 or any(len(label)>6 for label in source['labels']):
        raise ValueError('Save/load header exceeds its native frame')
    return source


def sequence(data, count, terminator):
    """Strings are adjacent u16 codes, without per-string padding or pointers."""
    result, start = [], 0
    for pos in range(0, len(data), 2):
        if struct.unpack_from('<H', data, pos)[0] == terminator:
            result.append(data[start:pos + 2])
            start = pos + 2
            if len(result) == count:
                return result, start
    raise ValueError('Truncated save/load string sequence')


def compile_saveload(data, alphabet):
    source = load_source()
    # Type-0 container uses 12-byte records; keep every offset, length and name.
    if struct.unpack_from('<I', data)[0] != 15:
        raise ValueError('Unexpected save/load container')
    if struct.unpack_from('<II', data, 4) != (0x100, 0x80) or struct.unpack_from('<II', data, 16) != (0x180, 0x580):
        raise ValueError('Unexpected save/load text slots')
    original_font = (ROOT / 'reference/fonts/font-inject-menus.txt').read_text(encoding='utf-8').replace('\n', '')
    messages, end = sequence(data[0x180:0x700], 29, 0x8000)
    for raw, entry in zip(messages, source['messages']):
        text = ''.join('\n' if v == 0x8001 else original_font[v] for v, in struct.iter_unpack('<H', raw[:-2]))
        if text != entry['en']:
            raise ValueError('Unexpected save/load baseline text: ' + repr(text))
    result = bytearray(data)
    def codes(text, alternate=False):
        raw = encode(text, alphabet, alternate=alternate)
        return raw[:len(raw) - 2] if raw.endswith(b'\xcd\xcd') else raw
    payload = b''.join(codes(e['ru']) for e in source['messages'])
    if len(payload) > end:
        raise ValueError('Russian save/load messages exceed reserved slot')
    # Preserve the unused trailing original data, including its extra terminator.
    result[0x180:0x180 + end] = payload + bytes(end - len(payload))
    labels, _ = sequence(data[0x11e:0x180], 5, 0x8001)
    decoded = [''.join(original_font[v] for v, in struct.iter_unpack('<H', raw[:-2])) for raw in labels]
    if decoded != ['Continue', 'Save', 'New File', 'Reminisce', 'Error{END}']:
        raise ValueError('Unexpected save/load baseline labels')
    payload = b''.join(codes(text, alternate=True) for text in source['labels'])
    if len(payload) > 0x180 - 0x11e:
        raise ValueError('Russian save/load labels exceed reserved slot')
    result[0x11e:0x180] = payload + bytes(0x180 - 0x11e - len(payload))
    # Digits/punctuation and their terminator are shared with date/file displays.
    return bytes(result), {'translated_messages': 29, 'translated_labels': 5,
                           'header_labels_fit': True, 'max_header_glyphs': 6,
                           'message_bytes': len(b''.join(codes(e['ru']) for e in source['messages'])),
                           'message_capacity': end}
