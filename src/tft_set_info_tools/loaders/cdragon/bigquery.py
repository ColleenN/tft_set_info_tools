"""Writing reference rows to BigQuery.

Each reference table gets its generator's columns plus VERSION_COLUMNS, so
every row says which capture, channel, build and set it came from. Tables are
only appended to: a new capture adds a full copy of its sets' rows.

A capture counts as loaded on a channel once it has a row for that channel
in loaded_captures, which is written after all of its reference rows. The
same object can be loaded under more than one channel.

capture_changes has one row per client capture: whether it's a new patch
and whether it changed the game data (see ``loaders.cdragon.changes``), and
capture_change_details one row per change, with old and new values as JSON
text. They're written separately from loaded_captures, so captures loaded
before they existed get rows too. A capture's details are written before its
capture_changes row; remove_partial_changes() deletes details left without
one. A run that dies
partway through a capture leaves rows with no loaded_captures entry;
remove_partial_loads() deletes those before the capture is loaded again.
"""

from __future__ import annotations

from datetime import datetime, timezone

from tft_set_info_tools.loaders.bigquery import TableWriter
from tft_set_info_tools.scripts.reference_tables import REFERENCE_TABLES

VERSION_COLUMNS = {
    "channel": "STRING",
    "build": "STRING",
    "cdragon_version": "STRING",
    "cdragon_status": "STRING",
    "captured_at": "TIMESTAMP",
    "source_object": "STRING",
    "set_number": "INT64",
    "mutator": "STRING",
}

LOADED_CAPTURES_TABLE = "loaded_captures"
LOADED_CAPTURES_COLUMNS = {
    "source_object": "STRING",
    "team_planner_object": "STRING",
    "channel": "STRING",
    "captured_at": "TIMESTAMP",
    "cdragon_version": "STRING",
    "outcome": "STRING",
    "detail": "STRING",
    "loaded_at": "TIMESTAMP",
}

CAPTURE_CHANGES_TABLE = "capture_changes"
CAPTURE_CHANGES_COLUMNS = {
    "source_object": "STRING",
    "channel": "STRING",
    "cdragon_version": "STRING",
    "patch": "STRING",
    "revision": "INT64",
    "new_patch": "BOOL",
    "data_changed": "BOOL",
    "change_count": "INT64",
    "compared_with": "STRING",
    "origin": "STRING",
    "recorded_at": "TIMESTAMP",
}

CAPTURE_CHANGE_DETAILS_TABLE = "capture_change_details"
CAPTURE_CHANGE_DETAILS_COLUMNS = {
    "source_object": "STRING",
    "channel": "STRING",
    "revision": "INT64",
    "compared_with": "STRING",
    "kind": "STRING",
    "api_name": "STRING",
    "name": "STRING",
    "field": "STRING",
    "old_value": "STRING",
    "new_value": "STRING",
    "summary": "STRING",
    "recorded_at": "TIMESTAMP",
}

LOADED = "loaded"
SKIPPED = "skipped"


def table_columns(name: str) -> dict[str, str]:
    if name == LOADED_CAPTURES_TABLE:
        return LOADED_CAPTURES_COLUMNS
    if name == CAPTURE_CHANGES_TABLE:
        return CAPTURE_CHANGES_COLUMNS
    if name == CAPTURE_CHANGE_DETAILS_TABLE:
        return CAPTURE_CHANGE_DETAILS_COLUMNS
    return {**VERSION_COLUMNS, **REFERENCE_TABLES[name].columns}


class ReferenceWriter(TableWriter):
    """Writes to the reference tables and loaded_captures in one dataset."""

    def ensure_tables(self) -> None:
        for name in [*REFERENCE_TABLES, LOADED_CAPTURES_TABLE, CAPTURE_CHANGES_TABLE, CAPTURE_CHANGE_DETAILS_TABLE]:
            self.ensure_table(name, table_columns(name))

    def recorded_captures(self) -> set[tuple[str, str]]:
        """(source object, channel) pairs already loaded or skipped."""
        rows = self.query(
            f"SELECT DISTINCT source_object, channel FROM `{self.table_id(LOADED_CAPTURES_TABLE)}`"
        )
        return {(row["source_object"], row["channel"]) for row in rows}

    def recorded_changes(self) -> set[str]:
        """Source objects that already have a capture_changes row."""
        rows = self.query(f"SELECT DISTINCT source_object FROM `{self.table_id(CAPTURE_CHANGES_TABLE)}`")
        return {row["source_object"] for row in rows}

    def remove_partial_changes(self) -> None:
        """Delete change details whose capture never got its capture_changes row."""
        self.query(
            f"DELETE FROM `{self.table_id(CAPTURE_CHANGE_DETAILS_TABLE)}` d WHERE NOT EXISTS "
            f"(SELECT 1 FROM `{self.table_id(CAPTURE_CHANGES_TABLE)}` c WHERE c.source_object = d.source_object)"
        )

    def remove_partial_loads(self) -> set[tuple[str, str]]:
        """Delete rows from captures that never reached loaded_captures on their channel.

        Returns the (source object, channel) pairs removed.
        """
        loaded = self.table_id(LOADED_CAPTURES_TABLE)

        def unrecorded(alias: str) -> str:
            return (
                f"NOT EXISTS (SELECT 1 FROM `{loaded}` l "
                f"WHERE l.source_object = {alias}.source_object AND l.channel = {alias}.channel)"
            )

        union = " UNION ALL ".join(
            f"SELECT DISTINCT source_object, channel FROM `{self.table_id(name)}`" for name in REFERENCE_TABLES
        )
        rows = self.query(f"SELECT DISTINCT source_object, channel FROM ({union}) r WHERE {unrecorded('r')}")
        partial = {(row["source_object"], row["channel"]) for row in rows}
        if partial:
            for name in REFERENCE_TABLES:
                self.query(f"DELETE FROM `{self.table_id(name)}` t WHERE {unrecorded('t')}")
        return partial

    def append(self, name: str, rows: list[dict]) -> None:
        self.load_rows(name, table_columns(name), rows)

    def record(
        self,
        source_object: str,
        team_planner_object: str | None,
        channel: str,
        captured_at: datetime,
        cdragon_version: str | None,
        outcome: str,
        detail: str | None = None,
    ) -> None:
        self.append(
            LOADED_CAPTURES_TABLE,
            [
                {
                    "source_object": source_object,
                    "team_planner_object": team_planner_object,
                    "channel": channel,
                    "captured_at": captured_at,
                    "cdragon_version": cdragon_version,
                    "outcome": outcome,
                    "detail": detail,
                    "loaded_at": datetime.now(timezone.utc),
                }
            ],
        )
