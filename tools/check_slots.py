"""Audit blank font cells against live English message locations before reusing them."""
import collections
import json
import struct
from pathlib import Path

from disc import Disc, img_entries
from game_text import (split_tables, split_map, split_messages, resource_location,
                       ON_MEM_EVENT, event_tables)

ROOT = Path(__file__).resolve().parents[1]


def audit(disc, catalog):
    index = {e['path']: e for e in img_entries(disc.read('boku2.idx'))}
    slots = set(range(216, 230)) | set(range(326, 345)) | set(range(1035, 1058))
    hits = collections.Counter()
    cache, seen, examples = {}, set(), []
    for entry in catalog:
        if not entry['en']:
            continue
        for o in entry['occurrences']:
            resolved = resource_location(o)
            if resolved is None:
                continue
            target, (t, line) = resolved
            if target.startswith('map/'):
                if target not in cache:
                    cache[target] = split_tables(split_map(disc.read(target))[1][1])
            else:
                if target not in cache:
                    e = index[target[4:]]
                    raw = disc.read_at(disc.entries['boku2.img']['lba'] * 2048 + e['offset'], e['size'])
                    cache[target] = event_tables(raw)[1] if target == ON_MEM_EVENT else [(0, 0, split_messages(raw))]
            key = target, t, line
            if key in seen:
                continue
            seen.add(key)
            raw = cache[target][t][2][line]
            if not raw:
                continue
            values = list(struct.unpack('<' + 'H' * (len(raw) // 2), raw[:len(raw) // 2 * 2]))
            glyphs = []
            i = 0
            alternate = target.rsplit('/', 1)[-1] in {'turi_info.msg', 'phot_info.msg', 'okan_info.msg', 'item_info.msg', 'insect_menu.msg', 'fishing.msg', 'fish_info.msg'}
            while i < len(values):
                value = values[i]
                if value == 0x8000:
                    break
                if value == 0x8002 and not alternate:
                    i += 2  # Timing parameter is not a glyph.
                    continue
                if value < 0x8000:
                    glyphs.append(value)
                i += 1
            referenced = set(glyphs) & slots
            if referenced:
                hits.update(referenced)
                examples.append(dict(id=entry['id'], file=target, table=t, line=line,
                                     slots=sorted(referenced), en=entry['en'][:100]))
    result = dict(hits=dict(hits), unused=sorted(slots - set(hits)), examples=examples)
    return result


