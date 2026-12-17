"""Structured representation of a single TFT set's metadata."""

from __future__ import annotations

import logging
import re
from collections import Counter

from tft_set_info_tools.datasource import CDragonDataSource, DefaultDataSource, TFTDataSource
from tft_set_info_tools.schema import (
    Augment,
    AugmentReference,
    AugmentTag,
    AugmentTier,
    Item,
    ItemStat,
    ItemType,
    SetDataSchema,
    ShopCharm,
    TraitStyle,
    TraitTier,
    Unit,
    UnitTrait,
    detect_schema,
)
from tft_set_info_tools.set_data.legacy_vocab import (
    COMPONENT_COLUMN_NAMES,
    ITEM_TYPE_COLUMN_NAMES,
    SUMMON_UNITS,
)
from tft_set_info_tools.trait_bonuses import TraitTierBonus, load_trait_tier_bonuses


logger = logging.getLogger(__name__)

# TFT Team Planner code shape: a version header, 10 champion slots, then the
# set's mutator. Two versions are in the wild:
#
# - v1 ("01" header): 10 slots of 2 hex digits each (e.g.
#   "010102030405060708090ATFTSet13"), champion IDs assigned by sorting shop
#   units alphabetically by apiName. This is the documented spec:
#   https://gist.github.com/bangingheads/243e396f78be1a4d49dc0577abf57a0b
# - v2 ("02" header): 10 slots of 3 hex digits each, needed once a set's
#   champion count outgrows v1's 1-byte (0-255) id space. Champion IDs are
#   the real `team_planner_code` values Community Dragon publishes per
#   champion (undocumented; reverse-engineered from a live TFTSet18 code).
_TEAM_PLANNER_CODE_RE = re.compile(
    r"\A(?P<version>0[12])(?P<champions>[0-9A-Fa-f]+)(?P<mutator>TFTSet\w+)\Z"
)
_TEAM_PLANNER_SLOT_WIDTH = {"01": 2, "02": 3}
_NUM_TEAM_PLANNER_SLOTS = 10


class TFTSetData:
    """Represents a single TFT set's metadata, read from a TFTDataSource."""

    def __init__(
        self,
        data_src: TFTDataSource | None = None,
        set_num: int | None = None,
    ):
        if data_src is None:
            data_src = DefaultDataSource()

        with data_src as source:
            raw = source.read()
            expected_schema = source.get_schema()

        schema: SetDataSchema
        if expected_schema is not None:
            schema = expected_schema()
            try:
                schema.validate(raw)
            except ValueError as exc:
                raise ValueError(f"{type(source).__name__}: {exc}") from exc
        else:
            schema = detect_schema(raw)

        if set_num is None:
            set_num = schema.latest_set_number(raw)

        self._schema = schema
        self._set_number = set_num
        self._extracted = schema.extract(raw, set_num)
        self._team_planner_codes = raw.get(CDragonDataSource.TEAM_PLANNER_CODES_KEY) or {}

    @property
    def set_number(self) -> int:
        return self._set_number

    @property
    def mutator(self) -> str:
        return self._extracted.mutator

    def get_traits(self) -> list[dict]:
        return self._extracted.traits

    def get_trait_tiers(self) -> list[TraitTier]:
        """Every trait's activation tiers, flattened and normalized across sources."""
        return [
            TraitTier(
                trait_name=trait["name"],
                trait_api_name=trait["apiName"].upper(),
                trait_desc=trait["desc"],
                min_units=effect["minUnits"],
                max_units=effect["maxUnits"],
                style=TraitStyle(effect["style"]),
                variables=effect.get("variables") or {},
            )
            for trait in self.get_traits()
            for effect in trait.get("effects") or []
        ]

    def get_trait_tier_bonuses(self) -> list[TraitTierBonus]:
        """The set's hand-classified tier bonuses (see trait_bonuses) for tiers this data has.

        Breakpoints can change mid-set, so rows naming a tier the data lacks are
        left out with a warning, as are tiers with no rows.
        """
        tiers = {(tier.trait_api_name, tier.min_units) for tier in self.get_trait_tiers()}
        bonuses = load_trait_tier_bonuses(self._set_number)
        if not bonuses:
            return []
        classified = {(b.trait_api_name, b.min_units) for b in bonuses}
        for trait, min_units in sorted(classified - tiers):
            logger.warning("Set %s has no tier %s of %s for its classified bonuses", self._set_number, min_units, trait)
        for trait, min_units in sorted(tiers - classified):
            logger.warning("Set %s tier %s of %s has no classified bonuses", self._set_number, min_units, trait)
        return [b for b in bonuses if (b.trait_api_name, b.min_units) in tiers]

    def get_unique_traits(self) -> list[str]:
        names = []
        seen = set()
        for tier in self.get_trait_tiers():
            if tier.trait_name in seen:
                continue
            seen.add(tier.trait_name)
            if tier.min_units == 1 and tier.max_units > 10:
                names.append(tier.trait_name)
        return names

    def get_items(self, item_type: ItemType | None = None) -> list[dict]:
        items = self._extracted.items
        if item_type is not None:
            items = [i for i in items if item_type in self._schema.get_item_types(i)]
        return items

    def get_units(self) -> list[dict]:
        return self._extracted.units

    @staticmethod
    def is_shop_unit(unit: dict) -> bool:
        """Whether a unit can appear in the shop.

        Uses the unit's ``shopUnit`` flag when the data has one: the Unreal
        client exports set it from the set's champions table, which leaves out
        alternate forms and hero-augment overrides that still carry traits.
        CDragon's old export has no flag and gives non-shop units no traits.
        """
        if "shopUnit" in unit:
            return bool(unit["shopUnit"])
        return len(unit.get("traits", [])) > 0

    def get_shop_units(self) -> list[dict]:
        return [c for c in self.get_units() if self.is_shop_unit(c)]

    def get_team_planner_champion_order(self) -> list[dict]:
        """Shop units in Team Planner champion-ID order.

        Per the Team Planner code spec, champion IDs are assigned by sorting
        shop units alphabetically by `apiName` (the spec's `character_id`)
        and numbering from 1: the unit at index 0 here is champion ID 1
        (hex `01`), index 1 is ID 2, and so on.
        """
        return sorted(self.get_shop_units(), key=lambda unit: unit["apiName"])

    def _team_planner_v2_lookup(self, mutator: str) -> dict[int, dict]:
        """`team_planner_code` -> unit dict, for v2 Team Planner codes.

        Sourced from the Team Planner champion-code data `CDragonDataSource`
        bundles in under `TEAM_PLANNER_CODES_KEY`; empty (and so unable to
        resolve any v2 code) for a `TFTSetData` built from any other source.
        """
        champions = self._team_planner_codes.get(mutator)
        if champions is None:
            raise ValueError(f"{mutator!r} not found in Team Planner champion-code data")

        units_by_api_name = {unit["apiName"]: unit for unit in self.get_shop_units()}
        return {
            champ["team_planner_code"]: units_by_api_name[champ["character_id"]]
            for champ in champions
            if champ["character_id"] in units_by_api_name
        }

    def decode_team_planner_code(self, code: str) -> list[dict | None]:
        """Expand a Team Planner hex `code` into its 10 champion slots.

        Handles both known code versions (see `_TEAM_PLANNER_CODE_RE` above):
        v1 ("01" header) derives champion IDs from `get_team_planner_champion_order()`;
        v2 ("02" header) looks them up in the Team Planner champion-code data
        bundled by `CDragonDataSource` (see `_team_planner_v2_lookup`), keyed
        to this set's mutator.

        Returns a list of 10 entries -- each either the unit dict (as from
        `get_shop_units()`) occupying that slot, or `None` for an empty slot.

        Raises ValueError if `code` isn't shaped like a known version, if its
        mutator doesn't match this set, or if a slot's champion ID has no
        corresponding unit.
        """
        match = _TEAM_PLANNER_CODE_RE.match(code.strip())
        if match is None:
            raise ValueError(f"{code!r} is not a valid team planner code")

        version = match["version"]
        mutator = match["mutator"]
        champions_hex = match["champions"]

        if mutator != self.mutator:
            raise ValueError(
                f"team planner code is for {mutator!r}, but this TFTSetData is {self.mutator!r}"
            )

        slot_width = _TEAM_PLANNER_SLOT_WIDTH[version]
        if len(champions_hex) != slot_width * _NUM_TEAM_PLANNER_SLOTS:
            raise ValueError(f"{code!r} is not a valid team planner code")

        if version == "01":
            id_to_unit = dict(enumerate(self.get_team_planner_champion_order(), start=1))
        else:
            id_to_unit = self._team_planner_v2_lookup(mutator)

        units: list[dict | None] = []
        for slot in range(_NUM_TEAM_PLANNER_SLOTS):
            raw_id = champions_hex[slot * slot_width : (slot + 1) * slot_width]
            champ_id = int(raw_id, 16)
            if champ_id == 0:
                units.append(None)
                continue
            try:
                units.append(id_to_unit[champ_id])
            except KeyError:
                raise ValueError(
                    f"champion id {champ_id} (slot {slot + 1}) is out of range for {mutator}"
                ) from None
        return units

    def get_team_planner_ids(self) -> tuple[int, dict[str, int]]:
        """The Team Planner code version this set's champion IDs belong to,
        and each shop unit's ID keyed by apiName.

        Version 2 IDs come from the champion-code data `CDragonDataSource`
        bundles in, when it has an entry for this set's mutator. Otherwise the
        IDs are version 1's, from `get_team_planner_champion_order()`.
        """
        if self.mutator in self._team_planner_codes:
            lookup = self._team_planner_v2_lookup(self.mutator)
            return 2, {unit["apiName"]: code for code, unit in lookup.items()}
        order = self.get_team_planner_champion_order()
        return 1, {unit["apiName"]: champ_id for champ_id, unit in enumerate(order, start=1)}

    def get_item_types(self, item: dict) -> frozenset[ItemType]:
        """Every ItemType a raw item from `get_items()` belongs to."""
        return self._schema.get_item_types(item)

    def is_equippable_item(self, item: dict) -> bool:
        """Whether a raw item from `get_items()` is real equippable gear."""
        return self._schema.is_equippable_item(item)

    def get_augment_tier(self, augment: dict) -> AugmentTier | None:
        """The lowest tier a raw augment from `get_augments()` is offered at, if it has a known one."""
        return self._schema.get_augment_tier(augment)

    def get_augment_tiers(self, augment: dict) -> tuple[AugmentTier, ...]:
        """Every tier a raw augment from `get_augments()` is offered at, lowest first."""
        tiers = self._schema.get_augment_tiers(augment)
        return tuple(t for t in AugmentTier if t in tiers)

    def get_augments(self, tier: AugmentTier | None = None) -> list[dict]:
        """The set's augments; given a tier, those offered at it."""
        augments = self._extracted.augments
        if tier is not None:
            augments = [a for a in augments if tier in self._schema.get_augment_tiers(a)]
        return augments

    def get_normalized_augments(self) -> list[Augment]:
        """Every augment, normalized to the fields common across every source."""
        return [
            Augment(
                name=raw["name"],
                api_name=raw["apiName"].upper(),
                tiers=self.get_augment_tiers(raw),
                desc=raw.get("desc"),
                effects=raw["effects"],
                icon=raw.get("icon"),
                tags=tuple(tag for tag in map(AugmentTag.parse, raw.get("clientTags") or []) if tag.type != "Tier"),
                references=tuple(
                    AugmentReference(ref["type"], ref["apiName"].upper()) for ref in raw.get("references") or []
                ),
            )
            for raw in self.get_augments()
        ]

    def _item_component_counts(self, raw: dict, item_types: frozenset[ItemType]) -> dict[str, int]:
        counts = {name: 0 for name in COMPONENT_COLUMN_NAMES.values()}
        if ItemType.COMPONENT in item_types:
            component = self._schema.get_component(raw)
            if component is not None:
                counts[COMPONENT_COLUMN_NAMES[component]] = 1
        else:
            for component_api_name in raw["composition"]:
                component = self._schema.get_component({"apiName": component_api_name})
                if component is not None:
                    counts[COMPONENT_COLUMN_NAMES[component]] += 1
        return counts

    @staticmethod
    def _item_stats(raw: dict) -> dict[ItemStat, float]:
        known = {stat.value: stat for stat in ItemStat}
        unknown = sorted(set(raw.get("stats") or {}) - set(known))
        if unknown:
            logger.warning("%s: unknown item stats %s", raw["apiName"], ", ".join(unknown))
        return {known[k]: v for k, v in (raw.get("stats") or {}).items() if k in known}

    def get_equippable_items(self) -> list[Item]:
        """Equippable items, normalized/filtered per the legacy seed schema.

        Uses `SetDataSchema.is_equippable_item()` to exclude consumables/
        markers the way the legacy tft_tools seed_gen package did, on top
        of the usual item/augment split already applied by `get_items()`.

        Logs a warning for excluded items carrying tags the schema doesn't
        recognize, and for emblems with no trait to report as trait_granted.
        """
        items = []
        unrecognized: Counter[str] = Counter()
        unrecognized_examples: dict[str, str] = {}
        traitless_emblems = []
        for raw in self.get_items():
            if not self._schema.is_equippable_item(raw):
                for tag in self._schema.unrecognized_tags(raw):
                    unrecognized[tag] += 1
                    unrecognized_examples.setdefault(tag, raw["apiName"])
                continue
            item_types = self._schema.get_item_types(raw)
            trait_granted = raw["incompatibleTraits"][0] if raw["incompatibleTraits"] else ""
            if ItemType.EMBLEM in item_types and not trait_granted:
                traitless_emblems.append(raw["apiName"])
            items.append(
                Item(
                    name=raw["name"],
                    api_name=raw["apiName"].upper(),
                    desc=raw.get("desc"),
                    effects=raw["effects"],
                    trait_granted=trait_granted,
                    unique=raw["unique"],
                    num_craftables=1 if raw["composition"] else 0,
                    type_counts={
                        name: 1 if item_type in item_types else 0
                        for item_type, name in ITEM_TYPE_COLUMN_NAMES.items()
                    },
                    component_counts=self._item_component_counts(raw, item_types),
                    stats=self._item_stats(raw),
                )
            )

        if unrecognized:
            logger.warning(
                "%s: excluded items carry unrecognized tags (tag: count, e.g. item): %s",
                self.mutator,
                ", ".join(
                    f"{tag}: {count}, e.g. {unrecognized_examples[tag]}"
                    for tag, count in unrecognized.most_common()
                ),
            )
        if traitless_emblems:
            logger.warning(
                "%s: %d emblem(s) have no trait_granted: %s",
                self.mutator,
                len(traitless_emblems),
                ", ".join(traitless_emblems),
            )
        return items

    def get_normalized_units(self) -> list[Unit]:
        """Shop units plus known summons, normalized per the legacy seed schema."""
        units = []
        for champ in self.get_units():
            has_traits = len(champ.get("traits", [])) > 0
            shop_unit = self.is_shop_unit(champ)
            if not (shop_unit or has_traits or champ["apiName"] in SUMMON_UNITS):
                continue
            units.append(
                Unit(
                    name=champ["name"],
                    api_name=champ["apiName"].upper(),
                    cost=champ["cost"],
                    role=champ.get("role"),
                    shop_unit=shop_unit,
                    stats=champ["stats"],
                    unlockable=bool(champ.get("unlockable", False)),
                    unlock_condition=champ.get("unlockCondition"),
                )
            )
        return units

    def get_shop_charms(self) -> list[ShopCharm]:
        """What the set's shop can hold besides units. Only client extracts have them."""
        return [
            ShopCharm(
                name=raw["name"],
                api_name=raw["apiName"].upper(),
                cost=raw["cost"],
                desc=raw["desc"],
                ability=raw["ability"],
                icon=raw["icon"],
            )
            for raw in self._extracted.shop_charms
        ]

    def get_normalized_unit_traits(self) -> list[UnitTrait]:
        """Every unit's innate traits, joined to each trait's api name."""
        trait_api_names = {t["name"]: t["apiName"].upper() for t in self.get_traits()}
        return [
            UnitTrait(
                unit_name=champ["name"],
                unit_api_name=champ["apiName"].upper(),
                trait_name=trait_name,
                trait_api_name=trait_api_names[trait_name],
            )
            for champ in self.get_units()
            for trait_name in champ.get("traits") or []
        ]
