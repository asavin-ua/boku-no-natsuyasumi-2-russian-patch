"""Build directly from a clean Japanese ISO and the project's baseline resources.

No original image is modified. Audio/video and untranslated resources remain bytes
from the base. ISO files that grow are relocated through ISO9660 directory records.
"""
from pathlib import Path
from project_paths import report_path
from contextlib import ExitStack
import collections
import hashlib
import json
import re
import struct

from disc import Disc, img_entries, SECTOR
from cyrillic import generate
from check_slots import audit
from ui_graphics import compile_ui, save_previews
from baseline import restore, Resources, credit_video
from prepare import read_catalog
from localize import apply_translations
from intro_video import compile_intro
from pss import audio_digest
from saveload import compile_saveload
from card_title import patch_titles, verify_titles
from remaining_ui import compile_remaining_ui
from diary_graphics import compile_diary
from diary_cover import compile_diary_cover
from new_indicator import compile_new_indicators
from ui_fixes import compile_ui_fixes
from insect_book import compile_insect_book
from keyboard import compile_keyboard, patch_name_input
from sumo import compile_sumo
from remaining_video import compile_remaining_video
from text_coverage import audit_coverage
from native_ui import compile_native_ui
from fortunes import compile_fortunes
from fishing import compile_fishing, compile_fishing_layout, RESOURCE as FISHING_RESOURCE, MESSAGES as FISHING_MESSAGES
from game_text import (encode_entry, split_messages, pack_messages,
                       split_tables, pack_tables, split_map, pack_map,
                       resource_location, ON_MEM_EVENT, event_tables, pack_event,
                       validate_table_alignment)

ROOT = Path(__file__).resolve().parents[1]
PROJECT = json.loads((ROOT / 'project.json').read_text(encoding='utf-8'))
OUTPUT = ROOT / PROJECT['paths']['output_iso']


def patch_iso(base, output, replacements):
    if base.path.resolve() != output.resolve() or not output.name.endswith('.building.iso'):
        raise ValueError('Only the newly created output candidate may be patched in place')
    moved = []
    with output.open('r+b') as f:
        for name, data in sorted(replacements.items()):
            old = base.entries[name]
            if len(data) <= (old['size'] + SECTOR - 1) // SECTOR * SECTOR:
                lba = old['lba']
            else:
                f.seek(0, 2)
                pad = (-f.tell()) % SECTOR
                f.write(bytes(pad))
                lba = f.tell() // SECTOR
                moved.append(name)
            f.seek(lba * SECTOR)
            f.write(data)
            f.write(bytes((-len(data)) % SECTOR))
            # ISO9660 stores both byte orders for each numeric field.
            f.seek(old['record'] + 2)
            f.write(struct.pack('<I', lba) + struct.pack('>I', lba))
            f.seek(old['record'] + 10)
            f.write(struct.pack('<I', len(data)) + struct.pack('>I', len(data)))
        f.seek(0, 2)
        sectors = f.tell() // SECTOR
        # Update all primary/supplementary volume descriptors, if present.
        for sector in range(16, 32):
            f.seek(sector * SECTOR)
            descriptor = f.read(7)
            if descriptor == b'\xffCD001\x01':
                break
            if descriptor in (b'\x01CD001\x01', b'\x02CD001\x01'):
                f.seek(sector * SECTOR + 80)
                f.write(struct.pack('<I', sectors) + struct.pack('>I', sectors))
    return moved


def digest_file(disc, name):
    e = disc.entries[name]
    h = hashlib.sha256()
    offset = e['lba'] * SECTOR
    for i in range(0, e['size'], 4 * 1024 * 1024):
        h.update(disc.read_at(offset + i, min(4 * 1024 * 1024, e['size'] - i)))
    return h.hexdigest()


def compile_candidate(original_path, OUTPUT, candidate, handles, manifest):
    base = Disc(candidate)
    handles.callback(base.file.close)
    catalog, _ = read_catalog()
    apply_translations(catalog)
    coverage_report = audit_coverage(catalog)
    resources = Resources(base, manifest)
    index = bytearray(resources.read('boku2.idx'))
    entries = img_entries(index)
    by_path = {e['path']: e for e in entries}
    baseline_img = resources.read('boku2.img')

    def read_img(path):
        e = by_path[path]
        return baseline_img[e['offset']:e['offset'] + e['size']]

    slot_audit = audit(resources.read, read_img, catalog)
    if slot_audit['hits']:
        raise ValueError('Cyrillic cells are referenced by existing English text')
    japanese = Disc(original_path)
    handles.callback(japanese.file.close)
    japanese_entries = {e['path']: e for e in img_entries(japanese.read('boku2.idx'))}
    japanese_img_lba = japanese.entries['boku2.img']['lba'] * SECTOR
    read_native_img = lambda path: japanese.read_at(
        japanese_img_lba + japanese_entries[path]['offset'], japanese_entries[path]['size'])
    font, crc, alphabets, preview = generate(read_img('system/bk_font.tms'), resources.read('boku2.crc'))
    reports = ROOT / 'reports'
    reports.mkdir(exist_ok=True)
    (reports / 'font-slot-audit.json').write_text(json.dumps(slot_audit, indent=2) + '\n', encoding='utf-8')
    preview.save(reports / 'font-ru.png')
    from PIL import Image
    background = Image.new('RGBA', preview.size, (30, 30, 30, 255))
    background.alpha_composite(preview)
    background.convert('RGB').save(reports / 'font-preview.png')
    modifications = collections.defaultdict(dict)
    skipped = []
    expected = []
    for entry in catalog:
        if not entry['ru']:
            continue
        for occurrence in entry['occurrences']:
            name = occurrence['file']
            resolved = resource_location(occurrence)
            if resolved is None:
                skipped.append(dict(id=entry['id'], file=name))
                continue
            target, pos = resolved
            previous = modifications[target].get(pos)
            if previous and encode_entry(previous, target, alphabets) != encode_entry(entry, target, alphabets):
                raise ValueError('Conflicting translations for ' + target + str(pos))
            modifications[target][pos] = entry
    img_changes = {'system/bk_font.tms': font}
    ui_changes, ui_previews, ui_labels = compile_ui(read_img)
    img_changes.update(ui_changes)
    read_localized = lambda path: img_changes[path] if path in img_changes else read_img(path)
    remaining_changes, remaining_ui_report = compile_remaining_ui(read_localized, catalog)
    img_changes.update(remaining_changes)
    ui_changes.update(remaining_changes)
    ui_labels += remaining_ui_report['labels']
    indicator_changes, indicator_report = compile_new_indicators(read_localized)
    img_changes.update(indicator_changes)
    ui_changes.update(indicator_changes)
    ui_labels += indicator_report['labels']
    fix_changes, fix_report = compile_ui_fixes(read_localized, read_native_img)
    img_changes.update(fix_changes)
    ui_changes.update(fix_changes)
    ui_labels += fix_report['collection_hints']
    diary_changes, diary_report = compile_diary(read_localized, previews=True)
    img_changes.update(diary_changes)
    cover_changes, cover_report = compile_diary_cover(read_localized, previews=True)
    img_changes.update(cover_changes)
    insect_changes, insect_previews, insect_report = compile_insect_book(read_localized)
    img_changes.update(insect_changes)
    keyboard_changes, keyboard_report = compile_keyboard(read_localized, catalog, executable=resources.read('scps_150.26'))
    img_changes.update(keyboard_changes)
    crc, sumo_report = compile_sumo(crc, alphabets['menu'])
    save_data, save_report = compile_saveload(img_changes.get('system/saveload.bin', read_img('system/saveload.bin')), alphabets['menu'])
    img_changes['system/saveload.bin'] = patch_titles(save_data)
    save_previews(ui_previews)
    executable, native_ui_report = compile_native_ui(resources.read('scps_150.26'), alphabets['menu'])
    executable = patch_name_input(compile_fishing_layout(executable))
    iso_changes = {'boku2.crc': crc, 'scps_150.26': executable}
    inserted = 0
    for target, edits in sorted(modifications.items()):
        is_map = target.startswith('map/')
        name = target[4:] if not is_map else target
        original = resources.read(target) if is_map else read_img(name)
        if is_map:
            header_size, components = split_map(original)
            tables = split_tables(components[1])
        elif target == ON_MEM_EVENT:
            components, tables = event_tables(original)
        else:
            tables = [(0, 0, split_messages(original, True))]
        for (table, line), entry in sorted(edits.items()):
            if table >= len(tables) or line >= len(tables[table][2]):
                raise ValueError('Out-of-range PO location: ' + target + str((table, line)))
            if 'expected_source_sha256' in entry:
                source_hash = hashlib.sha256(tables[table][2][line]).hexdigest()
                if source_hash not in entry['expected_source_sha256']:
                    raise ValueError('Unexpected original additional text: ' + target + str((table,line)))
            if 'expected_original' in entry and tables[table][2][line] != bytes.fromhex(entry['expected_original']):
                raise ValueError('Unexpected original choice text: ' + target + str((table, line)))
            data = encode_entry(entry, target, alphabets)
            tables[table][2][line] = data
            expected.append((target, table, line, data))
            inserted += 1
        if is_map:
            components[1] = pack_tables(tables)
            iso_changes[target] = pack_map(header_size, components)
        elif target == ON_MEM_EVENT:
            img_changes[name] = pack_event(components, tables, {table for table, _ in edits})
        else:
            img_changes[name] = pack_messages(tables[0][2], True)
    fishing_data, fishing_report = compile_fishing(
        read_localized(FISHING_RESOURCE), read_img(FISHING_MESSAGES), img_changes[FISHING_MESSAGES])
    img_changes[FISHING_RESOURCE] = fishing_data
    fortune_changes, fortune_report = compile_fortunes(
        lambda name: iso_changes[name] if name in iso_changes else resources.read(name), previews=True)
    iso_changes.update(fortune_changes)
    # Preserve every resource's order, aligned to PS2 DVD sectors, with updated IDX offsets.
    image = bytearray()
    untouched_hashes = {}
    for e in entries:
        data = img_changes.get(e['path'])
        if data is None:
            data = read_img(e['path'])
            untouched_hashes[e['path']] = (len(data), hashlib.sha256(data).hexdigest())
        struct.pack_into('<II', index, 16 + e['index'] * 16 + 8, len(image) // SECTOR, len(data))
        image += data
        image += bytes((-len(image)) % SECTOR)
    # Directory offsets refer to the first child; update these too, preserving flags/names.
    next_offset = len(image) // SECTOR
    file_offsets = {e['index']: struct.unpack_from('<I', index, 16 + e['index'] * 16 + 8)[0] for e in entries}
    for i in range((0x8140 - 16) // 16 - 1, -1, -1):
        if i in file_offsets:
            next_offset = file_offsets[i]
        else:
            struct.pack_into('<I', index, 16 + i * 16 + 8, next_offset)
    iso_changes['boku2.idx'] = bytes(index)
    iso_changes['boku2.img'] = image
    del baseline_img
    # Some maps have graphics or script changes without a catalog translation.
    for name in resources.records:
        if name not in iso_changes:
            iso_changes[name] = resources.read(name)
    baseline_media = {name: digest_file(base, name) for name in base.entries
                      if name.split('/')[0] in ('bgm', 'voice', 'movie')}
    original_intro = japanese.read('movie/m14.pss')
    intro, intro_report = compile_intro(original_intro, credit_video('movie/m14.pss', manifest),
                                        manifest['credits']['movie/m14.pss']['first_frame'])
    iso_changes['movie/m14.pss'] = intro
    movie_changes, movie_reports = compile_remaining_video(japanese.read, manifest)
    iso_changes.update(movie_changes)
    base.file.close()
    moved = patch_iso(base, candidate, iso_changes)
    # Read back from the built disc; validate actual locations, pointers and text bytes.
    output = Disc(candidate)
    handles.callback(output.file.close)
    built_elf = output.read('scps_150.26')
    if built_elf != executable:
        raise ValueError('Native menu executable read-back mismatch')
    if output.read('boku2.crc') != crc:
        raise ValueError('Font widths and battle subtitles read-back mismatch')
    for name, data in iso_changes.items():
        if name.startswith('map/') and output.read(name) != data:
            raise ValueError('Patched map read-back mismatch: ' + name)
    new_entries = {e['path']: e for e in img_entries(output.read('boku2.idx'))}
    new_img_lba = output.entries['boku2.img']['lba'] * SECTOR
    for name, expected_bytes in img_changes.items():
        entry = new_entries[name]
        actual_bytes = output.read_at(new_img_lba + entry['offset'], entry['size'])
        if actual_bytes != expected_bytes:
            raise ValueError('Graphic resource read-back mismatch: ' + name)
    card = new_entries['system/memcard.bin']
    if output.read_at(new_img_lba + card['offset'], card['size']) != read_native_img('system/memcard.bin'):
        raise ValueError('Memory card icon or PS2D resource changed')
    saved = new_entries['system/saveload.bin']
    save_report['icon_sys'] = verify_titles(
        japanese.read('scps_150.26'), built_elf,
        output.read_at(new_img_lba + saved['offset'], saved['size']))
    verified = {}
    for target, table, line, data in expected:
        if target not in verified:
            if target.startswith('map/'):
                raw = output.read(target)
                verified[target] = split_tables(split_map(raw)[1][1])
            else:
                e = new_entries[target[4:]]
                raw = output.read_at(new_img_lba + e['offset'], e['size'])
                verified[target] = event_tables(raw)[1] if target == ON_MEM_EVENT else [(0, 0, split_messages(raw))]
        if verified[target][table][2][line] != data:
            raise ValueError('Read-back mismatch: ' + target)
    # Verify every untouched IMG member after packing, not only the edited strings.
    untouched_img = 0
    for e in entries:
        if e['path'] in img_changes:
            continue
        new = new_entries[e['path']]
        actual = output.read_at(new_img_lba + new['offset'], new['size'])
        expected_size, expected_hash = untouched_hashes[e['path']]
        if new['size'] != expected_size or hashlib.sha256(actual).hexdigest() != expected_hash:
            raise ValueError('Untouched resource changed: ' + e['path'])
        untouched_img += 1
    # Localized movies have independent expected hashes; untouched media stay exact.
    media = {}
    for name in base.entries:
        if name.split('/')[0] in ('bgm', 'voice', 'movie'):
            digest = hashlib.sha256(iso_changes[name]).hexdigest() if name in iso_changes else baseline_media[name]
            if digest != digest_file(output, name):
                raise ValueError('Media changed: ' + name)
            media[name] = digest
    if audio_digest(output.read('movie/m14.pss')) != audio_digest(original_intro):
        raise ValueError('Opening audio read-back differs from Japanese original')
    for name in movie_changes:
        if audio_digest(output.read(name)) != audio_digest(japanese.read(name)):
            raise ValueError('Movie audio differs from Japanese original: ' + name)
    original_audio = []
    for name in base.entries:
        if name.split('/')[0] in ('bgm', 'voice'):
            if digest_file(japanese, name) != media[name]:
                raise ValueError('Audio differs from Japanese original: ' + name)
            original_audio.append(name)
    alignment_maps = alignment_tables = 0
    for name in output.entries:
        if name.startswith('map/'):
            components = split_map(output.read(name))[1]
            if len(components) > 1 and components[1] is not None:
                alignment_tables += validate_table_alignment(components[1])
                alignment_maps += 1
    report = dict(version=PROJECT['version'], input=report_path(original_path), output=report_path(OUTPUT),
                  direct_from_japanese=True, english_iso_created=False,
                  baseline_files=len(resources.records),
                  translated_unique=sum(bool(e['ru']) for e in catalog),
                  inserted_occurrences=inserted, changed_text_files=len(modifications),
                  relocated_iso_files=moved, skipped_occurrences=skipped, verified_media=media,
                  verified_untouched_img_files=untouched_img, original_japanese_audio=original_audio,
                  translated_ui_labels=ui_labels, changed_ui_resources=sorted(ui_changes),
                  saveload=save_report,
                  diary=diary_report, insect_book=insect_report,
                  diary_model=cover_report, new_indicators=indicator_report, ui_fixes=fix_report,
                  remaining_ui=remaining_ui_report, keyboard=keyboard_report,
                  battle_subtitles=sumo_report,
                  catalog_coverage=coverage_report,
                  native_ui=native_ui_report,
                  fishing=fishing_report,
                  fortunes=fortune_report,
                  localized_movies=[intro_report, *movie_reports],
                  map_table_alignment=dict(maps=alignment_maps, tables=alignment_tables,
                                           alignment_bytes=4, misaligned_tables=0),
                  emulator_tested=False, complete_translation=False)
    output.file.close()
    candidate.rename(OUTPUT)
    (reports / 'intro-video.json').write_text(json.dumps(intro_report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    (reports / 'build.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: report[k] for k in ['output', 'direct_from_japanese', 'english_iso_created',
                                            'translated_unique', 'inserted_occurrences', 'translated_ui_labels']}, ensure_ascii=True))
    return report


def main(input_path, output_path=OUTPUT):
    original, output = Path(input_path).resolve(), Path(output_path).resolve()
    candidate = output.with_suffix('.building.iso')
    if original in (output, candidate) or output.exists() or candidate.exists():
        raise FileExistsError('Output or partial ISO already exists; choose a new --output path')
    manifest = restore(original, candidate)
    try:
        with ExitStack() as handles:
            return compile_candidate(original, output, candidate, handles, manifest)
    except BaseException:
        candidate.unlink(missing_ok=True)
        raise


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Build a Russian beta without overwriting existing ISO files')
    parser.add_argument('--input', type=Path, required=True, help='Clean Japanese ISO')
    parser.add_argument('--output', type=Path, default=OUTPUT)
    args = parser.parse_args()
    main(args.input, args.output)
