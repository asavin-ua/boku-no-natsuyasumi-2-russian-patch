"""Native name-byte banks, inaccessible keys and displayed/selected consistency."""
import struct
import unittest
import numpy as np
from texture import Texture

import keyboard


def diary_fixture(offset=0xc9780,width=180,height=360):
    indices=np.zeros((height,width),dtype=np.uint8)
    # Preserve recognisable class rows and old Latin capitals. Cyrillic cells
    # are blank, reproducing the retail/Hilltop diary font, unlike name4bit.
    indices[:90]=np.tile(np.arange(width,dtype=np.uint8)%16,(90,1))
    indices[72:90,108:]=0
    if width>180:
        indices[:,180:]=6
    if height>360:
        indices[360:]=9
    flat=indices.ravel()
    pixels=(flat[::2]|flat[1::2]<<4).tobytes()
    palette=b''.join(bytes((255,255,255,round(i*128/15))) for i in range(16))
    header=struct.pack('<IIIHHBBBBHH',48+len(pixels)+len(palette),len(palette),len(pixels),48,16,0,0,3,4,width,height)+bytes(24)
    return bytes(offset)+b'TIM2\x04\x00\x01\x00'+bytes(8)+header+pixels+palette+b'unchanged tail'

def copied_model_glyph(data,code,offset=0xc9780,width=180):
    """Native 0x1b8ee0 byte-copy into a 32px-wide 4-bit model texture."""
    texture=Texture(data,offset)
    stride=width//2
    start=texture.start+((code-1)//10)*18*stride+((code-1)%10)*9
    model=bytearray(512)
    for row in range(18):
        model[row*16:row*16+9]=data[start+row*stride:start+row*stride+9]
    return bytes(model)


class KeyboardTests(unittest.TestCase):
    def test_name_uses_one_baseline_and_keeps_descenders(self):
        source = keyboard.load_source()
        face = keyboard.ImageFont.truetype(keyboard.font_path(source['diary_font']), source['diary_font_size'] * 4)
        for char in 'Андрей12ЁЙф':
            rows = np.nonzero(keyboard.name_glyph(char, face, 13) >= 96)[0]
            if char in 'рф':
                self.assertGreater(rows.max(), 14, char)
            else:
                self.assertIn(rows.max(), (12, 13), char)
        self.assertFalse(keyboard.name_glyph(' ', face, 13).any())

    def test_handwriting_matches_load_screen_without_touching_the_frame_or_class(self):
        raw = diary_fixture(0, 256, 384)
        saved = Texture(keyboard.compile_saved_name_atlas(raw, keyboard.load_source(), 0, (256, 384)))
        target = Texture(diary_fixture(0, 256, 512))
        target.indices.fill(5)
        actual = keyboard.copy_name_cells(target, saved)
        np.testing.assert_array_equal(actual[36:360, :180], saved.indices[36:360, :180])
        self.assertTrue(np.all(actual[:36] == 5))
        self.assertTrue(np.all(actual[360:] == 5))
        self.assertTrue(np.all(actual[:, 180:] == 5))
        saved.palette[1, 3] = 0
        with self.assertRaisesRegex(ValueError, 'Incompatible'):
            keyboard.copy_name_cells(target, saved)

    def test_save_load_mixed_latin_D_cyrillic_D_uses_256px_stride(self):
        raw=diary_fixture(0x69300,256,384)
        patched=keyboard.compile_saved_name_atlas(raw,keyboard.load_source(),0x69300,(256,384))
        latin=copied_model_glyph(patched,24,0x69300,256)
        cyrillic=copied_model_glyph(patched,115,0x69300,256)
        self.assertTrue(any(latin))
        self.assertTrue(any(cyrillic))
        self.assertNotEqual(latin,cyrillic)
        self.assertFalse(any(copied_model_glyph(raw,115,0x69300,256)))
        for cell in keyboard.cells(keyboard.load_source()['pages'][1]):
            if cell['char']!=' ':
                self.assertTrue(any(copied_model_glyph(patched,cell['code'],0x69300,256)),cell)

    def test_save_load_atlas_preserves_class_old_latin_padding_and_container(self):
        raw=diary_fixture(0x69300,256,384)
        patched=keyboard.compile_saved_name_atlas(raw,keyboard.load_source(),0x69300,(256,384))
        before,after=Texture(raw,0x69300),Texture(patched,0x69300)
        for code in range(1,47):
            self.assertEqual(copied_model_glyph(raw,code,0x69300,256),copied_model_glyph(patched,code,0x69300,256))
        np.testing.assert_array_equal(before.indices[:,180:],after.indices[:,180:])
        np.testing.assert_array_equal(before.indices[360:],after.indices[360:])
        end=before.start+before.pixel_size
        self.assertEqual(raw[:before.start],patched[:after.start])
        self.assertEqual(raw[end:],patched[end:])

    def test_mixed_latin_cyrillic_name_copies_both_diary_glyphs(self):
        source=keyboard.load_source()
        raw=diary_fixture()
        self.assertFalse(any(copied_model_glyph(raw,111)))
        patched,_=keyboard.compile_diary_names(raw,source)
        latin,cyrillic=copied_model_glyph(patched,21),copied_model_glyph(patched,111)
        self.assertTrue(any(latin))
        self.assertEqual(latin, copied_model_glyph(raw,21))
        self.assertTrue(any(cyrillic))
        self.assertNotEqual(latin,cyrillic)
        for page in source['pages']:
            for cell in keyboard.cells(page):
                if cell['char']!=' ':
                    self.assertTrue(any(copied_model_glyph(patched,cell['code'])),cell)

    def test_diary_name_patch_preserves_class_legacy_latin_and_container(self):
        raw=diary_fixture()
        patched,report=keyboard.compile_diary_names(raw,keyboard.load_source())
        for code in range(1,47):
            self.assertEqual(copied_model_glyph(raw,code),copied_model_glyph(patched,code))
        before,after=Texture(raw,0xc9780),Texture(patched,0xc9780)
        end=before.start+before.pixel_size
        self.assertEqual(raw[:before.start],patched[:after.start])
        self.assertEqual(raw[end:],patched[end:])
        self.assertTrue(report['native_byte_codes_preserved'])

    def test_unknown_diary_glyph_dimensions_are_rejected(self):
        raw=bytearray(diary_fixture())
        struct.pack_into('<H',raw,0xc9780+16+20,176)
        with self.assertRaisesRegex(ValueError,'Unexpected diary'):
            keyboard.compile_diary_names(raw,keyboard.load_source())

    def test_name_banks_keep_holes_and_do_not_overlap_class_glyphs(self):
        source = keyboard.load_source()
        banks = []
        for page in source['pages']:
            cells = keyboard.cells(page)
            self.assertEqual(len(cells), 86)
            self.assertEqual(len({cell['code'] for cell in cells}), 86)
            self.assertTrue(all(21 <= cell['code'] <= 200 for cell in cells))
            self.assertEqual({(cell['row'], cell['column']) for cell in cells},
                             {(r, c) for r in range(9) for c in range(10)} - keyboard.HOLES)
            banks.append({cell['code'] for cell in cells})
        self.assertFalse(banks[0] & banks[1])
        for row, column in keyboard.HOLES:
            with self.assertRaisesRegex(ValueError, 'Inaccessible'):
                keyboard.native_code(source['pages'][0], row, column)

    def test_only_cyrillic_input_and_legacy_saved_names(self):
        source = keyboard.load_source()
        labels = keyboard.source_translations(source)
        legacy, russian = source['pages']
        self.assertEqual(source['input_message'], russian['native_message'])
        self.assertEqual(labels[legacy['message_id']], '\n')
        for key in (legacy['label_id'], russian['label_id']):
            self.assertEqual(labels[key], '{STOP}')
        grid = labels[russian['message_id']]
        self.assertEqual(grid, keyboard.page_text(russian))
        self.assertNotRegex(grid, '[A-Za-z]')
        self.assertEqual(grid.replace(' ', '').replace('\n', ''),
                         'АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ'
                         "абвгдеёжзийклмнопрстуфхцчшщъыьэюя0123456789-.!?'()+:")
        # Previous alphas stored A..Z as byte codes 21..46. Those names
        # must keep their letters after adding Cyrillic in the other bank.
        first_bank = {cell['code']: cell['char'] for cell in keyboard.cells(source['pages'][0])}
        self.assertEqual(''.join(first_bank[index] for index in range(21, 47)),
                         'ABCDEFGHIJKLMNOPQRSTUVWXYZ')

    def test_guarded_cyrillic_input_preserves_unrelated_instructions(self):
        raw = bytearray(max(keyboard.INPUT_PATCH) - keyboard.EXECUTABLE_BASE + 4)
        raw[:4] = b'\x7fELF'
        for addr, word in keyboard.NATIVE_GUARDS.items():
            struct.pack_into('<I', raw, addr-keyboard.EXECUTABLE_BASE, word)
        for addr, (old, _) in keyboard.INPUT_PATCH.items():
            struct.pack_into('<I', raw, addr-keyboard.EXECUTABLE_BASE, old)
        result = keyboard.patch_name_input(raw)
        for addr in (0x1b577c, 0x1b5d20, 0x1b6b88):
            self.assertEqual(result[addr-keyboard.EXECUTABLE_BASE], 9)
        self.assertEqual(result[0x1b63fc-keyboard.EXECUTABLE_BASE], 111)
        self.assertEqual(result[0x1b6400-keyboard.EXECUTABLE_BASE], 21)
        expected = bytearray(raw)
        for addr, (_, new) in keyboard.INPUT_PATCH.items():
            struct.pack_into('<I', expected, addr-keyboard.EXECUTABLE_BASE, new)
        self.assertEqual(expected, result)
        raw[0x1b627c-keyboard.EXECUTABLE_BASE] ^= 1
        with self.assertRaisesRegex(ValueError, 'instruction'):
            keyboard.patch_name_input(raw)

    def test_single_grid_navigation_and_label_branches(self):
        # Decode branch immediates independently. MIPS branches are relative
        # to the delay slot, and the same labels are drawn in three states.
        for address, opcode, target in (
                (0x1b627c, 0x10a0, 0x1b63a0),  # Up on row zero -> button handling
                (0x1b5f08, 0x1060, 0x1b60e8),  # legacy focus -> grid
                (0x1b5d3c, 0x1000, 0x1b5d7c),  # entry -> Back
                (0x1b68fc, 0x1000, 0x1b6924),  # editing -> Back
                (0x1b6ba4, 0x1000, 0x1b6be4)):  # exit -> Back
            word = keyboard.INPUT_PATCH[address][1]
            self.assertEqual(word >> 16, opcode)
            self.assertEqual(address + 4 + 4 * (word & 0xffff), target)

    def test_single_grid_border_touches_both_corners_during_slide(self):
        patch = keyboard.INPUT_PATCH
        self.assertEqual(patch[0x1b5360][1], 0x24040005)  # full corner
        self.assertEqual(patch[0x1b5388][1], 0)  # no tab divider
        self.assertEqual(patch[0x1b5044][1] >> 16, 0x27c5)  # x from fp
        self.assertEqual(patch[0x1b5048][1], 0x26e60050)  # y from s7 + 80
        for offset in (-300, 0, 300):
            left = offset + (patch[0x1b5044][1] & 0xffff)
            right = left + 8 + (patch[0x1b5050][1] & 0xffff)
            self.assertEqual((left, right), (offset + 324 + 16, offset + 582))

    def test_visible_message_key_matches_the_stored_name_sprite(self):
        for page in keyboard.load_source()['pages']:
            lines = keyboard.page_text(page).splitlines()
            self.assertEqual(len(lines), 9)
            self.assertTrue(all(len(line) == 21 for line in lines))
            for cell in keyboard.cells(page):
                position = cell['column'] * 2 + (2 if cell['column'] >= 5 else 0)
                self.assertEqual(lines[cell['row']][position], cell['char'])
                # Draw-name subtracts one and divides by ten, independently
                # from the menu's Japanese gaps.
                x = ((cell['code'] - 1) % 10) * 18
                y = ((cell['code'] - 1) // 10) * 18
                self.assertTrue(0 <= x <= 162 and 36 <= y <= 342)

    def test_unknown_executable_abi_is_rejected_before_patching(self):
        data = bytearray(max(keyboard.NATIVE_GUARDS) - keyboard.EXECUTABLE_BASE + 4)
        data[:4] = b'\x7fELF'
        for address, word in keyboard.NATIVE_GUARDS.items():
            struct.pack_into('<I', data, address - keyboard.EXECUTABLE_BASE, word)
        self.assertEqual(keyboard.verify_executable(data), 10)
        data[0x1b647c - keyboard.EXECUTABLE_BASE] ^= 1
        with self.assertRaisesRegex(ValueError, 'native ABI changed'):
            keyboard.verify_executable(data)


if __name__ == '__main__':
    unittest.main()
