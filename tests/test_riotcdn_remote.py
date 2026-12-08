import io
import re

import httpx
import pytest

from tests.riotcdn_builders import FileSpec, build_manifest
from tft_set_info_tools.riotcdn import parse_manifest
from tft_set_info_tools.riotcdn.remote import (
    BundleFetcher, RemoteFile, cdn_from_manifest_url, download, merge_spans, split_multipart,
)
from tft_set_info_tools.scripts.cli import main

CDN = "https://cdn.test/channels/public"
SHARED = b"shared-block" * 20
UCAS = [bytes([i]) * (300 + 17 * i) for i in range(12)] + [SHARED]
FILES = [
    FileSpec("TFT/Content/Paks/pakchunk1-WindowsClient.utoc", [b"-==--==--==--==-" + b"t" * 80]),
    FileSpec("TFT/Content/Paks/pakchunk1-WindowsClient.ucas", UCAS + [SHARED]),
    FileSpec("TFT/Content/Paks/pakchunk0-WindowsClient.pak", [SHARED, b"pak" * 40]),
]


class FakeCdn:
    """Serves bundles like CloudFront: one range, several ranges as multipart, or the whole file."""

    def __init__(self, bundles, honor_ranges=True):
        self.bundles = {f"/channels/public/bundles/{k:016X}.bundle": v for k, v in bundles.items()}
        self.honor_ranges = honor_ranges
        self.ranges = []
        self.requested = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = self.bundles.get(request.url.path)
        if body is None:
            return httpx.Response(404)
        header = request.headers.get("range")
        if not header or not self.honor_ranges:
            return httpx.Response(200, content=body)
        spans = [tuple(map(int, r.split("-"))) for r in header.removeprefix("bytes=").split(",")]
        self.ranges.append(spans)
        self.requested.extend((request.url.path, span) for span in spans)
        if len(spans) == 1:
            start, last = spans[0]
            return httpx.Response(206, content=body[start:last + 1],
                                  headers={"content-range": f"bytes {start}-{last}/{len(body)}"})
        out = b""
        for start, last in spans:
            out += (b"\r\n--B0UND\r\nContent-Type: application/octet-stream\r\n"
                    + f"Content-Range: bytes {start}-{last}/{len(body)}\r\n\r\n".encode() + body[start:last + 1])
        out += b"\r\n--B0UND--\r\n"
        return httpx.Response(206, content=out, headers={"content-type": "multipart/byteranges; boundary=B0UND"})


@pytest.fixture
def built():
    return build_manifest(FILES, chunks_per_bundle=4)


@pytest.fixture
def cdn(built):
    return FakeCdn(built.bundles)


def make_fetcher(cdn, **kwargs):
    return BundleFetcher(CDN, client=httpx.Client(transport=httpx.MockTransport(cdn)), workers=2, **kwargs)


def ucas(built):
    return parse_manifest(built.data).find("*.ucas")[0]


def test_cdn_from_manifest_url():
    url = "https://teamfighttactics.secure.dyn.riotcdn.net/channels/public/releases/14AD70F774AB6938.manifest"
    assert cdn_from_manifest_url(url) == "https://teamfighttactics.secure.dyn.riotcdn.net/channels/public"
    with pytest.raises(ValueError):
        cdn_from_manifest_url("https://example.com/file.manifest")


def test_merge_spans_joins_overlapping_and_close_ranges():
    assert merge_spans([(50, 60), (0, 10), (12, 20), (5, 8)], gap=2) == [(0, 20), (50, 60)]
    assert merge_spans([(0, 10), (12, 20)], gap=1) == [(0, 10), (12, 20)]


def test_split_multipart_reads_each_parts_range():
    cdn = FakeCdn({1: bytes(range(100))})
    response = cdn(httpx.Request("GET", f"{CDN}/bundles/{1:016X}.bundle", headers={"range": "bytes=3-5,40-41"}))
    assert split_multipart(response.content, response.headers["content-type"]) == [(3, b"\3\4\5"), (40, b"()")]


@pytest.mark.parametrize("merge_gap", [0, 1 << 20])
@pytest.mark.parametrize("honor_ranges", [True, False])
def test_remote_file_reads_any_slice(built, merge_gap, honor_ranges):
    expected = b"".join(UCAS + [SHARED])
    cdn = FakeCdn(built.bundles, honor_ranges=honor_ranges)
    remote = io.BufferedReader(RemoteFile(ucas(built), make_fetcher(cdn, merge_gap=merge_gap)), 64)
    for start, length in [(0, 10), (299, 5), (1000, 1500), (len(expected) - 30, 100)]:
        remote.seek(start)
        assert remote.read(length) == expected[start:start + length]
    remote.seek(0)
    assert remote.read() == expected


def test_each_chunk_is_fetched_once(built, cdn):
    remote = RemoteFile(ucas(built), make_fetcher(cdn))
    remote.prefetch([(0, remote.file.size)])
    requests = len(cdn.ranges)
    remote.seek(0)
    remote.read()
    assert len(cdn.ranges) == requests


def test_prefetch_sends_one_request_per_bundle(built, cdn):
    fetcher = make_fetcher(cdn, merge_gap=0)
    remote = RemoteFile(ucas(built), fetcher)
    remote.prefetch([(0, remote.file.size)])
    assert fetcher.requests == len({c.bundle_id for c in remote.file.chunks})


def test_chunks_apart_in_a_bundle_share_one_multi_range_request(built, cdn):
    fetcher = make_fetcher(cdn, merge_gap=0)
    remote = RemoteFile(ucas(built), fetcher)
    first, third = remote.file.chunks[0], remote.file.chunks[2]
    assert first.bundle_id == third.bundle_id
    remote.prefetch([(0, 1), (sum(len(c) for c in UCAS[:2]), 1)])
    assert cdn.ranges == [[(first.offset, first.offset + first.compressed_size - 1),
                           (third.offset, third.offset + third.compressed_size - 1)]]


def test_max_ranges_splits_a_bundles_request(built, cdn):
    fetcher = make_fetcher(cdn, merge_gap=0, max_ranges=1)
    RemoteFile(ucas(built), fetcher).prefetch([(0, 10_000)])
    assert all(len(spans) == 1 for spans in cdn.ranges)


def test_a_repeated_chunk_is_fetched_once_and_written_everywhere(built, cdn, tmp_path):
    target = tmp_path / "pakchunk1-WindowsClient.ucas"
    download(ucas(built), make_fetcher(cdn), str(target))
    assert target.read_bytes() == b"".join(UCAS + [SHARED])
    assert len(cdn.requested) == len(set(cdn.requested))


def test_a_short_bundle_is_an_error(built):
    truncated = {k: v[:-5] for k, v in built.bundles.items()}
    remote = RemoteFile(ucas(built), make_fetcher(FakeCdn(truncated)))
    with pytest.raises(ValueError, match="came back without chunk"):
        remote.read()


def test_cli_fetches_matching_files(built, cdn, tmp_path, monkeypatch):
    manifest = tmp_path / "B3A88233405EEA7D.manifest"
    manifest.write_bytes(built.data)
    client = httpx.Client(transport=httpx.MockTransport(cdn))
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: client)
    out = tmp_path / "out"
    assert main(["riotcdn", "fetch", "-p", "*.utoc", "-p", "*.pak", "-o", str(out), "--cdn", CDN, str(manifest)]) == 0
    paks = out / "TFT/Content/Paks"
    assert sorted(p.name for p in paks.iterdir()) == ["pakchunk0-WindowsClient.pak", "pakchunk1-WindowsClient.utoc"]
    assert (paks / "pakchunk0-WindowsClient.pak").read_bytes() == SHARED + b"pak" * 40


def test_cli_fetch_needs_a_matching_file(built, tmp_path, capsys):
    manifest = tmp_path / "x.manifest"
    manifest.write_bytes(built.data)
    assert main(["riotcdn", "fetch", "-p", "*.exe", "-o", str(tmp_path), str(manifest)]) == 1
    assert re.search(r"no files in the manifest match \*\.exe", capsys.readouterr().err)
