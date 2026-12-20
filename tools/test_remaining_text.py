"""CRC subtitle slot boundaries and catalog-alias regressions."""
import json
from pathlib import Path
import struct
import unittest
from unittest.mock import patch

from game_text import resource_location, encode
from sumo import compile_sumo, TABLE_OFFSET, COUNT
import sumo
from cyrillic import generate


class RemainingTextTests(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).resolve().parents[1]
        _, _, self.alphabets, _ = generate((root / 'resources/templates/bk_font.tms').read_bytes(),
            bytes(0x16374) + (root / 'resources/templates/font-widths.bin').read_bytes())
        self.source = json.loads((root / 'sources/sumo.json').read_text(encoding='utf-8'))

    def crc(self):
        result = bytearray(b'X' * TABLE_OFFSET)
        header, payload = bytearray(struct.pack('<I', COUNT)), bytearray()
        by_index = {int(key[0]) * 17 + int(key[1:]): lines for key, lines in self.source.items()}
        for index in range(COUNT):
            lines = by_index.get(index)
            size = sum(4 if not line else 52 for line in lines) if lines else 0
            header += struct.pack('<II', 4 + COUNT * 8 + len(payload), size)
            payload += bytes(size)
        return bytes(result + header + payload + b'OPAQUE-MIPS-CODE')

    def test_all_subtitles_fit_original_slots_without_moving_table_or_code(self):
        source = self.crc()
        result, report = compile_sumo(source, self.alphabets['menu'])
        self.assertEqual(len(result), len(source))
        self.assertEqual(result[:TABLE_OFFSET + 4 + COUNT * 8], source[:TABLE_OFFSET + 4 + COUNT * 8])
        self.assertTrue(result.endswith(b'OPAQUE-MIPS-CODE'))
        self.assertEqual(report['translated_cues'], 66)
        for key, lines in self.source.items():
            index = int(key[0]) * 17 + int(key[1:])
            offset, size = struct.unpack_from('<II', source, TABLE_OFFSET + 4 + index * 8)
            raw = encode('{BREAK}\n'.join(line.rjust(25) if line else ' ' for line in lines) + '{STOP}',
                         self.alphabets['menu'], alternate=True)
            self.assertEqual(result[TABLE_OFFSET + offset:TABLE_OFFSET + offset + len(raw)], raw)

    def test_overflow_is_rejected(self):
        source = bytearray(self.crc())
        struct.pack_into('<I', source, TABLE_OFFSET + 8, 4)
        with self.assertRaisesRegex(ValueError, 'exceeds its original slot'):
            compile_sumo(bytes(source), self.alphabets['menu'])

    def test_standalone_reference_aliases_resolve_to_live_resources(self):
        for filename, expected in [('fish_info-msg/en.po', 'img/system/submenu/fish/fish_info.msg'),
                                   ('item_info-msg/en.po', 'img/system/submenu/item/item_info.msg')]:
            self.assertEqual(resource_location(dict(file='root/' + filename, comment='Table:0-Line:3')),
                             (expected, (0, 3)))


if __name__ == '__main__':
    unittest.main()
