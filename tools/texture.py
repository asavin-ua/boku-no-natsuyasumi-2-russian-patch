"""Bounded TIM2 reader/writer for native PS2 text atlases; keep palette and headers."""
import struct

import numpy as np
from PIL import Image


class Texture:
    def __init__(self, data, offset=0, palette_index=0):
        self.data = data
        self.offset = offset
        if data[offset:offset + 4] != b'TIM2':
            raise ValueError('Missing TIM2 header')
        picture = offset + (128 if data[offset + 5] == 1 else 16)
        total, palette_size, pixel_size, header_size, colors = struct.unpack_from('<IIIHH', data, picture)
        self.format = data[picture + 19]
        clut_format = data[picture + 18]
        self.width, self.height = struct.unpack_from('<HH', data, picture + 20)
        self.start = picture + header_size
        self.pixel_size = pixel_size
        if not self.width or not self.height or self.start + pixel_size + palette_size > len(data):
            raise ValueError('TIM2 bounds exceed resource')
        count = self.width * self.height
        packed = np.frombuffer(data[self.start:self.start + pixel_size], dtype=np.uint8)
        if self.format == 3 and not palette_size:
            self.palette = None
            self.indices = None
            rgba = packed[:count * 4].reshape(self.height, self.width, 4).copy()
            rgba[:, :, 3] = np.minimum(rgba[:, :, 3].astype(int) * 2, 255)
            self.image = Image.fromarray(rgba)
            return
        if self.format == 4:
            self.indices = np.stack((packed & 15, packed >> 4), axis=1).reshape(-1)[:count].reshape(self.height, self.width).copy()
        elif self.format == 5:
            self.indices = packed[:count].reshape(self.height, self.width).copy()
        else:
            raise ValueError('Unsupported indexed TIM2 format ' + str(self.format))
        if clut_format & 0x7f != 3:
            raise ValueError('Unsupported CLUT format')
        palette_start = self.start + pixel_size + palette_index * (256 if self.format == 4 else colors * 4)
        palette = np.frombuffer(data[palette_start:palette_start + colors * 4], dtype=np.uint8).reshape(colors, 4).copy()
        if not clut_format & 128 and self.format == 5:
            order = np.arange(colors)
            for i in range(colors):
                if i % 32 in range(8, 16):
                    order[i] = i + 8
                elif i % 32 in range(16, 24):
                    order[i] = i - 8
            palette = palette[order]
        palette[:, 3] = np.minimum(palette[:, 3].astype(int) * 2, 255)
        self.palette = palette
        self.image = Image.fromarray(palette[self.indices])

    def encode(self, image, alpha_only=False, preserve_alpha=False):
        image = image.convert('RGBA')
        if image.size != self.image.size:
            raise ValueError('Texture dimensions changed')
        edited = np.array(image)
        original = np.array(self.image)
        changed = np.any(edited != original, axis=2)
        if self.palette is None:
            rgba = np.frombuffer(self.data[self.start:self.start + self.pixel_size], dtype=np.uint8).reshape(self.height, self.width, 4).copy()
            replacement = edited.copy()
            replacement[:, :, 3] = (replacement[:, :, 3].astype(int) + 1) // 2
            if preserve_alpha:
                replacement[:, :, 3] = rgba[:, :, 3]
            rgba[changed] = replacement[changed]
            result = bytearray(self.data)
            result[self.start:self.start + self.pixel_size] = rgba.tobytes()
            return bytes(result)
        indices = self.indices.copy()
        pixels = edited[changed].astype(np.int32)
        # Quantize changed pixels only, with alpha-weighted RGB to ignore invisible color.
        palette = self.palette.astype(np.int32).copy()
        palette[:, :3] = palette[:, :3] * palette[:, 3:4] // 255
        for start in range(0, len(pixels), 4096):
            block = pixels[start:start + 4096].copy()
            block[:, :3] = block[:, :3] * block[:, 3:4] // 255
            if alpha_only:
                distances = (block[:, None, 3] - palette[None, :, 3]) ** 2
            else:
                distances = ((block[:, None, :] - palette[None, :, :]) ** 2).sum(axis=2)
            if preserve_alpha:
                matching_alpha = block[:, None, 3] == palette[None, :, 3]
                if not np.all(matching_alpha.any(axis=1)):
                    raise ValueError('No palette entry preserves requested alpha')
                distances[~matching_alpha] = np.iinfo(np.int32).max
            pixels[start:start + len(block), 0] = np.argmin(distances, axis=1)
        if len(pixels):
            indices[changed] = pixels[:, 0].astype(np.uint8)
        flat = indices.reshape(-1)
        packed = (flat[::2] | flat[1::2] << 4).tobytes() if self.format == 4 else flat.tobytes()
        result = bytearray(self.data)
        result[self.start:self.start + len(packed)] = packed
        return bytes(result)


def find_textures(data):
    cursor = 0
    while True:
        offset = data.find(b'TIM2', cursor)
        if offset < 0:
            return
        cursor = offset + 4
        try:
            texture = Texture(data, offset)
        except (ValueError, struct.error):
            continue
        yield offset, texture
