"""Regression checks for corruption-prone text controls and container size limits."""
import struct
import unittest
import hashlib
from pathlib import Path
import tempfile

import baseline

from texture import Texture
from ui_graphics import compile_dialog_mode
from PIL import Image, ImageDraw
from pss import packets, audio_digest

from game_text import encode, encode_entry, pack_tables, split_tables, split_messages, pack_messages, validate_table_alignment


class FormatTests(unittest.TestCase):
    def dialogue_atlas(self, broken=False):
        image = Image.new('RGBA', (128, 192), (20, 25, 30, 128))
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((81, 137, 119, 156), radius=2, fill=(0, 0, 0, 128),
                               outline=(150, 0, 35, 128), width=2)
        draw.rectangle((85, 142, 115, 151), fill=(220, 220, 220, 128))
        if broken:
            draw.rectangle((118, 140, 119, 154), fill=(0, 0, 0, 128))
        pixels = image.tobytes()
        header = b'TIM2\x04\x00\x01\x00' + bytes(8)
        picture = struct.pack('<IIIHHBBBBHH', 48 + len(pixels), 0, len(pixels), 48, 0,
                              0, 1, 0, 3, 128, 192) + bytes(24)
        return header + picture + pixels

    def test_dialogue_frame_right_side_and_round_corners_survive_erasure(self):
        raw = self.dialogue_atlas()
        output = compile_dialog_mode(raw, 'Голос')
        before, after = Texture(raw).image, Texture(output).image
        self.assertEqual(before.crop((118, 140, 120, 155)).tobytes(),
                         after.crop((118, 140, 120, 155)).tobytes())
        self.assertEqual(before.crop((80, 154, 124, 158)).tobytes(),
                         after.crop((80, 154, 124, 158)).tobytes())
        self.assertEqual(before.getchannel('A').tobytes(), after.getchannel('A').tobytes())

    def test_dialogue_rejects_already_open_frame(self):
        with self.assertRaisesRegex(ValueError, 'frame is already open'):
            compile_dialog_mode(self.dialogue_atlas(broken=True), 'Голос')

    def test_timed_pause_consumes_its_formatting_newline(self):
        self.assertEqual(encode('А{WAIT=0xe1}\nБ', {'А': 300, 'Б': 301}),
                         struct.pack('<6H', 300, 0x8002, 0xe1, 301, 0x8000, 0xcdcd))

    def test_alternate_final_newline_is_one_terminator(self):
        self.assertEqual(encode('А\n{STOP}', {'А': 300}, alternate=True), struct.pack('<2H', 300, 0x8001))

    def test_alternate_page_break_has_no_parameter(self):
        self.assertEqual(encode('А{BREAK}\nБ\n{STOP}', {'А': 300, 'Б': 301}, alternate=True),
                         struct.pack('<4H', 300, 0x8002, 301, 0x8001))

    def test_missing_glyph_is_an_error(self):
        with self.assertRaises(KeyError):
            encode('Ё', {})

    def test_encode_entry_checks_actual_renderer_and_terminator(self):
        alphabets = {'menu': {'А': 100}, 'base': {'А': 200, 'Б': 201}}
        entry = dict(id='example', en='', ru='А{STOP}')
        target = 'img/fish/fishing.msg'
        self.assertEqual(encode_entry(entry, target, alphabets), struct.pack('<HH', 100, 0x8001))
        self.assertEqual(encode_entry(entry, 'map/m_a.bin', alphabets), struct.pack('<HH', 200, 0x8000))
        entry['ru'] = 'Б'
        with self.assertRaisesRegex(ValueError, 'example.*fishing.msg.*menu'):
            encode_entry(entry, target, alphabets)

    def test_stop_is_final_in_both_encodings(self):
        for alternate in (False, True):
            with self.assertRaisesRegex(ValueError, 'after STOP'):
                encode('А\n{STOP}А', {'А': 300}, alternate)

    def test_reject_pointer_outside_payload(self):
        with self.assertRaises(ValueError):
            split_messages(struct.pack('<III', 1, 100, 4))

    def test_reject_16_bit_table_overflow(self):
        with self.assertRaises(ValueError):
            pack_tables([(0, 0, [bytes(65536)])])

    def test_tv_halfword_tail_cannot_misalign_next_native_table_header(self):
        # TV bytecode and text need only halfword alignment internally;
        # each following table's count and pointer array need word alignment.
        tables = [(0x3e80, 219, [b'ABCD', bytes(114), b'\0\x80']),
                  (0x3e81, 100, [b'\0\x80', None]),
                  (0x3e82, 0, [None, b'ABCD'])]
        raw = pack_tables(tables)
        self.assertEqual(split_tables(raw), tables)
        self.assertEqual(len(raw) % 4, 0)
        for i in range(len(tables)):
            size = struct.unpack_from('<H', raw, 8 + i * 12)[0]
            offset = struct.unpack_from('<I', raw, 12 + i * 12)[0]
            self.assertEqual(offset % 4, 0)
            self.assertEqual(size, len(pack_messages(tables[i][2], False)))
        self.assertEqual(pack_tables(split_tables(raw)), raw)
        self.assertEqual(validate_table_alignment(raw), 3)

    def test_alignment_validator_rejects_parseable_halfword_table(self):
        body = pack_messages([b'\0\x80'], False)
        raw = struct.pack('<IIHHI', 1, 0x3e81, len(body), 0, 18) + bytes(2) + body
        self.assertEqual(split_tables(raw), [(0x3e81, 0, [b'\0\x80'])])
        with self.assertRaisesRegex(ValueError, 'Unaligned native text table'):
            validate_table_alignment(raw)

    def test_texture_round_trip_and_preserve_unchanged_nibbles(self):
        header = b'TIM2\x04\x00\x01\x00' + bytes(8)
        picture = struct.pack('<IIIHHBBBBHH', 114, 64, 2, 48, 16, 0, 1, 3, 4, 2, 2) + bytes(24)
        palette = b''.join(bytes((i * 17, i * 17, i * 17, 0 if i == 0 else 128)) for i in range(16))
        raw = header + picture + b'\x10\x32' + palette
        texture = Texture(raw)
        self.assertEqual(texture.encode(texture.image), raw)
        image = texture.image.copy()
        image.putpixel((0, 0), (255, 255, 255, 255))
        encoded = texture.encode(image)
        self.assertEqual(encoded[texture.start], 0x1f)
        self.assertEqual(encoded[texture.start + 1:], raw[texture.start + 1:])
        self.assertEqual(encoded[:texture.start], raw[:texture.start])

    def test_pss_audio_packets_are_hashed_without_video(self):
        pack = b'\0\0\1\xba\x44' + bytes(9)
        audio = b'\0\0\1\xbd\0\x04test'
        video = b'\0\0\1\xe0\0\x03abc'
        data = pack + audio + video + b'\0\0\1\xb9'
        self.assertEqual(len(list(packets(data))), 4)
        self.assertEqual(audio_digest(data), (1, hashlib.sha256(audio).hexdigest()))

    def test_wood_palette_cannot_trade_opaque_silhouette_for_closer_rgb(self):
        header = b'TIM2\x04\x00\x01\x00' + bytes(8)
        picture = struct.pack('<IIIHHBBBBHH', 114, 64, 2, 48, 16, 0, 1, 3, 4, 2, 2) + bytes(24)
        palette = bytes((0, 0, 0, 128)) + bytes((255, 255, 255, 127)) + bytes((0, 0, 0, 128)) * 14
        raw = header + picture + bytes(2) + palette
        texture = Texture(raw)
        image = texture.image.copy()
        image.putpixel((0, 0), (255, 255, 255, 255))
        nearest = Texture(texture.encode(image)).image
        preserved = Texture(texture.encode(image, preserve_alpha=True)).image
        self.assertEqual(nearest.getpixel((0, 0))[3], 254)
        self.assertEqual(preserved.getchannel('A').tobytes(), texture.image.getchannel('A').tobytes())

    def test_reject_truncated_pss_packet(self):
        with self.assertRaises(ValueError):
            list(packets(b'\0\0\1\xe0\xff\xffabc'))


class DirectBuildSafetyTests(unittest.TestCase):
    def test_existing_candidate_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as folder:
            candidate = Path(folder) / 'existing.iso'
            candidate.write_bytes(b'keep this')
            with self.assertRaises(FileExistsError):
                baseline.restore(Path(folder) / 'missing.iso', candidate)
            self.assertEqual(candidate.read_bytes(), b'keep this')

    def test_wrong_original_is_rejected_before_output_creation(self):
        with tempfile.TemporaryDirectory() as folder:
            original, candidate = Path(folder) / 'input.iso', Path(folder) / 'output.iso'
            original.write_bytes(b'wrong revision')
            with self.assertRaises(ValueError):
                baseline.restore(original, candidate)
            self.assertFalse(candidate.exists())

    def test_crlf_is_normalized_only_for_reference_text(self):
        with tempfile.TemporaryDirectory() as folder:
            table = Path(folder) / 'font.txt'
            expected = dict(path='reference/fonts/font.txt', bytes=4,
                            sha256=hashlib.sha256(b'a\nb\n').hexdigest())
            for data in (b'a\nb\n', b'a\r\nb\r\n'):
                table.write_bytes(data)
                baseline.verify_file(table, expected)
            with self.assertRaises(ValueError):
                baseline.verify_file(table, dict(expected, path=''))
            table.write_bytes(b'a\r\nc\r\n')
            with self.assertRaisesRegex(ValueError, 'Text resource'):
                baseline.verify_file(table, expected)
            binary = table.with_suffix('.bin')
            binary.write_bytes(b'a\r\nb\r\n')
            with self.assertRaises(ValueError):
                baseline.verify_file(binary, dict(expected, path='reference/test.bin'))

    def test_resource_path_cannot_escape_project(self):
        with self.assertRaises(ValueError):
            baseline.resource_path('../outside.bin')

    def test_compact_record_relocates_components_and_checks_both_hashes(self):
        from package_baseline import encode_record
        original = b'abcde123'
        target = b'123.abcXY'
        data = encode_record('map/fixture.bin', original, target,
                             {0: (0, 5), 1: (5, 3)}, {0: (4, 5), 1: (0, 3)})
        record = baseline.unpack_records(baseline.MAGIC + data)['map/fixture.bin']
        self.assertEqual(baseline.apply_record(original, record), target)
        with self.assertRaisesRegex(ValueError, 'Original resource'):
            baseline.apply_record(b'changed', record)
        with self.assertRaisesRegex(ValueError, 'Restored resource'):
            baseline.apply_record(original, (*record[:-1], bytes(32)))
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            baseline.unpack_records(baseline.MAGIC + data + data)
        with self.assertRaisesRegex(ValueError, 'Truncated'):
            baseline.unpack_records(baseline.MAGIC + data[:-1])

    def test_component_copy_must_fit_both_buffers(self):
        for copy in [(0, 2, 3), (2, 0, 3)]:
            with self.assertRaisesRegex(ValueError, 'copy range'):
                baseline.predict(b'abcd', 4, [copy])


if __name__ == '__main__':
    unittest.main()
