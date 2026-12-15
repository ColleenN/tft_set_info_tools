"""The stat bonuses items list above their effect, valued from each item's curve table.

An item's tooltip opens with a stat block: one `<TFTCurveTable row="..." icon="..." type="stat"/>`
tag per stat. Row names differ from item to item (`Base_AP`, `AbilityPower`, `EmblemAP`), but the
icon always names the stat. The rows live in the curve table the item's asset names (`/.../CT_*`).
A stat computed in game is a `<TFTAttribute fallbackRow="..." type="stat"/>` tag instead, valued from
its fallback row.
"""

from __future__ import annotations

import logging
import re
import struct
from typing import Any

from tft_set_info_tools.schema.vocab import ItemStat
from tft_set_info_tools.unreal.assets import ExtractedFiles, TftAsset, package_path
from tft_set_info_tools.unreal.curves import Keys, evaluate, read_curve_table

logger = logging.getLogger(__name__)

STAT_TAG = re.compile(r"<(?:TFTCurveTable|TFTAttribute)\b[^>]*\btype=\"stat\"[^>]*/>", re.IGNORECASE)
ATTRIBUTE = re.compile(r'(\w+)="([^"]*)"')
STATS_BY_ICON = {
    "ad": ItemStat.AD,
    "ap": ItemStat.AP,
    "as": ItemStat.ATTACK_SPEED,
    "health": ItemStat.HEALTH,
    "armor": ItemStat.ARMOR,
    "mr": ItemStat.MAGIC_RESIST,
    "dura": ItemStat.DURABILITY,
    "damageamp": ItemStat.DAMAGE_AMP,
    "mana": ItemStat.MANA,
    "manaregen": ItemStat.MANA,
    "critchance": ItemStat.CRIT_CHANCE,
    "omnivamp": ItemStat.OMNIVAMP,
}


def stat_tags(texts: list[str]) -> list[dict[str, str]]:
    """The attributes of every stat tag in the texts, lowercased keys, first occurrence of each row."""
    tags, rows = [], set()
    for text in texts:
        for m in STAT_TAG.finditer(text):
            tag = {k.lower(): v for k, v in ATTRIBUTE.findall(m.group(0))}
            tag.setdefault("row", tag.get("fallbackrow", ""))
            if tag["row"] and tag["row"] not in rows:
                rows.add(tag["row"])
                tags.append(tag)
    return tags


def stat_value(keys: Keys, number_format: str | None) -> float:
    """The bonus a row gives, as a fraction for percent stats.

    `percentMinusOne` rows hold a multiplier (1.1 is +10%) and `invertedPercent`
    rows a damage-taken factor (0.9 is 10% durability).
    """
    value = evaluate(keys, 1)
    match (number_format or "").lower():
        case "percentminusone":
            value -= 1
        case "invertedpercent":
            value = 1 - value
    return round(value, 4)


def _curve_rows(asset: TftAsset, files: ExtractedFiles, tables: dict[str, str]) -> dict[str, Keys]:
    rows: dict[str, Keys] = {}
    for name in asset.names:
        path = tables.get(name.lower()) if name.startswith("/") and "/ct_" in name.lower() else None
        if path is None:
            continue
        try:
            rows.update(read_curve_table(files.read(path)))
        except (ValueError, struct.error):
            logger.debug("skipping %s: not a table of curves", path)
    return rows


def item_stats(files: ExtractedFiles, assets: list[TftAsset]) -> dict[str, dict[str, float]]:
    """{item api name: {stat: value}} for items whose tooltip has a stat block."""
    # References don't always match the folders' case.
    tables = {package_path(p).lower(): p for p in files.find("*/CT_*.uasset")}
    stats: dict[str, dict[str, float]] = {}
    for asset in assets:
        tags = stat_tags(asset.texts) if asset.kind == "Item" else []
        if not tags:
            continue
        rows = _curve_rows(asset, files, tables)
        values: dict[str, float] = {}
        for tag in tags:
            stat = STATS_BY_ICON.get(tag.get("icon", "").lower().removeprefix("icon."))
            if stat is None:
                logger.warning("%s: no stat for icon %r (row %s)", asset.api_name, tag.get("icon"), tag["row"])
                continue
            if tag["row"] not in rows:
                logger.warning("%s: no curve row %r for its %s", asset.api_name, tag["row"], stat.value)
                continue
            values[stat.value] = round(values.get(stat.value, 0) + stat_value(rows[tag["row"]], tag.get("format")), 4)
        stats[asset.api_name] = values
    return stats


def add_item_stats(data: dict[str, Any], stats: dict[str, dict[str, float]]) -> int:
    """Give every item a `stats` dict (empty without a stat block); return how many have one."""
    for item in data["items"]:
        item["stats"] = stats.get(item["apiName"], {})
    return sum(1 for item in data["items"] if item["stats"])
