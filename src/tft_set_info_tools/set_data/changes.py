"""What changed in a set's game data between two CDragon-shaped captures.

Only numbers and structure that play differently count: unit cost, stats,
ability variables and traits; trait breakpoints and their variables; item stats;
item and augment effects and recipes; and units, traits, items or augments added or
removed. Text and icons don't. Numbers are compared with a small tolerance,
so float noise from curve tables doesn't show up as a change.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from typing import Any

REL_TOL = 1e-6
ABS_TOL = 1e-9


@dataclass(frozen=True)
class Change:
    kind: str
    """unit, trait, item or augment."""
    api_name: str
    name: str | None
    field: str
    """What changed, e.g. ``stats.armor``, ``ability.Damage``, ``tier 4.BonusAS``; ``added`` or ``removed``."""
    old: Any = None
    new: Any = None

    def describe(self) -> str:
        who = f"{self.name or self.api_name} ({self.kind})"
        if self.field in ("added", "removed"):
            return f"{who} {self.field}"
        return f"{who} {self.field}: {_show(self.old)} → {_show(self.new)}"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _show(value: Any) -> str:
    if isinstance(value, float):
        return f"{value:g}"
    if isinstance(value, list):
        return "[" + ", ".join(_show(v) for v in value) + "]"
    return "none" if value is None else str(value)


def same(a: Any, b: Any) -> bool:
    """Equal, with numbers compared within REL_TOL / ABS_TOL."""
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return math.isclose(a, b, rel_tol=REL_TOL, abs_tol=ABS_TOL)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    return a == b


def _set_entry(data: dict[str, Any], set_number: int) -> dict[str, Any]:
    for entry in data.get("setData") or []:
        if entry.get("number") == set_number:
            return entry
    return {}


def _by_api(entries: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {e["apiName"]: e for e in entries or [] if e.get("apiName")}


def _fields(kind: str, api_name: str, name: str | None, old: dict[str, Any], new: dict[str, Any],
            prefix: str = "") -> Iterator[Change]:
    for key in sorted(old.keys() | new.keys()):
        if not same(old.get(key), new.get(key)):
            yield Change(kind, api_name, name, f"{prefix}{key}", old.get(key), new.get(key))


def _variables(entry: dict[str, Any]) -> dict[str, Any]:
    return {v["name"]: v.get("value") for v in (entry.get("ability") or {}).get("variables") or [] if v.get("name")}


def _unit_changes(api_name: str, old: dict[str, Any], new: dict[str, Any]) -> Iterator[Change]:
    name = new.get("name")
    if not same(old.get("cost"), new.get("cost")):
        yield Change("unit", api_name, name, "cost", old.get("cost"), new.get("cost"))
    yield from _fields("unit", api_name, name, old.get("stats") or {}, new.get("stats") or {}, "stats.")
    yield from _fields("unit", api_name, name, _variables(old), _variables(new), "ability.")
    old_traits, new_traits = sorted(old.get("traits") or []), sorted(new.get("traits") or [])
    if old_traits != new_traits:
        yield Change("unit", api_name, name, "traits", old_traits, new_traits)


def _tiers(trait: dict[str, Any]) -> dict[int, dict[str, Any]]:
    return {e.get("minUnits"): e for e in trait.get("effects") or []}


def _trait_changes(api_name: str, old: dict[str, Any], new: dict[str, Any]) -> Iterator[Change]:
    name = new.get("name")
    old_tiers, new_tiers = _tiers(old), _tiers(new)
    if sorted(old_tiers, key=str) != sorted(new_tiers, key=str):
        yield Change("trait", api_name, name, "breakpoints", sorted(old_tiers, key=str), sorted(new_tiers, key=str))
    for tier in sorted(old_tiers.keys() & new_tiers.keys(), key=str):
        a, b = old_tiers[tier], new_tiers[tier]
        if not same(a.get("maxUnits"), b.get("maxUnits")):
            yield Change("trait", api_name, name, f"tier {tier}.maxUnits", a.get("maxUnits"), b.get("maxUnits"))
        yield from _fields("trait", api_name, name, a.get("variables") or {}, b.get("variables") or {},
                           f"tier {tier}.")


def _item_changes(kind: str, api_name: str, old: dict[str, Any], new: dict[str, Any],
                  numbers: bool) -> Iterator[Change]:
    name = new.get("name")
    if numbers:
        yield from _fields(kind, api_name, name, old.get("stats") or {}, new.get("stats") or {}, "stats.")
        yield from _fields(kind, api_name, name, old.get("effects") or {}, new.get("effects") or {}, "effects.")
    old_recipe, new_recipe = sorted(old.get("composition") or []), sorted(new.get("composition") or [])
    if old_recipe != new_recipe:
        yield Change(kind, api_name, name, "recipe", old_recipe, new_recipe)


def _keyed(kind: str, old: dict[str, dict[str, Any]], new: dict[str, dict[str, Any]], compare) -> Iterator[Change]:
    for api_name in sorted(old.keys() - new.keys()):
        yield Change(kind, api_name, old[api_name].get("name"), "removed")
    for api_name in sorted(new.keys() - old.keys()):
        yield Change(kind, api_name, new[api_name].get("name"), "added")
    for api_name in sorted(old.keys() & new.keys()):
        yield from compare(api_name, old[api_name], new[api_name])


def diff_set_data(old: dict[str, Any], new: dict[str, Any], set_number: int) -> list[Change]:
    """Every change to set_number's units, traits, items and augments from old to new.

    Items' stats and effects are only compared when both captures have item effects, and augments'
    when both have augment effects. Client captures converted before the converter read those from
    curve tables have none, and filling them in isn't a game change.
    """
    old_set, new_set = _set_entry(old, set_number), _set_entry(new, set_number)
    changes = [
        *_keyed("unit", _by_api(old_set.get("champions")), _by_api(new_set.get("champions")), _unit_changes),
        *_keyed("trait", _by_api(old_set.get("traits")), _by_api(new_set.get("traits")), _trait_changes),
    ]
    augments = set(old_set.get("augments") or []) | set(new_set.get("augments") or [])
    old_items, new_items = _by_api(old.get("items")), _by_api(new.get("items"))
    for kind, wanted in (("item", lambda a: a not in augments), ("augment", lambda a: a in augments)):
        numbers = all(any(item.get("effects") for api_name, item in items.items() if wanted(api_name))
                      for items in (old_items, new_items))
        changes.extend(_keyed(
            kind,
            {k: v for k, v in old_items.items() if wanted(k)},
            {k: v for k, v in new_items.items() if wanted(k)},
            lambda api_name, a, b, kind=kind, numbers=numbers: _item_changes(kind, api_name, a, b, numbers),
        ))
    return changes
