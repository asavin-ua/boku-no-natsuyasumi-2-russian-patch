"""Fixed native menu slots must keep loader instructions and neighbouring data."""
import copy
import struct
import unittest
from native_ui import compile_native_ui,load_source,ELF_BASE

class NativeUITests(unittest.TestCase):
    def fixture(self):
        source=load_source()
        menu=source['menus'][0]
        start=int(menu['address'],0)-ELF_BASE
        raw=bytearray(b'\x99'*(start+64))
        raw[:4]=b'\x7fELF'
        raw[start:start+len(bytes.fromhex(menu['expected_hex']))]=bytes.fromhex(menu['expected_hex'])
        struct.pack_into('<I',raw,int(menu['loader_address'],0)-ELF_BASE,int(menu['loader_word'],0))
        alphabet={ch:i+1 for i,ch in enumerate(sorted(set(''.join(menu['choices']))))}
        return bytes(raw),source,alphabet

    def test_only_menu_slot_changes_and_compilation_is_idempotent(self):
        raw,source,alphabet=self.fixture()
        result,report=compile_native_ui(raw,alphabet,source)
        menu=source['menus'][0]
        start=int(menu['address'],0)-ELF_BASE
        end=start+len(bytes.fromhex(menu['expected_hex']))
        self.assertNotEqual(result[start:end],raw[start:end])
        self.assertEqual(result[:start],raw[:start])
        self.assertEqual(result[end:],raw[end:])
        self.assertEqual(result[-40:],raw[-40:])
        self.assertEqual(compile_native_ui(result,alphabet,source)[0],result)
        self.assertEqual(report['translated_labels'],2)

    def test_overlong_replacement_does_not_cross_into_pointer_table(self):
        raw,source,alphabet=self.fixture()
        source=copy.deepcopy(source)
        source['menus'][0]['choices'][0]*=10
        with self.assertRaisesRegex(ValueError,'fixed slot'):
            compile_native_ui(raw,alphabet,source)

    def test_unknown_text_and_unknown_loader_are_rejected(self):
        raw,source,alphabet=self.fixture()
        changed=bytearray(raw)
        changed[int(source['menus'][0]['address'],0)-ELF_BASE]^=1
        with self.assertRaisesRegex(ValueError,'Unknown native menu'):
            compile_native_ui(bytes(changed),alphabet,source)
        changed=bytearray(raw)
        changed[int(source['menus'][0]['loader_address'],0)-ELF_BASE]^=1
        with self.assertRaisesRegex(ValueError,'loader changed'):
            compile_native_ui(bytes(changed),alphabet,source)

if __name__=='__main__':
    unittest.main()
