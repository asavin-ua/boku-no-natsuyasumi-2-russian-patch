"""Maintainer-only import of existing Hilltop inputs into the project's resources.

Normal installation never needs an English ISO or the upstream checkout.
"""
from pathlib import Path
import hashlib
import json
import shutil

from disc import Disc, img_entries
from prepare import read_upstream_catalog, UPSTREAM
from baseline import verify_file

ROOT = Path(__file__).resolve().parents[1]


def record(path):
    with path.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    return dict(path=path.relative_to(ROOT).as_posix(), bytes=path.stat().st_size, sha256=digest)


def main(patch, english):
    project = json.loads((ROOT / 'project.json').read_text(encoding='utf-8'))
    folder = ROOT / 'resources/baseline'
    folder.mkdir(parents=True, exist_ok=True)
    if (ROOT / 'resources/manifest.json').exists():
        raise FileExistsError('Resource manifest already exists')
    patch, english = Path(patch), Path(english)
    verify_file(english, project['baseline'])
    parts = []
    digest = hashlib.sha256()
    with patch.open('rb') as source:
        index = 0
        while block := source.read(64 * 1024 * 1024):
            path = folder / f'part-{index:03d}.bin'
            with path.open('xb') as output:
                output.write(block)
            digest.update(block)
            parts.append(record(path))
            index += 1
    catalog, stats = read_upstream_catalog()
    canonical = [{k: e[k] for k in ('id', 'ja', 'en', 'occurrences')} for e in catalog]
    reference = ROOT / 'reference/text-catalog.json'
    reference.write_text(json.dumps(dict(upstream=project['upstream'], stats=stats, entries=canonical), ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    inputs = [record(reference)]
    fonts = ROOT / 'reference/fonts'
    fonts.mkdir(exist_ok=True)
    for name in ('font-inject.txt', 'font-inject-menus.txt', 'font-inject-simon.txt'):
        target = fonts / name
        shutil.copyfile(UPSTREAM / name, target)
        inputs.append(record(target))
    disc = Disc(english)
    entry = next(e for e in img_entries(disc.read('boku2.idx')) if e['path'] == 'system/bk_font.tms')
    templates = ROOT / 'resources/templates'
    templates.mkdir(exist_ok=True)
    font = templates / 'bk_font.tms'
    font.write_bytes(disc.read_at(disc.entries['boku2.img']['lba'] * 2048 + entry['offset'], entry['size']))
    widths = templates / 'font-widths.bin'
    widths.write_bytes(disc.read('boku2.crc')[0x16374:0x16374 + 1058])
    inputs.extend([record(font), record(widths)])
    disc.file.close()
    manifest = dict(format=1, source=project['original'], baseline=project['baseline'],
                    delta=dict(bytes=patch.stat().st_size, sha256=digest.hexdigest(), parts=parts),
                    inputs=inputs)
    (ROOT / 'resources/manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(dict(parts=len(parts), bytes=patch.stat().st_size, inputs=len(inputs))))


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--patch', required=True, type=Path)
    parser.add_argument('--english-input', required=True, type=Path)
    args = parser.parse_args()
    main(args.patch, args.english_input)
