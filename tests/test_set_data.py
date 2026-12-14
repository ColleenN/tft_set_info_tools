import json

import pytest

from tests.conftest import DictDataSource
from tft_set_info_tools.datasource import CDragonDataSource, LocalDataSource
from tft_set_info_tools.schema import ItemStat
from tft_set_info_tools.set_data import AugmentTier, ItemType, TFTSetData


def make_base(set_number=12, mutator="TFTSet12"):
    return {
        "items": [
            {
                "apiName": "TFT_Item_Support1",
                "name": "Support Item",
                "tags": ["{27557a09}"],
            },
            {
                "apiName": "TFT_Item_Artifact1",
                "name": "Artifact Item",
                "tags": ["{44ace175}"],
            },
            {
                "apiName": "TFT_Augment_Silver1",
                "name": "Silver Augment",
                "tags": ["{b72bd3bf}", "{d11fd6d5}"],
            },
            {
                "apiName": "TFT_Augment_Gold1",
                "name": "Gold Augment",
                "tags": ["{b72bd3bf}", "{ce1fd21c}"],
            },
            {
                "apiName": "TFT_Item_NotInSet",
                "name": "Item From Another Set",
                "tags": ["{44ace175}"],
            },
        ],
        "setData": [
            {
                "number": set_number,
                "mutator": mutator,
                "name": "Set12",
                "items": ["TFT_Item_Support1", "TFT_Item_Artifact1"],
                "augments": ["TFT_Augment_Silver1", "TFT_Augment_Gold1"],
                "champions": [
                    {"name": "Zilean", "apiName": "TFT12_Zilean", "cost": 2, "traits": ["Chrono"]},
                    {"name": "TrainingDummy", "apiName": "TFT_TrainingDummy", "cost": 0, "traits": []},
                ],
                "traits": [
                    {
                        "name": "Chrono",
                        "apiName": "TFT12_Chrono",
                        "desc": "Chrono desc",
                        "effects": [{"minUnits": 2, "maxUnits": 4, "style": 3}],
                    },
                    {
                        "name": "Preserver",
                        "apiName": "TFT12_Preserver",
                        "desc": "Preserver desc",
                        "effects": [{"minUnits": 1, "maxUnits": 25, "style": 1}],
                    },
                ],
            }
        ],
    }


def make_metatft_base():
    return {
        "units": [
            {
                "name": "Zilean",
                "apiName": "TFT12_Zilean",
                "cost": 2,
                "role": "support",
                "traits": ["Chrono"],
                "stats": {"hp": 550.0},
            },
        ],
        "traits": [
            {
                "name": "Chrono",
                "apiName": "TFT12_Chrono",
                "desc": "Chrono desc",
                "effects": [{"minUnits": 2, "maxUnits": 4, "style": 3}],
            },
        ],
        "items": [
            {
                "apiName": "DA_AdaptiveHelm",
                "name": "Adaptive Helm",
                "tags": ["Item.Equippable.Item.Artifact"],
                "effects": {},
                "incompatibleTraits": [],
                "unique": False,
                "composition": [],
            },
        ],
        "augments": [
            {
                "apiName": "DA_AdvancedLoan",
                "name": "Advanced Loan",
                "rarity": "Gold",
                "effects": {},
            },
        ],
        "_metadata": {"set": "TFTSet12", "patch": "pbe"},
    }


@pytest.fixture(autouse=True)
def clear_datasource_env(monkeypatch):
    for var in ("TFT_DATASOURCE_ORDER", "TFT_LOCAL_PATH"):
        monkeypatch.delenv(var, raising=False)


def test_from_dict_with_explicit_set_num():
    set_data = TFTSetData(DictDataSource(make_base()), set_num=12)
    assert set_data.mutator == "TFTSet12"


def test_defaults_to_latest_set_when_set_num_omitted():
    base = make_base(set_number=12)
    base["setData"].append(
        {
            "number": 13,
            "mutator": "TFTSet13",
            "name": "Set13",
            "items": [],
            "augments": [],
            "champions": [],
            "traits": [],
        }
    )
    set_data = TFTSetData(DictDataSource(base))
    assert set_data.mutator == "TFTSet13"


def test_missing_set_raises():
    with pytest.raises(ValueError):
        TFTSetData(DictDataSource(make_base()), set_num=999)


def test_get_items_excludes_augments_and_other_sets():
    set_data = TFTSetData(DictDataSource(make_base()), set_num=12)
    names = {item["apiName"] for item in set_data.get_items()}
    assert names == {"TFT_Item_Support1", "TFT_Item_Artifact1"}


def test_get_items_filtered_by_type():
    set_data = TFTSetData(DictDataSource(make_base()), set_num=12)
    names = {item["apiName"] for item in set_data.get_items(ItemType.ARTIFACT)}
    assert names == {"TFT_Item_Artifact1"}


def test_get_augments_returns_only_augments():
    set_data = TFTSetData(DictDataSource(make_base()), set_num=12)
    names = {item["apiName"] for item in set_data.get_augments()}
    assert names == {"TFT_Augment_Silver1", "TFT_Augment_Gold1"}


def test_get_augments_filtered_by_tier():
    set_data = TFTSetData(DictDataSource(make_base()), set_num=12)
    names = {item["apiName"] for item in set_data.get_augments(AugmentTier.GOLD)}
    assert names == {"TFT_Augment_Gold1"}


def with_two_tier_augment():
    base = make_base()
    base["items"].append(
        {"apiName": "TFT_Augment_GoldPrismatic1", "name": "Two Tiers", "tags": ["{cf1fd3af}", "{ce1fd21c}"], "effects": {}}
    )
    base["setData"][0]["augments"].append("TFT_Augment_GoldPrismatic1")
    for item in base["items"]:
        item.setdefault("effects", {})
    return TFTSetData(DictDataSource(base), set_num=12)


def test_augment_offered_at_two_tiers_is_in_both():
    set_data = with_two_tier_augment()
    gold = {a["apiName"] for a in set_data.get_augments(AugmentTier.GOLD)}
    prismatic = {a["apiName"] for a in set_data.get_augments(AugmentTier.PRISMATIC)}
    assert gold == {"TFT_Augment_Gold1", "TFT_Augment_GoldPrismatic1"}
    assert prismatic == {"TFT_Augment_GoldPrismatic1"}


def test_normalized_augment_keeps_every_tier_lowest_first():
    set_data = with_two_tier_augment()
    augment = next(a for a in set_data.get_normalized_augments() if a.api_name == "TFT_AUGMENT_GOLDPRISMATIC1")
    assert augment.tiers == (AugmentTier.GOLD, AugmentTier.PRISMATIC)
    assert augment.tier == AugmentTier.GOLD


def test_get_shop_units_excludes_traitless_champions():
    set_data = TFTSetData(DictDataSource(make_base()), set_num=12)
    names = {c["name"] for c in set_data.get_shop_units()}
    assert names == {"Zilean"}


def test_shop_unit_flag_overrides_traits():
    base = make_base()
    base["setData"][0]["champions"] += [
        {"name": "Zilean", "apiName": "TFT12_Zilean_Override", "cost": 2, "traits": ["Chrono"], "shopUnit": False},
        {"name": "Dummy", "apiName": "TFT12_FlaggedDummy", "cost": 0, "traits": [], "shopUnit": True},
    ]
    set_data = TFTSetData(DictDataSource(base), set_num=12)

    names = {c["apiName"] for c in set_data.get_shop_units()}

    assert names == {"TFT12_Zilean", "TFT12_FlaggedDummy"}


def test_normalized_units_keep_flagged_non_shop_units():
    base = make_base()
    for champion in base["setData"][0]["champions"]:
        champion["stats"] = {}
    base["setData"][0]["champions"].append(
        {"name": "Zilean", "apiName": "TFT12_Zilean_Override", "cost": 2, "traits": ["Chrono"], "shopUnit": False, "stats": {}}
    )
    set_data = TFTSetData(DictDataSource(base), set_num=12)

    shop = {u.api_name: u.shop_unit for u in set_data.get_normalized_units()}

    assert shop == {"TFT12_ZILEAN": True, "TFT12_ZILEAN_OVERRIDE": False, "TFT_TRAININGDUMMY": False}


def test_get_units_includes_traitless_champions():
    set_data = TFTSetData(DictDataSource(make_base()), set_num=12)
    names = {c["name"] for c in set_data.get_units()}
    assert names == {"Zilean", "TrainingDummy"}


def test_get_traits_returns_full_detail():
    set_data = TFTSetData(DictDataSource(make_base()), set_num=12)
    names = {t["name"] for t in set_data.get_traits()}
    assert names == {"Chrono", "Preserver"}


def test_get_unique_traits():
    set_data = TFTSetData(DictDataSource(make_base()), set_num=12)
    assert set_data.get_unique_traits() == ["Preserver"]


def _team_planner_code(mutator, *champion_ids):
    slots = list(champion_ids) + [0] * (10 - len(champion_ids))
    return "01" + "".join(f"{champ_id:02X}" for champ_id in slots) + mutator


def _make_champ(name, api_name, cost=1, traits=("Chrono",)):
    return {"name": name, "apiName": api_name, "cost": cost, "traits": list(traits)}


def make_team_planner_base(set_number=12, mutator="TFTSet12"):
    base = make_base(set_number=set_number, mutator=mutator)
    base["setData"][0]["champions"] = [
        _make_champ("Zilean", "TFT12_Zilean"),
        _make_champ("Ahri", "TFT12_Ahri"),
        _make_champ("TrainingDummy", "TFT_TrainingDummy", cost=0, traits=[]),
    ]
    return base


def test_get_team_planner_champion_order_sorts_shop_units_alphabetically():
    set_data = TFTSetData(DictDataSource(make_team_planner_base()), set_num=12)
    names = [c["name"] for c in set_data.get_team_planner_champion_order()]
    assert names == ["Ahri", "Zilean"]


def test_decode_team_planner_code_matches_gist_example():
    # Verbatim example from the spec, using its 10-champion alphabetical list.
    base = make_team_planner_base()
    base["setData"][0]["champions"] = [
        _make_champ(f"Champ{i}", f"TFT12_Champ{i:02d}") for i in range(1, 11)
    ]
    set_data = TFTSetData(DictDataSource(base), set_num=12)
    code = _team_planner_code("TFTSet12", 1, 2, 3, 4, 5, 6, 7, 8, 9, 10)
    assert code == "010102030405060708090ATFTSet12"

    units = set_data.decode_team_planner_code(code)
    assert [u["name"] for u in units] == [f"Champ{i}" for i in range(1, 11)]


def test_decode_team_planner_code_orders_and_leaves_empty_slots():
    set_data = TFTSetData(DictDataSource(make_team_planner_base()), set_num=12)
    # Alphabetically: TFT12_Ahri -> 01, TFT12_Zilean -> 02.
    code = _team_planner_code("TFTSet12", 1, 2)
    units = set_data.decode_team_planner_code(code)
    assert [u["name"] if u else None for u in units] == [
        "Ahri",
        "Zilean",
        None,
        None,
        None,
        None,
        None,
        None,
        None,
        None,
    ]


def test_decode_team_planner_code_rejects_malformed_code():
    set_data = TFTSetData(DictDataSource(make_team_planner_base()), set_num=12)
    with pytest.raises(ValueError):
        set_data.decode_team_planner_code("not-a-code")


def test_decode_team_planner_code_rejects_mismatched_mutator():
    set_data = TFTSetData(DictDataSource(make_team_planner_base()), set_num=12)
    with pytest.raises(ValueError):
        set_data.decode_team_planner_code(_team_planner_code("TFTSet13", 1))


def test_decode_team_planner_code_rejects_out_of_range_champion_id():
    set_data = TFTSetData(DictDataSource(make_team_planner_base()), set_num=12)
    with pytest.raises(ValueError):
        set_data.decode_team_planner_code(_team_planner_code("TFTSet12", 99))


def _team_planner_code_v2(mutator, *champion_ids):
    slots = list(champion_ids) + [0] * (10 - len(champion_ids))
    return "02" + "".join(f"{champ_id:03X}" for champ_id in slots) + mutator


def make_team_planner_v2_base(mutator="TFTSet12", team_planner_mutator=None):
    base = make_team_planner_base(mutator=mutator)
    base[CDragonDataSource.TEAM_PLANNER_CODES_KEY] = {
        team_planner_mutator or mutator: [
            {"character_id": "TFT12_Ahri", "team_planner_code": 1041},
            {"character_id": "TFT12_Zilean", "team_planner_code": 1055},
        ]
    }
    return base


def test_decode_team_planner_code_v2_uses_real_team_planner_code_ids():
    set_data = TFTSetData(DictDataSource(make_team_planner_v2_base()), set_num=12)
    code = _team_planner_code_v2("TFTSet12", 1041, 1055)

    units = set_data.decode_team_planner_code(code)

    assert [u["name"] if u else None for u in units] == [
        "Ahri",
        "Zilean",
        None,
        None,
        None,
        None,
        None,
        None,
        None,
        None,
    ]


def test_decode_team_planner_code_v2_rejects_missing_mutator_in_bundled_data():
    base = make_team_planner_v2_base(team_planner_mutator="TFTSet13")
    set_data = TFTSetData(DictDataSource(base), set_num=12)
    code = _team_planner_code_v2("TFTSet12", 1041)

    with pytest.raises(ValueError):
        set_data.decode_team_planner_code(code)


def test_decode_team_planner_code_v2_rejects_unmapped_champion_id():
    set_data = TFTSetData(DictDataSource(make_team_planner_v2_base()), set_num=12)
    code = _team_planner_code_v2("TFTSet12", 9999)

    with pytest.raises(ValueError):
        set_data.decode_team_planner_code(code)


def test_decode_team_planner_code_v2_rejects_when_source_has_no_bundled_data():
    # e.g. a TFTSetData built from a non-CDragon source has no team planner codes at all.
    set_data = TFTSetData(DictDataSource(make_team_planner_base()), set_num=12)
    code = _team_planner_code_v2("TFTSet12", 1041)

    with pytest.raises(ValueError):
        set_data.decode_team_planner_code(code)


def test_decode_team_planner_code_rejects_wrong_slot_width_for_version():
    set_data = TFTSetData(DictDataSource(make_team_planner_base()), set_num=12)
    # v1 header ("01"), but with v2-width (3 hex digit per slot) champion data.
    with pytest.raises(ValueError):
        set_data.decode_team_planner_code("01" + "0" * 30 + "TFTSet12")


def test_from_tft_data_source(tmp_path):
    path = tmp_path / "data.json"
    path.write_text(json.dumps(make_base()), encoding="utf-8")

    set_data = TFTSetData(LocalDataSource(path), set_num=12)

    assert set_data.mutator == "TFTSet12"


def test_from_none_uses_datasource_order(monkeypatch, tmp_path):
    path = tmp_path / "data.json"
    path.write_text(json.dumps(make_base()), encoding="utf-8")
    monkeypatch.setenv("TFT_DATASOURCE_ORDER", "local")
    monkeypatch.setenv("TFT_LOCAL_PATH", str(path))

    set_data = TFTSetData(set_num=12)

    assert set_data.mutator == "TFTSet12"


class _DeclaringDataSource(DictDataSource):
    """A DictDataSource that declares a schema via get_schema(), like a real origin source."""

    def __init__(self, data, schema):
        super().__init__(data)
        self.schema = schema


def test_uses_declared_schema_without_sniffing():
    from tft_set_info_tools.schema import CDragonSchema

    set_data = TFTSetData(_DeclaringDataSource(make_base(), CDragonSchema), set_num=12)
    assert set_data.mutator == "TFTSet12"


def test_raises_when_data_does_not_match_declared_schema():
    from tft_set_info_tools.schema import MetaTFTSchema

    with pytest.raises(ValueError):
        TFTSetData(_DeclaringDataSource(make_base(), MetaTFTSchema), set_num=12)


def make_cdragon_item_base():
    base = make_base()
    for item in base["items"]:
        item.setdefault("effects", {})
        item.setdefault("incompatibleTraits", [])
        item.setdefault("unique", False)
        item.setdefault("composition", [])
    return base


def test_normalized_getters_work_for_both_cdragon_and_metatft_sources():
    """TFTSetData and its normalized getters must not be CDragon-only.

    get_equippable_items()/_item_component_counts() previously read raw
    CDragon hash tags/api names directly; now that's delegated to the
    schema, so this should produce the same shape of result regardless of
    which source the data came from.
    """
    cdragon_data = TFTSetData(DictDataSource(make_cdragon_item_base()), set_num=12)
    metatft_data = TFTSetData(DictDataSource(make_metatft_base()), set_num=12)

    cdragon_items = {i.api_name: i for i in cdragon_data.get_equippable_items()}
    metatft_items = {i.api_name: i for i in metatft_data.get_equippable_items()}

    assert cdragon_items["TFT_ITEM_ARTIFACT1"].type_counts["artifacts"] == 1
    assert metatft_items["DA_ADAPTIVEHELM"].type_counts["artifacts"] == 1

    assert {a.api_name for a in cdragon_data.get_normalized_augments()} == {
        "TFT_AUGMENT_SILVER1",
        "TFT_AUGMENT_GOLD1",
    }
    assert {a.api_name for a in metatft_data.get_normalized_augments()} == {
        "DA_ADVANCEDLOAN"
    }


def test_cdragon_da_component_names_are_counted():
    """CDragon sets that name components DA_Component_* still get component counts.

    Covers both a component item itself and a craftable whose recipe
    ("composition") references DA_Component_* names, as TFTSet18 does.
    """
    base = make_cdragon_item_base()
    base["items"] += [
        {
            "apiName": "DA_Component_BFSword",
            "name": "B.F. Sword",
            "tags": ["component"],
            "effects": {},
            "incompatibleTraits": [],
            "unique": False,
            "composition": [],
        },
        {
            "apiName": "DA_InfinityEdge",
            "name": "Infinity Edge",
            "tags": ["{eda79d90}"],
            "effects": {},
            "incompatibleTraits": [],
            "unique": False,
            "composition": ["DA_Component_BFSword", "DA_Component_SparringGloves"],
        },
    ]
    base["setData"][0]["items"] += ["DA_Component_BFSword", "DA_InfinityEdge"]

    items = {
        i.api_name: i
        for i in TFTSetData(DictDataSource(base), set_num=12).get_equippable_items()
    }

    component = items["DA_COMPONENT_BFSWORD"]
    assert component.type_counts["components"] == 1
    assert component.component_counts["num_swords"] == 1
    assert sum(component.component_counts.values()) == 1

    craftable = items["DA_INFINITYEDGE"]
    assert craftable.num_craftables == 1
    assert craftable.component_counts["num_swords"] == 1
    assert craftable.component_counts["num_gloves"] == 1
    assert sum(craftable.component_counts.values()) == 2


def _cdragon_item(api_name, name, tags, composition=()):
    return {
        "apiName": api_name,
        "name": name,
        "tags": list(tags),
        "effects": {},
        "incompatibleTraits": [],
        "unique": False,
        "composition": list(composition),
    }


def test_cdragon_set_mixing_both_component_naming_schemes():
    """One CDragon set can carry TFT_Item_* and DA_Component_* names side by side.

    TFTSet18's payload lists both versions of each component, so every
    component, and every recipe built from either scheme (or a mix of the
    two), must resolve to the same component columns.
    """
    base = make_cdragon_item_base()
    new_items = [
        _cdragon_item("TFT_Item_BFSword", "B.F. Sword", ["component"]),
        _cdragon_item("DA_Component_BFSword", "B.F. Sword", ["component"]),
        _cdragon_item("TFT_Item_ChainVest", "Chain Vest", ["component"]),
        _cdragon_item("DA_Component_ChainVest", "Chain Vest", ["component"]),
        _cdragon_item(
            "TFT_Item_InfinityEdge",
            "Infinity Edge",
            ["{eda79d90}"],
            ["TFT_Item_BFSword", "TFT_Item_SparringGloves"],
        ),
        _cdragon_item(
            "DA_InfinityEdge",
            "Infinity Edge",
            ["{eda79d90}"],
            ["DA_Component_BFSword", "DA_Component_SparringGloves"],
        ),
        _cdragon_item(
            "DA_Bloodthirster",
            "Bloodthirster",
            ["{eda79d90}"],
            ["TFT_Item_BFSword", "DA_Component_NegatronCloak"],
        ),
        _cdragon_item(
            "DA_GuardianAngel",
            "Guardian Angel",
            ["{eda79d90}"],
            ["DA_Component_BFSword", "TFT_Item_ChainVest"],
        ),
    ]
    base["items"] += new_items
    base["setData"][0]["items"] += [i["apiName"] for i in new_items]

    items = {
        i.api_name: i
        for i in TFTSetData(DictDataSource(base), set_num=12).get_equippable_items()
    }

    def nonzero(api_name):
        return {k: v for k, v in items[api_name].component_counts.items() if v}

    # Both spellings of a component count as that same single component.
    assert nonzero("TFT_ITEM_BFSWORD") == {"num_swords": 1}
    assert nonzero("DA_COMPONENT_BFSWORD") == {"num_swords": 1}
    assert nonzero("TFT_ITEM_CHAINVEST") == {"num_vests": 1}
    assert nonzero("DA_COMPONENT_CHAINVEST") == {"num_vests": 1}

    # A recipe in either scheme gives the same counts.
    assert nonzero("TFT_ITEM_INFINITYEDGE") == {"num_swords": 1, "num_gloves": 1}
    assert nonzero("DA_INFINITYEDGE") == {"num_swords": 1, "num_gloves": 1}

    # A recipe mixing the two schemes counts each component once.
    assert nonzero("DA_BLOODTHIRSTER") == {"num_swords": 1, "num_cloaks": 1}
    assert nonzero("DA_GUARDIANANGEL") == {"num_swords": 1, "num_vests": 1}


def _equippable(api_name, tags, incompatible_traits=()):
    return {
        "apiName": api_name,
        "name": api_name,
        "tags": tags,
        "effects": {},
        "incompatibleTraits": list(incompatible_traits),
        "unique": False,
        "composition": [],
    }


def _set_data_with_items(items):
    raw = make_base()
    raw["items"] = items
    raw["setData"][0]["items"] = [i["apiName"] for i in items]
    raw["setData"][0]["augments"] = []
    return TFTSetData(DictDataSource(raw))


def test_get_equippable_items_warns_about_unrecognized_tags_on_excluded_items(caplog):
    set_data = _set_data_with_items(
        [
            _equippable("TFT_Item_Artifact1", ["{44ace175}", "{aaaaaaaa}"]),
            _equippable("DA_18_Mystery1", ["{0badc0de}"]),
            _equippable("DA_18_Mystery2", ["{0badc0de}"]),
            _equippable("DA_18_AfterShock", ["{5b609ae2}"]),
            _equippable("TFT_Consumable_Thing", ["Consumable"]),
        ]
    )

    with caplog.at_level("WARNING", logger="tft_set_info_tools.set_data.set_data"):
        items = set_data.get_equippable_items()

    assert [i.api_name for i in items] == ["TFT_ITEM_ARTIFACT1"]
    assert [r.getMessage() for r in caplog.records] == [
        "TFTSet12: excluded items carry unrecognized tags (tag: count, e.g. item): "
        "{0badc0de}: 2, e.g. DA_18_Mystery1"
    ]


def test_get_equippable_items_reads_stats_and_warns_about_unknown_ones(caplog):
    item = _equippable("TFT_Item_Artifact1", ["{44ace175}"])
    item["stats"] = {"ap": 0.25, "health": 150, "move_speed": 50}
    set_data = _set_data_with_items([item, _equippable("TFT_Item_Artifact2", ["{44ace175}"])])

    with caplog.at_level("WARNING", logger="tft_set_info_tools.set_data.set_data"):
        items = set_data.get_equippable_items()

    assert [i.stats for i in items] == [{ItemStat.AP: 0.25, ItemStat.HEALTH: 150}, {}]
    assert [r.getMessage() for r in caplog.records] == ["TFT_Item_Artifact1: unknown item stats move_speed"]


def test_get_equippable_items_warns_about_emblems_without_trait(caplog):
    set_data = _set_data_with_items(
        [
            _equippable("TFT12_Item_ChronoEmblem", ["{ebcd1bac}"], ["TFT12_Chrono"]),
            _equippable("DA_18_EmblemBrawler", ["{ebcd1bac}"]),
        ]
    )

    with caplog.at_level("WARNING", logger="tft_set_info_tools.set_data.set_data"):
        items = set_data.get_equippable_items()

    assert [i.trait_granted for i in items] == ["TFT12_Chrono", ""]
    assert [r.getMessage() for r in caplog.records] == [
        "TFTSet12: 1 emblem(s) have no trait_granted: DA_18_EmblemBrawler"
    ]


def test_get_equippable_items_logs_nothing_for_clean_data(caplog):
    set_data = _set_data_with_items([_equippable("TFT_Item_Artifact1", ["{44ace175}"])])

    with caplog.at_level("WARNING", logger="tft_set_info_tools.set_data.set_data"):
        set_data.get_equippable_items()

    assert caplog.records == []

