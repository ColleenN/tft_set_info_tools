import json

import httpx
import pytest
import time_machine

from tests.riotcdn_builders import CDN, FakeCdn, FileSpec, build_manifest
from tests.unreal_builders import KEY, PakSpec, build_iostore, build_locres, build_pak
from tests.unreal_client import build_client
from tft_set_info_tools.riotcdn.archive import (
    CaptureDestination, archive, default_selections, latest_release, parse_release,
)
from tft_set_info_tools.scripts.cli import main
from tft_set_info_tools.scripts.unreal import AES_KEY_ENV_VAR
from tft_set_info_tools.unreal import PakFile, select_entries

NOW = "2026-12-08T07:00:00+00:00"
PAKS = "TFT/Content/Paks"
PLUGINS = "TFT/Plugins/GameFeatures"
CLIENT_FILES = [
    (f"{PLUGINS}/Set_19/Content/Champions/Ahri.uasset", b"ahri" * 100),
    (f"{PLUGINS}/Set_19/Content/Audio/A_Music.uasset", b"music header"),
    (f"{PLUGINS}/Set_19/Content/Audio/A_Music.ubulk", b"\x01\x02" * 2000),
    (f"{PLUGINS}/Item_Shared/Content/Item/DA_Deathblade.uasset", b"blade" * 50),
    (f"{PLUGINS}/Arena_Base/Content/Arena.uasset", b"arena" * 400),
]
GAME = build_locres({"": {"ahri_name": "Ahri"}})
CHUNK1 = build_locres({"": {"blade_name": "Deathblade", "ahri_name": "Ahri (Set 19)"}})


def release_payload(revision="6086653", release_id="8A6FDD6373DF104C", recipe="Set19"):
    labels = {
        "riot:revision": {"values": [revision]},
        "Stream": {"values": ["rls-19.1.0"]},
        "riot:artifact_version_id": {"values": [f"rls-19.1.0.{revision}.Set19.Shipping.live"]},
    }
    if recipe:
        labels["BuildRecipesPackage"] = {"values": [recipe]}
    return {"releases": [{
        "release": {"product": "teamfighttactics", "id": release_id, "labels": labels},
        "download": {"url": f"{CDN}/releases/{release_id}.manifest"},
    }]}


class FakeBlob:
    def __init__(self, bucket, name):
        self.bucket = bucket
        self.name = name
        self.metadata = None

    def exists(self):
        return self.name in self.bucket.objects

    def upload_from_filename(self, path, content_type=None):
        with open(path, "rb") as f:
            self.bucket.store(self.name, f.read())
        self.bucket.metadata[self.name] = self.metadata

    def upload_from_string(self, data, content_type=None):
        self.bucket.store(self.name, data.encode() if isinstance(data, str) else data)


class FakeBucket:
    def __init__(self):
        self.objects = {}
        self.order = []
        self.metadata = {}

    def store(self, name, data):
        self.objects[name] = data
        self.order.append(name)

    def blob(self, name):
        return FakeBlob(self, name)


class FakeStorage:
    def __init__(self):
        self.buckets = {}

    def bucket(self, name):
        return self.buckets.setdefault(name, FakeBucket())


@pytest.fixture
def client_paks(tmp_path):
    disk = tmp_path / "client"
    disk.mkdir()
    build_iostore(disk / "pakchunk1-WindowsClient.utoc", CLIENT_FILES, key=KEY, block_size=128)
    build_pak(disk / "pakchunk0-WindowsClient.pak",
              [PakSpec("TFT/Content/Localization/Game/en-US/Game.locres", GAME, method="Zlib", encrypted=True),
               PakSpec("TFT/Content/Localization/Game/de-DE/Game.locres", b"de")], key=KEY)
    build_pak(disk / "pakchunk1-WindowsClient.pak",
              [PakSpec("TFT/Content/Localization/Game_locchunk1/en-US/Game_locchunk1.locres", CHUNK1)], key=KEY)
    return disk


def serve(client_paks):
    built = build_manifest([FileSpec(f"{PAKS}/{p.name}", [p.read_bytes()[i:i + 300]
                                                           for i in range(0, p.stat().st_size, 300)])
                            for p in sorted(client_paks.iterdir())])
    cdn = FakeCdn(built.bundles)
    state = {"payloads": {"live-NA1": release_payload(), "live-KR": release_payload()}, "sieve": []}

    def handler(request):
        if request.url.host == "sieve.services.riotcdn.net":
            state["sieve"].append(request.url)
            version_set = request.url.path.rsplit("/", 1)[-1]
            return httpx.Response(200, json=state["payloads"][version_set])
        if request.url.path.endswith(".manifest"):
            return httpx.Response(200, content=built.data)
        return cdn(request)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    client.state = state
    return client


@pytest.fixture
def http(client_paks):
    return serve(client_paks)


@pytest.fixture
def convertible_http(tmp_path):
    """A CDN serving the converter tests' client, packed into the client's containers."""
    files = tmp_path / "files"
    build_client(files)
    paths = {p.relative_to(files).as_posix(): p.read_bytes() for p in files.rglob("*") if p.is_file()}
    locres = {k: v for k, v in paths.items() if k.endswith(".locres")}
    disk = tmp_path / "convertible"
    disk.mkdir()
    build_iostore(disk / "pakchunk1-WindowsClient.utoc", [(k, v) for k, v in paths.items() if k not in locres],
                  key=KEY, block_size=256)
    build_pak(disk / "pakchunk0-WindowsClient.pak",
              [PakSpec(k, v) for k, v in locres.items() if "/Game/" in k], key=KEY)
    build_pak(disk / "pakchunk1-WindowsClient.pak",
              [PakSpec(k, v) for k, v in locres.items() if "/Game_locchunk1/" in k], key=KEY)
    return serve(disk)


def test_parse_release_reads_the_build_and_set():
    release = parse_release(release_payload(), "live-NA1")
    assert (release.id, release.revision, release.set_number) == ("8A6FDD6373DF104C", "6086653", 19)
    assert release.manifest_url == f"{CDN}/releases/8A6FDD6373DF104C.manifest"
    assert (release.channel, release.patch, release.prefix) == ("live", "19.1", "live/19.1/6086653")


def test_parse_release_wants_one_release_with_a_manifest():
    with pytest.raises(ValueError, match="expected one release"):
        parse_release({"releases": []}, "live-NA1")
    payload = release_payload()
    del payload["releases"][0]["download"]
    with pytest.raises(ValueError, match="no manifest URL"):
        parse_release(payload, "live-NA1")


def test_latest_release_asks_for_the_published_windows_client(http):
    latest_release(http, "live-NA1")
    url, = http.state["sieve"]
    assert url.path == "/api/v1/products/teamfighttactics/version-sets/live-NA1"
    assert dict(url.params) == {"q[artifact_type_id]": "client", "q[platform]": "windows", "q[published]": "true"}


def test_default_selections_name_the_sets_plugins():
    utoc, pak0, pak1 = default_selections(20)
    assert f"{PLUGINS}/Set_20/*" in utoc.include
    assert f"{PLUGINS}/Carousel_Set20/*" in utoc.include
    assert f"{PLUGINS}/Item_Shared/*" in utoc.include
    assert utoc.exclude == ("*/Audio/*.ubulk",)
    assert pak0.include == pak1.include == ("*/en-US/*.locres",)


def test_select_entries_applies_excludes(client_paks):
    pak = PakFile(client_paks / "pakchunk0-WindowsClient.pak", aes_key=KEY)
    assert [e.path for e in select_entries(pak, None, ["*/de-DE/*"])] == [
        "TFT/Content/Localization/Game/en-US/Game.locres"]


@time_machine.travel(NOW, tick=False)
def test_archive_extracts_the_chosen_files_and_writes_the_marker_last(http):
    storage = FakeStorage()
    result = archive(storage, "builds", ["live-NA1"], KEY, http_client=http)
    assert result.archived == ["live/19.1/6086653"]
    bucket = storage.buckets["builds"]
    prefix = "live/19.1/6086653"
    assert sorted(bucket.objects) == sorted([
        f"{prefix}/{PLUGINS}/Set_19/Content/Champions/Ahri.uasset",
        f"{prefix}/{PLUGINS}/Set_19/Content/Audio/A_Music.uasset",
        f"{prefix}/{PLUGINS}/Item_Shared/Content/Item/DA_Deathblade.uasset",
        f"{prefix}/TFT/Content/Localization/Game/en-US/Game.locres",
        f"{prefix}/TFT/Content/Localization/Game_locchunk1/en-US/Game_locchunk1.locres",
        f"{prefix}/strings.en-US.json",
        f"{prefix}/release.json",
    ])
    assert bucket.objects[f"{prefix}/{PLUGINS}/Set_19/Content/Champions/Ahri.uasset"] == b"ahri" * 100
    assert json.loads(bucket.objects[f"{prefix}/strings.en-US.json"]) == {
        "": {"ahri_name": "Ahri (Set 19)", "blade_name": "Deathblade"}}
    assert bucket.order[-1] == f"{prefix}/release.json"
    record = json.loads(bucket.objects[f"{prefix}/release.json"])
    assert record["revision"] == "6086653"
    assert record["set_number"] == 19
    assert record["archived_at"] == NOW
    assert record["uploaded_files"] == 6
    assert record["files"] == {f"{PAKS}/pakchunk1-WindowsClient.utoc": 3, f"{PAKS}/pakchunk0-WindowsClient.pak": 1,
                               f"{PAKS}/pakchunk1-WindowsClient.pak": 1}


def test_an_archived_build_is_skipped_unless_forced(http):
    storage = FakeStorage()
    archive(storage, "builds", ["live-NA1"], KEY, http_client=http)
    uploads = len(storage.buckets["builds"].order)
    assert archive(storage, "builds", ["live-NA1"], KEY, http_client=http).skipped == ["live/19.1/6086653"]
    assert len(storage.buckets["builds"].order) == uploads
    assert archive(storage, "builds", ["live-NA1"], KEY, http_client=http, force=True).archived
    assert len(storage.buckets["builds"].order) == 2 * uploads


def test_a_revision_on_several_version_sets_is_archived_once(http):
    result = archive(FakeStorage(), "builds", ["live-NA1", "live-KR"], KEY, http_client=http)
    assert result.archived == ["live/19.1/6086653"]
    assert result.skipped == []


def test_a_release_without_a_set_needs_one_passed(http):
    http.state["payloads"]["live-NA1"] = release_payload(recipe=None)
    with pytest.raises(ValueError, match="pass --set"):
        archive(FakeStorage(), "builds", ["live-NA1"], KEY, http_client=http)
    assert archive(FakeStorage(), "builds", ["live-NA1"], KEY, http_client=http, set_number=19).archived


def test_cli_archive_needs_a_bucket_and_key(monkeypatch, capsys):
    monkeypatch.delenv("TFT_ARCHIVE_BUCKET", raising=False)
    monkeypatch.delenv(AES_KEY_ENV_VAR, raising=False)
    assert main(["riotcdn", "archive"]) == 1
    assert "missing --bucket or $TFT_ARCHIVE_BUCKET" in capsys.readouterr().err
    monkeypatch.setenv("TFT_ARCHIVE_BUCKET", "builds")
    assert main(["riotcdn", "archive"]) == 1
    assert f"missing ${AES_KEY_ENV_VAR}" in capsys.readouterr().err


def test_cli_extract_excludes(client_paks, capsys, monkeypatch):
    monkeypatch.delenv(AES_KEY_ENV_VAR, raising=False)
    assert main(["unreal", "list", "-k", KEY.hex(), "-p", f"{PLUGINS}/Set_19/*", "-x", "*.ubulk",
                 str(client_paks / "pakchunk1-WindowsClient.utoc")]) == 0
    listed = [line.split()[-1] for line in capsys.readouterr().out.splitlines()]
    assert listed == [f"{PLUGINS}/Set_19/Content/Audio/A_Music.uasset", f"{PLUGINS}/Set_19/Content/Champions/Ahri.uasset"]


@time_machine.travel(NOW, tick=False)
def test_archive_converts_the_build_into_a_capture_for_the_loader(convertible_http):
    import gzip

    storage = FakeStorage()
    result = archive(storage, "builds", ["live-NA1"], KEY, http_client=convertible_http,
                     capture=CaptureDestination("metadata", "snapshots/cdragon/client"))
    assert result.archived == ["live/19.1/6086653"]
    captures = storage.buckets["metadata"]
    name, = captures.objects
    assert name == "snapshots/cdragon/client/20261208T070000Z_en_us.json.gz"
    assert captures.metadata[name] | {"sha256": None, "size-bytes": None} == {
        "mirror-target": "client-extract",
        "source-url": f"{CDN}/releases/8A6FDD6373DF104C.manifest",
        "captured-at": "2026-12-08T07:00:00Z",
        "sha256": None,
        "size-bytes": None,
        "channel": "live",
        "cdragon-version": "19.1.6086653+rls-19.1.0.6086653",
        "cdragon-status": "2026-12-08T07:00:00Z done",
    }
    data = json.loads(gzip.decompress(captures.objects[name]))
    assert data["build"] == "rls-19.1.0.6086653"
    assert {i["apiName"]: i["tags"] for i in data["items"]}["DA_Deathblade"] == ["{7ea41d13}"]
    record = json.loads(storage.buckets["builds"].objects["live/19.1/6086653/release.json"])
    assert record["capture"] == f"gs://metadata/{name}"


def test_archive_without_a_capture_destination_converts_nothing(http):
    storage = FakeStorage()
    archive(storage, "builds", ["live-NA1"], KEY, http_client=http)
    assert set(storage.buckets) == {"builds"}
    assert json.loads(storage.buckets["builds"].objects["live/19.1/6086653/release.json"])["capture"] is None
