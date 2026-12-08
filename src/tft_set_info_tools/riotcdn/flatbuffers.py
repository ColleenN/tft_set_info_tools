"""A minimal reader for FlatBuffers data, for the few tables a Riot manifest holds.

Only what the manifest uses is supported: tables, scalars, strings, vectors of
scalars and vectors of tables. Missing fields read as their default.
"""

from __future__ import annotations

import struct
from collections.abc import Iterator


class Table:
    """One FlatBuffers table at a position in a buffer."""

    __slots__ = ("buf", "pos", "_vtable", "_vtable_size")

    def __init__(self, buf: bytes, pos: int):
        self.buf = buf
        self.pos = pos
        soffset, = struct.unpack_from("<i", buf, pos)
        self._vtable = pos - soffset
        self._vtable_size, = struct.unpack_from("<H", buf, self._vtable)

    @classmethod
    def root(cls, buf: bytes) -> "Table":
        offset, = struct.unpack_from("<I", buf, 0)
        return cls(buf, offset)

    def _field(self, index: int) -> int | None:
        entry = 4 + 2 * index
        if entry >= self._vtable_size:
            return None
        offset, = struct.unpack_from("<H", self.buf, self._vtable + entry)
        return self.pos + offset if offset else None

    def _target(self, index: int) -> int | None:
        pos = self._field(index)
        if pos is None:
            return None
        offset, = struct.unpack_from("<I", self.buf, pos)
        return pos + offset

    def scalar(self, index: int, fmt: str, default: int = 0) -> int:
        pos = self._field(index)
        return default if pos is None else struct.unpack_from("<" + fmt, self.buf, pos)[0]

    def string(self, index: int) -> str:
        pos = self._target(index)
        if pos is None:
            return ""
        length, = struct.unpack_from("<I", self.buf, pos)
        return self.buf[pos + 4:pos + 4 + length].decode("utf-8")

    def scalars(self, index: int, fmt: str) -> tuple[int, ...]:
        pos = self._target(index)
        if pos is None:
            return ()
        length, = struct.unpack_from("<I", self.buf, pos)
        return struct.unpack_from(f"<{length}{fmt}", self.buf, pos + 4)

    def tables(self, index: int) -> Iterator["Table"]:
        pos = self._target(index)
        if pos is None:
            return
        length, = struct.unpack_from("<I", self.buf, pos)
        for i in range(length):
            element = pos + 4 + 4 * i
            offset, = struct.unpack_from("<I", self.buf, element)
            yield Table(self.buf, element + offset)
