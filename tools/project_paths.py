"""Project-relative report paths and Windows fonts without machine-specific roots."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def report_path(path):
    """Keep external input locations out of persisted reports."""
    path = Path(path).resolve()
    return path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else path.name


def font_path(name):
    """System fonts are external prerequisites, resolved through the OS environment."""
    if Path(name).name != name or '/' in name or '\\' in name:
        raise ValueError('Expected a font filename')
    directory = os.environ.get('WINDIR') or os.environ.get('SystemRoot')
    if not directory:
        raise RuntimeError('Windows system fonts are required')
    path = Path(directory) / 'Fonts' / name
    if not path.is_file():
        raise FileNotFoundError('Required system font is missing: ' + name)
    return str(path)
