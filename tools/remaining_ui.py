"""Remaining menu atlases, bottle-cap labels and battle technique sprites."""
from project_paths import font_path
from pathlib import Path
import json
import struct

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from texture import Texture
from ui_graphics import buv, place, text_tile, restore_wood

ROOT = Path(__file__).resolve().parents[1]


def compile_paper_badge(data, region):
    """Erase enclosed black lettering; retain the callout outline and alpha."""
    texture = Texture(data)
    left, top, right, bottom = region['rect']
    original = np.asarray(texture.image)
    patch = original[top:bottom,left:right].copy()
    opaque = patch[patch[:,:,3]>=250]
    if len(opaque)==0:
        raise ValueError('Badge has no opaque paper')
    colors,counts = np.unique(opaque[:,:3],axis=0,return_counts=True)
    paper = colors[counts.argmax()]
    dark = patch[:,:,:3].min(axis=2)<int(paper.min())
    visited = np.zeros(dark.shape,dtype=bool)
    frame = np.zeros(dark.shape,dtype=bool)
    from collections import deque
    height,width = dark.shape
    for yy,xx in zip(*np.nonzero(dark)):
        if visited[yy,xx]:continue
        queue=deque([(int(yy),int(xx))]);visited[yy,xx]=True;component=[];border=False
        while queue:
            y,x=queue.popleft();component.append((y,x))
            if y in (0,height-1) or x in (0,width-1) or patch[y,x,3]<250:
                border=True
            for dy in (-1,0,1):
                for dx in (-1,0,1):
                    ny,nx=y+dy,x+dx
                    if 0<=ny<height and 0<=nx<width and dark[ny,nx] and not visited[ny,nx]:
                        visited[ny,nx]=True;queue.append((ny,nx))
        ys,xs=zip(*component)
        if border:frame[ys,xs]=True
        else:
            patch[ys,xs,:3]=paper
            # One grey ink CLUT entry has alpha 254 and no paper-colour peer.
            # Normalize erased interior ink to opaque paper, not the silhouette.
            patch[ys,xs,3]=255
    image=texture.image.copy()
    image.paste(Image.fromarray(patch),(left,top))
    tl,tt,tr,tb=region['text_rect']
    if not (left<=tl<tr<=right and top<=tt<tb<=bottom):
        raise ValueError('Badge text rectangle escapes callout')
    tile=text_tile((tr-tl,tb-tt),region['text'],region['size'],color='black',
                   font_name=region.get('font','arial.ttf'),scale=4)
    ink=np.asarray(tile)[:,:,3]>0
    blocked=frame[tt-top:tb-top,tl-left:tr-left] | (original[tt:tb,tl:tr,3]<250)
    if np.any(ink & blocked):
        raise ValueError('Badge lettering overlaps native outline')
    alpha=image.getchannel('A')
    image.alpha_composite(tile,(tl,tt))
    image.putalpha(alpha)
    result=texture.encode(image,preserve_alpha=True)
    after=np.asarray(Texture(result).image)
    if not np.array_equal(original[:,:,3]<250,after[:,:,3]<250):
        raise ValueError('Badge silhouette changed')
    if not np.array_equal(original[top:bottom,left:right][frame],after[top:bottom,left:right][frame]):
        raise ValueError('Badge outline changed')
    return result


def erase_ink(image, box, mode):
    patch = np.array(image.crop(box))
    rgb = patch[:, :, :3].astype(float)
    if mode == 'red':
        mask = (rgb[:, :, 0] > rgb[:, :, 1] * 1.45) & (rgb[:, :, 0] > rgb[:, :, 2] * 1.15)
    else:
        mask = rgb.min(axis=2) > 125
    mask &= patch[:, :, 3] > 0
    mask = np.array(Image.fromarray(mask.astype('uint8') * 255).filter(__import__('PIL.ImageFilter', fromlist=['MaxFilter']).MaxFilter(3))) > 0
    for _ in range(160):
        padded = np.pad(rgb, ((1, 1), (1, 1), (0, 0)), mode='edge')
        average = (padded[:-2, 1:-1] + padded[2:, 1:-1] + padded[1:-1, :-2] + padded[1:-1, 2:]) / 4
        rgb[mask] = average[mask]
    patch[:, :, :3] = np.clip(rgb, 0, 255).astype('uint8')
    image.paste(Image.fromarray(patch), box[:2])


def bubble_labels(data, records, labels):
    if len(labels) != len(records):
        raise ValueError('Bubble label count changed')
    result = data
    for (x, y, w, h, palette, _), label in zip(records, labels):
        texture = Texture(result, 0, palette)
        image = texture.image.copy()
        original = np.asarray(image)
        draw = ImageDraw.Draw(image)
        for row in range(y + 16, y + 59):
            pixels = original[row, x + 3:x + w - 3]
            paper = np.flatnonzero((pixels[:, :3].min(axis=1) > 180) & (pixels[:, 3] > 200))
            if len(paper):
                draw.line((x + 3 + int(paper[0]), row, x + 3 + int(paper[-1]), row), fill=(230, 230, 230, 255))
        place(image, (x + 9, y + 21, x + w - 9, y + 56), label, 17,
              color='black', scale=4)
        result = texture.encode(image)
    return result


def compile_remaining_ui(read, catalog):
    spec = json.loads((ROOT / 'sources/remaining-ui.json').read_text(encoding='utf-8'))
    changes, previews = {}, {}
    labels = 0
    def current(path):
        return changes[path] if path in changes else read(path)
    def texture_for(path, box=None, offset=0):
        data = current(path)
        if offset:
            return Texture(data, offset)
        palette = 0
        if box:
            try:
                records = buv(read(path.removesuffix('.tm2') + '.buv'))
                cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
                candidates = [r for r in records if r[0] <= cx < r[0] + r[2] and r[1] <= cy < r[1] + r[3]]
                if candidates:
                    palette = min(candidates, key=lambda r: r[2] * r[3])[4]
            except (KeyError, ValueError):
                pass
        return Texture(data, 0, palette)
    def save(path, texture, image):
        changes[path] = texture.encode(image)
        previews[path.replace('/', '_')] = Texture(changes[path], texture.offset).image

    for stem, text in spec['bubbles'].items():
        path = stem + '.tm2'
        changes[path] = bubble_labels(read(path), buv(read(stem + '.buv')), text)
        previews[path.replace('/', '_')] = Texture(changes[path]).image
        labels += len(text)

    path = 'system/submenu/img/fish_tool.tm2'
    texture = Texture(read(path))
    image = texture.image.copy()
    tile = image.crop((190, 190, 206, 206))
    layouts = [(0, 0, 0), (240, 0, 3), (0, 224, 1), (0, 448, 2),
               (240, 224, 0), (240, 448, 1), (480, 0, 2)]
    for x, y, selected in layouts:
        for yy in range(y + 12, y + 204, 16):
            for xx in range(x + 8, x + 224, 16):
                image.paste(tile.crop((0, 0, min(16, x + 224 - xx), min(16, y + 204 - yy))), (xx, yy))
        options = spec['fishing_tackle'][:4] if x == 0 or (x == 240 and y == 0) else [spec['fishing_tackle'][4], *spec['fishing_tackle'][1:3]]
        for n, text in enumerate(options):
            if len(options) == 4:
                top = y + 20 + n * 50
            else:
                top = y + 43 + n * 49
            place(image, (x + 8, top, x + 224, top + 25), text, 19 if n == selected else 17,
                  color=(180, 190, 194), stroke=1, stroke_color=(34, 56, 60), scale=4)
            labels += 1
    save(path, texture, image)

    for region in spec['regions']:
        path = region['resource']
        box = tuple(region['rect'])
        if region.get('erase') == 'badge':
            changes[path] = compile_paper_badge(current(path),region)
            previews[path.replace('/','_')] = Texture(changes[path]).image
            labels += 1
            continue
        texture = texture_for(path, box, region.get('offset', 0))
        image = texture.image.copy()
        if region.get('erase') == 'wood':
            restore_wood(image, box)
        elif region.get('erase') in {'light', 'red'}:
            erase_ink(image, box, region['erase'])
        else:
            background = region.get('background', 'transparent')
            fill = (0, 0, 0, 0) if background == 'transparent' else tuple(background)
            ImageDraw.Draw(image).rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill=fill)
        color = region.get('color', 'white')
        if isinstance(color, list):
            color = tuple(color)
        text_box = tuple(region.get('text_rect', box))
        if not (box[0] <= text_box[0] < text_box[2] <= box[2]
                and box[1] <= text_box[1] < text_box[3] <= box[3]):
            raise ValueError('UI text rectangle escapes its erased region: ' + path)
        place(image, text_box, region['text'], region['size'], color=color,
              stroke=region.get('stroke', 0),
              stroke_color=tuple(region['stroke_color']) if isinstance(region.get('stroke_color'), list)
                  else region.get('stroke_color', 'black'),
              font_name=region.get('font', 'arial.ttf'), scale=4)
        save(path, texture, image)
        labels += 1

    for number, label in enumerate(spec['bottle_caps']):
        path = f'system/submenu/img/okan_{number:02}.tm2.arn'
        texture = Texture(read(path))
        image = texture.image.copy()
        ImageDraw.Draw(image).rectangle((0, 0, image.width - 1, 21), fill=(0, 0, 0, 0))
        place(image, (4, 1, 252, 22), f'{number + 1}. {label}', 18,
              color=(180, 180, 180), stroke=1, stroke_color=(64, 64, 64), scale=4)
        save(path, texture, image)
        labels += 1

    # Repack only the sprite coordinates; keep the BUV order and flags.
    path = 'system/wrestling/img/technique.tm2'
    texture = Texture(read(path))
    record_data = bytearray(read('system/wrestling/img/technique.buv'))
    records = buv(record_data)
    technique = {}
    for entry in catalog:
        for occurrence in entry['occurrences']:
            if occurrence['file'].endswith('/system/wrestling/msg/technique.msg.po'):
                from game_text import location
                _, line = location(occurrence['comment'])
                technique[line] = entry['ru'].replace('{STOP}', '').strip()
    text = [spec['victory']] + [technique[n] for n in range(len(records) - 1)]
    if any(not value for value in text):
        raise ValueError('Battle technique translation missing')
    canvas = Image.new('RGBA', texture.image.size)
    font = ImageFont.truetype(font_path('arialbd.ttf'), 23)
    draw = ImageDraw.Draw(canvas)
    x, y, row_height = 0, 0, 42
    for index, label in enumerate(text):
        width = min(630, max(28, round(draw.multiline_textbbox((0, 0), label, font=font)[2]) + 8))
        if x + width > canvas.width:
            x, y = 0, y + row_height
        if y + row_height > canvas.height:
            raise ValueError('Battle technique atlas overflow')
        place(canvas, (x + 2, y + 2, x + width - 2, y + row_height - 2), label, 23,
              font_name='arialbd.ttf', stroke=1, scale=4)
        struct.pack_into('<4H', record_data, 4 + 12 * index, x, y, width, row_height)
        x += width + 1
        labels += 1
    save(path, texture, canvas)
    changes['system/wrestling/img/technique.buv'] = bytes(record_data)

    folder = ROOT / 'reports/remaining-ui'
    folder.mkdir(parents=True, exist_ok=True)
    for name, image in previews.items():
        path = next((key for key in changes if key.replace('/', '_') == name), None)
        if path and path.endswith('.tm2'):
            try:
                for x, y, w, h, palette, _ in buv(read(path.removesuffix('.tm2') + '.buv')):
                    tex = Texture(changes[path], 0, palette)
                    image.paste(tex.image.crop((x, y, x + w, y + h)), (x, y))
            except (KeyError, ValueError):
                pass
        background = Image.new('RGBA', image.size, (45, 48, 51, 255))
        background.alpha_composite(image)
        background.convert('RGB').save(folder / (name + '.png'))
    report = dict(labels=labels, resources=len(changes), paths=sorted(changes))
    (folder / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return changes, report
