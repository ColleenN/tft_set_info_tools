"""Read a release's files from the bundles on Riot's patch CDN.

Chunks are small (often around a kilobyte) and scattered through their
bundles, so chunks wanted from one bundle are fetched together: their byte
ranges are merged when close and sent as one multi-range request.
"""

from __future__ import annotations

import bisect
import io
import logging
import re
import tempfile
from collections import defaultdict, deque
from collections.abc import Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from itertools import islice
from typing import BinaryIO

from tft_set_info_tools.riotcdn.manifest import Chunk, Manifest, ManifestFile, decompress_body

logger = logging.getLogger(__name__)

DEFAULT_CDN = "https://teamfighttactics.secure.dyn.riotcdn.net/channels/public"
CONTENT_RANGE = re.compile(rb"content-range:\s*bytes\s+(\d+)-(\d+)/", re.IGNORECASE)


def cdn_from_manifest_url(url: str) -> str:
    """The channel URL a manifest's bundles live under, e.g. .../channels/public."""
    base, sep, _ = url.partition("/releases/")
    if not sep:
        raise ValueError(f"not a release manifest URL: {url}")
    return base


def merge_spans(ranges: Iterable[tuple[int, int]], gap: int) -> list[tuple[int, int]]:
    """Merge (start, end) byte ranges, end exclusive, that overlap or sit within gap bytes."""
    spans: list[tuple[int, int]] = []
    for start, end in sorted(ranges):
        if spans and start - spans[-1][1] <= gap:
            spans[-1] = (spans[-1][0], max(spans[-1][1], end))
        else:
            spans.append((start, end))
    return spans


def split_multipart(body: bytes, content_type: str) -> list[tuple[int, bytes]]:
    """The (start, data) parts of a multipart/byteranges response."""
    match = re.search(r'boundary="?([^";]+)"?', content_type)
    if not match:
        raise ValueError(f"multipart response without a boundary: {content_type}")
    delimiter = b"--" + match.group(1).encode()
    parts = []
    pos = body.find(delimiter)
    while pos >= 0 and not body.startswith(b"--", pos + len(delimiter)):
        headers_end = body.index(b"\r\n\r\n", pos)
        found = CONTENT_RANGE.search(body, pos, headers_end)
        if not found:
            raise ValueError("multipart part without a Content-Range")
        start, last = int(found.group(1)), int(found.group(2))
        data_start = headers_end + 4
        parts.append((start, body[data_start:data_start + last - start + 1]))
        pos = body.find(delimiter, data_start + last - start + 1)
    return parts


class BundleFetcher:
    """Fetch and decompress chunks from a channel's bundles."""

    def __init__(self, cdn: str = DEFAULT_CDN, client=None, workers: int = 8,
                 merge_gap: int = 64 * 1024, max_ranges: int = 100):
        if client is None:
            import httpx

            client = httpx.Client(timeout=120, follow_redirects=True)
        self.cdn = cdn.rstrip("/")
        self.client = client
        self.workers = workers
        self.merge_gap = merge_gap
        self.max_ranges = max_ranges
        self.requests = 0

    def bundle_url(self, bundle_id: int) -> str:
        return f"{self.cdn}/bundles/{bundle_id:016X}.bundle"

    def _get(self, bundle_id: int, spans: list[tuple[int, int]]) -> list[tuple[int, bytes]]:
        header = "bytes=" + ",".join(f"{start}-{end - 1}" for start, end in spans)
        response = self.client.get(self.bundle_url(bundle_id), headers={"Range": header})
        self.requests += 1
        response.raise_for_status()
        if response.status_code == 200:
            return [(0, response.content)]
        content_type = response.headers.get("content-type", "")
        if content_type.startswith("multipart/byteranges"):
            return split_multipart(response.content, content_type)
        found = CONTENT_RANGE.search(b"content-range: " + response.headers.get("content-range", "").encode())
        if not found:
            raise ValueError(f"partial response from {self.bundle_url(bundle_id)} without a Content-Range")
        return [(int(found.group(1)), response.content)]

    def _fetch_bundle(self, bundle_id: int, chunks: list[Chunk]) -> list[tuple[Chunk, bytes]]:
        spans = merge_spans(((c.offset, c.offset + c.compressed_size) for c in chunks), self.merge_gap)
        parts = []
        for i in range(0, len(spans), self.max_ranges):
            parts.extend(self._get(bundle_id, spans[i:i + self.max_ranges]))
        parts.sort()
        starts = [start for start, _ in parts]
        out = []
        for chunk in chunks:
            start, data = parts[bisect.bisect_right(starts, chunk.offset) - 1]
            raw = data[chunk.offset - start:chunk.offset - start + chunk.compressed_size]
            if len(raw) != chunk.compressed_size:
                raise ValueError(f"bundle {bundle_id:016X} came back without chunk {chunk.id:016X}")
            payload = decompress_body(raw)
            if len(payload) != chunk.size:
                raise ValueError(f"chunk {chunk.id:016X} is {len(payload)} bytes, manifest says {chunk.size}")
            out.append((chunk, payload))
        return out

    def fetch(self, chunks: Iterable[Chunk]) -> Iterator[tuple[Chunk, bytes]]:
        """Each distinct chunk with its data, a bundle at a time, in no particular order."""
        by_bundle: dict[int, dict[int, Chunk]] = defaultdict(dict)
        for chunk in chunks:
            by_bundle[chunk.bundle_id][chunk.id] = chunk
        bundles = iter(by_bundle.items())
        with ThreadPoolExecutor(self.workers) as pool:
            window = deque(pool.submit(self._fetch_bundle, b, list(c.values()))
                           for b, c in islice(bundles, 2 * self.workers))
            while window:
                results = window.popleft().result()
                following = next(bundles, None)
                if following:
                    window.append(pool.submit(self._fetch_bundle, following[0], list(following[1].values())))
                yield from results


class ChunkStore:
    """A release file's fetched chunks, written at their place in a cache file.

    The cache is a temporary file by default, which stays sparse, so each
    chunk is downloaded once however often the file is reopened.
    """

    def __init__(self, file: ManifestFile, fetcher: BundleFetcher, cache: BinaryIO | None = None):
        self.file = file
        self.fetcher = fetcher
        self.cache = cache if cache is not None else tempfile.TemporaryFile()
        self._starts = []
        pos = 0
        for chunk in file.chunks:
            self._starts.append(pos)
            pos += chunk.size
        self._have: set[int] = set()

    def _chunk_indices(self, start: int, length: int) -> range:
        if length <= 0 or start >= self.file.size:
            return range(0)
        first = bisect.bisect_right(self._starts, start) - 1
        last = bisect.bisect_right(self._starts, min(start + length, self.file.size) - 1) - 1
        return range(first, last + 1)

    def prefetch(self, ranges: Iterable[tuple[int, int]]) -> None:
        """Fetch every chunk under the (offset, length) ranges not already fetched."""
        positions: dict[int, list[int]] = defaultdict(list)
        for start, length in ranges:
            for i in self._chunk_indices(start, length):
                if i not in self._have:
                    positions[self.file.chunks[i].id].append(i)
        if not positions:
            return
        wanted = {self.file.chunks[idx[0]].id: self.file.chunks[idx[0]] for idx in positions.values()}
        logger.debug("fetching %d chunks of %s", len(wanted), self.file.path)
        for chunk, data in self.fetcher.fetch(wanted.values()):
            for i in positions[chunk.id]:
                self.cache.seek(self._starts[i])
                self.cache.write(data)
                self._have.add(i)

    def read_at(self, start: int, length: int) -> bytes:
        length = max(min(length, self.file.size - start), 0)
        if not length:
            return b""
        self.prefetch([(start, length)])
        self.cache.seek(start)
        return self.cache.read(length)

    def close(self) -> None:
        self.cache.close()


class RemoteFile(io.RawIOBase):
    """A release file read straight from the CDN, fetching only the chunks that get read.

    Call prefetch() with every range about to be read to fetch them in one
    batch. Files opened on a shared `store` reuse its chunks and leave it open
    when closed.
    """

    def __init__(self, file: ManifestFile | None = None, fetcher: BundleFetcher | None = None,
                 cache: BinaryIO | None = None, *, store: ChunkStore | None = None):
        super().__init__()
        self._owns_store = store is None
        self.store = store if store is not None else ChunkStore(file, fetcher, cache)
        self.file = self.store.file
        self.name = self.file.path
        self._pos = 0

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._pos

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        base = {io.SEEK_SET: 0, io.SEEK_CUR: self._pos, io.SEEK_END: self.file.size}[whence]
        self._pos = max(base + offset, 0)
        return self._pos

    def prefetch(self, ranges: Iterable[tuple[int, int]]) -> None:
        self.store.prefetch(ranges)

    def readall(self) -> bytes:
        data = self.store.read_at(self._pos, self.file.size - self._pos)
        self._pos += len(data)
        return data

    def readinto(self, buffer) -> int:
        data = self.store.read_at(self._pos, len(buffer))
        buffer[:len(data)] = data
        self._pos += len(data)
        return len(data)

    def close(self) -> None:
        if not self.closed and self._owns_store:
            self.store.close()
        super().close()


class ManifestOpener:
    """Opens a release's files by their path in the manifest, for the Unreal readers' `opener`.

    Every open of a path shares one ChunkStore, so prefetched chunks are kept
    until close().
    """

    def __init__(self, manifest: Manifest, fetcher: BundleFetcher):
        self.files = {f.path: f for f in manifest.files}
        self.fetcher = fetcher
        self._stores: dict[str, ChunkStore] = {}

    def store(self, path: str) -> ChunkStore:
        path = path.replace("\\", "/")
        if path not in self._stores:
            if path not in self.files:
                raise FileNotFoundError(f"no file in the release manifest at {path}")
            self._stores[path] = ChunkStore(self.files[path], self.fetcher)
        return self._stores[path]

    def __call__(self, path: str) -> BinaryIO:
        """Unbuffered, so a read fetches only what it asks for and no read-ahead."""
        return RemoteFile(store=self.store(path))

    def prefetch(self, ranges: dict[str, list[tuple[int, int]]]) -> None:
        """Fetch the ranges of each path, as an Unreal reader's read_ranges() lists them."""
        for path, path_ranges in ranges.items():
            self.store(path).prefetch(path_ranges)

    def close(self) -> None:
        for store in self._stores.values():
            store.close()
        self._stores.clear()


def download(file: ManifestFile, fetcher: BundleFetcher, target: str) -> None:
    """Write a whole release file to target."""
    with open(target, "w+b") as out:
        remote = RemoteFile(file, fetcher, cache=out)
        remote.prefetch([(0, file.size)])
        out.truncate(file.size)
