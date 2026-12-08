import httpx
import pytest

from tests.riotcdn_builders import CDN, FakeCdn, FileSpec, build_manifest
from tests.unreal_builders import KEY, PakSpec, build_iostore, build_pak
from tft_set_info_tools.riotcdn import parse_manifest
from tft_set_info_tools.riotcdn.remote import BundleFetcher, ManifestOpener
from tft_set_info_tools.scripts.cli import main
from tft_set_info_tools.scripts.unreal import AES_KEY_ENV_VAR

PAKS = "TFT/Content/Paks"
SET_FILES = [(f"TFT/Plugins/GameFeatures/Set_19/Content/unit{i}.uasset", bytes([i]) * (400 + 31 * i)) for i in range(8)]
AUDIO = [(f"TFT/Plugins/GameFeatures/Set_19/Content/Audio/sound{i}.uasset",
          bytes((i * 7 + j * 13 + j // 251) % 251 for j in range(3000))) for i in range(6)]
LOCRES = b"locres-en" * 30


def chunked(data: bytes, size: int = 256) -> list[bytes]:
    return [data[i:i + size] for i in range(0, len(data), size)]


@pytest.fixture(autouse=True)
def no_key_in_env(monkeypatch):
    monkeypatch.delenv(AES_KEY_ENV_VAR, raising=False)


@pytest.fixture
def release(tmp_path):
    disk = tmp_path / "client"
    disk.mkdir()
    build_iostore(disk / "pakchunk1-WindowsClient.utoc", SET_FILES + AUDIO, key=KEY, compress=False, block_size=128)
    build_pak(disk / "pakchunk0-WindowsClient.pak",
              [PakSpec("TFT/Content/Localization/Game/en-US/Game.locres", LOCRES, method="Zlib", encrypted=True),
               PakSpec("TFT/Content/Localization/Game/de-DE/Game.locres", b"de" * 500)],
              key=KEY, block_size=128)
    specs = [FileSpec(f"{PAKS}/{p.name}", chunked(p.read_bytes())) for p in sorted(disk.iterdir())]
    built = build_manifest(specs, chunks_per_bundle=8)
    manifest = tmp_path / "release.manifest"
    manifest.write_bytes(built.data)
    return manifest, FakeCdn(built.bundles)


@pytest.fixture
def client(release, monkeypatch):
    client = httpx.Client(transport=httpx.MockTransport(release[1]))
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: client)
    return client


def test_opener_serves_manifest_paths_and_rejects_others(release, client):
    manifest, _ = release
    opener = ManifestOpener(parse_manifest(manifest.read_bytes()), BundleFetcher(CDN, client=client))
    with opener(f"{PAKS}/pakchunk1-WindowsClient.utoc") as f:
        assert f.read(16) == b"-==--==--==--==-"
    with opener(f"{PAKS}\\pakchunk1-WindowsClient.utoc") as f:
        assert f.read(16) == b"-==--==--==--==-"
    with pytest.raises(FileNotFoundError, match="no file in the release manifest"):
        opener(f"{PAKS}/pakchunk9-WindowsClient.utoc")


def test_reopening_a_file_reuses_its_chunks(release, client):
    manifest, cdn = release
    opener = ManifestOpener(parse_manifest(manifest.read_bytes()), BundleFetcher(CDN, client=client))
    with opener(f"{PAKS}/pakchunk1-WindowsClient.ucas") as f:
        first = f.read()
    requests = len(cdn.requested)
    with opener(f"{PAKS}/pakchunk1-WindowsClient.ucas") as f:
        assert f.read() == first
    assert len(cdn.requested) == requests


def test_extract_from_a_manifest_fetches_only_what_it_extracts(release, client, tmp_path, capsys, monkeypatch):
    manifest, _ = release
    fetched = []
    original = BundleFetcher.fetch

    def recording_fetch(self, chunks):
        chunks = list(chunks)
        fetched.extend(c.id for c in chunks)
        return original(self, chunks)

    monkeypatch.setattr(BundleFetcher, "fetch", recording_fetch)
    out = tmp_path / "out"
    args = ["unreal", "extract", "-m", str(manifest), "--cdn", CDN, "-k", KEY.hex(), "-o", str(out),
            "-p", "*/Set_19/Content/unit*", f"{PAKS}/pakchunk1-WindowsClient.utoc"]
    assert main(args) == 0
    content = out / "TFT/Plugins/GameFeatures/Set_19/Content"
    assert sorted(p.name for p in content.iterdir()) == [f"unit{i}.uasset" for i in range(8)]
    assert (content / "unit5.uasset").read_bytes() == SET_FILES[5][1]
    assert "fetched 8 files' data in" in capsys.readouterr().err

    ucas, = parse_manifest(manifest.read_bytes()).find("*.ucas")
    ucas_chunks = {c.id for c in ucas.chunks}
    fetched_ucas = ucas_chunks & set(fetched)
    set_bytes = sum(len(data) for _, data in SET_FILES)
    assert 0 < len(fetched_ucas) <= set_bytes // 256 + 2
    assert len(ucas_chunks) > 60


def test_extract_a_pak_from_a_manifest(release, client, tmp_path):
    manifest, _ = release
    out = tmp_path / "out"
    assert main(["unreal", "extract", "-m", str(manifest), "--cdn", CDN, "-k", KEY.hex(), "-o", str(out),
                 "-p", "*/en-US/*.locres", f"{PAKS}/pakchunk0-WindowsClient.pak"]) == 0
    assert (out / "TFT/Content/Localization/Game/en-US/Game.locres").read_bytes() == LOCRES
    assert not (out / "TFT/Content/Localization/Game/de-DE").exists()


def test_list_from_a_manifest(release, client, capsys):
    manifest, _ = release
    assert main(["unreal", "list", "-m", str(manifest), "--cdn", CDN, "-k", KEY.hex(),
                 "-p", "*/Audio/*", f"{PAKS}/pakchunk1-WindowsClient.utoc"]) == 0
    assert len(capsys.readouterr().out.splitlines()) == 6


def test_extract_defaults_to_a_folder_named_after_the_container(release, client, tmp_path, monkeypatch):
    manifest, _ = release
    monkeypatch.chdir(tmp_path)
    assert main(["unreal", "extract", "-m", str(manifest), "--cdn", CDN, "-k", KEY.hex(),
                 "-p", "*/unit0.*", f"{PAKS}/pakchunk1-WindowsClient.utoc"]) == 0
    assert (tmp_path / "pakchunk1-WindowsClient/TFT/Plugins/GameFeatures/Set_19/Content/unit0.uasset").exists()
