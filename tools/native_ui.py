"""Translate fixed executable menu strings, retaining instructions and pointers."""
from pathlib import Path
import json
import struct
from game_text import encode

ROOT=Path(__file__).resolve().parents[1]
ELF_BASE=0xff000

def load_source():
    source=json.loads((ROOT/'sources/native-ui.json').read_text(encoding='utf-8'))
    if source['format']!=1:
        raise ValueError('Unexpected native menu source format')
    return source

def compile_native_ui(executable,alphabet,source=None):
    source=source or load_source()
    if executable[:4]!=b'\x7fELF':
        raise ValueError('Native menu requires known executable')
    result=bytearray(executable)
    changes=[]
    labels=0
    for menu in source['menus']:
        address=int(menu['address'],0);start=address-ELF_BASE
        loader=int(menu['loader_address'],0)-ELF_BASE
        expected=bytes.fromhex(menu['expected_hex'])
        if struct.unpack_from('<I',executable,loader)[0]!=int(menu['loader_word'],0):
            raise ValueError('Native menu loader changed: '+menu['id'])
        text='\n'.join(menu['choices'])+'\n'
        raw=encode(text,alphabet,alternate=True).rstrip(b'\xcd')
        limit=int(menu['loader_word'],0)&65535
        if len(raw)+2>limit or len(raw)+2>len(expected):
            raise ValueError('Native menu exceeds its fixed slot: '+menu['id'])
        replacement=raw+bytes(len(expected)-len(raw))
        if executable[start:start+len(expected)] not in (expected,replacement):
            raise ValueError('Unknown native menu contents: '+menu['id'])
        result[start:start+len(expected)]=replacement
        changes.append(dict(id=menu['id'],address=address,bytes=len(expected),choices=menu['choices']))
        labels+=len(menu['choices'])
    cursor=0
    for menu in sorted(changes,key=lambda m:m['address']):
        start=menu['address']-ELF_BASE
        if result[cursor:start]!=executable[cursor:start]:
            raise ValueError('Native menu modified code or pointers')
        cursor=start+menu['bytes']
    if result[cursor:]!=executable[cursor:]:
        raise ValueError('Native menu modified trailing data')
    return bytes(result),dict(source='sources/native-ui.json',translated_labels=labels,
                              menus=changes,instructions_and_pointers_preserved=True)
