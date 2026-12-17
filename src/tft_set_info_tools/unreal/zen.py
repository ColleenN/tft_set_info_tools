"""Name tables of cooked ("zen") Unreal packages.

IoStore assets are zen packages. Their property values are stored without
names or types, but each package lists the names it uses and the packages
it imports in clear. That's enough to identify an asset and what it
references without a mappings file.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

# Summary layout written by the TFT client's engine version, up to the name table.
SUMMARY_SIZE = 60
HEADER_SIZE_OFFSET = 4
IMPORTED_PACKAGE_NAMES_OFFSET = 48
BULK_DATA_ENTRY_SIZE = 32
BULK_DATA_SEPARATE_FILE = 1 << 8
BULK_DATA_OPTIONAL = 1 << 11


@dataclass(frozen=True)
class BulkData:
    """Where a package keeps one piece of bulk data, such as a texture's largest mip.

    `offset` is into the package's .ubulk file if `separate`, else into its body.
    """

    offset: int
    size: int
    flags: int

    @property
    def separate(self) -> bool:
        return bool(self.flags & BULK_DATA_SEPARATE_FILE)

    @property
    def optional(self) -> bool:
        """Whether the separate file is a .uptnl rather than a .ubulk."""
        return bool(self.flags & BULK_DATA_OPTIONAL)


def read_name_batch(data: bytes, pos: int) -> tuple[list[str], int]:
    """Read a name batch: count, buffer size, hash version, hashes, lengths, then strings.

    Returns the names and the position after them.
    """
    count, _ = struct.unpack_from("<II", data, pos)
    pos += 8 + 8 + 8 * count
    lengths = struct.unpack_from(f">{count}h", data, pos)
    pos += 2 * count
    names = []
    for n in lengths:
        if n < 0:
            n &= 0x7FFF
            names.append(data[pos:pos + 2 * n].decode("utf-16-le"))
            pos += 2 * n
        else:
            names.append(data[pos:pos + n].decode("utf-8", "replace"))
            pos += n
    return names, pos


class ZenPackage:
    """The names and imported package paths of a zen package."""

    def __init__(self, data: bytes) -> None:
        has_versioning, self.header_size = struct.unpack_from("<II", data, 0)
        pos = SUMMARY_SIZE
        if has_versioning:
            pos += 4 + 4 * 3  # zen version, UE4 and UE5 file versions, licensee version
            n, = struct.unpack_from("<i", data, pos)
            pos += 4 + 20 * n  # custom versions: GUID and version
        self.names, self._names_end = read_name_batch(data, pos)
        offset, = struct.unpack_from("<I", data, IMPORTED_PACKAGE_NAMES_OFFSET)
        self.imported_packages = read_name_batch(data, offset)[0] if offset else []
        self.body = data[self.header_size:]
        self._header = data[:self.header_size]

    def bulk_data(self) -> list[BulkData]:
        """The package's bulk data map, which follows the name table after some padding."""
        padding, = struct.unpack_from("<Q", self._header, self._names_end)
        pos = self._names_end + 8 + padding
        size, = struct.unpack_from("<Q", self._header, pos)
        pos += 8
        entries = []
        for start in range(pos, pos + size, BULK_DATA_ENTRY_SIZE):
            offset, _, length, flags = struct.unpack_from("<qqqI", self._header, start)
            entries.append(BulkData(offset, length, flags))
        return entries

    def names_with_prefix(self, prefix: str) -> list[str]:
        return [n for n in self.names if n.startswith(prefix)]

    def identifier(self) -> str | None:
        """The asset's `Identifier.<Kind>.<Name>` tag, if it has one."""
        ids = self.names_with_prefix("Identifier.")
        return ids[0] if ids else None
