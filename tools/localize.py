from pathlib import Path
import json
import re

ROOT = Path(__file__).resolve().parents[1]


def apply_translations(catalog):
    sources = ROOT / 'sources'
    common = json.loads((sources / 'common.json').read_text(encoding='utf-8'))
    text_rules = json.loads((sources / 'text_rules.json').read_text(encoding='utf-8'))
    rules = text_rules['japanese_overrides']
    speakers = text_rules.get('speakers', {})
    menu_font_ja = set(text_rules.get('menu_font_ja', []))
    explicit = {}
    translation_files = [sources / 'ru.tsv', *sorted((sources / 'dialogue').glob('*.tsv'))]
    for path in translation_files:
        for line in path.read_text(encoding='utf-8').splitlines():
            if not line or line.startswith('#'):
                continue
            key, text = line.split('\t', 1)
            if key in explicit:
                raise ValueError('Duplicate translation ID ' + key)
            explicit[key] = text.replace('\\n', '\n')
    known = {e['id'] for e in catalog}
    if explicit.keys() - known:
        raise ValueError('Unknown translation IDs: ' + repr(explicit.keys() - known))
    for entry in catalog:
        en = entry['en']
        rule = rules.get(entry['ja'])
        entry.pop('font', None)
        entry.pop('expected_original', None)
        if entry['ja'] in menu_font_ja:
            entry['font'] = 'menu'
        if rule:
            if rule['font'] not in {'base', 'menu', 'simon'}:
                raise ValueError('Unsupported font override for ' + entry['id'])
            entry['font'] = rule['font']
            entry['expected_original'] = rule['expected_original']
        match = re.fullmatch(r'(\s*)(.*?)(\s*(?:\{STOP\})?\s*)', en, flags=re.S)
        ru = None
        if entry['id'] in explicit:
            ru = explicit[entry['id']]
        elif rule:
            ru = rule['ru']
        elif match and match[2].strip() in common:
            ru = match[1] + common[match[2].strip()] + match[3]
        if ru is None:
            entry['ru'] = ''
            entry['status'] = 'todo'
            continue
        # Keep timing codes, terminators and explicit page breaks in order.
        tokens = lambda text: re.findall(r'\{(?:WAIT=[^}]+|STOP|BREAK)\}', text)
        controls_source = en or entry['ja']
        # BREAK is a line break in compact descriptions; its count may change
        # with layout. Timed pauses and terminators must keep their sequence.
        fixed = lambda text: [t for t in tokens(text) if t != '{BREAK}']
        if fixed(controls_source) != fixed(ru):
            raise ValueError('Control code mismatch for ' + entry['id'])
        if '{STOP}' in ru and not ru.endswith('{STOP}'):
            raise ValueError('Text after STOP for ' + entry['id'])
        if ('{BREAK}' in controls_source) != ('{BREAK}' in ru):
            raise ValueError('BREAK mode mismatch for ' + entry['id'])
        # English speaker labels can disagree with the Japanese dialogue.
        speaker, quote, _ = entry['ja'].partition('「')
        if speaker and quote:
            allowed = speakers.get(speaker)
            if not allowed:
                raise ValueError(f"Unknown Japanese speaker {speaker!r} for {entry['id']}")
            if not any(ru.startswith(name + ':\n') for name in allowed):
                raise ValueError(f"Speaker mismatch for {entry['id']}: expected {allowed}")
        entry['ru'] = ru
        entry['status'] = 'draft'
    coverage_path = sources / 'text-coverage.json'
    if coverage_path.exists():
        coverage = json.loads(coverage_path.read_text(encoding='utf-8'))
        kinds = {key: 'alias' for key in coverage['alias_ids']}
        kinds.update({key: 'separately-compiled' for key in coverage['external_handlers']})
        kinds.update({key: 'language-neutral' for key in coverage['language_neutral_ids']})
        for entry in catalog:
            if not entry['ru'] and entry['id'] in kinds:
                entry['status'] = kinds[entry['id']]
    return catalog


def main():
    path = ROOT / 'sources/compiled/catalog.json'
    catalog = apply_translations(json.loads(path.read_text(encoding='utf-8')))
    path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    done = [e for e in catalog if e['ru']]
    print(json.dumps(dict(translated_unique=len(done), translated_occurrences=sum(len(e['occurrences']) for e in done))))


if __name__ == '__main__':
    main()
