"""Augment effect values, gameplay tags and references, from what augment assets name.

Effects come from curve tables. An augment that comes in several versions (Booster Pack, Booster Pack+) often shares one table with
them, holding a row per version (`CombinedChampsValueNormal`, `CombinedChampsValuePlus`). From a shared
table an augment takes only the rows its asset or tooltip names.

References are the units, items and traits an augment's asset names. Most are what it gives, but the
asset doesn't say when, how many, or whether it only checks for them.
"""

from __future__ import annotations

import collections
import logging
import re
import struct
from typing import Any

from tft_set_info_tools.unreal.assets import ExtractedFiles, TftAsset, package_path
from tft_set_info_tools.unreal.curves import Keys, read_curve_table

logger = logging.getLogger(__name__)

CLIENT_TAG_PREFIXES = ("Augment.", "Item.", "Trait.")
REFERENCE_TYPES = {"Champion": "unit", "Item": "item", "Trait": "trait"}
TOOLTIP_ROW = re.compile(r'<TFT\w+\b[^>]*?\b(?:row|fallbackRow)="([^"]+)"', re.IGNORECASE)


def _is_curve_table(package: str) -> bool:
    return package.startswith("/") and package.rsplit("/", 1)[1].lower().startswith("ct_")


def table_packages(asset: TftAsset) -> list[str]:
    """The curve tables an asset uses, lowercased.

    An asset can also import a sibling's table, with the same rows at other values, so imports only
    count when the asset names no table itself.
    """
    for packages in (asset.names, asset.imports):
        tables = sorted({p.lower() for p in packages if _is_curve_table(p)})
        if tables:
            return tables
    return []


def _named_rows(asset: TftAsset) -> set[str]:
    rows = {name.lower() for name in asset.names}
    for text in asset.texts:
        rows.update(row.strip().lower() for row in TOOLTIP_ROW.findall(text or ""))
    return rows


def effect_value(keys: Keys) -> float | dict[str, float]:
    """A row's value, or {x: value} for a row that varies along its curve (by stage, say)."""
    values = {y for _, y in keys}
    return values.pop() if len(values) == 1 else {f"{x:g}": y for x, y in keys}


def augment_effects(files: ExtractedFiles, assets: list[TftAsset]) -> dict[str, dict[str, Any]]:
    """{augment api name: {row: value}} for augments with a curve table."""
    # References don't always match the folders' case.
    paths = {package_path(p).lower(): p for p in files.find("*/CT_*.uasset")}
    tables_by_asset = {a: [t for t in table_packages(a) if t in paths] for a in assets if a.kind == "Augment"}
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
        values = {
            row: effect_value(keys)
            for table in tables
            for row, keys in rows_by_table.get(table, {}).items()
            if keys and (uses[table] == 1 or row.lower() in named)
        }
        if values:
            effects[asset.api_name] = values
    return effects


def add_augment_effects(data: dict[str, Any], effects: dict[str, dict[str, Any]]) -> int:
    """Fill in augments' `effects`; return how many have any."""
    for item in data["items"]:
        if item["apiName"] in effects:
            item["effects"] = effects[item["apiName"]]
    return len(effects)


def augment_tags(assets: list[TftAsset]) -> dict[str, list[str]]:
    """{augment api name: its gameplay tags}."""
    return {a.api_name: sorted({n for n in a.names if n.startswith(CLIENT_TAG_PREFIXES)})
            for a in assets if a.kind == "Augment"}


def augment_references(assets: list[TftAsset]) -> dict[str, list[dict[str, str]]]:
    """{augment api name: [{type, apiName}, ...]}, for the units, items and traits each asset names."""
    by_package = {a.package.lower(): a for a in assets if a.kind in REFERENCE_TYPES}
    references = {}
    for asset in assets:
        if asset.kind != "Augment":
            continue
        packages = {p.lower() for p in [*asset.names, *asset.imports]}
        named = sorted({(REFERENCE_TYPES[by_package[p].kind], by_package[p].api_name)
                        for p in packages & by_package.keys()})
        references[asset.api_name] = [{"type": kind, "apiName": api_name} for kind, api_name in named]
    return references


def add_augment_metadata(data: dict[str, Any], tags: dict[str, list[str]],
                         references: dict[str, list[dict[str, str]]]) -> None:
    """Give augments their `clientTags` and `references`. `tags` holds CDragon's codes instead."""
    for item in data["items"]:
        if item["apiName"] in tags:
            item["clientTags"] = tags[item["apiName"]]
            item["references"] = references[item["apiName"]]
