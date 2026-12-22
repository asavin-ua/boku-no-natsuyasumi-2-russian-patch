"""Project status, resource audit and Russian ISO installation from a Japanese original."""
from pathlib import Path
import argparse
import hashlib
import json

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['status', 'audit', 'build'])
    parser.add_argument('--input', type=Path, help='Clean Japanese ISO; optional for audit, required for build')
    parser.add_argument('--output', type=Path, help='New Russian ISO (default: project root); existing files are never overwritten')
    args = parser.parse_args()
    project = json.loads((ROOT / 'project.json').read_text(encoding='utf-8'))
    if args.command == 'build':
        if not args.input:
            parser.error('build requires --input with a clean Japanese ISO')
        from build import main as build
        output = args.output or ROOT / (args.input.stem + '.ru.iso')
        build(args.input, output)
        return
    if args.command == 'status':
        print(json.dumps({k: project[k] for k in ['name', 'version', 'status', 'progress', 'verification']}, ensure_ascii=True, indent=2))
        return
    from prepare import read_catalog
    from localize import apply_translations
    from game_text import encode_entry, resource_location
    from cyrillic import generate
    catalog, stats = read_catalog()
    apply_translations(catalog)
    translated = [e for e in catalog if e['ru']]
    speaker_checks = sum(1 for e in translated if '「' in e['ja'] and not e['ja'].startswith('「'))
    if speaker_checks != project['dialogue']['japanese_speaker_checks']:
        raise ValueError(f'Update Japanese speaker count in project.json: {speaker_checks}')
    _, _, alphabets, _ = generate(
        (ROOT / 'resources/templates/bk_font.tms').read_bytes(),
        bytes(0x16374) + (ROOT / 'resources/templates/font-widths.bin').read_bytes())
    positions = {}
    for entry in translated:
        for occurrence in entry['occurrences']:
            resolved = resource_location(occurrence)
            if resolved is None:
                continue
            data = encode_entry(entry, resolved[0], alphabets)
            if positions.setdefault(resolved, data) != data:
                raise ValueError(f'Conflicting translations for {resolved}')
    actual = dict(unique_pairs=len(catalog), total_occurrences=stats['occurrences'],
                  translated_unique=len(translated), inserted_occurrences=len(positions))
    if actual != project['progress']:
        raise ValueError('Update project.json and README: translation progress changed: ' + repr(actual))
    from text_coverage import audit_coverage
    coverage = audit_coverage(catalog)
    if coverage != project['catalog_coverage']:
        raise ValueError('Update project.json coverage: ' + repr(coverage))
    for value in project['paths'].values():
        path = (ROOT / value).resolve()
        if not path.is_relative_to(ROOT):
            raise ValueError('Project path escapes root: ' + value)
    from baseline import audit_resources
    from intro_video import load_subtitles
    from saveload import load_source
    save_source = load_source()
    from native_ui import load_source as load_native_ui
    native_source = load_native_ui()
    from fortunes import load_source as load_fortunes
    fortune_source = load_fortunes()
    if (project['fortunes']['unique_cards'] != len(fortune_source['cards'])
            or project['fortunes']['card_copies'] != len(fortune_source['cards'])*len(fortune_source['maps'])):
        raise ValueError('Update project.json and README: fortune card progress changed')
    if project['native_ui']['translated_labels'] != sum(len(m['choices']) for m in native_source['menus']):
        raise ValueError('Update project.json and README: native menu progress changed')
    if (project['saveload']['translated_messages'] != len(save_source['messages'])
            or project['saveload']['translated_labels'] != len(save_source['labels'])
            or project['saveload']['max_header_chars'] != save_source['label_max_chars']):
        raise ValueError('Update project.json and README: save/load progress changed')
    subtitles = load_subtitles()
    if project['video']['translated_cues'] != len(subtitles['cues']) or project['video']['english_credits_from_frame'] != subtitles['credits_start_frame']:
        raise ValueError('Update project.json and README: movie subtitle progress changed')
    if project['video']['translated_date_cards'] != 1 or project['video']['date_card_text'] != subtitles['date_card']['text']:
        raise ValueError('Update project.json and README: opening date card changed')
    manifest = audit_resources()
    if manifest['source'] != project['original'] or manifest['baseline'] != project['baseline']:
        raise ValueError('Baseline profiles differ from project.json')
    credits = manifest['credits']
    package_bytes = manifest['delta']['bytes'] + sum(
        part['bytes'] for clip in credits.values() for part in clip['parts'])
    if project['compact_resources'] != dict(format=manifest['format'], files=manifest['delta']['files'],
                                             package_bytes=package_bytes, english_credit_clips=len(credits),
                                             xdelta_required=False):
        raise ValueError('Update compact resource metadata in project.json')
    from keyboard import load_source as load_keyboard, source_translations
    from card_title import name_pairs
    if len(name_pairs()) != project['saveload']['icon_sys_name_cells']:
        raise ValueError('Memory card name cell count differs from project.json')
    keyboard = load_keyboard()
    settings = project['keyboard']
    if (settings['latin'] or not settings['russian'] or settings['tabs'] != 0
            or settings['input_message'] != keyboard['input_message']
            or settings['maximum_name_length'] != keyboard['maximum_name_length']):
        raise ValueError('Keyboard settings differ from project.json')
    expected = source_translations(keyboard)
    if {e['id']: e['ru'] for e in translated if e['id'] in expected} != expected:
        raise ValueError('Keyboard messages differ from the input layout')
    if args.input:
        if args.input.stat().st_size != project['original']['bytes']:
            raise ValueError('Japanese ISO size mismatch')
        with args.input.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != project['original']['sha256']:
                raise ValueError('Japanese ISO SHA-256 mismatch')
    print(json.dumps(dict(ok=True, progress=actual, japanese_speaker_checks=speaker_checks,
                          baseline_files=manifest['delta']['files'], package_bytes=package_bytes,
                          original_verified=bool(args.input))))


if __name__ == '__main__':
    main()
