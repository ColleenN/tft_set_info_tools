import gzip
import io
import json
import struct

import pytest
import time_machine
from PIL import Image

from tests.test_riotcdn_archive import FakeBucket, FakeStorage, serve
from tests.unreal_builders import KEY, PakSpec, build_iostore, build_pak, build_texture, build_zen
from tests.unreal_client import SET, build_client, write
from tft_set_info_tools.riotcdn.archive import CaptureDestination, archive
from tft_set_info_tools.riotcdn.icons import capture_icons, upload_icons
from tft_set_info_tools.unreal.assets import ExtractedFiles

PORTRAIT = f"{SET}/Champions/Kalista/T_Kalista_PC"
PORTRAIT_ICON = "tft/plugins/gamefeatures/set_19/content/champions/kalista/t_kalista_pc.png"
SPELL_ICON = "tft/plugins/gamefeatures/set_19/content/champions/kalista/t_kalista_spellicon.png"
RED, BLUE = 0xF800, 0x001F
FOLDER = "snapshots/client-icons/live"
FIRST, SECOND = "2026-12-08T07:00:00+00:00", "2026-12-10T07:00:00+00:00"


def block(color):
    return struct.pack("<HHI", color, color, 0)


def pixel(stored):
    return Image.open(io.BytesIO(gzip.decompress(stored))).convert("RGB").getpixel((0, 0))


def write_portrait(root, color):
    write(root, f"{PORTRAIT}.uasset", build_texture("PF_DXT1", 4, 4, block(color), separate=True))
    write(root, f"{PORTRAIT}.ubulk", block(color))


def upload(root, bucket, icons=(PORTRAIT_ICON,), at=FIRST):
    with time_machine.travel(at, tick=False):
        return upload_icons(ExtractedFiles(root), icons, bucket, FOLDER, {"channel": "live", "revision": "1"})


def test_capture_icons_covers_units_abilities_traits_items_and_shop_charms():
    data = {
        "items": [{"icon": "item.png"}, {"icon": None}],
        "setData": [{
            "traits": [{"icon": "trait.png"}],
            "champions": [{"icon": "pc.png", "squareIcon": "square.png", "tileIcon": None,
                           "ability": {"icon": "spell.png"}}],
            "shopCharms": [{"icon": "charm.png"}, {"icon": None}],
        }],
    }
    assert capture_icons(data) == {"item.png", "trait.png", "pc.png", "square.png", "spell.png", "charm.png"}


def test_icon_is_saved_under_its_path_like_a_mirrored_one(tmp_path):
    write_portrait(tmp_path, RED)
    bucket = FakeBucket()
    assert upload(tmp_path, bucket).saved == 1
    name, = bucket.objects
    assert name == f"{FOLDER}/{PORTRAIT_ICON}/20261208T070000Z_t_kalista_pc.png.gz"
    assert pixel(bucket.objects[name]) == (255, 0, 0)
    assert bucket.metadata[name].keys() == {"channel", "revision", "sha256"}


def test_only_changed_icons_get_a_new_copy(tmp_path):
    write_portrait(tmp_path, RED)
    bucket = FakeBucket()
    upload(tmp_path, bucket)
    again = upload(tmp_path, bucket, at=SECOND)
    assert (again.saved, again.unchanged, len(bucket.objects)) == (0, 1, 1)
    write_portrait(tmp_path, BLUE)
    assert upload(tmp_path, bucket, at=SECOND).saved == 1
    assert pixel(bucket.objects[max(bucket.objects)]) == (0, 0, 255)


def test_icons_without_a_usable_texture_are_reported_and_skipped(tmp_path, caplog):
    write_portrait(tmp_path, RED)
    write(tmp_path, f"{SET}/Champions/Kalista/T_Kalista_SpellIcon.uasset", build_zen(["Sprite"], body=b"sprite"))
    bucket = FakeBucket()
    result = upload(tmp_path, bucket, (PORTRAIT_ICON, SPELL_ICON, "tft/content/gone.png"))
    assert result.saved == 1
    assert result.missing == ["tft/content/gone.png", SPELL_ICON]
    assert "no texture for icon tft/content/gone.png" in caplog.text


@pytest.mark.parametrize("icon_folder", [None, "snapshots/client-icons"])
def test_archive_saves_icons_before_the_capture_that_names_them(tmp_path, icon_folder):
    files = tmp_path / "files"
    build_client(files)
    write_portrait(files, RED)
    paths = {p.relative_to(files).as_posix(): p.read_bytes() for p in files.rglob("*") if p.is_file()}
    disk = tmp_path / "disk"
    disk.mkdir()
    build_iostore(disk / "pakchunk1-WindowsClient.utoc",
                  [(k, v) for k, v in paths.items() if not k.endswith(".locres")], key=KEY, block_size=256)
    for chunk, table in (("pakchunk0", "/Game/"), ("pakchunk1", "/Game_locchunk1/")):
        build_pak(disk / f"{chunk}-WindowsClient.pak",
                  [PakSpec(k, v) for k, v in paths.items() if k.endswith(".locres") and table in k], key=KEY)
    storage = FakeStorage()

    archive(storage, "builds", ["live-NA1"], KEY, http_client=serve(disk),
            capture=CaptureDestination("metadata", "snapshots/cdragon/client", icon_folder))

    record = json.loads(storage.buckets["builds"].objects["live/19.1/6086653/release.json"])
    *icons, capture = storage.buckets["metadata"].order
    assert capture.startswith("snapshots/cdragon/client/")
    if icon_folder is None:
        assert icons == []
        assert record["icons"] is None
    else:
        assert [name.rsplit("/", 1)[0] for name in icons] == [f"{FOLDER}/{PORTRAIT_ICON}"]
        assert record["icons"]["saved"] == 1
        assert SPELL_ICON in record["icons"]["missing"]
