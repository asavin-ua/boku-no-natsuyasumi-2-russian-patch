"""Fortune translations must stay inside the English panel, preserving native art."""
import copy
import hashlib
import struct
import unittest
import numpy as np
from fortunes import compile_card, compile_fortunes, load_source
from game_text import pack_map, split_map
from texture import Texture


def fixture():
    source = copy.deepcopy(load_source())
    component = bytearray(b'\x99' * 0xa2860)
    for card in source['cards']:
        indices = np.zeros((128,128),dtype=np.uint8)
        indices[2,2:126] = indices[54,2:126] = indices[125,2:126] = 15
        indices[2:126,2] = indices[2:126,125] = 15
        indices[12:44,16:42] = 14  # Native Japanese-art stand-in.
        indices[71:113,24:99] = 11  # English-ink stand-in.
        flat = indices.ravel()
        pixels = (flat[::2] | flat[1::2]<<4).tobytes()
        palette = b''.join(bytes((255,255,255,round(i*128/15))) for i in range(16))
        picture = struct.pack('<IIIHHBBBBHH',48+len(pixels)+64,64,len(pixels),48,16,0,0,3,4,128,128)+bytes(24)
        raw = b'TIM2\x04\x00\x01\x00'+bytes(8)+picture+pixels+palette
        offset = int(card['offset'],0)
        component[offset:offset+len(raw)] = raw
        card['expected_pixel_sha256'] = hashlib.sha256(pixels).hexdigest()
    return bytes(component), source


class FortuneTests(unittest.TestCase):
    def test_native_japanese_frame_palette_headers_and_other_textures_are_exact(self):
        data, source = fixture()
        card = source['cards'][0]
        result, _ = compile_card(data,card,source)
        before, after = Texture(data,int(card['offset'],0)), Texture(result,int(card['offset'],0))
        outside = np.ones((128,128),dtype=bool)
        outside[55:125,3:125] = False
        np.testing.assert_array_equal(before.indices[outside],after.indices[outside])
        self.assertEqual(data[:before.start],result[:after.start])
        self.assertEqual(data[before.start+before.pixel_size:],result[after.start+after.pixel_size:])
        np.testing.assert_array_equal(before.palette,after.palette)

    def test_four_translations_have_visible_distinct_ink_inside_panel_margins(self):
        data, source = fixture()
        outputs = []
        for card in source['cards']:
            _, image = compile_card(data,card,source)
            body = image.getchannel('A').crop((3,55,125,125))
            bounds = body.getbbox()
            self.assertIsNotNone(bounds)
            left,top,right,bottom = bounds
            self.assertGreaterEqual(left+3,8)
            self.assertGreaterEqual(top+55,61)
            self.assertLessEqual(right+3,120)
            self.assertLessEqual(bottom+55,119)
            outputs.append(body.tobytes())
        self.assertEqual(len(set(outputs)),4)

    def test_both_maps_preserve_dialogue_geometry_offsets_and_other_components(self):
        data, source = fixture()
        parts = [bytes([i])*17 for i in range(14)]
        parts[6] = data
        original = pack_map(128,parts)
        changes, report = compile_fortunes(lambda _:original,source)
        self.assertEqual(report['card_copies'],8)
        for result in changes.values():
            self.assertEqual(len(result),len(original))
            self.assertEqual(result[:128],original[:128])
            before, after = split_map(original)[1],split_map(result)[1]
            for i in range(14):
                if i!=6:
                    self.assertEqual(before[i],after[i])

    def test_unknown_original_pixels_and_dimensions_rejected(self):
        data, source = fixture()
        card = source['cards'][0]
        texture = Texture(data,int(card['offset'],0))
        bad = bytearray(data)
        bad[texture.start] ^= 1
        with self.assertRaisesRegex(ValueError,'Unknown original fortune'):
            compile_card(bad,card,source)
        bad = bytearray(data)
        struct.pack_into('<H',bad,int(card['offset'],0)+16+20,64)
        with self.assertRaisesRegex(ValueError,'dimensions'):
            compile_card(bad,card,source)


if __name__=='__main__':
    unittest.main()
