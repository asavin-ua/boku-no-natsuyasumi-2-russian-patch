"""Restore baseline changes into the output candidate without an English ISO cache."""
from pathlib import Path
import hashlib
import json
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DECODER = ROOT / 'tools/xdelta/xdelta3-3.2.2-windows-x86_64/xdelta3.exe'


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
    if path.stat().st_size != expected['bytes']:
        raise ValueError('Unexpected file size: ' + str(path))
    if digest(path) != expected['sha256']:
        raise ValueError('SHA-256 mismatch: ' + str(path))


def load_manifest():
    manifest = json.loads((ROOT / 'resources/manifest.json').read_text(encoding='utf-8'))
    if manifest['format'] != 1:
        raise ValueError('Unsupported baseline resource format')
    records = manifest['delta']['parts'] + manifest['inputs']
    names = [r['path'] for r in records]
    if len(names) != len(set(names)):
        raise ValueError('Duplicate resource path')
    if not manifest['delta']['parts'] or sum(r['bytes'] for r in manifest['delta']['parts']) != manifest['delta']['bytes']:
        raise ValueError('Invalid baseline part lengths')
    for record in records:
        resource_path(record['path'])
    return manifest


def audit_resources():
    manifest = load_manifest()
    for record in manifest['delta']['parts'] + manifest['inputs']:
        verify_file(resource_path(record['path']), record)
    return manifest


def restore(original, candidate):
    """Only the final output candidate is written; all prerequisites remain read-only."""
    original, candidate = Path(original).resolve(), Path(candidate).resolve()
    if original == candidate or candidate.exists():
        raise FileExistsError('Output candidate already exists or equals original')
    manifest = load_manifest()
    verify_file(original, manifest['source'])
    for record in manifest['inputs']:
        verify_file(resource_path(record['path']), record)
    for record in manifest['delta']['parts']:
        if resource_path(record['path']).stat().st_size != record['bytes']:
            raise ValueError('Baseline resource is incomplete: ' + record['path'])
    if not DECODER.is_file():
        raise FileNotFoundError('Install xdelta3 as described in docs/DEVELOPMENT.md')
    candidate.parent.mkdir(parents=True, exist_ok=True)
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    output = candidate.open('xb')
    try:
        with output, tempfile.TemporaryFile() as errors:
            process = subprocess.Popen([str(DECODER), '-d', '-c', '-s', str(original)],
                                       stdin=subprocess.PIPE, stdout=output, stderr=errors,
                                       creationflags=flags)
            try:
                whole = hashlib.sha256()
                with process.stdin as destination:
                    for record in manifest['delta']['parts']:
                        part = hashlib.sha256()
                        with resource_path(record['path']).open('rb') as stream:
                            while block := stream.read(1024 * 1024):
                                part.update(block)
                                whole.update(block)
                                destination.write(block)
                        if part.hexdigest() != record['sha256']:
                            raise ValueError('Corrupt baseline part: ' + record['path'])
                code = process.wait()
            except BaseException as error:
                if process.poll() is None:
                    process.kill()
                process.wait()
                errors.seek(0)
                details = errors.read().decode(errors='replace')[-2000:]
                if details:
                    raise RuntimeError('xdelta3 failed: ' + details) from error
                raise
            if code:
                errors.seek(0)
                raise RuntimeError('xdelta3 failed: ' + errors.read().decode(errors='replace')[-2000:])
            if whole.hexdigest() != manifest['delta']['sha256']:
                raise ValueError('Combined baseline checksum mismatch')
        verify_file(candidate, manifest['baseline'])
    except BaseException:
        candidate.unlink(missing_ok=True)
        raise
    return manifest
