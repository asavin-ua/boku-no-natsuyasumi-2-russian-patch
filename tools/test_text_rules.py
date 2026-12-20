"""Missing English translations and native choice font/control regressions."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import localize


class TextRuleTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        source = self.root / 'sources'
        source.mkdir()
        (source / 'common.json').write_text('{}', encoding='utf-8')
        (source / 'ru.tsv').write_text('', encoding='utf-8')
        self.rules = json.loads((localize.ROOT / 'sources/text_rules.json').read_text(encoding='utf-8'))
        self.rule = next(iter(self.rules['japanese_overrides'].values()))
        self.write_rules()
        override = patch.object(localize, 'ROOT', self.root)
        override.start()
        self.addCleanup(override.stop)

    def write_rules(self):
        (self.root / 'sources/text_rules.json').write_text(json.dumps(self.rules), encoding='utf-8')

    def choice(self, english=''):
        return dict(id='choice', ja=next(iter(self.rules['japanese_overrides'])), en=english)

    def test_empty_english_choice_is_translated_with_native_menu_font(self):
        entry = self.choice()
        localize.apply_translations([entry])
        self.assertEqual(entry['ru'], 'Нет\nДа\n{STOP}')
        self.assertEqual(entry['font'], 'menu')
        self.assertEqual(bytes.fromhex(entry['expected_original']),
                         b'\xa0\0\xc1\0\x01\x80\xab\0\xb7\0\xc5\0\x01\x80\0\x80')

    def test_missing_terminator_is_rejected_using_japanese_source(self):
        self.rule['ru'] = 'Нет\nДа'
        self.write_rules()
        with self.assertRaisesRegex(ValueError, 'Control code mismatch'):
            localize.apply_translations([self.choice()])

    def test_override_cannot_drop_a_pause_in_nonempty_english_source(self):
        with self.assertRaisesRegex(ValueError, 'Control code mismatch'):
            localize.apply_translations([self.choice('No\nYes{WAIT=0x10}\n{STOP}')])


if __name__ == '__main__':
    unittest.main()
