"""Bounds, sentinels and sequential-string checks for the save/load container."""
import struct
import unittest
from unittest.mock import patch

from cyrillic import generate, ROOT
from game_text import encode
from saveload import compile_saveload, load_source, sequence


class SaveLoadTests(unittest.TestCase):
    def test_save_load_header_labels_fit_the_original_frame(self):
        source=load_source()
        self.assertEqual(source['label_max_chars'],6)
        self.assertTrue(all(len(label)<=6 for label in source['labels']))
        source['labels'][1]='Сохранить'
        with patch('saveload.json.loads',return_value=source):
            with self.assertRaisesRegex(ValueError,'native frame'):
                load_source()

    @classmethod
    def setUpClass(cls):
        _, _, cls.alphabets, _ = generate((ROOT / 'resources/templates/bk_font.tms').read_bytes(), bytes(101398))

    def fixture(self):
        source = load_source()
        alphabet = {c: i for i, c in enumerate((ROOT / 'reference/fonts/font-inject-menus.txt').read_text(encoding='utf-8').replace('\n', ''))}
        def codes(text):
            raw = encode(text, alphabet)
            return raw[:-2] if raw.endswith(b'\xcd\xcd') else raw
        raw = bytearray(b'\x5a' * 0xa00)
        struct.pack_into('<I', raw, 0, 15)
        struct.pack_into('<II', raw, 4, 0x100, 0x80)
        struct.pack_into('<II', raw, 16, 0x180, 0x580)
        labels = b''.join(b''.join(struct.pack('<H', alphabet[c]) for c in text) + b'\x01\x80'
                          for text in ['Continue', 'Save', 'New File', 'Reminisce', 'Error{END}'])
        raw[0x11c:0x11e] = b'\x01\x80'
        raw[0x11e:0x180] = labels + bytes(98 - len(labels))
        payload = b''.join(codes(e['en']) for e in source['messages'])
        self.assertEqual(len(payload), 1396)
        raw[0x180:0x180 + len(payload)] = payload
        return bytes(raw)

    def test_translate_29_strings_and_preserve_surrounding_data(self):
        raw = self.fixture()
        output, report = compile_saveload(raw, self.alphabets['menu'])
        self.assertEqual(len(output), len(raw))
        self.assertEqual(output[:0x11e], raw[:0x11e])
        self.assertEqual(output[0x180 + 1396:], raw[0x180 + 1396:])
        messages, end = sequence(output[0x180:0x700], 29, 0x8000)
        # Compare encoded text directly: Latin lookalikes share glyph indices.
        for actual, entry in zip(messages, load_source()['messages']):
            expected = encode(entry['ru'], self.alphabets['menu'])
            self.assertEqual(actual, expected[:len(actual)])
        self.assertLessEqual(end, 1396)
        self.assertEqual(report['translated_messages'], 29)
        self.assertEqual(len(sequence(output[0x11e:0x180], 5, 0x8001)[0]), 5)

    def test_changed_baseline_is_rejected(self):
        raw = bytearray(self.fixture())
        raw[0x180] ^= 1
        with self.assertRaisesRegex(ValueError, 'baseline text'):
            compile_saveload(raw, self.alphabets['menu'])

    def test_overflow_is_rejected(self):
        source = load_source()
        source['messages'][0]['ru'] = 'А' * 1000
        with patch('saveload.load_source', return_value=source):
            with self.assertRaisesRegex(ValueError, 'exceed reserved slot'):
                compile_saveload(self.fixture(), self.alphabets['menu'])

    def test_truncated_sequence_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'Truncated'):
            sequence(bytes(20), 1, 0x8000)


if __name__ == '__main__':
    unittest.main()
