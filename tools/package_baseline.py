"""Maintainer import from a verified Hilltop v1.2 byte stream, without a disc copy."""
import argparse
from compression import zstd
import hashlib
import json
from pathlib import Path
import re
import struct
import sys
import tempfile

from baseline import (ROOT, HEADER, COPY, MAGIC, CREDITS, predict, xor_bytes,
                      verify_file, unpack_records, apply_record, read_exact)
from disc import Disc, SECTOR, img_entries
from intro_video import decoded_frame_hashes
from pss import elementary_video


def components(data):
    count = struct.unpack_from('<I', data)[0]
    if count > 1000 or 4 + 8 * count > len(data):
        raise ValueError('Invalid map header')
    return {i: struct.unpack_from('<II', data, 4 + i * 8) for i in range(count)}


def img_layout(index):
    return {e['path']: (e['offset'], e['size']) for e in img_entries(index)}


def encode_record(name, original, target, old=None, new=None):
    """Align each component with its original before compressing the changed bytes."""
    if new is None:
        old, new = {0: (0, len(original))}, {0: (0, len(target))}
    copies = []
    for key, (dst, size) in new.items():
        src, available = old.get(key, (0, 0))
        if min(size, available):
            copies.append((dst, src, min(size, available)))
    prediction = predict(original, len(target), copies)
    packed = zstd.compress(xor_bytes(prediction, target), 6)
    label = name.encode('ascii')
    header = HEADER.pack(len(label), len(target), len(copies), len(packed),
                         hashlib.sha256(original).digest(), hashlib.sha256(target).digest())
    return header + label + b''.join(COPY.pack(*c) for c in copies) + packed


def save(path, data):
    with path.open('xb') as output:
        output.write(data)
    return dict(path=path.relative_to(ROOT).as_posix(), bytes=len(data),
                sha256=hashlib.sha256(data).hexdigest())


def frames(path, data):
    path.write_bytes(data)
    return [line.rsplit(b',', 1)[-1].strip() for line in decoded_frame_hashes(path)]


def pack_credits(name, pss, folder):
    cut, end = CREDITS[name]
    video = elementary_video(pss)
    # Start on a sequence header before the cut. Allow open-GOP leading pictures
    # to be dropped, then determine the actual offset by decoded frame counts.
    pictures = [m.start() for m in re.finditer(b'\x00\x00\x01\x00', video)]
    start = video.rfind(b'\x00\x00\x01\xb3', 0, pictures[cut - 30])
    if start < 0:
        raise ValueError('No MPEG sequence before title or credits')
    tail = video[start:]
    with tempfile.TemporaryDirectory(dir=ROOT / 'reports') as tmp:
        path = Path(tmp) / 'check.m2v'
        full = frames(path, video)
        clipped = frames(path, tail)
    first = end - len(clipped)
    if len(full) != end or not 0 <= first <= cut or full[cut:] != clipped[cut-first:]:
        raise ValueError('Credit frames differ: ' + name)
    packed = zstd.compress(tail, 9)
    if zstd.decompress(packed) != tail:
        raise ValueError('Credit compression mismatch')
    parts = []
    stride = 64 * 1024 * 1024
    for offset in range(0, len(packed), stride):
        filename = f'{Path(name).stem}-{len(parts):02d}.zst'
        parts.append(save(folder / filename, packed[offset:offset+stride]))
    return dict(first_frame=first, end_frame=end, verified_from=cut, bytes=len(tail),
                sha256=hashlib.sha256(tail).hexdigest(), parts=parts)


def package(japanese, stream, folder):
    project = json.loads((ROOT / 'project.json').read_text(encoding='utf-8'))
    previous = json.loads((ROOT / 'resources/manifest.json').read_text(encoding='utf-8'))
    verify_file(japanese, project['original'])
    for record in previous['inputs']:
        verify_file(ROOT / record['path'], record)
    folder.mkdir(exist_ok=True)
    (ROOT / 'reports').mkdir(exist_ok=True)
    jp = Disc(japanese)
    digest = hashlib.sha256()
    position = 0

    def read(length):
        nonlocal position
        data = read_exact(stream, length)
        digest.update(data)
        position += length
        return data

    def skip_to(offset):
        if offset < position:
            raise ValueError('Overlapping source extents')
        while position < offset:
            read(min(4 * 1024 * 1024, offset - position))

    try:
        header = read(2 * 1024 * 1024)
        index = Disc.from_header(header)
        delta = bytearray(MAGIC)
        credits = {}
        files = 0
        for name, entry in sorted(index.entries.items(), key=lambda item: item[1]['lba']):
            if name.startswith(('voice/', 'bgm/', 'movie/')) and name not in CREDITS:
                continue
            skip_to(entry['lba'] * SECTOR)
            target = read(entry['size'])
            if name in CREDITS:
                credits[name] = pack_credits(name, target, folder)
                print('Verified credits', name, credits[name]['first_frame'], flush=True)
                continue
            original = jp.read(name)
            if name == 'boku2.idx':
                img = img_layout(original), img_layout(target)
            if original == target:
                continue
            if name == 'boku2.img':
                layout = img
            elif name.startswith('map/'):
                layout = components(original), components(target)
            else:
                layout = ()
            record = encode_record(name, original, target, *layout)
            if apply_record(original, unpack_records(MAGIC + record)[name]) != target:
                raise ValueError('Delta verification failed for ' + name)
            delta.extend(record)
            files += 1
        skip_to(project['baseline']['bytes'])
        if stream.read(1) or digest.hexdigest() != project['baseline']['sha256'] or set(credits) != set(CREDITS):
            raise ValueError('Unexpected Hilltop source')
    finally:
        jp.file.close()
    metadata = save(folder / 'files.bin', delta)
    metadata['files'] = files
    return dict(format=2, source=project['original'], baseline=project['baseline'],
                delta=metadata, credits=credits, inputs=previous['inputs'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True, help='Clean Japanese ISO')
    args = parser.parse_args()
    manifest = package(args.input, sys.stdin.buffer, ROOT / 'resources/baseline')
    with (ROOT / 'reports/manifest-new.json').open('x', encoding='utf-8', newline='\n') as f:
        json.dump(manifest, f, indent=2)
        f.write('\n')
    print('Verified', manifest['delta']['files'], 'file deltas')
