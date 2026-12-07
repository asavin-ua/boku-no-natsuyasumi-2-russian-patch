"""The live fishing container must receive the translated MSG, not a stale copy."""
import struct
import unittest
from fishing import (compile_fishing, compile_fishing_layout, TEXT_OFFSET,
                     SIZE_FIELD, LABEL_X, ELF_BASE)
from game_text import pack_messages, split_map, split_messages


class FishingTests(unittest.TestCase):
    def fixture(self):
        messages = pack_messages([bytes.fromhex(s) for s in (
            '0100020001800300028004000180',
            '0500018006000180', '0700018008000180')])
        raw = bytearray(b'\x55' * TEXT_OFFSET)
        struct.pack_into('<I', raw, 0, 18)
        for i in range(17):
            struct.pack_into('<II', raw, 4 + i * 8, 0xa0 + i * 16, 16)
        payload = messages + bytes((-len(messages)) % 16)
        struct.pack_into('<II', raw, SIZE_FIELD - 4, TEXT_OFFSET, len(payload))
        raw += payload
        return bytes(raw), messages

    def test_all_three_live_tables_updated_and_other_assets_preserved(self):
        raw, original = self.fixture()
        messages = split_messages(original)
        messages = [m.replace(b'\x01\x00', b'\x11\x00') for m in messages]
        localized = pack_messages(messages)
        result, report = compile_fishing(raw, original, localized)
        self.assertEqual(split_map(result)[1][-1][:len(localized)], localized)
        self.assertEqual(split_map(result)[1][:-1], split_map(raw)[1][:-1])
        self.assertEqual(result[:SIZE_FIELD], raw[:SIZE_FIELD])
        self.assertEqual(result[SIZE_FIELD + 4:TEXT_OFFSET], raw[SIZE_FIELD + 4:TEXT_OFFSET])
        self.assertEqual(report['synchronized_tables'], 3)

    def test_shorter_text_clears_old_tail_and_longer_text_extends_only_last_component(self):
        raw, original = self.fixture()
        for repeat in (0, 100):
            messages = split_messages(original)
            messages[0] = b'\x12\x00' * repeat + messages[0][4:]
            localized = pack_messages(messages)
            result, _ = compile_fishing(raw, original, localized)
            size = struct.unpack_from('<I', result, SIZE_FIELD)[0]
            self.assertEqual(size % 16, 0)
            self.assertEqual(result[TEXT_OFFSET:TEXT_OFFSET + len(localized)], localized)
            self.assertFalse(any(result[TEXT_OFFSET + len(localized):]))
            self.assertEqual(split_map(result)[1][:-1], split_map(raw)[1][:-1])

    def test_unknown_copy_layout_and_changed_control_boundaries_rejected(self):
        raw, original = self.fixture()
        wrong = bytearray(raw)
        wrong[TEXT_OFFSET + 28] ^= 1
        with self.assertRaisesRegex(ValueError, 'Unknown embedded'):
            compile_fishing(wrong, original, original)
        wrong = bytearray(raw)
        struct.pack_into('<I', wrong, 0, 17)
        with self.assertRaises(ValueError):
            compile_fishing(wrong, original, original)
        messages = split_messages(original)
        messages[0] = messages[0].replace(b'\x02\x80', b'\x01\x80')
        with self.assertRaisesRegex(ValueError, 'controls changed'):
            compile_fishing(raw, original, pack_messages(messages))

    def test_stat_labels_keep_colons_digits_and_other_code_exact(self):
        raw = bytearray(b'\x55' * (max(a for a, _, _ in LABEL_X) - ELF_BASE + 32))
        raw[:4] = b'\x7fELF'
        for address, old, _ in LABEL_X:
            struct.pack_into('<I', raw, address - ELF_BASE, old)
        result = compile_fishing_layout(raw)
        allowed = {address - ELF_BASE + i for address, _, _ in LABEL_X for i in range(4)}
        self.assertTrue(all(i in allowed for i, (a, b) in enumerate(zip(raw, result)) if a != b))
        for (address, old, new), colon in zip(LABEL_X, (0x110, 0x1a4)):
            self.assertEqual(struct.unpack_from('<I', result, address - ELF_BASE)[0], new)
            self.assertGreaterEqual(colon - (new & 65535), 50)
            self.assertEqual(old >> 16, new >> 16)
        self.assertEqual(compile_fishing_layout(result), result)
        raw[LABEL_X[0][0] - ELF_BASE + 2] ^= 1
        with self.assertRaisesRegex(ValueError, 'coordinate'):
            compile_fishing_layout(raw)


if __name__ == '__main__':
    unittest.main()
