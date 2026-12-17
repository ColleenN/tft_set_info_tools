import gzip
import json

import pytest
import time_machine

from tests.test_riotcdn_archive import FakeStorage
from tests.test_riotcdn_icons import PORTRAIT, PORTRAIT_ICON, RED, pixel, write_portrait
from tft_set_info_tools.riotcdn.archived_icons import save_archived_icons
from tft_set_info_tools.riotcdn.reconvert import ReconvertError
from tft_set_info_tools.scripts.cli import main

PREFIX = "live/19.2/6133309"
CAPTURE = "snapshots/cdragon/client/20261211T200000Z_en_us.json.gz"


def archived_build(tmp_path, capture=f"gs://metadata/{CAPTURE}"):
    storage = FakeStorage()
    builds = storage.bucket("builds")
    write_portrait(tmp_path, RED)
    for path in (f"{PORTRAIT}.uasset", f"{PORTRAIT}.ubulk"):
        builds.store(f"{PREFIX}/{path}", (tmp_path / path).read_bytes())
    builds.store(f"{PREFIX}/{PORTRAIT}_Unused.uasset", b"not in the capture")
    builds.store(f"{PREFIX}/release.json", json.dumps({
        "id": "A", "version_set": "live-NA1", "revision": "6133309", "manifest_url": "https://cdn/a.manifest",
        "stream": "rls-19.2.0", "set_number": 19, "capture": capture}).encode())
    data = {"items": [], "setData": [{"traits": [], "champions": [{"icon": PORTRAIT_ICON}]}]}
    storage.bucket("metadata").store(CAPTURE, gzip.compress(json.dumps(data).encode()))
    return storage


@time_machine.travel("2026-12-17T07:00:00+00:00", tick=False)
def test_saves_the_captures_icons_from_the_archive(tmp_path):
    storage = archived_build(tmp_path)
    result = save_archived_icons(storage, "builds", "live", "6133309", "snapshots/client-icons")
    assert (result.saved, result.missing) == (1, [])
    saved = storage.bucket("metadata").objects[
        f"snapshots/client-icons/live/{PORTRAIT_ICON}/20261217T070000Z_t_kalista_pc.png.gz"]
    assert pixel(saved) == (255, 0, 0)


def test_uses_the_captures_of_this_build_newest_first(tmp_path):
    storage = archived_build(tmp_path)
    captures = storage.bucket("metadata")

    def add_capture(name, icon, revision, channel="live"):
        data = {"items": [{"icon": icon}], "setData": []}
        captures.store(f"snapshots/cdragon/client/{name}_en_us.json.gz", gzip.compress(json.dumps(data).encode()))
        captures.metadata[f"snapshots/cdragon/client/{name}_en_us.json.gz"] = {
            "channel": channel, "cdragon-version": f"19.2.{revision}+rls-19.2.0.{revision}"}

    captures.metadata[CAPTURE] = {"channel": "live", "cdragon-version": "19.2.6133309+rls-19.2.0.6133309"}
    add_capture("20261217T060000Z", "tft/reconverted.png", 6133309)
    add_capture("20261218T060000Z", "tft/later_build.png", 6140000)
    add_capture("20261218T070000Z", "tft/pbe.png", 6133309, channel="pbe")

    result = save_archived_icons(storage, "builds", "live", "6133309", "snapshots/client-icons")
    assert (result.saved, result.missing) == (0, ["tft/reconverted.png"])


def test_needs_an_archived_build_with_a_capture(tmp_path):
    with pytest.raises(ReconvertError, match="no archived live build 1"):
        save_archived_icons(FakeStorage(), "builds", "live", "1", "icons")
    with pytest.raises(ValueError, match="without a capture"):
        save_archived_icons(archived_build(tmp_path, capture=None), "builds", "live", "6133309", "icons")


def test_cli_icons_needs_a_bucket_and_folder(monkeypatch, capsys):
    for var in ("TFT_ARCHIVE_BUCKET", "TFT_ARCHIVE_ICON_FOLDER"):
        monkeypatch.delenv(var, raising=False)
    assert main(["riotcdn", "icons", "--revision", "6133309"]) != 0
    error = capsys.readouterr().err
    assert "--bucket or $TFT_ARCHIVE_BUCKET" in error
    assert "--icon-folder or $TFT_ARCHIVE_ICON_FOLDER" in error
