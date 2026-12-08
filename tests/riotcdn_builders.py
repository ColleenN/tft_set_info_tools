"""Build small Riot release manifests for tests, encoded with the flatbuffers package."""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

import flatbuffers
import httpx
import pyzstd

CDN = "https://cdn.test/channels/public"


@dataclass
class FileSpec:
    path: str
    chunks: list[bytes]
    link: str = ""


@dataclass
class BuiltManifest:
    data: bytes
    bundles: dict[int, bytes] = field(default_factory=dict)
    chunk_ids: dict[str, list[int]] = field(default_factory=dict)


def _vector(builder: flatbuffers.Builder, offsets: list[int]) -> int:
    builder.StartVector(4, len(offsets), 4)
    for offset in reversed(offsets):
        builder.PrependUOffsetTRelative(offset)
    return builder.EndVector()


def _u64_vector(builder: flatbuffers.Builder, values: list[int]) -> int:
    builder.StartVector(8, len(values), 8)
    for value in reversed(values):
        builder.PrependUint64(value)
    return builder.EndVector()


def build_manifest(files: list[FileSpec], chunks_per_bundle: int = 2, manifest_id: int = 0xB3A88233405EEA7D,
                   frame_size: int = 64, body_size: int | None = None,
                   file_size_field: int | None = None) -> BuiltManifest:
    """A manifest whose chunks are packed into bundles in file order, and the bundles' contents."""
    built = BuiltManifest(data=b"")
    chunk_list = []
    known: dict[bytes, int] = {}
    for spec in files:
        ids = []
        for payload in spec.chunks:
            if payload not in known:
                known[payload] = 0x1000 + len(known)
                chunk_list.append((known[payload], payload, pyzstd.compress(payload)))
            ids.append(known[payload])
        built.chunk_ids[spec.path] = ids

    directories = {"": (0, 0)}
    file_dirs = []
    for spec in files:
        parent = ""
        for part in spec.path.split("/")[:-1]:
            path = f"{parent}/{part}" if parent else part
            if path not in directories:
                directories[path] = (len(directories) + 0x50, directories[parent][0])
            parent = path
        file_dirs.append(directories[parent][0])

    builder = flatbuffers.Builder(1024)

    bundle_offsets = []
    for start in range(0, len(chunk_list), chunks_per_bundle):
        group = chunk_list[start:start + chunks_per_bundle]
        bundle_id = 0x7000 + start
        built.bundles[bundle_id] = b"".join(compressed for _, _, compressed in group)
        chunk_offsets = []
        for chunk_id, payload, compressed in group:
            builder.StartObject(3)
            builder.PrependUint64Slot(0, chunk_id, 0)
            builder.PrependUint32Slot(1, len(compressed), 0)
            builder.PrependUint32Slot(2, len(payload), 0)
            chunk_offsets.append(builder.EndObject())
        chunks_vector = _vector(builder, chunk_offsets)
        builder.StartObject(2)
        builder.PrependUint64Slot(0, bundle_id, 0)
        builder.PrependUOffsetTRelativeSlot(1, chunks_vector, 0)
        bundle_offsets.append(builder.EndObject())
    bundles_vector = _vector(builder, bundle_offsets)

    file_offsets = []
    for i, spec in enumerate(files):
        name = builder.CreateString(spec.path.split("/")[-1])
        link = builder.CreateString(spec.link) if spec.link else 0
        ids = _u64_vector(builder, built.chunk_ids[spec.path])
        builder.StartObject(10)
        builder.PrependUint64Slot(0, 0x9000 + i, 0)
        builder.PrependUint64Slot(1, file_dirs[i], 0)
        builder.PrependUint32Slot(2, sum(len(c) for c in spec.chunks) if file_size_field is None else file_size_field, 0)
        builder.PrependUOffsetTRelativeSlot(3, name, 0)
        builder.PrependUOffsetTRelativeSlot(7, ids, 0)
        if link:
            builder.PrependUOffsetTRelativeSlot(9, link, 0)
        file_offsets.append(builder.EndObject())
    files_vector = _vector(builder, file_offsets)

    directory_offsets = []
    for path, (dir_id, parent_id) in directories.items():
        name = builder.CreateString(path.split("/")[-1])
        builder.StartObject(3)
        builder.PrependUint64Slot(0, dir_id, 0)
        builder.PrependUint64Slot(1, parent_id, 0)
        builder.PrependUOffsetTRelativeSlot(2, name, 0)
        directory_offsets.append(builder.EndObject())
    directories_vector = _vector(builder, directory_offsets)

    builder.StartObject(4)
    builder.PrependUOffsetTRelativeSlot(0, bundles_vector, 0)
    builder.PrependUOffsetTRelativeSlot(2, files_vector, 0)
    builder.PrependUOffsetTRelativeSlot(3, directories_vector, 0)
    builder.Finish(builder.EndObject())
    body = bytes(builder.Output())

    compressed = b"".join(pyzstd.compress(body[i:i + frame_size]) for i in range(0, len(body), frame_size))
    header = struct.pack("<4sBBHIIQI", b"RMAN", 2, 0, 0, 28, len(compressed), manifest_id,
                         len(body) if body_size is None else body_size)
    built.data = header + compressed + b"\0" * 256
    return built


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
