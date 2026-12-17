"""Augments' gameplay tags and references, from what their assets name.

References are the units, items and traits an augment's asset names. Most are what it gives, but the
asset doesn't say when, how many, or whether it only checks for them.
"""

from __future__ import annotations

from typing import Any

from tft_set_info_tools.unreal.assets import TftAsset

CLIENT_TAG_PREFIXES = ("Augment.", "Item.", "Trait.")
REFERENCE_TYPES = {"Champion": "unit", "Item": "item", "Trait": "trait"}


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
