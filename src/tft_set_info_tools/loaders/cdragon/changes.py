"""What each client capture changed, as rows for capture_changes and capture_change_details.

Each capture is compared with the newest earlier revision in its folder on the
same channel, with the build archive's own comparison
(``riotcdn.changes.compare_with_previous``), so the flags here and the ones
the archive puts on the capture's metadata follow one rule. The comparison is
always run here rather than read from the metadata, because the metadata only
carries the summary and captures archived before the archive compared builds
have none; if the two disagree, it's logged.

Only client builds (versions like ``19.1.6110175+rls-19.1.0.6110175``) are
compared; Community Dragon's own captures aren't builds of one channel in
revision order. A reconverted capture isn't either: its build was recorded
from its first capture, and comparing again would count converter changes as
game changes.
"""

from __future__ import annotations

import gzip
import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from tft_set_info_tools.loaders.cdragon.captures import CDragonCapture
from tft_set_info_tools.loaders.cdragon.sets import sets_to_load
from tft_set_info_tools.riotcdn.changes import RECONVERTED, compare_with_previous, parse_cdragon_version

logger = logging.getLogger(__name__)

COMPUTED = "computed"

_CLIENT_BUILD_RE = re.compile(r"\+rls-")


def is_client_build(capture: CDragonCapture) -> bool:
    return bool(_CLIENT_BUILD_RE.search(capture.cdragon_version or ""))


def is_reconverted(capture: CDragonCapture) -> bool:
    """A capture made again from an archived build: its build's changes were recorded from the first one."""
    return (capture.metadata.get(RECONVERTED) or "").lower() == "true"


@dataclass(frozen=True)
class CaptureChanges:
    summary: dict[str, Any]
    """The capture_changes row."""
    details: list[dict[str, Any]]
    """One capture_change_details row per change."""


def _check_metadata(capture: CDragonCapture, summary: dict[str, Any]) -> None:
    metadata = capture.metadata
    for key, column in (("new-patch", "new_patch"), ("data-changed", "data_changed")):
        if key in metadata and (metadata[key].strip().lower() == "true") != summary[column]:
            logger.warning("%s: metadata says %s=%s but the comparison found %s", capture.object_name, key,
                           metadata[key], summary[column])


def capture_changes(capture: CDragonCapture, storage_client, min_set: int) -> CaptureChanges | None:
    """What one capture changed, or None if it isn't a client build with a set to compare, or is reconverted.

    capture.channel is the folder's channel unless the source overrides it;
    the comparison always uses the channel the capture's metadata names,
    which is what the archive compared on.
    """
    parsed = parse_cdragon_version(capture.cdragon_version)
    if parsed is None or not is_client_build(capture) or is_reconverted(capture):
        return None
    patch, revision = parsed
    channel = capture.metadata.get("channel") or capture.channel

    bucket = storage_client.bucket(capture.bucket)
    data = json.loads(gzip.decompress(bucket.blob(capture.object_name).download_as_bytes()))
    set_numbers = sets_to_load(data, min_set)
    if not set_numbers:
        return None
    folder = capture.object_name.rsplit("/", 1)[0]
    record = compare_with_previous(data, set_numbers[-1], channel, patch, revision, bucket, folder)
    compared = record["compared_with"]
    recorded_at = datetime.now(timezone.utc)

    summary = {
        "source_object": capture.object_name,
        "channel": channel,
        "cdragon_version": capture.cdragon_version,
        "patch": patch,
        "revision": revision,
        "new_patch": record["new_patch"],
        "data_changed": record["data_changed"],
        "change_count": len(record["changes"]),
        "compared_with": compared["cdragon_version"] if compared else None,
        "origin": COMPUTED,
        "recorded_at": recorded_at,
    }
    _check_metadata(capture, summary)
    details = [
        {
            "source_object": capture.object_name,
            "channel": channel,
            "revision": revision,
            "compared_with": summary["compared_with"],
            "kind": change["kind"],
            "api_name": change["api_name"],
            "name": change["name"],
            "field": change["field"],
            "old_value": json.dumps(change["old"], ensure_ascii=False),
            "new_value": json.dumps(change["new"], ensure_ascii=False),
            "summary": change["summary"],
            "recorded_at": recorded_at,
        }
        for change in record["changes"]
    ]
    return CaptureChanges(summary, details)
