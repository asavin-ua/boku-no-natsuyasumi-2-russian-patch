"""Read-only text preflight against a previous test ISO, without rebuilding movies."""
import argparse
import collections
import json
from pathlib import Path
import re
import struct

from cyrillic import generate
from disc import Disc, img_entries, SECTOR
from game_text import (encode, split_map, split_tables, split_messages,
                       pack_tables, resource_location, ON_MEM_EVENT, event_tables,
                       pack_event, font_style)
from localize import apply_translations
from prepare import read_catalog

ROOT = Path(__file__).resolve().parents[1]


def main(iso):
    catalog, _ = read_catalog()
    apply_translations(catalog)
    _, crc, alphabets, _ = generate(
        (ROOT / 'resources/templates/bk_font.tms').read_bytes(),
        bytes(0x16374) + (ROOT / 'resources/templates/font-widths.bin').read_bytes())
    edits = collections.defaultdict(dict)
    lines = []
    skipped = []
    for entry in catalog:
        if not entry['ru']:
            continue
        for occurrence in entry['occurrences']:
            resolved = resource_location(occurrence)
            if resolved is None:
                skipped.append(dict(id=entry['id'], file=occurrence['file']))
                continue
            target, pos = resolved
            style = font_style(entry, target)
            alternate = not target.startswith('map/') and Path(target).name in {
                'turi_info.msg', 'phot_info.msg', 'okan_info.msg', 'item_info.msg',
                'insect_menu.msg', 'fishing.msg', 'fish_info.msg'}
            data = encode(entry['ru'], alphabets[style], alternate)
            if pos in edits[target] and edits[target][pos] != data:
                raise ValueError('Conflicting translation: ' + target + str(pos))
            edits[target][pos] = data
            if target.startswith('map/') or target == ON_MEM_EVENT:
                for line in re.split(r'\n|\{(?:WAIT=[^}]+|BREAK|STOP)\}', entry['ru']):
                    width = sum(10 if style == 'menu' else crc[0x16374 + alphabets[style][c]] + 2 for c in line)
                    lines.append(dict(id=entry['id'], target=target, style=style,
                                      width=width, text=line))
    disc = Disc(iso)
    try:
        idx = {e['path']: e for e in img_entries(disc.read('boku2.idx'))}
        img_start = disc.entries['boku2.img']['lba'] * SECTOR
        table_sizes = []
        for target, changes in edits.items():
            if target.startswith('map/'):
                tables = split_tables(split_map(disc.read(target))[1][1])
            else:
                entry = idx[target[4:]]
                raw = disc.read_at(img_start + entry['offset'], entry['size'])
                if target == ON_MEM_EVENT:
                    components, tables = event_tables(raw)
                else:
                    tables = [(0, 0, split_messages(raw))]
            for (table, line), data in changes.items():
                tables[table][2][line] = data
            if target.startswith('map/'):
                raw = pack_tables(tables)  # Enforces the native 16-bit table limit.
                table_sizes.extend(struct.unpack_from('<H', raw, 8 + i * 12)[0]
                                   for i in range(len(tables)))
            elif target == ON_MEM_EVENT:
                pack_event(components, tables, {table for table, _ in changes})
        report = dict(translated_unique=sum(bool(e['ru']) for e in catalog),
                      inserted_occurrences=sum(map(len, edits.values())),
                      text_files=len(edits), max_table_bytes=max(table_sizes),
                      max_map_line_width=max(x['width'] for x in lines),
                      skipped_occurrences=skipped,
                      widest_lines=sorted({(x['id'], x['text']): x for x in lines}.values(),
                                          key=lambda x: x['width'], reverse=True)[:30])
        (ROOT / 'reports/dialogue').mkdir(parents=True, exist_ok=True)
        (ROOT / 'reports/dialogue/preflight.json').write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(json.dumps({k: v for k, v in report.items() if k not in {'widest_lines', 'skipped_occurrences'}}))
    finally:
        disc.file.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--iso', type=Path, required=True)
    main(parser.parse_args().iso)
