"""Render a decoded native wooden Take button for approval without building an ISO."""
import argparse
import hashlib
import json
from project_paths import font_path
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from disc import Disc, img_entries, SECTOR
from texture import Texture
from ui_fixes import ROOT, compile_ui_fixes


def img_reader(disc):
    entries = {e['path']:e for e in img_entries(disc.read('boku2.idx'))}
    def read(name):
        e = entries[name]
        return disc.read_at(disc.entries['boku2.img']['lba'] * SECTOR + e['offset'], e['size'])
    return read


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True, help='Japanese ISO (read only)')
    parser.add_argument('--current', type=Path, required=True, help='Current Russian ISO (read only)')
    args = parser.parse_args()
    japanese, current = Disc(args.input), Disc(args.current)
    try:
        native_read, current_read = img_reader(japanese), img_reader(current)
        changes, report = compile_ui_fixes(current_read, native_read)
        path = 'system/submenu/img/a_kicon.tm2'
        old, new = Texture(current_read(path)).image, Texture(changes[path]).image
        folder = ROOT / 'reports/take-review'
        font = ImageFont.truetype(font_path('arial.ttf'), 20)
        # Show native sampling at the usual integer enlargement, with the same
        # neighbouring Back sign. This is a resource preview, not an emulator shot.
        sheet = Image.new('RGBA', (1100, 370), (32, 46, 36, 255))
        draw = ImageDraw.Draw(sheet)
        for column, (title, atlas) in enumerate([('Сейчас (beta.2)', old), ('Предлагается', new)]):
            x = column * 550
            draw.text((x + 20, 16), title, font=font, fill='white')
            take = atlas.crop((0, 0, 88, 80)).resize((264, 240), Image.Resampling.NEAREST)
            back = atlas.crop((0, 144, 74, 192)).resize((222, 144), Image.Resampling.NEAREST)
            sheet.alpha_composite(take, (x + 3, 76))
            sheet.alpha_composite(back, (x + 300, 156))
        sheet.convert('RGB').save(folder / 'review.png')
        new.crop((0,0,88,80)).save(folder / 'take-native.png')
        report.update(iso_built=False, approval_pending=True,
                      preview='reports/take-review/review.png',
                      decoded_resource_sha256=hashlib.sha256(changes[path]).hexdigest())
        (folder / 'verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(json.dumps(report))
    finally:
        japanese.file.close()
        current.file.close()


if __name__ == '__main__':
    main()
