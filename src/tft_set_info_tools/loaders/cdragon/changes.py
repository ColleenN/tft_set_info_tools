"""Whether each client capture is a new patch or changed the game, as rows for capture_changes.

The build archive puts ``new-patch`` and ``data-changed`` on each capture it
uploads (``riotcdn.changes``). Captures uploaded before it did have neither,
so for those the same comparison is run here, against the same folder. Either
way the flags come from one rule, so the reference tables and anything else
reading the capture metadata agree on which builds changed the game.

Only client builds (versions like ``19.1.6110175+rls-19.1.0.6110175``) are
compared; Community Dragon's own captures aren't builds of one channel in
revision order.
"""

from __future__ import annotations

import gzip
import json
import logging
import re
from datetime import datetime, timezone
from typing import Any

from tft_set_info_tools.loaders.cdragon.captures import CDragonCapture
from tft_set_info_tools.loaders.cdragon.sets import sets_to_load
from tft_set_info_tools.riotcdn.changes import compare_with_previous, parse_cdragon_version

logger = logging.getLogger(__name__)

FROM_METADATA = "metadata"
COMPUTED = "computed"

_CLIENT_BUILD_RE = re.compile(r"\+rls-")


def is_client_build(capture: CDragonCapture) -> bool:
    return bool(_CLIENT_BUILD_RE.search(capture.cdragon_version or ""))


def _flag(value: str) -> bool:
    return value.strip().lower() == "true"


def change_row(capture: CDragonCapture, storage_client, min_set: int) -> dict[str, Any] | None:
    """The capture_changes row for one capture, or None if it isn't a client build.

    capture.channel is the folder's channel unless the source overrides it;
    the comparison always uses the channel the capture's metadata names,
    which is what the archive compared on.
    """
    parsed = parse_cdragon_version(capture.cdragon_version)
    if parsed is None or not is_client_build(capture):
        return None
    patch, revision = parsed
    channel = capture.metadata.get("channel") or capture.channel
    metadata = capture.metadata
    row: dict[str, Any] = {
        "source_object": capture.object_name,
        "channel": channel,
        "cdragon_version": capture.cdragon_version,
        "patch": patch,
        "revision": revision,
    }

    if "data-changed" in metadata and "new-patch" in metadata:
        count = metadata.get("change-count")
        return row | {
            "new_patch": _flag(metadata["new-patch"]),
            "data_changed": _flag(metadata["data-changed"]),
            "change_count": int(count) if count else None,
            "compared_with": metadata.get("compared-with") or None,
            "origin": FROM_METADATA,
            "recorded_at": datetime.now(timezone.utc),
        }

    bucket = storage_client.bucket(capture.bucket)
    data = json.loads(gzip.decompress(bucket.blob(capture.object_name).download_as_bytes()))
    set_numbers = sets_to_load(data, min_set)
    if not set_numbers:
        return None
    folder = capture.object_name.rsplit("/", 1)[0]
    record = compare_with_previous(data, set_numbers[-1], channel, patch, revision, bucket, folder)
    compared = record["compared_with"]
    return row | {
        "new_patch": record["new_patch"],
        "data_changed": record["data_changed"],
        "change_count": len(record["changes"]),
        "compared_with": compared["cdragon_version"] if compared else None,
        "origin": COMPUTED,
        "recorded_at": datetime.now(timezone.utc),
    }
