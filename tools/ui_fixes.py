"""Fix readability and missing specimen-box hints in their native sprite regions."""
from pathlib import Path
import json

import numpy as np
from PIL import Image

from texture import Texture
from ui_graphics import place, restore_wood, text_tile

ROOT = Path(__file__).resolve().parents[1]


def render_take(image, spec, text, native_image):
    """Fit the caption into a slightly widened native wooden insect silhouette."""
    result = image.copy()
    native = native_image.crop(tuple(spec['sprite']))
    restore_wood(native, tuple(spec['erase_bounds']))
    x, y, right, bottom = spec['destination_bounds']
    resized = native.crop(tuple(spec['source_crop'])).resize(
        (right - x, bottom - y), Image.Resampling.LANCZOS)
    background = Image.new('RGBA', native.size)
    background.paste(resized, (x, y))
    # Reject a layout whose ink would reach transparent holes in the wood.
    left, top, right, bottom = spec['text_bounds']
    tile = text_tile((right - left, bottom - top), text, spec['font_size'],
                     color=tuple(spec['ink']), font_name='ARIALNB.TTF', scale=4)
    ink = np.asarray(tile)[:, :, 3] > 16
    wood_alpha = np.asarray(background)[top:bottom, left:right, 3]
    if np.any(wood_alpha[ink] < 245):
        raise ValueError('Take text reaches the native silhouette edge')
    alpha = background.getchannel('A')
    background.alpha_composite(tile, (left, top))
    background.putalpha(alpha)
    result.paste(background, tuple(spec['sprite'][:2]))
    return result


def clear_gradient(image, box):
    """Interpolate clean side columns, retaining horizontal seams and blue shading."""
    x, y, right, bottom = box
    original = np.asarray(image)
    left = original[y:bottom, x - 1].astype(float)
    edge = original[y:bottom, right].astype(float)
    weights = (np.arange(right - x) + 1)[None, :, None] / (right - x + 1)
    patch = np.rint(left[:, None] * (1 - weights) + edge[:, None] * weights).astype('uint8')
    image.paste(Image.fromarray(patch), (x, y))


def unchanged_outside(before, after, boxes):
    mask = np.ones(before.shape[:2], dtype=bool)
    for x, y, right, bottom in boxes:
        mask[y:bottom, x:right] = False
    return np.array_equal(before[mask], after[mask])


def compile_ui_fixes(read, read_native):
    spec = json.loads((ROOT / 'sources/ui-fixes.json').read_text(encoding='utf-8'))
    ui = json.loads((ROOT / 'sources/ui.json').read_text(encoding='utf-8'))
    changes, previews = {}, {}
    path = 'system/submenu/img/a_kicon.tm2'
    data = read(path)
    texture = Texture(data)
    native = Texture(read_native(path))
    if native.image.size != texture.image.size:
        raise ValueError('Native wooden button atlas dimensions changed')
    image = render_take(texture.image, spec['take_button'], ui['wood_signs'][2], native.image)
    encoded = texture.encode(image)
    decoded = Texture(encoded)
    if not unchanged_outside(texture.indices, decoded.indices, [spec['take_button']['sprite']]):
        raise ValueError('Take button changed another sprite')
    desired_alpha = np.asarray(image)[:80, :88, 3]
    actual_alpha = np.asarray(decoded.image)[:80, :88, 3]
    if np.any(actual_alpha[desired_alpha == 0] != 0):
        raise ValueError('Wooden button gained an opaque background')
    left, top, right, bottom = spec['take_button']['text_bounds']
    ink = np.asarray(text_tile((right-left, bottom-top), ui['wood_signs'][2],
                              spec['take_button']['font_size'], font_name='ARIALNB.TTF', scale=4))[:, :, 3] > 16
    if np.any(actual_alpha[top:bottom, left:right][ink] < 245):
        raise ValueError('Encoded wooden button has transparent lettering')
    changes[path] = encoded
    previews['take-button.png'] = decoded.image.crop((0, 0, 88, 80))

    path = 'system/submenu/img/insect_base.tm2'
    data = read(path)
    texture = Texture(data, 0, 3)
    image = texture.image.copy()
    boxes = []
    for hint in spec['collection_hints']:
        box = tuple(hint['bounds'])
        clear_gradient(image, box)
        place(image, box, hint['text'], hint['font_size'], color='white',
              stroke=1, stroke_color=(25, 40, 59), scale=4)
        boxes.append(box)
    encoded = texture.encode(image)
    decoded = Texture(encoded, 0, 3)
    if not unchanged_outside(texture.indices, decoded.indices, boxes):
        raise ValueError('Collection hints changed panel, icons or other sprites')
    changes[path] = encoded
    previews['collection-hints.png'] = decoded.image.crop((192, 480, 288, 672))
    folder = ROOT / 'reports/take-review'
    folder.mkdir(parents=True, exist_ok=True)
    for name, image in previews.items():
        background = Image.new('RGBA', image.size, (45, 48, 51, 255))
        background.alpha_composite(image)
        background.resize((image.width * 3, image.height * 3), Image.Resampling.NEAREST).save(folder / name)
    report = dict(take_button_style='native-wood', take_scale_x=86 / 78,
                  take_text_inside_wood=True,
                  collection_hints=len(boxes), unchanged_other_indices=True,
                  resources=sorted(changes))
    return changes, report
