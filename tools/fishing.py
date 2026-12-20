"""Synchronize the live fishing text copy without repacking its other assets."""
import struct
from game_text import split_map, split_messages

RESOURCE = 'fish/img/fish_on_mem.bin'
MESSAGES = 'fish/fishing.msg'
TEXT_OFFSET = 0x438d0
SIZE_FIELD = 0x90
ELF_BASE = 0xff000
# Five menu glyphs take 50 px. Keep the original colon/digit positions and
# move only the labels left, leaving 56 and 51 px before their colons.
LABEL_X = ((0x1b151c, 0x340700ec, 0x340700d8),
           (0x1b15c4, 0x34070185, 0x34070171))


def controls(message):
    return [word for word, in struct.iter_unpack('<H', message)
            if 0x8000 <= word <= 0x8002]


def compile_fishing(container, original_messages, localized_messages):
    header, parts = split_map(container)
    if header != 0xa0 or len(parts) != 18:
        raise ValueError('Unknown fishing container layout')
    offset, size = struct.unpack_from('<II', container, SIZE_FIELD - 4)
    if offset != TEXT_OFFSET or offset + size != len(container):
        raise ValueError('Fishing text must be the final component')
    if any(struct.unpack_from('<II', container, 4 + i * 8)[0] + len(part) > offset
           for i, part in enumerate(parts[:-1]) if part is not None):
        raise ValueError('Fishing text overlaps another component')
    if (parts[-1][:len(original_messages)] != original_messages or
            any(parts[-1][len(original_messages):])):
        raise ValueError('Unknown embedded fishing messages')
    before = split_messages(original_messages)
    after = split_messages(localized_messages)
    if len(before) != 3 or len(after) != 3 or any(m is None for m in before + after):
        raise ValueError('Fishing requires three message tables')
    if any(controls(a) != controls(b) for a, b in zip(before, after)):
        raise ValueError('Fishing message controls changed')
    payload = localized_messages + bytes((-len(localized_messages)) % 16)
    result = bytearray(container[:offset])
    result += payload
    # Keep the old allocation when the Russian text is shorter; erase stale EN.
    result += bytes(max(0, len(container) - len(result)))
    struct.pack_into('<I', result, SIZE_FIELD, len(payload))
    parsed = split_map(result)[1]
    if parsed[:-1] != parts[:-1] or parsed[-1][:len(localized_messages)] != localized_messages:
        raise ValueError('Fishing synchronization failed')
    return bytes(result), dict(resource=RESOURCE, message_source=MESSAGES,
                              synchronized_tables=3, text_offset=offset,
                              old_bytes=size, new_bytes=len(payload),
                              other_components_preserved=True,
                              controls_preserved=True)


def compile_fishing_layout(executable):
    if executable[:4] != b'\x7fELF':
        raise ValueError('Fishing layout requires known executable')
    result = bytearray(executable)
    for address, old, new in LABEL_X:
        offset = address - ELF_BASE
        if struct.unpack_from('<I', executable, offset)[0] not in (old, new):
            raise ValueError('Unknown fishing label coordinate')
        struct.pack_into('<I', result, offset, new)
    return bytes(result)
