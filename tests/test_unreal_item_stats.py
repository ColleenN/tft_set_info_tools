import logging

import pytest

from tests.unreal_builders import build_zen, curve_table, text_property
from tests.unreal_client import ITEMS, SET, write
from tft_set_info_tools.unreal.assets import ExtractedFiles, load_assets
from tft_set_info_tools.unreal.item_stats import add_item_stats, item_stats, stat_tags, stat_value

VOID_STAFF = ('<TFTCurveTable row="Base_AP" icon="icon.AP" format="percent" type="stat"/> '
              '<TFTCurveTable row="Base_AttackSpeed" icon="Icon.AS" format="percentMinusOne" type="stat"/> '
              '<TFTCurveTable row="Base_ManaPerSecond" icon="icon.ManaRegen" type="stat"/>')


def item(root, folder, api_name, texts, table=None, *, kind="Item", tag="Item.Equippable.Item.Craftable",
         table_name=None):
    package = f"/{folder.split('/Plugins/GameFeatures/')[1].replace('/Content', '')}"
    ct = f"CT_{api_name.removeprefix('DA_')}"
    names = [api_name, f"Identifier.{kind}.{api_name}", tag]
    if table is not None:
        names.append(f"{package}/{table_name or ct}")
        write(root, f"{folder}/{ct}.uasset", curve_table(table))
    body = b"".join(text_property(f"{0xF0 + i:032X}", t) for i, t in enumerate(texts))
    write(root, f"{folder}/{api_name}.uasset", build_zen(names, body=body))


def stats(root):
    files = ExtractedFiles(root)
    return item_stats(files, load_assets(files))


def test_stat_tags_reads_attributes_once_per_row():
    tags = stat_tags([VOID_STAFF, '<TFTCurveTable row="Base_AP" icon="icon.AP" type="stat"/> Bonus <TFTCurveTable row="X"/>'])
    assert [t["row"] for t in tags] == ["Base_AP", "Base_AttackSpeed", "Base_ManaPerSecond"]
    assert tags[1] == {"row": "Base_AttackSpeed", "icon": "Icon.AS", "format": "percentMinusOne", "type": "stat"}


@pytest.mark.parametrize("number_format, value, expected", [
    ("percent", 0.25, 0.25),
    (None, 30, 30),
    ("percentMinusOne", 1.1, 0.1),
    ("PercentMinusOne", 1.35, 0.35),
    ("invertedPercent", 0.9, 0.1),
])
def test_stat_value(number_format, value, expected):
    assert stat_value([(1, value)], number_format) == expected


def test_item_stats_values_each_tag_from_the_items_curve_table(tmp_path):
    item(tmp_path, f"{ITEMS}/VoidStaff", "DA_VoidStaff", ["Void Staff", VOID_STAFF, "Attacks and Abilities Shred."],
         {"Base_AP": [(1, 0.35)], "Base_AttackSpeed": [(1, 1.1)], "Base_ManaPerSecond": [(1, 1)], "ShredDuration": [(1, 3)]})
    assert stats(tmp_path) == {"DA_VoidStaff": {"ap": 0.35, "attack_speed": 0.1, "mana": 1}}


def test_item_stats_values_an_attribute_tag_from_its_fallback_row(tmp_path):
    item(tmp_path, f"{ITEMS}/SteadfastHeart", "DA_SteadfastHeart", ["Steadfast Heart",
         '<TFTAttribute attributeId="X.HealthCalc1" icon="icon.Health" type="stat" fallbackRow="Base_Health"/> '
         '<TFTCurveTable row="Base_Armor" icon="icon.Armor" type="stat"/>',
         'Heals <TFTAttribute attributeID="X.GenericCalc1" fallbackRow="Default"/> Health.'],
         {"Base_Health": [(1, 250)], "Base_Armor": [(1, 20)], "Default": [(1, 5)]})
    assert stats(tmp_path) == {"DA_SteadfastHeart": {"health": 250, "armor": 20}}


def test_item_stats_finds_a_table_whose_reference_case_differs(tmp_path):
    item(tmp_path, f"{SET}/Traits/Bodyguard/Emblem", "DA_Bodyguard19_Emblem",
         ["Bodyguard Emblem", '<TFTCurveTable row="EmblemArmor" icon="icon.Armor" type="stat"/>'],
         {"EmblemArmor": [(1, 30)], "EmblemMR": [(1, 30)]}, table_name="ct_bodyguard19_emblem")
    assert stats(tmp_path) == {"DA_Bodyguard19_Emblem": {"armor": 30}}


def test_item_stats_reads_the_override_of_a_table(tmp_path):
    folder, package = f"{ITEMS}/Deathblade", "/Item_Shared/Item/Deathblade"
    write(tmp_path, f"{folder}/CT_Deathblade.uasset", curve_table({"AD": [(1, 0.55)], "Amp": [(1, 0.1)]}))
    write(tmp_path, f"{folder}/AppliedOverrideAssets/CT_Deathblade.uasset", curve_table({"AD": [(1, 0.6)]}))
    write(tmp_path, f"{folder}/DA_Deathblade.uasset", build_zen(
        ["DA_Deathblade", "Identifier.Item.Deathblade", f"{package}/AppliedOverrideAssets/CT_Deathblade",
         f"{package}/CT_Deathblade"],
        body=text_property(f"{1:032X}", '<TFTCurveTable row="AD" icon="icon.AD" format="percent" type="stat"/>')))
    assert stats(tmp_path) == {"DA_Deathblade": {"ad": 0.6}}


def test_item_stats_skips_items_without_a_stat_block_and_augments(tmp_path):
    item(tmp_path, f"{ITEMS}/Plain", "DA_Plain", ["Plain", "Does a thing."], {"Damage": [(1, 5)]})
    item(tmp_path, f"{SET}/Augments/Bulk", "DA_Bulk", ["Bulk", VOID_STAFF],
         {"Base_AP": [(1, 0.35)]}, kind="Augment", tag="Augment.Gold")
    assert stats(tmp_path) == {}


def test_item_stats_warns_about_unknown_icons_and_missing_rows(tmp_path, caplog):
    item(tmp_path, f"{ITEMS}/Odd", "DA_Odd", ["Odd",
         '<TFTCurveTable row="Speed" icon="icon.MoveSpeed" type="stat"/> '
         '<TFTCurveTable row="Base_AD" icon="icon.AD" format="percent" type="stat"/> '
         '<TFTCurveTable row="Base_Health" icon="icon.Health" type="stat"/>'],
         {"Speed": [(1, 50)], "Base_Health": [(1, 150)]})
    with caplog.at_level(logging.WARNING):
        assert stats(tmp_path) == {"DA_Odd": {"health": 150}}
    assert "no stat for icon 'icon.MoveSpeed'" in caplog.text
    assert "no curve row 'Base_AD'" in caplog.text


def test_add_item_stats_gives_every_item_a_dict():
    data = {"items": [{"apiName": "DA_VoidStaff"}, {"apiName": "DA_Plain"}]}
    assert add_item_stats(data, {"DA_VoidStaff": {"ap": 0.35}}) == 1
    assert data["items"] == [{"apiName": "DA_VoidStaff", "stats": {"ap": 0.35}}, {"apiName": "DA_Plain", "stats": {}}]
