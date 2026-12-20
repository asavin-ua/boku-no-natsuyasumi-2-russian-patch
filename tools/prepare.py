"""Import upstream translation data without executing the upstream build scripts."""
from pathlib import Path
import collections
import hashlib
import json
import sys
import zipfile

import polib

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = ROOT / 'reference/upstream/HilltopWorks-BokuNoNatsuyasumi2'


def read_upstream_catalog():
    catalog = {}
    records = []
    with zipfile.ZipFile(UPSTREAM / 'boku-no-natsuyasumi-2.zip') as archive:
        for name in sorted(archive.namelist()):
            if not name.endswith('.po'):
                continue
            text = archive.read(name).decode('utf-8-sig').replace('#.Table', '#. Table')
            po = polib.pofile(text)
            for entry in po:
                if not entry.msgid or entry.obsolete:
                    continue
                # Keep Japanese in the key: identical English can have different meanings.
                key = hashlib.sha256((entry.msgid + '\0' + entry.msgstr).encode()).hexdigest()[:16]
                catalog.setdefault(key, dict(id=key, ja=entry.msgid, en=entry.msgstr, ru='', status='todo', occurrences=[]))
                occurrence = dict(file=name, comment=entry.comment)
                catalog[key]['occurrences'].append(occurrence)
                records.append(dict(id=key, **occurrence))
    english = {e['en'] for e in catalog.values() if e['en']}
    stats = dict(unique_pairs=len(catalog), occurrences=len(records), unique_english=len(english),
                 english_characters=sum(map(len, english)), po_files=len({r['file'] for r in records}))
    return list(catalog.values()), stats


def read_catalog():
    source = json.loads((ROOT / 'reference/text-catalog.json').read_text(encoding='utf-8'))
    entries = source['entries']
    additional_path = ROOT / 'sources/additional-text.json'
    if additional_path.exists():
        additional = json.loads(additional_path.read_text(encoding='utf-8'))
        if additional['format'] != 1:
            raise ValueError('Unknown additional text format')
        for entry in additional['entries']:
            if not entry.get('expected_source_sha256'):
                raise ValueError('Additional text needs original source hashes')
        entries.extend(additional['entries'])
    known_ids = set()
    from game_text import resource_location
    positions = {}
    for entry in entries:
        expected = hashlib.sha256((entry['ja'] + '\0' + entry['en']).encode()).hexdigest()[:16]
        if entry['id'] != expected:
            raise ValueError('Text catalog ID mismatch')
        if entry['id'] in known_ids:
            raise ValueError('Duplicate text catalog ID: ' + entry['id'])
        known_ids.add(entry['id'])
        if 'expected_source_sha256' in entry:
            hashes = entry['expected_source_sha256']
            if not hashes or any(len(h) != 64 or any(c not in '0123456789abcdef' for c in h) for h in hashes):
                raise ValueError('Invalid additional text source hashes')
            for occurrence in entry['occurrences']:
                location = resource_location(occurrence)
                if location is None or not location[0].startswith('map/'):
                    raise ValueError('Additional text must resolve to a map')
                if location in positions:
                    raise ValueError('Additional text position already registered: ' + repr(location))
                positions[location] = entry['id']
        else:
            for occurrence in entry['occurrences']:
                positions[resource_location(occurrence)] = entry['id']
        entry['ru'], entry['status'] = '', 'todo'
    english = {entry['en'] for entry in entries if entry['en']}
    stats = dict(unique_pairs=len(entries), occurrences=sum(len(e['occurrences']) for e in entries),
                 unique_english=len(english), english_characters=sum(map(len, english)),
                 po_files=len({o['file'] for e in entries for o in e['occurrences']}))
    return entries, stats


def main():
    catalog, stats = read_catalog()
    output = ROOT / 'sources/compiled'
    output.mkdir(parents=True, exist_ok=True)
    target = output / 'catalog.json'
    target.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    reports = ROOT / 'reports'
    reports.mkdir(exist_ok=True)
    (reports / 'catalog-stats.json').write_text(json.dumps(stats, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(stats))


if __name__ == '__main__':
    main()
