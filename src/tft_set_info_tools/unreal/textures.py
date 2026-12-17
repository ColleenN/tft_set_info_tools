"""Decode cooked textures (`T_*.uasset`) to images.

A texture's body holds its size, its pixel format's name, its mip count, then
its mips from largest to smallest. Each mip is an index into the package's bulk
data map, its pixels if they're stored inline, and its own size.
"""

from __future__ import annotations

import io
import re
import struct
from collections.abc import Callable
from typing import TYPE_CHECKING

from tft_set_info_tools.unreal.zen import ZenPackage

if TYPE_CHECKING:
    from PIL import Image

BLOCK_COMPRESSION = {"PF_DXT1": 1, "PF_DXT5": 3, "PF_BC7": 7}
"""Pixel formats by the number of the BC format they are."""

# The format's FString, the first mip stored, the mip count, then the first mip's bulk data index.
PIXEL_FORMAT = re.compile(rb"(?s)(.{4})(PF_\w+)\x00.{4}(.{4})(.{4})")


class TextureError(ValueError):
    """The package isn't a texture, or is one this can't decode."""


def decode_texture(data: bytes, read_bulk: Callable[[], bytes]) -> Image.Image:
    """The largest mip of a texture package, as an RGBA image.

    `read_bulk` returns the contents of the package's .ubulk file. It's only
    called when the mip is stored there.
    """
    from PIL import Image

    package = ZenPackage(data)
    body = package.body
    match = next((m for m in PIXEL_FORMAT.finditer(body) if struct.unpack("<i", m[1])[0] == len(m[2]) + 1), None)
    if match is None:
        raise TextureError("no pixel format: not a texture")
    pixel_format = match[2].decode()
    mips, index = struct.unpack("<II", match[3] + match[4])
    if not mips:
        raise TextureError("the texture has no mips")
    try:
        bulk = package.bulk_data()[index]
        if bulk.optional:
            raise TextureError("the largest mip is in a .uptnl file")
        if bulk.separate:
            pixels, size_at = read_bulk()[bulk.offset:bulk.offset + bulk.size], match.end()
        else:
            pixels, size_at = body[bulk.offset:bulk.offset + bulk.size], match.end() + bulk.size
        size = struct.unpack_from("<II", body, size_at)
    except (struct.error, IndexError) as exc:
        raise TextureError(f"unreadable mip: {exc}") from exc
    try:
        if pixel_format == "PF_B8G8R8A8":
            return Image.frombytes("RGBA", size, pixels, "raw", "BGRA")
        if pixel_format in BLOCK_COMPRESSION:
            return Image.frombytes("RGBA", size, pixels, "bcn", BLOCK_COMPRESSION[pixel_format])
    except ValueError as exc:
        raise TextureError(f"{pixel_format} pixels don't fit {size[0]}x{size[1]}: {exc}") from exc
    raise TextureError(f"unsupported pixel format: {pixel_format}")


def to_png(image: Image.Image) -> bytes:
    """The image as a PNG, without its alpha channel if it's fully opaque."""
    if image.getchannel("A").getextrema()[0] == 255:
        image = image.convert("RGB")
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()
