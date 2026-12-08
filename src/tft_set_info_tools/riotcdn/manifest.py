"""Read Riot's release manifests (RMAN), which list a build's files and where their data lives.

A manifest is a header followed by a zstd-compressed FlatBuffers body. The body
lists bundles (files on the CDN holding compressed chunks back to back),
directories, and files, each file being an ordered list of chunk IDs.

A file's size is taken from its chunks rather than its own size field, since
client files (pakchunk1's .ucas) run past 4 GiB.
"""

from __future__ import annotations

import fnmatch
import struct
from dataclasses import dataclass

from tft_set_info_tools.riotcdn.flatbuffers import Table

MAGIC = b"RMAN"
HEADER = struct.Struct("<4sBBHIIQI")


@dataclass(frozen=True)
class Chunk:
    id: int
    bundle_id: int
    offset: int
    compressed_size: int
    size: int


@dataclass(frozen=True)
class ManifestFile:
    path: str
    size: int
    chunks: tuple[Chunk, ...]
    link: str = ""


@dataclass(frozen=True)
class Manifest:
    id: int
    files: tuple[ManifestFile, ...]

    def find(self, *patterns: str) -> list[ManifestFile]:
        """Files whose path matches any of the shell-style patterns."""
        return [f for f in self.files if any(fnmatch.fnmatchcase(f.path, p) for p in patterns)]


def decompress_body(data: bytes) -> bytes:
    """Decompress every zstd frame of a body; the manifest's body holds several."""
    try:
        import pyzstd
    except ImportError as exc:
        raise ImportError("reading Riot manifests needs pyzstd: pip install tft_set_info_tools[riotcdn]") from exc
    return pyzstd.decompress(data)


def parse_manifest(data: bytes) -> Manifest:
    if len(data) < HEADER.size or data[:4] != MAGIC:
        raise ValueError("not a Riot manifest: missing RMAN header")
    _, major, _, _, offset, compressed_size, manifest_id, body_size = HEADER.unpack_from(data)
    if major != 2:
        raise ValueError(f"unsupported manifest version {major}")
    body = decompress_body(data[offset:offset + compressed_size])
    if body_size and len(body) != body_size:
        raise ValueError(f"manifest body is {len(body)} bytes, header says {body_size}")
    return Manifest(id=manifest_id, files=read_files(Table.root(body)))


def read_files(root: Table) -> tuple[ManifestFile, ...]:
    chunks = {}
    for bundle in root.tables(0):
        bundle_id = bundle.scalar(0, "Q")
        offset = 0
        for chunk in bundle.tables(1):
            compressed_size = chunk.scalar(1, "I")
            chunk_id = chunk.scalar(0, "Q")
            chunks[chunk_id] = Chunk(chunk_id, bundle_id, offset, compressed_size, chunk.scalar(2, "I"))
            offset += compressed_size

    directories = {d.scalar(0, "Q"): (d.scalar(1, "Q"), d.string(2)) for d in root.tables(3)}

    files = []
    for entry in root.tables(2):
        parts = [entry.string(3)]
        directory_id = entry.scalar(1, "Q")
        seen = set()
        while directory_id in directories and directory_id not in seen:
            seen.add(directory_id)
            directory_id, name = directories[directory_id]
            if name:
                parts.append(name)
        try:
            file_chunks = tuple(chunks[c] for c in entry.scalars(7, "Q"))
        except KeyError as exc:
            raise ValueError(f"{entry.string(3)} uses chunk {exc.args[0]:016X}, which no bundle holds") from None
        files.append(ManifestFile(
            path="/".join(reversed(parts)),
            size=sum(c.size for c in file_chunks),
            chunks=file_chunks,
            link=entry.string(9),
        ))
    return tuple(files)
