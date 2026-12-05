"""The metatft_comps and metatft_comp_details tables: rows from saved copies.

All rows from one copy go in the same load job, so a copy is either fully
loaded or not at all, and an unloaded copy is retried on the next run.
"""

from __future__ import annotations

from datetime import datetime, timezone

from tft_set_info_tools.loaders.bigquery import TableWriter
from tft_set_info_tools.loaders.metatft.captures import DETAIL, DETAIL_JSON_KEYS, OVERVIEW, OVERVIEW_JSON_KEYS

_LEADING_COLUMNS = {
    "channel": "STRING",
    "tft_set": "STRING",
    "clustering_id": "INT64",
    "clustering_created_at": "TIMESTAMP",
    "last_updated": "TIMESTAMP",
    "sample_size": "INT64",
    "latest_patch_sample_size": "INT64",
    "stage": "INT64",
    "cluster": "STRING",
    "name": "STRING",
    "forwards_link_void": "FLOAT64",
}
_TRAILING_COLUMNS = {
    "extra": "JSON",
    "captured_at": "TIMESTAMP",
    "source_object": "STRING",
    "loaded_at": "TIMESTAMP",
}

TABLES = {
    OVERVIEW: "metatft_comps",
    DETAIL: "metatft_comp_details",
}
COLUMNS = {
    OVERVIEW: {
        **_LEADING_COLUMNS,
        "stage_stats": "JSON",
        "stage_latest_stats": "JSON",
        **{key: "JSON" for key in OVERVIEW_JSON_KEYS},
        **_TRAILING_COLUMNS,
    },
    DETAIL: {**_LEADING_COLUMNS, **{key: "JSON" for key in DETAIL_JSON_KEYS}, **_TRAILING_COLUMNS},
}


class MetaTFTWriter(TableWriter):
    def ensure_tables(self) -> None:
        for kind, table in TABLES.items():
            self.ensure_table(table, COLUMNS[kind])

    def loaded_objects(self) -> set[str]:
        """Copies already in either table."""
        sql = " UNION DISTINCT ".join(
            f"SELECT DISTINCT source_object FROM `{self.table_id(table)}`" for table in TABLES.values()
        )
        return {row["source_object"] for row in self.query(sql)}

    def append(self, kind: str, rows: list[dict]) -> None:
        loaded_at = datetime.now(timezone.utc)
        self.load_rows(TABLES[kind], COLUMNS[kind], [{**row, "loaded_at": loaded_at} for row in rows])
