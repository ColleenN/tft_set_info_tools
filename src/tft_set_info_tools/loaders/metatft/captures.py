"""Mirrored MetaTFT early comps copies, and the rows each one becomes.

tft_mirroring saves them under <path>/<channel>/ as:

- ``overview/<stamp>_comps_overview.gz``: every comp in stages 2-5, under
  ``comps_overview["stage-N"].comps``. Becomes one metatft_comps row per comp.
- ``stage-N/<cluster>/<stamp>_comps_full.gz``: one comp's full breakdown,
  under ``comps_full``. Becomes one metatft_comp_details row.

Clusters are renumbered whenever MetaTFT re-clusters, so a comp is only
identified by (clustering_id, stage, cluster). Fields this loader doesn't know
go into the extra column rather than being dropped.
"""

from __future__ import annotations

import gzip
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone

from tft_set_info_tools.loaders.captures import Capture

DEFAULT_PATH = "snapshots/metatft-early-comps"

OVERVIEW = "overview"
DETAIL = "detail"

_STAGE_RE = re.compile(r"\Astage-(\d+)\Z")

_DOCUMENT_KEYS = ("tft_set", "clustering_id", "clustering_created_at", "lastUpdated", "sampleSize", "latestPatchSampleSize")
_COMP_SCALARS = ("cluster", "name", "forwards_link_void")
OVERVIEW_JSON_KEYS = ("stats", "latest_stats", "units", "forwards_links", "backwards_links")
DETAIL_JSON_KEYS = (
    *OVERVIEW_JSON_KEYS,
    "items",
    "num_units",
    "ranks",
    "servers",
    "transition_from_stats",
    "transition_from_stats_latest",
    "transition_to_stats",
    "transition_to_stats_latest",
    "variations",
)


@dataclass(frozen=True, kw_only=True)
class MetaTFTCapture(Capture):
    kind: str
    channel: str
    stage: int | None = None


def _classify(relative: str) -> tuple[str, str, int | None] | None:
    """(kind, channel, stage) from a copy's name under the loader's path."""
    parts = relative.split("/")
    if len(parts) == 3 and parts[1] == OVERVIEW:
        return OVERVIEW, parts[0], None
    if len(parts) == 4 and (match := _STAGE_RE.match(parts[1])):
        return DETAIL, parts[0], int(match[1])
    return None


def list_metatft_captures(client, bucket: str, path: str = DEFAULT_PATH) -> list[MetaTFTCapture]:
    """Every saved overview and comp copy under path, oldest first."""
    prefix = f"{path.rstrip('/')}/"
    captures = []
    for blob in client.list_blobs(bucket, prefix=prefix):
        classified = _classify(blob.name[len(prefix) :])
        if classified is None:
            continue
        kind, channel, stage = classified
        channel = (blob.metadata or {}).get("channel", channel)
        captures.append(MetaTFTCapture.from_blob(bucket, blob, kind=kind, channel=channel, stage=stage))
    return sorted(captures, key=lambda capture: capture.captured_at)


def parse_document(content: bytes) -> dict:
    """A saved copy's JSON (gzipped or not). Raises on MetaTFT's error bodies,
    which come back with a 200 (e.g. for an unknown tft_set)."""
    if content[:2] == b"\x1f\x8b":
        content = gzip.decompress(content)
    document = json.loads(content)
    if "error" in document:
        raise ValueError(f"MetaTFT returned an error: {document['error']}")
    return document


def _last_updated(value) -> datetime | None:
    if value is None:
        return None
    return datetime.fromtimestamp(value / 1000, tz=timezone.utc)


def _document_fields(document: dict) -> dict:
    tft_set, clustering_id, created_at, last_updated, sample_size, latest_sample_size = (
        document.get(key) for key in _DOCUMENT_KEYS
    )
    return {
        "tft_set": tft_set,
        "clustering_id": clustering_id,
        "clustering_created_at": created_at,
        "last_updated": _last_updated(last_updated),
        "sample_size": sample_size,
        "latest_patch_sample_size": latest_sample_size,
    }


def _comp_fields(comp: dict, json_keys: tuple[str, ...]) -> dict:
    known = {*_COMP_SCALARS, *json_keys}
    extra = {key: value for key, value in comp.items() if key not in known}
    return {
        **{key: comp.get(key) for key in _COMP_SCALARS},
        **{key: comp.get(key) for key in json_keys},
        "extra": extra or None,
    }


def _capture_fields(capture: MetaTFTCapture) -> dict:
    return {"channel": capture.channel, "captured_at": capture.captured_at, "source_object": capture.object_name}


def overview_rows(capture: MetaTFTCapture, content: bytes) -> list[dict]:
    """One row per comp in an overview copy, with its stage's totals."""
    document = parse_document(content)
    stages = document.get("comps_overview")
    if not isinstance(stages, dict):
        raise ValueError("overview has no comps_overview")
    base = {**_capture_fields(capture), **_document_fields(document)}
    rows = []
    for stage_key, stage in stages.items():
        match = _STAGE_RE.match(stage_key)
        if match is None:
            raise ValueError(f"unexpected comps_overview key {stage_key!r}")
        for comp in stage.get("comps") or []:
            rows.append(
                {
                    **base,
                    "stage": int(match[1]),
                    "stage_stats": stage.get("stats"),
                    "stage_latest_stats": stage.get("latest_stats"),
                    **_comp_fields(comp, OVERVIEW_JSON_KEYS),
                }
            )
    return rows


def detail_row(capture: MetaTFTCapture, content: bytes) -> dict:
    document = parse_document(content)
    comp = document.get("comps_full")
    if not isinstance(comp, dict):
        raise ValueError("comp copy has no comps_full")
    return {
        **_capture_fields(capture),
        **_document_fields(document),
        "stage": capture.stage,
        **_comp_fields(comp, DETAIL_JSON_KEYS),
    }
