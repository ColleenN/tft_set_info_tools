import pyzstd
import pytest

from tests.riotcdn_builders import FileSpec, build_manifest
from tft_set_info_tools.riotcdn import parse_manifest
from tft_set_info_tools.scripts.cli import main

FILES = [
    FileSpec("TFT/Content/Paks/pakchunk0-WindowsClient.pak", [b"pak0" * 50, b"tail"]),
    FileSpec("TFT/Content/Paks/pakchunk1-WindowsClient.utoc", [b"toc" * 30]),
    FileSpec("TFT/Content/Paks/pakchunk1-WindowsClient.ucas", [b"a" * 300, b"b" * 200, b"c" * 10]),
    FileSpec("TFT.exe", [b"MZ" + b"\0" * 40]),
]


@pytest.fixture
def built():
    return build_manifest(FILES)


def test_reads_paths_sizes_and_id(built):
    manifest = parse_manifest(built.data)
    assert manifest.id == 0xB3A88233405EEA7D
    assert [(f.path, f.size) for f in manifest.files] == [
        ("TFT/Content/Paks/pakchunk0-WindowsClient.pak", 204),
        ("TFT/Content/Paks/pakchunk1-WindowsClient.utoc", 90),
        ("TFT/Content/Paks/pakchunk1-WindowsClient.ucas", 510),
        ("TFT.exe", 42),
    ]


def test_chunks_locate_each_files_data_in_its_bundles(built):
    for spec, f in zip(FILES, parse_manifest(built.data).files):
        assert [c.id for c in f.chunks] == built.chunk_ids[spec.path]
        data = b"".join(
            pyzstd.decompress(built.bundles[c.bundle_id][c.offset:c.offset + c.compressed_size])
            for c in f.chunks
        )
        assert data == b"".join(spec.chunks)
        assert [c.size for c in f.chunks] == [len(p) for p in spec.chunks]


def test_reads_a_body_split_across_many_zstd_frames():
    built = build_manifest(FILES, frame_size=16)
    assert len(parse_manifest(built.data).files) == 4


def test_find_matches_shell_patterns(built):
    manifest = parse_manifest(built.data)
    assert [f.path for f in manifest.find("*/pakchunk1-*", "*.exe")] == [
        "TFT/Content/Paks/pakchunk1-WindowsClient.utoc",
        "TFT/Content/Paks/pakchunk1-WindowsClient.ucas",
        "TFT.exe",
    ]


def test_size_comes_from_the_chunks_not_the_size_field():
    built = build_manifest(FILES, file_size_field=7)
    assert [f.size for f in parse_manifest(built.data).files] == [204, 90, 510, 42]


def test_reads_symlinks():
    built = build_manifest([FileSpec("Game/current", [], link="Game/v2")])
    f, = parse_manifest(built.data).files
    assert (f.path, f.size, f.chunks, f.link) == ("Game/current", 0, (), "Game/v2")


def test_rejects_a_file_that_is_not_a_manifest():
    with pytest.raises(ValueError, match="RMAN header"):
        parse_manifest(b"<html>Access Denied</html>")


def test_rejects_a_body_whose_size_disagrees_with_the_header():
    built = build_manifest(FILES, body_size=12345)
    with pytest.raises(ValueError, match="header says 12345"):
        parse_manifest(built.data)


def test_cli_lists_matching_files_sorted(built, tmp_path, capsys):
    path = tmp_path / "B3A88233405EEA7D.manifest"
    path.write_bytes(built.data)
    assert main(["riotcdn", "list", "-p", "*/Paks/*", str(path)]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "         204 TFT/Content/Paks/pakchunk0-WindowsClient.pak",
        "         510 TFT/Content/Paks/pakchunk1-WindowsClient.ucas",
        "          90 TFT/Content/Paks/pakchunk1-WindowsClient.utoc",
    ]


def test_cli_reports_a_missing_manifest_file(tmp_path, capsys):
    assert main(["riotcdn", "list", str(tmp_path / "missing.manifest")]) == 1
    assert "manifest file not found" in capsys.readouterr().err
