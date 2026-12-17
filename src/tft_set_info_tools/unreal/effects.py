"""Item and augment effect values, from the curve tables their assets name.

Several versions of an augment (Booster Pack, Booster Pack+) often share one table, with a row per
version (`CombinedChampsValueNormal`, `CombinedChampsValuePlus`). From a table shared with others of
its kind, an item or augment takes only the rows its asset or tooltip names.

Rows behind an item's stat block are left out: they're its stats (see item_stats.py).
"""

from __future__ import annotations

import collections
import logging
import re
import struct
from typing import Any

from tft_set_info_tools.unreal.assets import ExtractedFiles, TftAsset, package_path
from tft_set_info_tools.unreal.curves import Keys, read_curve_table
from tft_set_info_tools.unreal.item_stats import stat_tags

logger = logging.getLogger(__name__)

TOOLTIP_ROW = re.compile(r'<TFT\w+\b[^>]*?\b(?:row|fallbackRow)="([^"]+)"', re.IGNORECASE)


def _named_rows(asset: TftAsset) -> set[str]:
    rows = {name.lower() for name in asset.names}
    for text in asset.texts:
        rows.update(row.strip().lower() for row in TOOLTIP_ROW.findall(text or ""))
    return rows


def effect_value(keys: Keys) -> float | dict[str, float]:
    """A row's value, or {x: value} for a row that varies along its curve (by stage, say)."""
    values = {y for _, y in keys}
    return values.pop() if len(values) == 1 else {f"{x:g}": y for x, y in keys}


def curve_effects(files: ExtractedFiles, assets: list[TftAsset], kind: str) -> dict[str, dict[str, Any]]:
    """{api name: {row: value}} for the assets of a kind ("Item" or "Augment") with a curve table."""
    paths = {package_path(p).lower(): p for p in files.find("*/CT_*.uasset")}
    tables_by_asset = {a: [t for t in a.curve_tables() if t in paths] for a in assets if a.kind == kind}
    uses = collections.Counter(t for tables in tables_by_asset.values() for t in tables)
    rows_by_table: dict[str, dict[str, Keys]] = {}
    for table in uses:
        try:
            rows_by_table[table] = read_curve_table(files.read(paths[table]))
        except (ValueError, struct.error):
            logger.debug("skipping %s: not a table of curves", paths[table])

    effects: dict[str, dict[str, Any]] = {}
    for asset, tables in tables_by_asset.items():
        named = _named_rows(asset)
        stat_rows = {tag["row"].lower() for tag in stat_tags(asset.texts)} if kind == "Item" else set()
        values = {
            row: effect_value(keys)
            for table in tables
            for row, keys in rows_by_table.get(table, {}).items()
            if keys and row.lower() not in stat_rows and (uses[table] == 1 or row.lower() in named)
        }
        if values:
            effects[asset.api_name] = values
    return effects


def add_effects(data: dict[str, Any], effects: dict[str, dict[str, Any]]) -> int:
    """Fill in items' or augments' `effects`; return how many have any."""
    for item in data["items"]:
        if item["apiName"] in effects:
            item["effects"] = effects[item["apiName"]]
    return len(effects)
