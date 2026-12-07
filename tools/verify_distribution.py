"""Read-only publication audit: inventory, private paths, Git exclusions and sizes."""
from pathlib import Path
import json
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
ROOT_FILES = {'.gitattributes', '.gitignore', 'AGENTS.md', 'README.md',
              'install.cmd', 'project.json', 'requirements.txt'}
PUBLIC_DIRS = {'docs', 'sources', 'resources', 'reference', 'tools'}
LOCAL_PREFIXES = ('.venv/', 'work/', 'reports/', 'sources/compiled/',
                  'reference/upstream/', 'tools/xdelta/', '.git/')
LOCAL_SUFFIXES = {'.iso', '.zip', '.7z', '.rar', '.pyc', '.pyo', '.log',
                  '.sav', '.ps2', '.p2s', '.tmp', '.partial', '.bak'}
TEXT_SUFFIXES = {'.py', '.json', '.md', '.txt', '.tsv', '.cmd'}


def local_only(path):
    name = path.as_posix()
    return (name.startswith(LOCAL_PREFIXES) or '__pycache__' in path.parts
            or path.suffix.lower() in LOCAL_SUFFIXES or path.name.startswith('.env'))


def publication_files(root=ROOT):
    """Use Git's actual prospective index when available; otherwise explicit roots."""
    if (root / '.git').exists():
        result = subprocess.run(['git', '-C', str(root), 'ls-files', '-z',
                                 '--cached', '--others', '--exclude-standard'],
                                check=True, capture_output=True)
        return sorted({Path(p) for p in result.stdout.decode('utf-8').split('\0') if p})
    result = [Path(name) for name in ROOT_FILES if (root / name).is_file()]
    for name in PUBLIC_DIRS:
        for path in (root / name).rglob('*'):
            relative = path.relative_to(root)
            if path.is_file() and not local_only(relative):
                result.append(relative)
    return sorted(result)


def verify(root=ROOT):
    files = publication_files(root)
    errors = []
    # Do not match URL schemes or escaped newlines following a speaker's name.
    absolute = re.compile(r'(?<![\w\\])[A-Za-z]:[\\/]')
    profile = re.compile(r'(?i)(?:[A-Za-z]:[\\/]|^/)(?:Users|home)[\\/]')
    secret = re.compile(r'(?:-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|'
                        r'gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})')
    for path in files:
        if local_only(path):
            errors.append('Local data included in Git: ' + path.as_posix())
            continue
        full = root / path
        if not full.is_file() or full.is_symlink():
            errors.append('Missing file or symlink: ' + path.as_posix())
            continue
        if full.stat().st_size >= 100 * 1024 * 1024:
            errors.append('File exceeds GitHub regular-file limit: ' + path.as_posix())
        if path.suffix.lower() in TEXT_SUFFIXES:
            text = full.read_text(encoding='utf-8')
            if absolute.search(text) or profile.search(text):
                errors.append('Absolute local path: ' + path.as_posix())
            if secret.search(text):
                errors.append('Credential-like content: ' + path.as_posix())
    ignore = set((root / '.gitignore').read_text(encoding='utf-8').splitlines())
    for prefix in LOCAL_PREFIXES[:-1]:
        if '/' + prefix not in ignore:
            errors.append('Missing ignore rule: ' + prefix)
    for path in ROOT_FILES:
        if Path(path) not in files:
            errors.append('Missing root file: ' + path)
    # Internal document links must work in a clean checkout, without local reports.
    for path in files:
        if path.suffix.lower() != '.md':continue
        for target in re.findall(r'\]\(([^\s)]+)', (root/path).read_text(encoding='utf-8')):
            if '://' in target or target.startswith('#'):continue
            resolved = (root/path.parent/target.split('#')[0]).resolve()
            if not resolved.is_relative_to(root.resolve()) or resolved.relative_to(root.resolve()) not in files:
                errors.append('Unpublished document target: ' + path.as_posix())
    if errors:
        raise ValueError('\n'.join(sorted(set(errors))))
    return dict(ok=True,files=len(files),bytes=sum((root/p).stat().st_size for p in files),
                largest_file_bytes=max((root/p).stat().st_size for p in files),
                git_index_checked=(root/'.git').exists(),personal_paths_found=0)


if __name__ == '__main__':
    print(json.dumps(verify()))
