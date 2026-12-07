"""Validate a dialogue TSV and wrap ordinary text while preserving control tokens."""
import argparse
import json
from pathlib import Path
import re
import textwrap

ROOT = Path(__file__).resolve().parents[1]
TOKEN = re.compile(r'(\{(?:WAIT=[^}]+|BREAK|STOP)\})')


def wrap(text, width=40):
    result = ''
    for part in TOKEN.split(text):
        if not part:
            continue
        if TOKEN.fullmatch(part):
            result = result.rstrip('\n') + part
            if part != '{STOP}':
                result += '\n'
        else:
            if result.endswith('}\n'):
                part = part.lstrip('\n')
            lines = []
            for line in part.split('\n'):
                lines.extend(textwrap.wrap(line, width, break_long_words=False,
                                           break_on_hyphens=False) or [''])
            result += '\n'.join(lines)
    return result


def main(path):
    path = path.resolve()
    if not path.is_relative_to(ROOT / 'sources/dialogue') or path.suffix != '.tsv':
        raise ValueError('Only sources/dialogue/*.tsv may be formatted')
    catalog = json.loads((ROOT / 'reference/text-catalog.json').read_text(encoding='utf-8'))['entries']
    catalog = {e['id']: e for e in catalog}
    rows, seen = [], set()
    for line in path.read_text(encoding='utf-8').splitlines():
        if not line or line.startswith('#'):
            rows.append(line)
            continue
        key, raw = line.split('\t', 1)
        if key in seen or key not in catalog:
            raise ValueError('Duplicate or unknown ID: ' + key)
        seen.add(key)
        text = raw.replace('\\n', '\n')
        original = catalog[key]['en'] or catalog[key]['ja']
        controls = lambda value: TOKEN.findall(value)
        # Dialogue translation must keep pauses and terminators exactly.
        if controls(text) != controls(original):
            raise ValueError('Control mismatch: ' + key)
        formatted = wrap(text)
        if controls(formatted) != controls(text):
            raise ValueError('Formatter changed controls: ' + key)
        rows.append(key + '\t' + formatted.replace('\n', '\\n'))
    path.write_text('\n'.join(rows) + '\n', encoding='utf-8')
    print(json.dumps(dict(file=str(path.relative_to(ROOT)), entries=len(seen))))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('path', type=Path)
    main(parser.parse_args().path)
