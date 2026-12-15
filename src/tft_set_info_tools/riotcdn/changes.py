"""Whether an archived build changed the game, compared with the build before it.

A build is compared with the newest capture on the same channel from an
earlier revision, whatever its patch. It's a new patch when there's no such
capture or it's from another patch, and it changed the game data when the set
data diff (``set_data.changes``) finds anything. A build that does either is
what a lettered patch (19.1b, 19.1c) or an announcement goes by.
"""

from __future__ import annotations

import gzip
import json
import logging
import re
from dataclasses import dataclass
from typing import Any

from tft_set_info_tools.set_data.changes import diff_set_data

logger = logging.getLogger(__name__)

CHANGES = "changes.json"
RECONVERTED = "reconverted"
"""Capture metadata key, "true" on a capture made again from an archived build (see reconvert.py)."""

_VERSION_RE = re.compile(r"\A(\d+)\.(\d+)\.(\d+)\+")


def parse_cdragon_version(version: str | None) -> tuple[str, int] | None:
    """`19.1.6086653+rls-19.1.0.6086653` -> ("19.1", 6086653)."""
    match = _VERSION_RE.match(version or "")
    return (f"{match[1]}.{match[2]}", int(match[3])) if match else None


@dataclass(frozen=True)
class PreviousCapture:
    name: str
    patch: str
    revision: int
    cdragon_version: str


def previous_capture(bucket, folder: str, channel: str, revision: int) -> PreviousCapture | None:
    """The capture in folder with the highest revision below revision, on channel.

    A revision captured more than once (see reconvert.py) is represented by
    its newest capture. Capture names start with their UTC timestamp.
    """
    best = None
    for blob in bucket.list_blobs(prefix=f"{folder.rstrip('/')}/"):
        metadata = blob.metadata or {}
        if metadata.get("channel") != channel:
            continue
        parsed = parse_cdragon_version(metadata.get("cdragon-version"))
        if parsed is None or parsed[1] >= revision:
            continue
        if best is None or (parsed[1], blob.name) > (best.revision, best.name):
            best = PreviousCapture(blob.name, parsed[0], parsed[1], metadata["cdragon-version"])
    return best


def compare_with_previous(data: dict[str, Any], set_number: int, channel: str, patch: str, revision: int,
                          bucket, folder: str) -> dict[str, Any]:
    """The change record for a build's converted set data: what it's compared with and what changed."""
    previous = previous_capture(bucket, folder, channel, revision)
    record: dict[str, Any] = {
        "channel": channel,
        "patch": patch,
        "revision": revision,
        "set": set_number,
        "compared_with": None,
        "new_patch": previous is None or previous.patch != patch,
        "changes": [],
    }
    if previous is not None:
        record["compared_with"] = {"patch": previous.patch, "revision": previous.revision,
                                   "cdragon_version": previous.cdragon_version, "capture": previous.name}
        old = json.loads(gzip.decompress(bucket.blob(previous.name).download_as_bytes()))
        record["changes"] = [c.to_dict() | {"summary": c.describe()} for c in diff_set_data(old, data, set_number)]
    record["data_changed"] = bool(record["changes"])
    return record


def change_metadata(record: dict[str, Any], record_url: str) -> dict[str, str]:
    """Object metadata for the capture, so readers can tell without opening the record."""
    compared = record["compared_with"]
    return {
        "new-patch": str(record["new_patch"]).lower(),
        "data-changed": str(record["data_changed"]).lower(),
        "change-count": str(len(record["changes"])),
        "compared-with": compared["cdragon_version"] if compared else "",
        "changes": record_url,
    }
