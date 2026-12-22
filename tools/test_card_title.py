"""Regressions for the Browser name table, distinct from in-game glyph IDs."""
import struct
import unittest
from unittest.mock import patch

import card_title
import keyboard
from cyrillic import CYRILLIC


def fixture():
    data = bytearray(b'\x5a' * 0xa00)
    struct.pack_into('<III', data, 28, 0x700, 0x200, 0x940)
    data[0x940:0x94c] = b'sv_sjis.txt\0'
    data[0x700:0x900] = b'\x81\x40' * 256
    return data


def name(data, codes):
    # Model the EE loop at 0x1a7728 with the actual unsigned byte indices.
    return b''.join(data[0x700+2*i:0x702+2*i] for i in codes.ljust(8, b'\0'))


class CardTitleTests(unittest.TestCase):
    def test_name_and_padding(self):
        data = card_title.patch_titles(fixture())
        self.assertEqual(name(data, bytes.fromhex('6f a2 94 a5 97 9c b6 b7')).decode('shift_jis'),
                         'Андрей１２')
        self.assertEqual(name(data, bytes([117, 152])), b'\x84\x46\x84\x76' + b'\x81\x40' * 6)
        self.assertEqual(name(data, b''), b'\x81\x40' * 8)

    def test_each_key_maps_to_one_full_width_pair(self):
        original = fixture()
        data = card_title.patch_titles(original)
        expected = CYRILLIC + '０１２３４５６７８９　−．！？’（）＋：'
        codes = [i for i in range(111, 201) if i not in (149, 150, 159, 160)]
        for i, glyph in zip(codes, expected, strict=True):
            self.assertEqual(name(data, bytes([i])*8).decode('shift_jis'), glyph*8)
        # Mask only the 86 authorized cells, including the unchanged space.
        masked = bytearray(data)
        for i in codes:
            masked[0x700+2*i:0x702+2*i] = b'\x81\x40'
        self.assertEqual(masked, original)

    def test_reject_bad_table_or_occupied_slot(self):
        for pos in (28, 33, 36, 0x700, 0x7de, 0x940):
            with self.subTest(offset=pos), self.assertRaises(ValueError):
                data = fixture()
                data[pos] ^= 1
                card_title.patch_titles(data)
        with self.assertRaises(ValueError):
            card_title.patch_titles(fixture()[:0x8ff])

    def test_reject_incompatible_keyboard(self):
        source = keyboard.load_source()
        with patch('card_title.load_source', return_value=source):
            source['maximum_name_length'] = 9
            with self.assertRaises(ValueError):
                card_title.name_pairs()
            source['maximum_name_length'] = 8
            page = source['pages'][1]
            page['characters'] = page['characters'].replace('ё', 'е')
            with self.assertRaises(ValueError):
                card_title.name_pairs()

    def test_detect_changes_to_checksum_paths_and_save_blocks(self):
        jp = bytearray(0x19b200)
        node = 0x16f630
        for i in range(43):
            size = 0xb796 - 40 - 42 if i == 0 else 1
            struct.pack_into('<QQI', jp, node, 0, size, node + 24 + keyboard.EXECUTABLE_BASE)
            node += 24
        ru = jp.copy()
        for pos in (0xa14b0, 0xa14b8, 0xa14d0, 0xa14e0):
            ru[pos] = 4
        card_title.verify_layout(jp, ru)
        for pos in (0xa51f0, 0xa1540, 0xa8728, 0x19b170, 0x16f638, 0xb747c):
            with self.subTest(offset=pos), self.assertRaises(ValueError):
                damaged = ru.copy()
                damaged[pos] ^= 1
                card_title.verify_layout(jp, damaged)
