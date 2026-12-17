"""Charms: what a shop slot can hold besides a champion.

A charm runs an ability when bought, which can give the player something, but the charm itself can't be
held. It has a name, a description and a cost tier of its own, but no `Identifier.*` tag, so it isn't
one of the assets `load_assets` returns.
"""

from __future__ import annotations

from typing import Any

from tft_set_info_tools.unreal.assets import ExtractedFiles, TftAsset
from tft_set_info_tools.unreal.locres import LocresFile
from tft_set_info_tools.unreal.set_data import COSTS, PORTRAIT
from tft_set_info_tools.unreal.unlocks import TAG_PATTERN

SHOP_COMPONENT = "ShopComponent"
# Champions and items have a shop component too, but they can also be dragged.
DRAG_COMPONENT = "DragComponent"
ABILITY_PREFIX = "GA_"
CLASS_SUFFIX = "_C"


def is_charm(names: list[str]) -> bool:
    return SHOP_COMPONENT in names and DRAG_COMPONENT not in names


def build_charm(asset: TftAsset) -> dict[str, Any]:
    name, desc = (asset.texts + [None, None])[:2]
    return {
        "ability": next((n.removesuffix(CLASS_SUFFIX) for n in asset.names
                         if n.startswith(ABILITY_PREFIX) and n.endswith(CLASS_SUFFIX)), None),
        "apiName": asset.api_name,
        "cost": next((COSTS[n] for n in asset.names if n in COSTS), None),
        "desc": desc,
        "icon": asset.texture(PORTRAIT),
        "name": TAG_PATTERN.sub("", name).strip() if name else asset.api_name,
    }


def shop_charms(files: ExtractedFiles, strings: LocresFile, set_number: int) -> list[dict[str, Any]]:
    """The set's charms, cheapest first."""
    charms = []
    for path in files.find(f"*/Set_{set_number}/Content/*/DA_*.uasset"):
        data = files.read(path)
        if SHOP_COMPONENT.encode() not in data:
            continue
        asset = TftAsset(path, data, strings)
        if is_charm(asset.names):
            charms.append(build_charm(asset))
    return sorted(charms, key=lambda c: (c["cost"] or 0, c["apiName"]))
