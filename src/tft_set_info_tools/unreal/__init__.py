"""Readers for the Unreal Engine files that ship with the standalone TFT client."""

from __future__ import annotations

import fnmatch
import os
from collections.abc import Iterable

from tft_set_info_tools.unreal.codecs import Opener, open_file
from tft_set_info_tools.unreal.iostore import IoStoreEntry, IoStoreReader
from tft_set_info_tools.unreal.pak import PakEntry, PakFile

__all__ = [
    "IoStoreEntry", "IoStoreReader", "Opener", "PakEntry", "PakFile", "open_container", "open_file", "select_entries",
]


def open_container(path: str | os.PathLike[str], aes_key: bytes | None = None,
                   opener: Opener = open_file) -> PakFile | IoStoreReader:
    """Open a .pak file, or an IoStore container given its .utoc or .ucas file.

    `opener` opens the container's files by path, for containers not on disk.
    """
    base, ext = os.path.splitext(os.fspath(path))
    ext = ext.lower()
    if ext == ".pak":
        return PakFile(path, aes_key=aes_key, opener=opener)
    if ext in (".utoc", ".ucas"):
        return IoStoreReader(base + ".utoc", aes_key=aes_key, opener=opener)
    raise ValueError(f"not an Unreal container: {path}")


def select_entries(container: PakFile | IoStoreReader, include: Iterable[str] | None = None,
                   exclude: Iterable[str] | None = None) -> list:
    """Entries matching any include pattern (all if none) and no exclude pattern, by shell-style match."""
    entries = container.find(*include) if include else list(container.entries)
    exclude = list(exclude or ())
    return [e for e in entries if not any(fnmatch.fnmatchcase(e.path, p) for p in exclude)]
