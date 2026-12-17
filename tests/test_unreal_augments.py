import pytest

from tests.unreal_builders import build_zen, curve_table, text_property
from tests.unreal_client import SET, build_client, write
from tft_set_info_tools.unreal.assets import ExtractedFiles, load_assets
from tft_set_info_tools.unreal.augments import (
    add_augment_effects,
    add_augment_metadata,
    augment_effects,
    augment_references,
    augment_tags,
    effect_value,
)

PACKAGES = "/Set_19/Augments"


def augment(root, api_name, *, texts=(), names=(), imports=()):
    body = b"".join(text_property(f"{0xF0 + i:032X}", t) for i, t in enumerate(texts))
    write(root, f"{SET}/Augments/{api_name}.uasset", build_zen(
        [api_name, f"Identifier.Augment.{api_name}", "Augment.Tier.Gold", *names], list(imports), body=body))


def table(root, name, rows):
    write(root, f"{SET}/Augments/{name}.uasset", curve_table(rows))


def effects(root):
    files = ExtractedFiles(root)
    return augment_effects(files, load_assets(files))


def test_takes_every_row_of_its_own_table(tmp_path):
    table(tmp_path, "CT_Gold", {"NumGold": [(1, 20)], "Delay": [(1, 0.5)], "Empty": []})
    augment(tmp_path, "DA_Gold", names=[f"{PACKAGES}/ct_gold"])
    assert effects(tmp_path) == {"DA_Gold": {"NumGold": 20, "Delay": 0.5}}


def test_takes_only_named_rows_of_a_shared_table(tmp_path):
    table(tmp_path, "CT_Pack", {"Value": [(1, 12)], "ValuePlus": [(1, 18)], "Chance": [(1, 0.05)],
                                "God": [(1, 0.001)]})
    augment(tmp_path, "DA_Pack", names=[f"{PACKAGES}/CT_Pack", "Chance"],
            texts=['Gain <TFTCurveTable format="p" row="Value "/> gold.'])
    augment(tmp_path, "DA_PackPlus", names=[f"{PACKAGES}/CT_Pack"],
            texts=['Gain <TFTCurveTable row="valueplus"/> gold.'])
    assert effects(tmp_path) == {"DA_Pack": {"Value": 12, "Chance": 0.05}, "DA_PackPlus": {"ValuePlus": 18}}


def test_imported_table_only_counts_without_a_named_one(tmp_path):
    table(tmp_path, "CT_Gold", {"NumGold": [(1, 21)]})
    table(tmp_path, "CT_GoldPlus", {"NumGold": [(1, 28)]})
    table(tmp_path, "CT_Buffet", {"Anvils": [(1, 3)]})
    augment(tmp_path, "DA_GoldPlus", names=[f"{PACKAGES}/CT_GoldPlus"], imports=[f"{PACKAGES}/CT_Gold"])
    augment(tmp_path, "DA_Buffet", imports=[f"{PACKAGES}/CT_Buffet"])
    assert effects(tmp_path) == {"DA_GoldPlus": {"NumGold": 28}, "DA_Buffet": {"Anvils": 3}}


def test_unreadable_and_missing_tables_are_skipped(tmp_path):
    write(tmp_path, f"{SET}/Augments/CT_Odds.uasset", build_zen(["Odds"], body=b"\0" * 32))
    augment(tmp_path, "DA_Odds", names=[f"{PACKAGES}/CT_Odds", f"{PACKAGES}/CT_Gone"])
    assert effects(tmp_path) == {}


@pytest.mark.parametrize("keys, expected", [
    ([(1, 25.0)], 25.0),
    ([(0, 3.0), (1, 3.0)], 3.0),
    ([(1, 25.0), (2, 40.0), (4, 80.0)], {"1": 25.0, "2": 40.0, "4": 80.0}),
])
def test_effect_value(keys, expected):
    assert effect_value(keys) == expected


def test_add_augment_effects_leaves_other_items_alone():
    data = {"items": [{"apiName": "DA_Gold", "effects": {}}, {"apiName": "DA_Sword", "effects": {}}]}
    assert add_augment_effects(data, {"DA_Gold": {"NumGold": 20}}) == 1
    assert [i["effects"] for i in data["items"]] == [{"NumGold": 20}, {}]


def test_client_without_augment_tables_has_no_effects(tmp_path):
    build_client(tmp_path)
    assert effects(tmp_path) == {}


def test_tags_and_references(tmp_path):
    build_client(tmp_path)
    augment(tmp_path, "DA_RangerCrown",
            names=["Augment.RoundVariant.Early", "Trait.ArmyTags.HasPositioningTrait", "Encounter.Round.Early",
                   "/set_19/champions/kalista/da_kalista19", "/Set_Shared/Loot/DA_BlueOrb_Empty",
                   "/Item_Shared/Item/Component_BFSword/DA_Component_BFSword"],
            imports=["/Set_19/Traits/Ranger/DA_Ranger", "/Set_19/Champions/Kalista/DA_Kalista19"])
    assets = load_assets(ExtractedFiles(tmp_path))
    assert augment_tags(assets)["DA_RangerCrown"] == [
        "Augment.RoundVariant.Early", "Augment.Tier.Gold", "Trait.ArmyTags.HasPositioningTrait"]
    assert augment_references(assets) == {
        "DA_CyberneticBulk": [],
        "DA_RangerCrown": [
            {"type": "item", "apiName": "DA_Component_BFSword"},
            {"type": "trait", "apiName": "DA_Ranger"},
            {"type": "unit", "apiName": "DA_Kalista19"},
        ],
    }


def test_only_augments_get_metadata():
    data = {"items": [{"apiName": "DA_Gold"}, {"apiName": "DA_Sword"}]}
    add_augment_metadata(data, {"DA_Gold": ["Augment.Tier.Gold"]}, {"DA_Gold": []})
    assert data["items"] == [
        {"apiName": "DA_Gold", "clientTags": ["Augment.Tier.Gold"], "references": []}, {"apiName": "DA_Sword"}]
