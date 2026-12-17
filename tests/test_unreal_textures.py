import io
import struct

import pytest
from PIL import Image

from tests.unreal_builders import build_texture, build_zen
from tft_set_info_tools.unreal.textures import TextureError, decode_texture, to_png
from tft_set_info_tools.unreal.zen import ZenPackage

RED_BLOCK = struct.pack("<HHI", 0xF800, 0xF800, 0)
HALF_ALPHA = bytes([128, 128]) + b"\0" * 6


def bc7_block(red, green, blue, alpha):
    """A solid mode 6 block; channels must be even, since the shared low bit is 0."""
    bits, at = 1 << 6, 7
    for value in (red, green, blue, alpha):
        for _ in range(2):
            bits |= (value >> 1) << at
            at += 7
    return bits.to_bytes(16, "little")


def no_bulk():
    raise AssertionError("the .ubulk file shouldn't be read")


def colors(image):
    return {color for _, color in image.getcolors()}


@pytest.mark.parametrize("pixel_format, block, color", [
    ("PF_DXT1", RED_BLOCK, (255, 0, 0, 255)),
    ("PF_DXT5", HALF_ALPHA + RED_BLOCK, (255, 0, 0, 128)),
    ("PF_BC7", bc7_block(200, 100, 50, 128), (200, 100, 50, 128)),
])
def test_block_compressed_textures(pixel_format, block, color):
    image = decode_texture(build_texture(pixel_format, 8, 4, block * 2), no_bulk)
    assert image.size == (8, 4)
    assert colors(image) == {color}


def test_uncompressed_texture_keeps_its_pixel_order():
    pixels = bytes([3, 2, 1, 255, 6, 5, 4, 0])
    image = decode_texture(build_texture("PF_B8G8R8A8", 2, 1, pixels), no_bulk)
    assert [image.getpixel((x, 0)) for x in (0, 1)] == [(1, 2, 3, 255), (4, 5, 6, 0)]


def test_mip_in_the_ubulk_file():
    data = build_texture("PF_DXT1", 4, 4, RED_BLOCK, separate=True)
    assert colors(decode_texture(data, lambda: RED_BLOCK + b"smaller mips")) == {(255, 0, 0, 255)}


def test_size_is_the_stored_mips_when_the_largest_was_stripped():
    data = build_texture("PF_DXT1", 4, 4, RED_BLOCK, first_mip=1)
    assert decode_texture(data, no_bulk).size == (4, 4)


@pytest.mark.parametrize("data, error", [
    (build_zen(["PF_DXT1"], body=b"sprite" * 10), "not a texture"),
    (build_texture("PF_FloatRGBA", 1, 1, b"\0" * 8), "unsupported pixel format: PF_FloatRGBA"),
    (build_texture("PF_DXT1", 8, 8, RED_BLOCK), "don't fit 8x8"),
    (build_texture("PF_DXT1", 4, 4, RED_BLOCK, separate=True, flags=0x10D01), "uptnl"),
])
def test_undecodable_packages(data, error):
    with pytest.raises(TextureError, match=error):
        decode_texture(data, no_bulk)


@pytest.mark.parametrize("alpha, mode", [(255, "RGB"), (254, "RGBA")])
def test_png_keeps_alpha_only_when_it_is_used(alpha, mode):
    png = Image.open(io.BytesIO(to_png(Image.new("RGBA", (2, 2), (10, 20, 30, alpha)))))
    assert (png.format, png.mode) == ("PNG", mode)
    assert png.convert("RGBA").getpixel((0, 0)) == (10, 20, 30, alpha)


@pytest.mark.parametrize("versioning", [False, True])
def test_bulk_data_map(versioning):
    data = build_zen(["None"], ["/Set_19/DA_Other"], versioning=versioning, bulk=[(113, 8, 0x48), (0, 64, 0x10501)])
    package = ZenPackage(data)
    assert package.imported_packages == ["/Set_19/DA_Other"]
    assert [(b.offset, b.size, b.separate) for b in package.bulk_data()] == [(113, 8, False), (0, 64, True)]
