import pytest

from tests.conftest import DictDataSource
from tests.test_seeds import make_full_base
from tft_set_info_tools.scripts.reference_tables import REFERENCE_TABLES
from tft_set_info_tools.set_data import TFTSetData
from tft_set_info_tools.set_data import set_data as set_data_module
from tft_set_info_tools.trait_bonuses import TraitTierBonus

BONUSES = {
    12: [
        TraitTierBonus("TFT12_CHRONO", 2, "attack_speed", "team", "Team Attack Speed"),
        TraitTierBonus("TFT12_CHRONO", 2, "attack_speed", "trait_units", "Chrono units gain more"),
        TraitTierBonus("TFT12_CHRONO", 3, "mana", "trait_units", "A tier this data doesn't have"),
        TraitTierBonus("TFT12_PRESERVER", 1, None, None, "Gold"),
    ],
}


@pytest.fixture(autouse=True)
def bonuses(monkeypatch):
    monkeypatch.setattr(set_data_module, "load_trait_tier_bonuses", lambda n: BONUSES.get(n, []))


@pytest.fixture
def set_data():
    base = make_full_base()
    # Units carrying different stats would add different seed columns.
    base["setData"][0]["champions"][1]["stats"] = {"hp": 1000.0, "armor": 40.0}
    base["setData"][0]["champions"][0].update(unlockable=True, unlockCondition="Have 85 or more gold")
    items = {item["apiName"]: item for item in base["items"]}
    items["TFT_Item_GuinsoosRageblade"]["desc"] = "Attacks grant stacking Attack Speed."
    items["TFT_Augment_TestAugment"].update(
        desc="Gain 2 gold.",
        icon="augments/test.png",
        clientTags=["Augment.ExcludeFromCatalog", "Augment.RoundVariant.Early", "Augment.Tier.Silver",
                    "Augment.Variant.PrismaticTour.KDA", "Item.Equippable.Item.Emblem"],
        references=[{"type": "unit", "apiName": "TFT12_Zilean"}, {"type": "trait", "apiName": "TFT12_Chrono"}],
    )
    base["setData"][0]["shopCharms"] = [
        {"name": "Cello", "apiName": "DA_GrantCello", "cost": 3, "desc": "Gain the Cello", "ability": "GA_Grant",
         "icon": "shop/cello.png"},
    ]
    items["TFT_Item_GuinsoosRageblade"]["stats"] = {"ap": 0.1, "attack_speed": 0.1}
    return TFTSetData(DictDataSource(base), set_num=12)


def rows(set_data, table):
    return REFERENCE_TABLES[table].generate(set_data)


@pytest.mark.parametrize("table", list(REFERENCE_TABLES))
def test_every_row_has_exactly_the_declared_columns(set_data, table):
    generated = rows(set_data, table)

    assert generated
    for row in generated:
        assert list(row) == list(REFERENCE_TABLES[table].columns)


def test_items_carry_no_type_or_component_columns(set_data):
    by_name = {r["item_api_name"]: r for r in rows(set_data, "items")}

    assert set(by_name) == {"TFT_ITEM_RECURVEBOW", "TFT_ITEM_GUINSOOSRAGEBLADE"}
    assert by_name["TFT_ITEM_GUINSOOSRAGEBLADE"]["num_craftables"] == 1
    assert by_name["TFT_ITEM_GUINSOOSRAGEBLADE"]["effects"] == {"a": 1}


def test_items_have_a_column_per_stat_null_where_the_item_gives_none(set_data):
    by_name = {r["item_api_name"]: r for r in rows(set_data, "items")}
    stats = {k: v for k, v in by_name["TFT_ITEM_GUINSOOSRAGEBLADE"].items() if k.startswith("stat_")}

    assert stats == {
        "stat_ad": None, "stat_ap": 0.1, "stat_attack_speed": 0.1, "stat_health": None, "stat_armor": None,
        "stat_magic_resist": None, "stat_durability": None, "stat_damage_amp": None, "stat_mana": None,
        "stat_crit_chance": None, "stat_omnivamp": None,
    }
    assert REFERENCE_TABLES["items"].columns["stat_ap"] == "FLOAT64"
    assert not any(v for k, v in by_name["TFT_ITEM_RECURVEBOW"].items() if k.startswith("stat_"))


def test_item_types_are_one_row_per_item_and_type(set_data):
    pairs = {(r["item_api_name"], r["item_type"]) for r in rows(set_data, "item_types")}

    assert pairs == {
        ("TFT_ITEM_RECURVEBOW", "component"),
        ("TFT_ITEM_GUINSOOSRAGEBLADE", "support"),
    }


def test_item_components_are_one_row_per_item_and_component(set_data):
    counts = {
        (r["item_api_name"], r["component"]): r["count"] for r in rows(set_data, "item_components")
    }

    assert counts == {
        ("TFT_ITEM_RECURVEBOW", "bow"): 1,
        ("TFT_ITEM_GUINSOOSRAGEBLADE", "bow"): 2,
    }


def test_unit_stats_are_one_json_value(set_data):
    by_name = {r["api_name"]: r for r in rows(set_data, "units")}

    assert by_name["TFT12_ZILEAN"]["stats"] == {"hp": 550.0, "mana": 70.0}
    assert by_name["TFT_TRAININGDUMMY"]["stats"] == {"hp": 1000.0, "armor": 40.0}


def test_units_carry_unlock_conditions(set_data):
    by_name = {r["api_name"]: r for r in rows(set_data, "units")}

    assert (by_name["TFT12_ZILEAN"]["unlockable"], by_name["TFT12_ZILEAN"]["unlock_condition"]) == (
        True, "Have 85 or more gold")
    # CDragon data has no unlock fields.
    assert (by_name["TFT_TRAININGDUMMY"]["unlockable"], by_name["TFT_TRAININGDUMMY"]["unlock_condition"]) == (
        False, None)


def test_json_columns_hold_parsed_values(set_data):
    tier = rows(set_data, "trait_tiers")[0]
    augment = rows(set_data, "augments")[0]

    assert tier["tier_variables"] == {}
    assert augment["effects"] == {"x": 1}


def test_augment_tiers_one_row_per_tier(set_data):
    assert rows(set_data, "augment_tiers") == [{"item_api_name": "TFT_AUGMENT_TESTAUGMENT", "tier": "SILVER"}]


def test_augment_offered_at_two_tiers_gets_a_row_for_each():
    base = make_full_base()
    augment = next(i for i in base["items"] if i["apiName"] == "TFT_Augment_TestAugment")
    augment["tags"] = augment["tags"] + ["{cf1fd3af}"]
    tiers = rows(TFTSetData(DictDataSource(base), set_num=12), "augment_tiers")
    assert [r["tier"] for r in tiers] == ["SILVER", "PRISMATIC"]
    assert "tier" not in rows(TFTSetData(DictDataSource(base), set_num=12), "augments")[0]


def test_augment_tags_leave_out_tiers(set_data):
    tags = rows(set_data, "augment_tags")

    assert {r["item_api_name"] for r in tags} == {"TFT_AUGMENT_TESTAUGMENT"}
    assert [(r["tag"], r["tag_type"], r["tag_value"]) for r in tags] == [
        ("Augment.ExcludeFromCatalog", "ExcludeFromCatalog", None),
        ("Augment.RoundVariant.Early", "RoundVariant", "Early"),
        ("Augment.Variant.PrismaticTour.KDA", "Variant", "PrismaticTour.KDA"),
        ("Item.Equippable.Item.Emblem", "Item", "Equippable.Item.Emblem"),
    ]


def test_augment_references_use_the_other_tables_api_names(set_data):
    references = {(r["reference_type"], r["reference_api_name"]) for r in rows(set_data, "augment_references")}

    assert references == {("unit", "TFT12_ZILEAN"), ("trait", "TFT12_CHRONO")}
    assert "TFT12_ZILEAN" in {r["api_name"] for r in rows(set_data, "units")}


def test_augments_without_client_metadata_have_no_tag_or_reference_rows():
    base = TFTSetData(DictDataSource(make_full_base()), set_num=12)

    assert rows(base, "augment_tags") == rows(base, "augment_references") == []
    assert rows(base, "augments")[0]["icon"] is None


def test_items_and_augments_carry_their_description(set_data):
    items = {r["item_api_name"]: r["desc"] for r in rows(set_data, "items")}
    augment = rows(set_data, "augments")[0]

    assert items == {
        "TFT_ITEM_RECURVEBOW": None,
        "TFT_ITEM_GUINSOOSRAGEBLADE": "Attacks grant stacking Attack Speed.",
    }
    assert augment["desc"] == "Gain 2 gold."


def test_trait_tier_bonuses_keep_only_tiers_the_data_has(set_data, caplog):
    generated = rows(set_data, "trait_tier_bonuses")

    assert [(r["trait_api_name"], r["min_units"], r["stat"], r["scope"], r["selfish"]) for r in generated] == [
        ("TFT12_CHRONO", 2, "attack_speed", "team", False),
        ("TFT12_CHRONO", 2, "attack_speed", "trait_units", True),
        ("TFT12_PRESERVER", 1, None, None, None),
    ]
    assert "no tier 3 of TFT12_CHRONO" in caplog.text
    assert "tier 4 of TFT12_CHRONO has no classified bonuses" in caplog.text


def test_set_without_classified_bonuses_has_no_rows(monkeypatch, set_data, caplog):
    monkeypatch.setattr(set_data_module, "load_trait_tier_bonuses", lambda n: [])

    assert rows(set_data, "trait_tier_bonuses") == []
    assert "no classified bonuses" not in caplog.text


def test_shop_charms(set_data):
    assert rows(set_data, "shop_charms") == [
        {"name": "Cello", "api_name": "DA_GRANTCELLO", "cost": 3, "desc": "Gain the Cello", "ability": "GA_Grant",
         "icon": "shop/cello.png"},
    ]


def test_no_shop_charms_without_a_client_extract():
    assert rows(TFTSetData(DictDataSource(make_full_base()), set_num=12), "shop_charms") == []
