"""Hand-classified bonuses for each trait tier, kept per set in set<N>.csv.

The client data says what a tier does only in its description, and a tier
can give several bonuses to different units (Arcanist gives the team AP and
Arcanists more). So each bonus is a row: the stat it adds, or the stat it's
worth when it names none (a Shield as health, ricochets as damage_amp), and
who gets it. A row with neither stat nor scope is a bonus no combat stat
captures, such as gold. Every tier lists all the bonuses active at it, not
only the ones it adds.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from importlib import resources

STATS = frozenset({
    "ad", "ap", "attack_speed", "health", "armor", "magic_resist", "durability",
    "damage_amp", "mana", "crit_chance", "crit_damage", "omnivamp",
})
SCOPES = frozenset({
    "trait_units",  # only units with the trait (for a unique trait, the unit itself)
    "team",  # every allied unit
    "allies",  # particular allies, with or without the trait: front rows, a spotlight hex, summons
})


@dataclass(frozen=True)
class TraitTierBonus:
    trait_api_name: str
    min_units: int
    stat: str | None
    scope: str | None
    note: str

    @property
    def selfish(self) -> bool | None:
        return None if self.scope is None else self.scope == "trait_units"


def _bonus(row: dict[str, str], line: int) -> TraitTierBonus:
    stat, scope = row["stat"] or None, row["scope"] or None
    if stat is not None and stat not in STATS:
        raise ValueError(f"line {line}: unknown stat {stat!r}")
    if scope is not None and scope not in SCOPES:
        raise ValueError(f"line {line}: unknown scope {scope!r}")
    if (stat is None) != (scope is None):
        raise ValueError(f"line {line}: stat and scope must both be set or both be blank")
    return TraitTierBonus(row["trait_api_name"].upper(), int(row["min_units"]), stat, scope, row["note"])


def load_trait_tier_bonuses(set_number: int) -> list[TraitTierBonus]:
    """The set's classified bonuses; empty for a set with no file."""
    path = resources.files(__package__) / f"set{set_number}.csv"
    if not path.is_file():
        return []
    with path.open(newline="", encoding="utf-8") as f:
        return [_bonus(row, line) for line, row in enumerate(csv.DictReader(f), start=2)]
