"""Normalized, source-agnostic shapes for TFT set metadata records."""

from __future__ import annotations

from dataclasses import dataclass, field

from tft_set_info_tools.schema.vocab import AugmentTier, ItemStat, TraitStyle


@dataclass(frozen=True)
class TraitTier:
    """One activation threshold of a trait, in a shape common to every source.

    Raw trait effect dicts carry this same core (minUnits/maxUnits/style/
    variables) on every source, but sources aren't consistent about what
    *else* they attach per-tier (e.g. MetaTFT sometimes adds a per-tier
    "desc" that CDragon never has, and not even on every tier of every
    trait). Pulling out just the fields that are actually part of the TFT
    domain model -- rather than passing the raw dict through as-is -- keeps
    consumers from being exposed to that per-source variance.
    """

    trait_name: str
    trait_api_name: str
    trait_desc: str
    min_units: int
    max_units: int
    style: TraitStyle
    variables: dict


@dataclass(frozen=True)
class AugmentTag:
    """One of an augment's client gameplay tags, split into a type and a value.

    `Augment.RoundVariant.Early` is type `RoundVariant`, value `Early`; `Item.Equippable.Item.Emblem` is
    type `Item`, value `Equippable.Item.Emblem`. A bare tag (`Augment.ExcludeFromCatalog`) has no value.
    """

    tag: str
    type: str
    value: str | None

    @classmethod
    def parse(cls, tag: str) -> AugmentTag:
        type_, _, value = tag.removeprefix("Augment.").partition(".")
        return cls(tag, type_, value or None)


@dataclass(frozen=True)
class AugmentReference:
    """A unit, item or trait an augment's client asset names."""

    type: str
    api_name: str


@dataclass(frozen=True)
class Augment:
    """One augment, normalized to the fields common across every source."""

    name: str
    api_name: str
    tiers: tuple[AugmentTier, ...]
    desc: str | None
    effects: dict
    icon: str | None = None
    tags: tuple[AugmentTag, ...] = ()
    """Client tags other than its tiers; empty when the source doesn't give them."""
    references: tuple[AugmentReference, ...] = ()
    """Empty when the source doesn't give them."""

    @property
    def tier(self) -> AugmentTier | None:
        """The lowest tier the augment is offered at."""
        return self.tiers[0] if self.tiers else None


@dataclass(frozen=True)
class Item:
    """One equippable item, normalized to the fields the legacy seed schema needs.

    `type_counts`/`component_counts` are keyed the same way regardless of
    source: `type_counts` by the lowercase name used in seed columns (e.g.
    "artifacts"), `component_counts` by the seed column name itself (e.g.
    "num_swords").
    """

    name: str
    api_name: str
    desc: str | None
    effects: dict
    trait_granted: str
    unique: bool
    num_craftables: int
    type_counts: dict[str, int]
    component_counts: dict[str, int]
    stats: dict[ItemStat, float] = field(default_factory=dict)
    """The stat bonuses its tooltip lists; empty when the source doesn't give them."""


@dataclass(frozen=True)
class Unit:
    """One playable/summon unit, normalized to the fields the legacy seed schema needs."""

    name: str
    api_name: str
    cost: int
    role: str | None
    shop_unit: bool
    stats: dict
    unlockable: bool = False
    unlock_condition: str | None = None


@dataclass(frozen=True)
class ShopCharm:
    """Something other than a unit that a shop slot can hold. It takes effect when bought."""

    name: str
    api_name: str
    cost: int | None
    desc: str | None
    ability: str | None
    """The client ability that runs when it's bought, which tells apart charms with the same name."""
    icon: str | None


@dataclass(frozen=True)
class UnitTrait:
    """One (unit, innate trait) pairing."""

    unit_name: str
    unit_api_name: str
    trait_name: str
    trait_api_name: str


@dataclass
class ExtractedSet:
    mutator: str
    units: list[dict]
    traits: list[dict]
    items: list[dict]
    augments: list[dict]
    shop_charms: list[dict] = field(default_factory=list)
    """Empty when the source doesn't give them."""
