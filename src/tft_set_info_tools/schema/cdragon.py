"""Community Dragon schema."""

from __future__ import annotations

from tft_set_info_tools.schema.base import SetDataSchema
from tft_set_info_tools.schema.models import ExtractedSet
from tft_set_info_tools.schema.vocab import (
    AUGMENT_HASH_MARKER,
    SET_MECHANIC_ITEM_TAG,
    AugmentTier,
    Component,
    ItemType,
)

# Legacy CDragon-hash-tag/api-name vocabulary, ported byte-for-byte from the
# tft_tools seed_gen package.
#
# CDragon uses two component naming schemes: the long-standing TFT_Item_*
# names, and the DA_Component_* names newer sets (e.g. TFTSet18) use for both
# their component items and the "composition" recipes of their craftables.
# Both are mapped here, since one CDragon payload carries both schemes.
_COMPONENT_API_NAMES = {
    "TFT_Item_BFSword": Component.SWORD,
    "TFT_Item_ChainVest": Component.VEST,
    "TFT_Item_FryingPan": Component.PAN,
    "TFT_Item_GiantsBelt": Component.BELT,
    "TFT_Item_NeedlesslyLargeRod": Component.ROD,
    "TFT_Item_NegatronCloak": Component.CLOAK,
    "TFT_Item_RecurveBow": Component.BOW,
    "TFT_Item_SparringGloves": Component.GLOVES,
    "TFT_Item_Spatula": Component.SPATULA,
    "TFT_Item_TearOfTheGoddess": Component.TEAR,
    "DA_Component_BFSword": Component.SWORD,
    "DA_Component_ChainVest": Component.VEST,
    "DA_Component_FryingPan": Component.PAN,
    "DA_Component_GiantsBelt": Component.BELT,
    "DA_Component_NeedlesslyLargeRod": Component.ROD,
    "DA_Component_NegatronCloak": Component.CLOAK,
    "DA_Component_RecurveBow": Component.BOW,
    "DA_Component_SparringGloves": Component.GLOVES,
    "DA_Component_Spatula": Component.SPATULA,
    "DA_Component_TearOfTheGoddess": Component.TEAR,
}

_EQUIPPABLE_ITEM_HASHES = {
    "component",
    "{27557a09}",
    "{44ace175}",
    "{d304f83b}",
    "{7ea41d13}",
    "{6ef5c598}",
    "{ebcd1bac}",
    "{eda79d90}",
    "{218b53a5}",
    "{a3eeef8b}",
    "{b73b012f}",
    SET_MECHANIC_ITEM_TAG,
}

WISP_TAG = "{5b609ae2}"
"""Set 18's wisps, the set mechanic."""

_NON_EQUIPPABLE_ITEM_HASHES = {
    WISP_TAG,
    "Consumable",
    "TFT_Consumable_ItemRemover",
    "TFT_Consumable_ItemReroller",
    "{b4fe26c6}",
    "{fb608fdb}",
    "{56b1acc8}",
}


# Tags confirmed to carry no meaning for classification. Tags on excluded
# items that are in neither this set nor the vocabulary above get logged by
# TFTSetData, so add a tag here once it's been checked.
_IGNORED_ITEM_TAGS = {
    "{016eafa1}",  # Gwen's Scissors (set 16 consumable)
    "{d02ae323}",  # TFT6_Augment_FourScore
    "{d12ae4b6}",  # TFT6_Augment_FourScore
    "{ec243f6b}",  # Sentinel Swarm
}

_RECOGNIZED_ITEM_TAGS = (
    _EQUIPPABLE_ITEM_HASHES
    | _NON_EQUIPPABLE_ITEM_HASHES
    | _IGNORED_ITEM_TAGS
    | {t.type_hash for t in ItemType}
    | {t.value for t in AugmentTier}
    | {AUGMENT_HASH_MARKER}
)


class CDragonSchema(SetDataSchema):
    """Community Dragon shape: {"setData": [{...one entry per set...}], "items": [...]}.

    Items and augments share the top-level "items" pool; each set entry lists
    which of them are its items and which are its augments. That split is
    taken from the set entry rather than from AUGMENT_HASH_MARKER, which
    newer sets (e.g. TFTSet18) leave off many augments.
    """

    @staticmethod
    def matches(raw: dict) -> bool:
        return "setData" in raw

    def latest_set_number(self, raw: dict) -> int:
        return max(entry["number"] for entry in raw["setData"])

    def _set_entry(self, raw: dict, set_num: int) -> dict:
        """The standard-mode entry for set_num.

        setData carries several entries per set number (PAIRS, PvE, TURBO and
        event variants alongside the standard one), in no particular order,
        so the entry is picked by its "TFTSet<n>" mutator. Sets with no such
        entry (e.g. set 1, which only has "TFTSetTutorial") fall back to the
        first entry with a matching number.
        """
        candidates = [e for e in raw["setData"] if e["number"] == set_num]
        if not candidates:
            raise ValueError(f"Could not locate set {set_num} in the provided data")
        standard = f"TFTSet{set_num}"
        return next((e for e in candidates if e["mutator"] == standard), candidates[0])

    def extract(self, raw: dict, set_num: int) -> ExtractedSet:
        entry = self._set_entry(raw, set_num)
        item_names = set(entry["items"])
        augment_names = set(entry["augments"])
        items = [i for i in raw["items"] if i["apiName"] in item_names]
        augments = [i for i in raw["items"] if i["apiName"] in augment_names]
        return ExtractedSet(
            mutator=entry["mutator"],
            units=entry["champions"],
            traits=entry["traits"],
            items=items,
            augments=augments,
            shop_charms=entry.get("shopCharms") or [],
        )

    def get_item_types(self, item: dict) -> frozenset[ItemType]:
        tags = item.get("tags", [])
        return frozenset(t for t in ItemType if t.type_hash in tags)

    def get_augment_tiers(self, augment: dict) -> frozenset[AugmentTier]:
        tags = augment.get("tags", [])
        return frozenset(t for t in AugmentTier if t.value in tags)

    def get_component(self, item: dict) -> Component | None:
        return _COMPONENT_API_NAMES.get(item["apiName"])

    def is_equippable_item(self, item: dict) -> bool:
        tags = set(item.get("tags", []))
        if tags & _NON_EQUIPPABLE_ITEM_HASHES:
            return False
        if "Armory" in item["apiName"]:
            return False
        if tags & _EQUIPPABLE_ITEM_HASHES:
            return item["apiName"] != "TFT16_Item_Bilgewater_BrigandsDice"
        return item["apiName"] == "TFT9_Item_CrownOfDemacia"

    def unrecognized_tags(self, item: dict) -> frozenset[str]:
        return frozenset(t for t in item.get("tags", []) if t not in _RECOGNIZED_ITEM_TAGS)
