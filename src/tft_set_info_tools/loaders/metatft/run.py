"""One MetaTFT loader run: append rows for every copy not loaded yet.

A copy that can't be read or parsed is logged and left out, so the next run
tries it again; the rest still load. Rows go out in batches of whole copies,
since a comp copy is about 265 KB of JSON and a first load reads hundreds.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from tft_set_info_tools.loaders.metatft.bigquery import MetaTFTWriter
from tft_set_info_tools.loaders.metatft.captures import (
    DETAIL,
    OVERVIEW,
    detail_row,
    list_metatft_captures,
    overview_rows,
)

logger = logging.getLogger(__name__)

COPIES_PER_LOAD = 50


@dataclass
class RunResult:
    loaded: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)


def _rows(capture, content: bytes) -> list[dict]:
    if capture.kind == OVERVIEW:
        return overview_rows(capture, content)
    return [detail_row(capture, content)]


def load_early_comps(storage_client, bigquery_client, bucket: str, dataset: str, path: str) -> RunResult:
    writer = MetaTFTWriter(bigquery_client, dataset)
    writer.ensure_tables()
    loaded = writer.loaded_objects()

    result = RunResult()
    pending = {OVERVIEW: [], DETAIL: []}
    pending_copies = 0

    def flush():
        nonlocal pending_copies
        for kind, rows in pending.items():
            writer.append(kind, rows)
            rows.clear()
        pending_copies = 0

    for capture in list_metatft_captures(storage_client, bucket, path):
        if capture.object_name in loaded:
            continue
        try:
            blob = storage_client.bucket(bucket).get_blob(capture.object_name)
            rows = _rows(capture, blob.download_as_bytes())
        except Exception:
            logger.exception("failed to load %s", capture.object_name)
            result.failed.append(capture.object_name)
            continue
        pending[capture.kind].extend(rows)
        result.loaded.append(capture.object_name)
        pending_copies += 1
        if pending_copies >= COPIES_PER_LOAD:
            flush()

    flush()
    logger.info("loaded %d, failed %d MetaTFT copies", len(result.loaded), len(result.failed))
    return result
