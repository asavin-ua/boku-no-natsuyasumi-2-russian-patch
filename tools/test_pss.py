"""Focused checks for PSS replacement scheduling and exact audio preservation."""
import struct
import unittest

import pss


SEQUENCE = bytes.fromhex('000001b32801e0250afca381')
PACK = bytes.fromhex('000001ba44000400040100ebcbf8')


def elementary(pictures=4, body_size=70):
    # Decode order I0,P3,B1,B2; temporal references are not presentation order.
    types = [(0, 1), (3, 2), (1, 3), (2, 3)]
    output = bytearray(SEQUENCE)
    for index, (reference, kind) in enumerate(types[:pictures]):
        output.extend(b'\0\0\1\0' + struct.pack('>H', reference << 6 | kind << 3))
        output.extend(bytes((32 + index,)) * body_size)
    return bytes(output) + b'\0\0\1\xb7'


def template():
    video = elementary()
    output = bytearray()
    for index in range(8):
        output.extend(PACK)
        payload = video[index * 237:(index + 1) * 237].ljust(237, b'\0')
        optional = pss._timestamp(4304, 3) + pss._timestamp(1304, 1) if index == 0 else b'\xff' * 10
        header = b'\0\0\1\xe0' + struct.pack('>H', 250) + bytes((0x83, 0xc0 if index == 0 else 0, 10)) + optional
        output.extend(header + payload)
        audio = b'Japanese original packet ' + bytes((index,))
        output.extend(b'\0\0\1\xbd' + struct.pack('>H', len(audio)) + audio)
    output.extend(b'\0\0\1\xb9')
    return bytes(output)


class PssReplacementTests(unittest.TestCase):
    def test_audio_and_pack_bytes_remain_at_their_original_offsets(self):
        original = template()
        result, report = pss.replace_video(original, elementary(body_size=65))
        self.assertEqual(len(result), len(original))
        self.assertEqual(pss.audio_digest(result), pss.audio_digest(original))
        for stream, start, end in pss.packets(original):
            if stream != 0xe0:
                self.assertEqual(result[start:end], original[start:end])
        self.assertLessEqual(report['peak_buffer_bytes'], report['vbv_buffer_bytes'])
        expected, _ = pss.compact_video(elementary(body_size=65))
        self.assertEqual(pss.elementary_video(result), expected)

    def test_pts_describes_first_new_picture_in_each_pes(self):
        result, _ = pss.replace_video(template(), elementary())
        videos = [(start, end) for stream, start, end in pss.packets(result) if stream == 0xe0]
        # Second PES contains the final B picture, display index2, decode index3.
        start, _ = videos[1]
        self.assertEqual(result[start + 7] & 0xc0, 0x80)
        self.assertEqual(pss.timestamp(result[start + 9:start + 14]), 10304)

    def test_wrong_frame_count_or_frame_rate_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'frame_count'):
            pss.replace_video(template(), elementary(pictures=3))
        changed = bytearray(elementary())
        changed[7] = changed[7] & 0xf0 | 3
        with self.assertRaisesRegex(ValueError, 'fps_'):
            pss.replace_video(template(), bytes(changed))

    def test_a_picture_larger_than_the_vbv_buffer_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'VBV'):
            pss.replace_video(template(), elementary(body_size=229377))

    def test_insufficient_video_slots_is_an_error(self):
        with self.assertRaisesRegex(ValueError, 'insufficient'):
            pss.replace_video(template(), elementary(body_size=2000))

    def test_new_picture_cannot_arrive_later_than_template_clock_bound(self):
        original = bytearray(template())
        for stream, start, end in pss.packets(original):
            if stream == 0xba and start:
                # All later packs arrive at SCR3000; the original tiny I picture
                # fits in pack0, whereas the larger replacement needs pack1.
                original[start + 7] = 0x5d
                original[start + 8] = 0xc4
        with self.assertRaisesRegex(ValueError, 'underflow'):
            pss.replace_video(bytes(original), elementary(body_size=300))

    def test_compaction_only_removes_long_zero_runs_at_unit_boundaries(self):
        source = elementary().replace(b'\0\0\1\0', b'\0' * 30 + b'\0\0\1\0')
        compacted, removed = pss.compact_video(source)
        self.assertGreater(removed, 0)
        self.assertEqual(source.replace(b'\0', b''), compacted.replace(b'\0', b''))
        self.assertEqual(pss.video_info(source), pss.video_info(compacted))
        self.assertIn(b'\0' * 3 + b'\0\0\1\0', compacted)

    def test_timestamp_markers_and_33_bit_range(self):
        for value in (0, 1, (1 << 32) + 10, (1 << 33) - 1):
            self.assertEqual(pss.timestamp(pss._timestamp(value, 3)), value)
        with self.assertRaises(ValueError):
            pss.timestamp(b'\0' * 5)
        with self.assertRaises(ValueError):
            pss._timestamp(1 << 33, 3)

    def test_truncated_packet_headers_are_rejected(self):
        for value in (b'\0\0\1', b'\0\0\1\xbd', b'\0\0\1\xba\x44'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                list(pss.packets(value))


if __name__ == '__main__':
    unittest.main()
