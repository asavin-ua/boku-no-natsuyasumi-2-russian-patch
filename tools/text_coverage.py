"""Account for translated text, duplicate source aliases and nonlinguistic tables."""
import json
from pathlib import Path
import re

from game_text import resource_location

ROOT = Path(__file__).resolve().parents[1]


def audit_coverage(catalog):
    source = json.loads((ROOT / 'sources/text-coverage.json').read_text(encoding='utf-8'))
    if source['format'] != 1:
        raise ValueError('Unknown coverage source format')
    by_id = {e['id']: e for e in catalog}
    positions = {resolved for e in catalog if e['ru'] for o in e['occurrences']
                 if (resolved := resource_location(o)) is not None}
    groups = [set(source['alias_ids']), set(source['external_handlers']),
              set(source['language_neutral_ids'])]
    covered = set().union(*groups)
    if len(covered) != sum(map(len, groups)) or covered - by_id.keys():
        raise ValueError('Duplicate or unknown coverage ID')
    if any(by_id[key]['ru'] for key in covered):
        raise ValueError('Translated entry still listed as a coverage exception')
    for key in groups[0]:
        if not all(resource_location(o) in positions for o in by_id[key]['occurrences']):
            raise ValueError('Untranslated alias has no translated live location: ' + key)
    for key, handler in source['external_handlers'].items():
        if handler not in {'saveload', 'diary_prompt'}:
            raise ValueError('Unknown external text handler: ' + key)
    for key in groups[2]:
        value = re.sub(r'\{STOP\}', '', by_id[key]['en'])
        if not re.fullmatch(r'[0-9 A-I\n/\-%]*', value):
            raise ValueError('Language-neutral exception contains words: ' + key)
    remaining = [e['id'] for e in catalog if not e['ru'] and e['id'] not in covered]
    if remaining:
        raise ValueError('Player text remains untranslated: ' + repr(remaining))
    return dict(translated_unique=sum(bool(e['ru']) for e in catalog),
                live_translated_positions=len(positions), alias_entries=len(groups[0]),
                separately_compiled_entries=len(groups[1]), language_neutral_entries=len(groups[2]),
                untranslated_player_entries=0)
