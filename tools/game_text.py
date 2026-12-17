"""Validated parsers for the game's pointer tables. Preserve untranslated bytes."""
import re
import struct
from pathlib import Path

ON_MEM_EVENT = 'img/data/map/evt/on_mem_event.bin'
ALTERNATE_MESSAGES = {'turi_info.msg', 'phot_info.msg', 'okan_info.msg', 'item_info.msg',
                      'insect_menu.msg', 'fishing.msg', 'fish_info.msg'}


def alternate_mode(target):
    return not target.startswith('map/') and Path(target).name in ALTERNATE_MESSAGES


def encode_entry(entry, target, alphabets):
    """Use the same font and terminator for audit, preflight and installation."""
    style = font_style(entry, target)
    try:
        return encode(entry['ru'], alphabets[style], alternate_mode(target))
    except (KeyError, ValueError, struct.error) as exc:
        raise ValueError(f"Cannot encode {entry['id']} in {target} ({style}): {exc}") from exc


def font_style(entry, target):
    """Match each resource's renderer; horizontal fish descriptions use 10px menus."""
    is_map = target.startswith('map/')
    style = 'base' if is_map or target == ON_MEM_EVENT or Path(target).name == 'eat.msg' else 'menu'
    if is_map and (entry['en'].startswith('Simon:') or entry['ru'].startswith('Саймон:')):
        style = 'simon'
    if is_map and Path(target).name.startswith('m_z'):
        style = 'menu'
    return entry.get('font', style)


def u32(data, offset):
    return struct.unpack_from('<I', data, offset)[0]


def split_messages(data, sized=True):
    n = u32(data, 0)
    stride = 8 if sized else 4
    if n > 20000 or 4 + n * stride > len(data):
        raise ValueError('Invalid message count')
    offsets = [u32(data, 4 + i * stride) for i in range(n)]
    result = []
    for i, offset in enumerate(offsets):
        if offset == 0:
            result.append(None)
            continue
        end = offset + u32(data, 8 + i * stride) if sized else next((o for o in offsets[i + 1:] if o), len(data))
        if not 4 + n * stride <= offset <= end <= len(data):
            raise ValueError(f'Invalid message bounds: {i}')
        result.append(data[offset:end])
    return result


def pack_messages(messages, sized=True):
    stride = 8 if sized else 4
    header = bytearray(struct.pack('<I', len(messages)))
    cursor = 4 + len(messages) * stride
    payload = bytearray()
    for message in messages:
        if message is None:
            header += bytes(stride)
            continue
        header += struct.pack('<I', cursor)
        if sized:
            header += struct.pack('<I', len(message))
        payload += message
        cursor += len(message)
    return bytes(header + payload)


def split_tables(data):
    n = u32(data, 0)
    if n > 2000 or 4 + n * 12 > len(data):
        raise ValueError('Invalid table count')
    result = []
    for i in range(n):
        magic, size, flags, offset = struct.unpack_from('<IHHI', data, 4 + 12 * i)
        if not 4 + n * 12 <= offset <= offset + size <= len(data):
            raise ValueError('Invalid table bounds')
        result.append((magic, flags, split_messages(data[offset:offset + size], False)))
    return result


def pack_tables(tables):
    header = bytearray(struct.pack('<I', len(tables)))
    payload = bytearray()
    cursor = 4 + 12 * len(tables)
    for magic, flags, messages in tables:
        data = pack_messages(messages, False)
        if len(data) > 65535:
            raise ValueError('Text table exceeds its 16-bit size field')
        # Table headers contain native 32-bit words. A translated final
        # message can change the table length by two bytes (TV scripts do
        # this), so do not concatenate the next header at an odd halfword.
        # Keep padding outside the declared table size: message/script
        # bytes and null pointers must survive the round trip exactly.
        padding = (-cursor) % 4
        payload += bytes(padding)
        cursor += padding
        header += struct.pack('<IHHI', magic, len(data), flags, cursor)
        payload += data
        cursor += len(data)
    payload += bytes((-cursor) % 4)
    return bytes(header + payload)


def validate_table_alignment(data):
    """Native table counts/pointers are 32-bit words, unlike message contents."""
    tables = split_tables(data)
    for i in range(len(tables)):
        offset = u32(data, 12 + i * 12)
        if offset % 4:
            raise ValueError(f'Unaligned native text table {i}: 0x{offset:x}')
    return len(tables)


def split_map(data):
    n = u32(data, 0)
    header_size = u32(data, 4)
    if n > 1000 or header_size < 4 + 8 * n:
        raise ValueError('Invalid map container')
    result = []
    for i in range(n):
        offset, size = struct.unpack_from('<II', data, 4 + i * 8)
        if offset == size == 0:
            result.append(None)
        elif not header_size <= offset <= offset + size <= len(data):
            raise ValueError('Invalid map component')
        else:
            result.append(data[offset:offset + size])
    return header_size, result


def pack_map(header_size, components):
    header = bytearray(struct.pack('<I', len(components)))
    payload = bytearray()
    cursor = header_size
    for data in components:
        if data is None:
            header += bytes(8)
            continue
        header += struct.pack('<II', cursor, len(data))
        padded = data + bytes((-len(data)) % 16)
        payload += padded
        cursor += len(padded)
    return bytes(header + bytes(header_size - len(header)) + payload)


def location(comment):
    match = re.search(r'Table:(\d+)-Line:(\d+)', comment)
    if not match:
        raise ValueError('Missing table/line location: ' + comment)
    return tuple(map(int, match.groups()))


def resource_location(occurrence):
    """Resolve catalog paths, including extracted on-memory event components."""
    name = occurrence['file']
    table, line = location(occurrence['comment'])
    for alias, path in [('fish_info-msg/en.po', 'system/submenu/fish/fish_info.msg'),
                        ('item_info-msg/en.po', 'system/submenu/item/item_info.msg')]:
        if name.endswith('/' + alias):
            return 'img/' + path, (table, line)
    event = re.search(r'/(?:IMG|diary)/en/data/map/evt/~on_mem_event/([2-5])\.bin\.po$', name)
    if event:
        if table != 0:
            raise ValueError('Unexpected event table: ' + name)
        return ON_MEM_EVENT, (int(event[1]), line)
    if '/MAP/en/' in name:
        return 'map/' + Path(name).name.removesuffix('.po').lower() + '.bin', (table, line)
    if '/IMG/en/' in name:
        path = name.split('/IMG/en/', 1)[1].removesuffix('.po').lower()
        return 'img/' + path, (table, line)
    return None


def event_tables(data):
    """Keep binary event components 0/1 opaque; only 2..5 contain text."""
    components = split_messages(data, True)
    if len(components) != 6 or any(component is None for component in components):
        raise ValueError('Unexpected on-memory event container')
    tables = [None, None] + [(0, 0, split_messages(component, False))
                             for component in components[2:]]
    return components, tables


def pack_event(components, tables, edited_components):
    result = list(components)
    for component in edited_components:
        if component not in range(2, 6):
            raise ValueError('Event binary component is not text')
        result[component] = pack_messages(tables[component][2], False)
    return pack_messages(result, True)


def encode(text, alphabet, alternate=False):
    """Strictly reject missing glyphs and unsupported controls instead of dropping them."""
    if '{STOP}' in text and text.partition('{STOP}')[2]:
        raise ValueError('Text after STOP')
    result = bytearray()
    i = 0
    while i < len(text):
        if alternate and text.startswith('\n{STOP}', i):
            result += struct.pack('<H', 0x8001)
            break
        elif text.startswith('{STOP}', i):
            result += struct.pack('<H', 0x8001 if alternate else 0x8000)
            break
        elif text.startswith('{BREAK}', i):
            result += struct.pack('<H', 0x8002)
            i += 7
            if text[i:i + 1] == '\n':
                i += 1
        elif text.startswith('{WAIT=', i):
            end = text.index('}', i)
            result += struct.pack('<HH', 0x8002, int(text[i + 6:end], 16))
            i = end + 1
            if text[i:i + 1] == '\n':
                i += 1
        elif text[i] == '\n':
            result += struct.pack('<H', 0x8001)
            i += 1
        else:
            result += struct.pack('<H', alphabet[text[i]])
            i += 1
    terminator = struct.pack('<H', 0x8001 if alternate else 0x8000)
    if not result.endswith(terminator):
        result += terminator
    return bytes(result + b'\xcd' * ((-len(result)) % 4))
