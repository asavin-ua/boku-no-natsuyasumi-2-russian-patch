"""Small, bounded ISO9660 and Boku2 IMG readers. No mount or external ISO editor."""
from pathlib import Path
import io
import struct

SECTOR = 2048


class Disc:
    def __init__(self, path):
        self.path = Path(path)
        self.file = self.path.open('rb')
        self._index()

    @classmethod
    def from_header(cls, data):
        """Index a streamed disc using just its directory sectors."""
        view = cls.__new__(cls)
        view.file = io.BytesIO(data)
        view._index()
        return view

    def _index(self):
        pvd = self.read_at(16 * SECTOR, SECTOR)
        if pvd[:7] != b'\x01CD001\x01':
            raise ValueError('Not an ISO9660 disc')
        self.entries = {}
        self._walk(struct.unpack_from('<I', pvd, 158)[0], struct.unpack_from('<I', pvd, 166)[0])

    def read_at(self, offset, size):
        self.file.seek(offset)
        data = self.file.read(size)
        if len(data) != size:
            raise ValueError('Unexpected end of disc')
        return data

    def _walk(self, lba, size, prefix=''):
        data = self.read_at(lba * SECTOR, size)
        pos = 0
        while pos < size:
            length = data[pos]
            if not length:
                pos = (pos // SECTOR + 1) * SECTOR
                continue
            record = data[pos:pos + length]
            name = record[33:33 + record[32]]
            record_offset = lba * SECTOR + pos
            pos += length
            if name in (b'\x00', b'\x01'):
                continue
            name = prefix + name.decode('ascii').split(';')[0].lower()
            extent, length = struct.unpack_from('<I', record, 2)[0], struct.unpack_from('<I', record, 10)[0]
            if record[25] & 2:
                self._walk(extent, length, name + '/')
            else:
                self.entries[name] = dict(lba=extent, size=length, record=record_offset)

    def read(self, name):
        e = self.entries[name.lower()]
        return self.read_at(e['lba'] * SECTOR, e['size'])


def img_entries(index):
    # DFI directory table: 16 byte records, followed by zero terminated names.
    first_name = 0x8140
    if index[:4] != b'DFI\0':
        raise ValueError('Unexpected Boku2 index')
    names = index[first_name:].split(b'\0')
    stack = []
    escape = False
    result = []
    for i in range((first_name - 16) // 16):
        is_dir, info, name_offset, sector, size = struct.unpack_from('<HHIII', index, 16 + 16 * i)
        name = names[i].decode('ascii')
        if is_dir:
            stack.append(name)
            if info == 0:
                escape = True
            continue
        path = '/'.join([n for n in stack if n != '/'] + [name]).lower()
        result.append(dict(path=path, offset=sector * SECTOR, size=size, index=i))
        if info == 0 and stack:
            stack.pop()
            if escape and stack:
                stack.pop()
                escape = False
    return result


if __name__ == '__main__':
    import sys
    disc = Disc(sys.argv[1])
    index = disc.read('boku2.idx')
    entries = img_entries(index)
    root = Path(sys.argv[2])
    root.mkdir(parents=True, exist_ok=True)
    import json
    (root / 'iso-index.json').write_text(json.dumps(disc.entries, indent=2))
    (root / 'img-index.json').write_text(json.dumps(entries, indent=2))
    for e in entries:
        if any(s in e['path'] for s in ('font', '.msg')):
            p = root / 'img' / e['path']
            p.parent.mkdir(parents=True, exist_ok=True)
            data = disc.read_at(disc.entries['boku2.img']['lba'] * SECTOR + e['offset'], e['size'])
            p.write_bytes(data)
    print('Disc files:', len(disc.entries), 'IMG files:', len(entries))
