import pytest

from tests.unreal_builders import build_zen, curve_table, text_property
from tests.unreal_client import SET, build_client, write
from tft_set_info_tools.unreal.assets import ExtractedFiles, load_assets
from tft_set_info_tools.unreal.effects import add_effects, curve_effects, effect_value

PACKAGES = "/Set_19/Augments"


def asset(root, api_name, *, kind="Augment", texts=(), names=(), imports=()):
    body = b"".join(text_property(f"{0xF0 + i:032X}", t) for i, t in enumerate(texts))
    write(root, f"{SET}/Augments/{api_name}.uasset", build_zen(
        [api_name, f"Identifier.{kind}.{api_name}", *names], list(imports), body=body))


def table(root, name, rows):
    write(root, f"{SET}/Augments/{name}.uasset", curve_table(rows))


def effects(root, kind="Augment"):
    files = ExtractedFiles(root)
    return curve_effects(files, load_assets(files), kind)


def test_takes_every_row_of_its_own_table(tmp_path):
    table(tmp_path, "CT_Gold", {"NumGold": [(1, 20)], "Delay": [(1, 0.5)], "Empty": []})
    asset(tmp_path, "DA_Gold", names=[f"{PACKAGES}/ct_gold"])
    assert effects(tmp_path) == {"DA_Gold": {"NumGold": 20, "Delay": 0.5}}


def test_takes_only_named_rows_of_a_shared_table(tmp_path):
    table(tmp_path, "CT_Pack", {"Value": [(1, 12)], "ValuePlus": [(1, 18)], "Chance": [(1, 0.05)],
                                "God": [(1, 0.001)]})
    asset(tmp_path, "DA_Pack", names=[f"{PACKAGES}/CT_Pack", "Chance"],
            texts=['Gain <TFTCurveTable format="p" row="Value "/> gold.'])
    asset(tmp_path, "DA_PackPlus", names=[f"{PACKAGES}/CT_Pack"],
            texts=['Gain <TFTCurveTable row="valueplus"/> gold.'])
    assert effects(tmp_path) == {"DA_Pack": {"Value": 12, "Chance": 0.05}, "DA_PackPlus": {"ValuePlus": 18}}


def test_imported_table_only_counts_without_a_named_one(tmp_path):
    table(tmp_path, "CT_Gold", {"NumGold": [(1, 21)]})
    table(tmp_path, "CT_GoldPlus", {"NumGold": [(1, 28)]})
    table(tmp_path, "CT_Buffet", {"Anvils": [(1, 3)]})
    asset(tmp_path, "DA_GoldPlus", names=[f"{PACKAGES}/CT_GoldPlus"], imports=[f"{PACKAGES}/CT_Gold"])
    asset(tmp_path, "DA_Buffet", imports=[f"{PACKAGES}/CT_Buffet"])
    assert effects(tmp_path) == {"DA_GoldPlus": {"NumGold": 28}, "DA_Buffet": {"Anvils": 3}}


def test_unreadable_and_missing_tables_are_skipped(tmp_path):
    write(tmp_path, f"{SET}/Augments/CT_Odds.uasset", build_zen(["Odds"], body=b"\0" * 32))
    asset(tmp_path, "DA_Odds", names=[f"{PACKAGES}/CT_Odds", f"{PACKAGES}/CT_Gone"])
    assert effects(tmp_path) == {}


@pytest.mark.parametrize("keys, expected", [
    ([(1, 25.0)], 25.0),
    ([(0, 3.0), (1, 3.0)], 3.0),
    ([(1, 25.0), (2, 40.0), (4, 80.0)], {"1": 25.0, "2": 40.0, "4": 80.0}),
])
def test_effect_value(keys, expected):
    assert effect_value(keys) == expected


def test_add_effects_leaves_other_items_alone():
    data = {"items": [{"apiName": "DA_Gold", "effects": {}}, {"apiName": "DA_Sword", "effects": {}}]}
    assert add_effects(data, {"DA_Gold": {"NumGold": 20}}) == 1
    assert [i["effects"] for i in data["items"]] == [{"NumGold": 20}, {}]


def test_item_effects_leave_out_the_stat_block(tmp_path):
    table(tmp_path, "CT_RedBuff", {"Base_AS": [(1, 1.45)], "Burn": [(1, 1)], "Duration": [(1, 5)]})
    asset(tmp_path, "DA_RedBuff", kind="Item", names=[f"{PACKAGES}/CT_RedBuff"], texts=[
        '<TFTCurveTable row="Base_AS" icon="icon.AS" format="percentMinusOne" type="stat"/>',
        'Burn enemies for <TFTCurveTable row="Burn"/>%.'])
    assert effects(tmp_path, "Item") == {"DA_RedBuff": {"Burn": 1, "Duration": 5}}
    assert effects(tmp_path) == {}


def test_table_shared_with_an_augment_is_still_the_items_own(tmp_path):
    table(tmp_path, "CT_Chalice", {"Mana": [(1, 10)], "Range": [(1, 2)]})
    for kind in ("Item", "Augment"):
        asset(tmp_path, f"DA_Chalice{kind}", kind=kind, names=[f"{PACKAGES}/CT_Chalice"])
    assert effects(tmp_path, "Item") == {"DA_ChaliceItem": {"Mana": 10, "Range": 2}}


def test_client_without_augment_tables_has_no_effects(tmp_path):
    build_client(tmp_path)
    assert effects(tmp_path) == {}
