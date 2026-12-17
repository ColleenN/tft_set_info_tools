"""Turn extracted client files into a gzipped en_us.json capture and its metadata, ready to upload.

The capture takes the shape of a CDragon export, so it goes through the same
loader as mirrored CDragon captures. The client's own item tags are replaced
with the CDragon codes the loader classifies items by.
"""

from __future__ import annotations

import datetime
import gzip
import hashlib
import json
import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tft_set_info_tools.schema.cdragon import CDragonSchema
from tft_set_info_tools.schema.vocab import SET_MECHANIC_ITEM_TAG, AugmentTier, ItemType
from tft_set_info_tools.unreal.assets import ExtractedFiles, load_assets, read_strings, scan_recipes
from tft_set_info_tools.unreal.augments import add_augment_metadata, augment_references, augment_tags
from tft_set_info_tools.unreal.effects import add_effects, curve_effects
from tft_set_info_tools.unreal.item_stats import add_item_stats, item_stats
from tft_set_info_tools.unreal.set_data import build_tft_data, enrich, latest_set, set_entry
from tft_set_info_tools.unreal.shop_charms import shop_charms
from tft_set_info_tools.unreal.unlocks import unlock_conditions
from tft_set_info_tools.unreal.zen import ZenPackage

logger = logging.getLogger(__name__)

BUILD_PATTERN = re.compile(r"^[A-Za-z]+-(\d+\.\d+)\.\d+\.(\d+)$")
MIRROR_TARGET = "client-extract"
COMPLETED_ITEM_TAG = "{7ea41d13}"
"""CDragon's code for a completed (craftable) item."""
TAG_CODES = {
    "Item.Equippable.Item.Component": ItemType.COMPONENT.type_hash,
    "Item.Equippable.Item.Craftable": COMPLETED_ITEM_TAG,
    "Item.Equippable.Item.Artifact": ItemType.ARTIFACT.type_hash,
    "Item.Equippable.Item.Radiant": ItemType.RADIANT.type_hash,
    "Item.Equippable.Item.Emblem": ItemType.EMBLEM.type_hash,
    "Item.Equippable.Item.Emblem.Elusive": ItemType.EMBLEM.type_hash,
    "Item.Equippable.Item.Support": ItemType.SUPPORT.type_hash,
    "Item.Equippable.Item.Tacticians": ItemType.TAC_ITEM.type_hash,
    "Item.Equippable.Item.ThiefsGloves": ItemType.TG_ITEM.type_hash,
}
AUGMENT_TIER_CODES = {
    "Augment.Tier.Silver": AugmentTier.SILVER.value,
    "Augment.Tier.Gold": AugmentTier.GOLD.value,
    "Augment.Tier.Prismatic": AugmentTier.PRISMATIC.value,
}
# On augments and consumables these tags name the items they grant or act on
# (Band of Thieves, Salvager), not what the asset is, so they get no code.
NOT_ITEMS_OF_THEIR_TAGS = ("Augment.", "Item.Equippable.Consumable")
SET_MECHANIC_PATTERN = re.compile(r"^Item\.Equippable\.Item\.Set\d+\.")
UNIQUE_TRAIT_EFFECTS = [{"maxUnits": 25, "minUnits": 1, "style": 6, "variables": {}}]


class ConversionError(Exception):
    """The extracted data needs a decision by hand before it can be uploaded."""


@dataclass(frozen=True)
class Upload:
    capture: Path
    metadata: Path
    fields: dict[str, str]


def cdragon_version(build: str) -> str:
    """`rls-19.1.0.6018196` -> `19.1.6018196+rls-19.1.0.6018196`, CDragon's version format."""
    m = BUILD_PATTERN.match(build)
    if not m:
        raise ValueError(f"not a client build like rls-19.1.0.6018196: {build}")
    return f"{m.group(1)}.{m.group(2)}+{build}"


def shop_units(files: ExtractedFiles, set_number: int) -> set[str]:
    """The champions in the set's shop pool, from the client's champions table."""
    paths = files.find(f"*/DT_{set_number}_ChampionsTable.uasset")
    if not paths:
        raise FileNotFoundError(f"DT_{set_number}_ChampionsTable.uasset is not among the extracted files")
    names = ZenPackage(files.read(paths[0])).names
    return {n for n in names if "/" not in n and n.startswith("DA_")}


def trait_styles(effects: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Breakpoint styles as CDragon numbers them: 1 for the first, 4 for the last, 3 between.

    A trait with no breakpoints is unique, and gets one breakpoint at a single unit.
    """
    if not effects:
        return [dict(e) for e in UNIQUE_TRAIT_EFFECTS]
    for i, effect in enumerate(effects):
        effect["style"] = 4 if i == len(effects) - 1 else 1 if i == 0 else 3
    return effects


def add_tag_codes(data: dict[str, Any], set_number: int) -> None:
    """Replace each item's client tags with the CDragon codes the loader reads.

    Items get the codes in TAG_CODES, except augments and consumables (see
    NOT_ITEMS_OF_THEIR_TAGS); augments get their tiers' codes. A set
    mechanic's item (an `Item.Equippable.Item.Set<N>.*` client tag) that the
    loader still wouldn't count as equippable gets SET_MECHANIC_ITEM_TAG. An
    emblem's traits become its incompatibleTraits, which is where the loader
    reads the trait it grants.
    """
    schema = CDragonSchema()
    trait_names = {t["name"]: t["apiName"] for t in set_entry(data, set_number)["traits"]}
    for item in data["items"]:
        tags = item["tags"]
        codes = [AUGMENT_TIER_CODES[t] for t in tags if t in AUGMENT_TIER_CODES]
        if not any(t.startswith(NOT_ITEMS_OF_THEIR_TAGS) for t in tags):
            codes += [TAG_CODES[t] for t in tags if t in TAG_CODES]
        item["tags"] = list(dict.fromkeys(codes))
        if any(SET_MECHANIC_PATTERN.match(t) for t in tags) and not schema.is_equippable_item(item):
            item["tags"].append(SET_MECHANIC_ITEM_TAG)
        if ItemType.EMBLEM.type_hash in item["tags"]:
            item["incompatibleTraits"] = [trait_names[n] for n in item.get("associatedTraits") or [] if n in trait_names]


def finish(data: dict[str, Any], shop: set[str], unlocks: dict[str, str | None], set_number: int,
           build: str) -> None:
    """The loader-facing fixes besides item tags."""
    for item in data["items"]:
        item["unique"] = bool(item["unique"])
    for s in [data["sets"][str(set_number)], set_entry(data, set_number)]:
        for champion in s["champions"]:
            champion["shopUnit"] = champion["apiName"] in shop
            champion["unlockable"] = champion["apiName"] in unlocks
            champion["unlockCondition"] = unlocks.get(champion["apiName"])
    for trait in set_entry(data, set_number)["traits"]:
        trait["effects"] = trait_styles(trait["effects"])
    data["build"] = build


def write_upload(data: dict[str, Any], output: str | os.PathLike[str], build: str, set_number: int,
                 locale: str = "en-US", channel: str = "live", source: str | None = None) -> Upload:
    """Write `<timestamp>_<locale>.json.gz` and `metadata_<timestamp>.json` into `output`."""
    now = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
    stamp, captured_at = now.strftime("%Y%m%dT%H%M%SZ"), now.strftime("%Y-%m-%dT%H:%M:%SZ")
    raw = json.dumps(data, ensure_ascii=False).encode()
    fields = {
        "mirror-target": MIRROR_TARGET,
        "source-url": source or f"manual:tft-{channel}-client-extract-set{set_number}",
        "captured-at": captured_at,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "size-bytes": str(len(raw)),
        "channel": channel,
        "cdragon-version": cdragon_version(build),
        "cdragon-status": f"{captured_at} done",
    }
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    capture = output / f"{stamp}_{locale.replace('-', '_').lower()}.json.gz"
    capture.write_bytes(gzip.compress(raw, mtime=0))
    metadata = output / f"metadata_{stamp}.json"
    metadata.write_text(json.dumps(fields, indent=1), encoding="utf-8")
    return Upload(capture, metadata, fields)


def convert(roots: list[str | os.PathLike[str]], build: str, output: str | os.PathLike[str], *,
            set_number: int | None = None, locale: str = "en-US", channel: str = "live",
            source: str | None = None, raw_output: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """Build an upload from folders of extracted files; return a summary of it.

    `channel` and `source` go in the capture's metadata: the channel it was
    extracted from, and where the files came from (e.g. a release manifest URL).
    """
    cdragon_version(build)
    files = ExtractedFiles(*roots)
    strings = read_strings(files, locale)
    assets = load_assets(files, strings)
    if set_number is None:
        set_number = latest_set(assets)
        if set_number is None:
            raise ConversionError("no set's champions are among the extracted files")
    data = build_tft_data(assets, set_number)
    if not set_entry(data, set_number)["champions"]:
        raise ConversionError(f"no Set {set_number} champions are among the extracted files")
    counts = enrich(files, data, scan_recipes(files), set_number)
    counts["item_stats"] = add_item_stats(data, item_stats(files, assets))
    counts["item_effects"] = add_effects(data, curve_effects(files, assets, "Item"))
    counts["augment_effects"] = add_effects(data, curve_effects(files, assets, "Augment"))
    add_augment_metadata(data, augment_tags(assets), augment_references(assets))
    charms = set_entry(data, set_number)["shopCharms"] = shop_charms(files, strings, set_number)
    if raw_output:
        Path(raw_output).parent.mkdir(parents=True, exist_ok=True)
        Path(raw_output).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    add_tag_codes(data, set_number)
    shop = shop_units(files, set_number)
    unlocks = unlock_conditions(files, assets, strings, set_number)
    missing = sorted(name for name, condition in unlocks.items() if condition is None)
    if missing:
        logger.warning("locked champions with no unlock condition text: %s", ", ".join(missing))
    finish(data, shop, unlocks, set_number, build)
    upload = write_upload(data, output, build, set_number, locale, channel, source)
    return {"file": upload.capture.name, "metadata": upload.metadata.name, **upload.fields,
            "set": set_number, "shop_units": len(shop), "unlockable_units": len(unlocks),
            "shop_charms": len(charms), **{f"enriched_{k}": v for k, v in counts.items()}}
