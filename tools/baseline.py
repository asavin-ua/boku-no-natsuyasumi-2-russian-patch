"""Verified file deltas and English credit sequences for the Japanese disc."""
from compression import zstd
from pathlib import Path
import hashlib
import io
import json
import shutil
import struct

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
CREDITS = {'movie/m14.pss': (4200, 7314), 'movie/m15.pss': (2960, 9139),
           'movie/m22.pss': (2960, 9139)}
MAGIC = b'B2RU\x02'
HEADER = struct.Struct('<HIII32s32s')
COPY = struct.Struct('<III')


def resource_path(name):
    path = (ROOT / name).resolve()
    if Path(name).is_absolute() or not path.is_relative_to(ROOT):
        raise ValueError('Resource path escapes project: ' + name)
    return path


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def verify_file(path, expected):
    path = Path(path)
    # The catalog and font tables are read in universal-newline mode. Match
    # the Git blob even when updating an existing Windows checkout in place.
    if expected.get('path', '').startswith('reference/') and path.suffix in ('.json', '.txt'):
        data = path.read_bytes().replace(b'\r\n', b'\n')
        if len(data) != expected['bytes'] or hashlib.sha256(data).hexdigest() != expected['sha256']:
            raise ValueError('Text resource mismatch: ' + str(path))
        return
    if path.stat().st_size != expected['bytes']:
        raise ValueError('Unexpected file size: ' + str(path))
    if digest(path) != expected['sha256']:
        raise ValueError('SHA-256 mismatch: ' + str(path))


def load_manifest():
    manifest = json.loads((ROOT / 'resources/manifest.json').read_text(encoding='utf-8'))
    if manifest['format'] != 2 or set(manifest['credits']) != set(CREDITS):
        raise ValueError('Unexpected compact resource format or movie set')
    for name, (start, end) in CREDITS.items():
        info = manifest['credits'][name]
        if not info['parts'] or not 0 <= info['first_frame'] <= start or info['end_frame'] != end:
            raise ValueError('Invalid credit frame range for ' + name)
    return manifest


def audit_resources():
    manifest = load_manifest()
    records = [manifest['delta'], *manifest['inputs']]
    for info in manifest['credits'].values():
        records.extend(info['parts'])
    paths = set()
    for record in records:
        path = resource_path(record['path'])
        if path in paths:
            raise ValueError('Duplicate resource path')
        paths.add(path)
        verify_file(path, record)
    return manifest


def credit_video(name, manifest):
    info = manifest['credits'][name]
    packed = b''.join(resource_path(r['path']).read_bytes() for r in info['parts'])
    video = zstd.decompress(packed)
    if len(video) != info['bytes'] or hashlib.sha256(video).hexdigest() != info['sha256']:
        raise ValueError('Invalid credit video: ' + name)
    return video


def predict(original, size, copies):
    """Place original components at their new offsets before XOR decoding."""
    result = bytearray(size)
    for dst, src, count in copies:
        if src + count > len(original) or dst + count > size:
            raise ValueError('Invalid component copy range')
        result[dst:dst+count] = original[src:src+count]
    return result


def xor_bytes(left, right):
    if len(left) != len(right):
        raise ValueError('Invalid delta length')
    return np.bitwise_xor(np.frombuffer(left, dtype=np.uint8),
                          np.frombuffer(right, dtype=np.uint8)).tobytes()


def read_exact(stream, count):
    data = stream.read(count)
    if len(data) != count:
        raise ValueError('Truncated baseline record')
    return data


def unpack_records(data):
    stream = io.BytesIO(data)
    if read_exact(stream, len(MAGIC)) != MAGIC:
        raise ValueError('Invalid baseline header')
    records = {}
    while stream.tell() < len(data):
        length, size, count, packed, before, after = HEADER.unpack(read_exact(stream, HEADER.size))
        name = read_exact(stream, length).decode('ascii')
        if name in records or not (name.startswith('map/') or name in {
                'boku2.img', 'boku2.idx', 'scps_150.26', 'boku2.crc'}):
            raise ValueError('Unexpected or duplicate baseline target: ' + name)
        copies = list(COPY.iter_unpack(read_exact(stream, count * COPY.size)))
        records[name] = (size, copies, read_exact(stream, packed), before, after)
    return records


def apply_record(original, record):
    size, copies, packed, before, after = record
    if hashlib.sha256(original).digest() != before:
        raise ValueError('Original resource SHA-256 mismatch')
    if size > len(original) + 16 * 1024 * 1024 or zstd.get_frame_info(packed).decompressed_size != size:
        raise ValueError('Invalid baseline resource size')
    data = xor_bytes(predict(original, size, copies), zstd.decompress(packed))
    if hashlib.sha256(data).digest() != after:
        raise ValueError('Restored resource SHA-256 mismatch')
    return data


class Resources:
    """Read a patched member on demand. Addresses always refer to the Japanese ISO."""
    def __init__(self, disc, manifest):
        self.disc = disc
        delta = manifest['delta']
        self.records = unpack_records(resource_path(delta['path']).read_bytes())
        if len(self.records) != delta['files'] or self.records.keys() - disc.entries.keys():
            raise ValueError('Unexpected baseline resource list')

    def read(self, name):
        data = self.disc.read(name)
        if name in self.records:
            return apply_record(data, self.records[name])
        return data


def restore(original, candidate):
    """Create the candidate from the verified Japanese disc, preserving its layout."""
    original, candidate = Path(original).resolve(), Path(candidate).resolve()
    if original == candidate or candidate.exists():
        raise FileExistsError('Output candidate already exists or equals original')
    manifest = audit_resources()
    verify_file(original, manifest['source'])
    candidate.parent.mkdir(parents=True, exist_ok=True)
    output = candidate.open('xb')
    try:
        with output, original.open('rb') as source:
            shutil.copyfileobj(source, output, 4 * 1024 * 1024)
        verify_file(candidate, manifest['source'])
    except BaseException:
        candidate.unlink(missing_ok=True)
        raise
    return manifest
