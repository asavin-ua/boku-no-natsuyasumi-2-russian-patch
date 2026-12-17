"""Dialogue source integration and formatting/control-code regressions."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import localize
from wrap_dialogue import wrap, TOKEN
from game_text import (resource_location, ON_MEM_EVENT, pack_messages,
                       split_messages, event_tables, pack_event)


class DialogueTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / 'sources'
        (self.source / 'dialogue').mkdir(parents=True)
        (self.source / 'common.json').write_text('{}', encoding='utf-8')
        (self.source / 'ru.tsv').write_text('', encoding='utf-8')
        (self.source / 'text_rules.json').write_text(json.dumps({
            'japanese_overrides': {}, 'menu_font_ja': ['choice']
        }), encoding='utf-8')
        override = patch.object(localize, 'ROOT', self.root)
        override.start()
        self.addCleanup(override.stop)

    def write(self, path, content):
        (self.source / path).write_text(content, encoding='utf-8')

    def test_independent_sources_keep_native_choice_font_and_controls(self):
        self.write('dialogue/a.tsv', 'a\tНет\\nДа{STOP}\n')
        self.write('dialogue/b.tsv', 'b\tСлова{WAIT=0x10}\\nЕщё{STOP}\n')
        entries = [dict(id='a', ja='choice', en='No\nYes{STOP}'),
                   dict(id='b', ja='speech', en='Words{WAIT=0x10}\nMore{STOP}')]
        localize.apply_translations(entries)
        self.assertEqual(entries[0]['font'], 'menu')
        self.assertEqual(entries[1]['ru'], 'Слова{WAIT=0x10}\nЕщё{STOP}')

    def test_duplicate_id_across_sources_is_rejected(self):
        self.write('ru.tsv', 'a\tОдин\n')
        self.write('dialogue/a.tsv', 'a\tДругой\n')
        with self.assertRaisesRegex(ValueError, 'Duplicate translation ID'):
            localize.apply_translations([dict(id='a', ja='x', en='one')])

    def test_japanese_speaker_takes_precedence_over_english_or_missing_label(self):
        self.write('text_rules.json', json.dumps({
            'japanese_overrides': {}, 'speakers': {'タケシ': ['Такэси'], '二人': ['Оба', 'Хором']}
        }))
        for en in ('Shigeru:\n"Hi!"', ''):
            entry = dict(id='a', ja='タケシ「やあ!」', en=en)
            self.write('ru.tsv', 'a\tСигэру:\\n«Привет!»\n')
            with self.assertRaisesRegex(ValueError, 'Speaker mismatch for a'):
                localize.apply_translations([entry])
            self.write('ru.tsv', 'a\tТакэси:\\n«Привет!»\n')
            localize.apply_translations([entry])
        for label in ('Оба', 'Хором'):
            self.write('ru.tsv', f'a\t{label}:\\n«Привет!»\n')
            localize.apply_translations([dict(id='a', ja='二人「やあ!」', en='')])

    def test_break_count_can_change_but_mode_must_match(self):
        entry = dict(id='a', ja='', en='first{BREAK}second{STOP}')
        self.write('ru.tsv', 'a\tА{BREAK}Б{BREAK}В{STOP}\n')
        localize.apply_translations([entry])
        self.write('ru.tsv', 'a\tАБВ{STOP}\n')
        with self.assertRaisesRegex(ValueError, 'BREAK mode'):
            localize.apply_translations([entry])
        entry['en'] = 'first{STOP}'
        self.write('ru.tsv', 'a\tА{BREAK}Б{STOP}\n')
        with self.assertRaisesRegex(ValueError, 'BREAK mode'):
            localize.apply_translations([entry])

    def test_missing_speaker_rules_cannot_silently_disable_check(self):
        self.write('ru.tsv', 'a\tТакэси:\\n«Привет!»\n')
        with self.assertRaisesRegex(ValueError, 'Unknown Japanese speaker'):
            localize.apply_translations([dict(id='a', ja='タケシ「やあ!」', en='')])

    def test_stop_cannot_hide_trailing_text(self):
        self.write('ru.tsv', 'a\tСлова{STOP}Пропуск\n')
        with self.assertRaisesRegex(ValueError, 'after STOP'):
            localize.apply_translations([dict(id='a', ja='', en='Words{STOP}')])

    def test_timed_pages_cannot_be_dropped_or_reordered(self):
        self.write('dialogue/a.tsv', 'a\tТекст{WAIT=0x20}Ещё{WAIT=0x10}{STOP}\n')
        with self.assertRaisesRegex(ValueError, 'Control code mismatch'):
            localize.apply_translations([dict(id='a', ja='x', en='Text{WAIT=0x10}More{WAIT=0x20}{STOP}')])

    def test_wrapping_preserves_speaker_pages_and_timing(self):
        text = 'Боку:\n«Длинная фраза для переноса по словам.{WAIT=0x20}\nЕщё слова.{BREAK}Конец.»{STOP}'
        result = wrap(text, width=16)
        self.assertEqual(TOKEN.findall(result), TOKEN.findall(text))
        self.assertTrue(result.startswith('Боку:\n'))
        self.assertIn('{WAIT=0x20}\nЕщё', result)
        self.assertEqual(TOKEN.sub(' ', result).split(), TOKEN.sub(' ', text).split())
        self.assertEqual(wrap(result, width=16), result)


class EventContainerTests(unittest.TestCase):
    def container(self):
        return pack_messages([b'opaque header', b'opaque event script'] + [
            pack_messages([None, b'first\0\0\0', b'second\0\0'], False)
            for _ in range(4)], True)

    def test_extracted_component_path_resolves_to_real_img_container(self):
        occurrence = dict(file='root/IMG/en/data/map/evt/~on_mem_event/4.bin.po',
                          comment='Table:0-Line:6')
        self.assertEqual(resource_location(occurrence), (ON_MEM_EVENT, (4, 6)))
        occurrence['file'] = occurrence['file'].replace('/IMG/en/', '/diary/en/')
        self.assertEqual(resource_location(occurrence), (ON_MEM_EVENT, (4, 6)))
        occurrence['comment'] = 'Table:1-Line:6'
        with self.assertRaisesRegex(ValueError, 'Unexpected event table'):
            resource_location(occurrence)

    def test_only_selected_text_component_changes_and_null_pointer_survives(self):
        source = self.container()
        components, tables = event_tables(source)
        self.assertEqual(pack_event(components, tables, set()), source)
        tables[4][2][1] = b'longer translated text\0\0'
        result = split_messages(pack_event(components, tables, {4}), True)
        for index in [0, 1, 2, 3, 5]:
            self.assertEqual(result[index], components[index])
        self.assertEqual(split_messages(result[4], False),
                         [None, b'longer translated text\0\0', b'second\0\0'])

    def test_binary_component_cannot_be_repacked_as_text(self):
        components, tables = event_tables(self.container())
        with self.assertRaisesRegex(ValueError, 'not text'):
            pack_event(components, tables, {1})
        with self.assertRaisesRegex(ValueError, 'Unexpected on-memory'):
            event_tables(pack_messages([b'x'] * 5))


if __name__ == '__main__':
    unittest.main()
