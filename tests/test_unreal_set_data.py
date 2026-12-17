import pytest

from tests.unreal_builders import build_zen, curve_table, text_property
from tests.unreal_client import SET, build_client, component_references, texts, write
from tft_set_info_tools.unreal.assets import (
    ExtractedFiles,
    TftAsset,
    icon_path,
    load_assets,
    package_path,
    read_strings,
    scan_recipes,
)
from tft_set_info_tools.unreal.set_data import build_champion, build_item, build_tft_data, enrich, latest_set, set_entry


@pytest.fixture
def files(tmp_path):
    build_client(tmp_path)
    return ExtractedFiles(tmp_path)


@pytest.fixture
def data(files):
    return build_tft_data(load_assets(files, read_strings(files)), 19)


def test_package_and_icon_paths():
    assert package_path(f"{SET}/Champions/Kalista/DA_Kalista19.uasset") == "/Set_19/Champions/Kalista/DA_Kalista19"
    assert package_path("TFT/Content/UI/DA_Thing.uasset") == "/Game/UI/DA_Thing"
    assert icon_path("/Set_19/A/T_X") == "tft/plugins/gamefeatures/set_19/content/a/t_x.png"
    assert icon_path("/Game/UI/T_X") == "tft/content/ui/t_x.png"


def test_extracted_files_from_several_folders(tmp_path):
    write(tmp_path / "a", "TFT/one.uasset", b"a")
    write(tmp_path / "b", "TFT/one.uasset", b"b")
    write(tmp_path / "b", "TFT/two.uasset", b"two")
    files = ExtractedFiles(tmp_path / "a", tmp_path / "b")
    assert sorted(files.files) == ["TFT/one.uasset", "TFT/two.uasset"]
    assert files.read("TFT/one.uasset") == b"a"


def test_extracted_files_needs_a_folder(tmp_path):
    with pytest.raises(NotADirectoryError):
        ExtractedFiles(tmp_path / "missing")


def test_strings_merge_later_tables_over_earlier(files):
    assert read_strings(files).get("00000000000000000000000000000002") == "Piercing Spear"


def test_strings_need_the_locale(files):
    with pytest.raises(FileNotFoundError, match="fr-FR"):
        read_strings(files, "fr-FR")


def test_loads_only_readable_tft_assets(files):
    assets = load_assets(files)
    assert sorted(a.api_name for a in assets) == [
        "DA_Component_BFSword", "DA_CyberneticBulk", "DA_Deathblade", "DA_Kalista19", "DA_Ranger"]
    assert latest_set(assets) == 19


def test_champion(data):
    kalista, = set_entry(data, 19)["champions"]
    assert kalista == {
        "ability": {
            "desc": "Kalista fires a spear that deals 200 damage.",
            "icon": "tft/plugins/gamefeatures/set_19/content/champions/kalista/t_kalista_spellicon.png",
            "name": "Piercing Spear",
            "variables": [],
        },
        "apiName": "DA_Kalista19",
        "characterName": "Kalista",
        "cost": 2,
        "icon": "tft/plugins/gamefeatures/set_19/content/champions/kalista/t_kalista_pc.png",
        "name": "Kalista",
        "role": "DA_Role_ADCarry",
        "squareIcon": None,
        "stats": {"armor": 30, "attackSpeed": 0.7, "critChance": None, "critMultiplier": None, "damage": None,
                  "hp": 650, "initialMana": 0, "magicResist": None, "mana": None, "range": 1},
        "tileIcon": None,
        "traits": ["Ranger"],
    }


def test_trait(data):
    ranger, = set_entry(data, 19)["traits"]
    assert ranger["name"] == "Ranger"
    assert ranger["desc"] == "Rangers gain Attack Speed.\n(2) 10% Attack Speed\n(4) 25% Attack Speed"
    assert ranger["effects"] == [
        {"maxUnits": 3, "minUnits": 2, "style": None, "variables": {}},
        {"maxUnits": 25, "minUnits": 4, "style": None, "variables": {}},
    ]
    assert ranger["icon"] == "tft/plugins/gamefeatures/set_19/content/traits/ranger/t_ranger.png"


def test_items_and_augments(data):
    items = {i["apiName"]: i for i in data["items"]}
    assert items["DA_Deathblade"]["name"] == "Deathblade"
    assert items["DA_Deathblade"]["desc"] == "Gain 50% Attack Damage."
    assert items["DA_Deathblade"]["tags"] == ["Item.Equippable.Item.Craftable"]
    assert items["DA_Deathblade"]["composition"] == ["DA_Component_BFSword"]
    assert items["DA_CyberneticBulk"]["tags"] == ["Augment.Tier.Silver"]
    s = set_entry(data, 19)
    assert s["items"] == ["DA_Component_BFSword", "DA_Deathblade"]
    assert s["augments"] == ["DA_CyberneticBulk"]


STAT_BLOCK = ('<TFTCurveTable row="Base_AP" icon="icon.AP" format="percent" type="stat"/> '
              '<TFTCurveTable row="Base_AttackSpeed" icon="icon.AS" format="percentMinusOne" type="stat"/>')


def item_with_texts(tmp_path, api_name, *sources):
    build_client(tmp_path)
    body = b"".join(text_property(f"{0xF0 + i:032X}", source) for i, source in enumerate(sources))
    write(tmp_path, f"{SET}/Items/{api_name}.uasset",
          build_zen([api_name, f"Identifier.Item.{api_name}", "Item.Equippable.Item.Craftable"], body=body))
    files = ExtractedFiles(tmp_path)
    data = build_tft_data(load_assets(files, read_strings(files)), 19)
    return next(i for i in data["items"] if i["apiName"] == api_name)


def test_item_effect_beats_a_longer_stat_block(tmp_path):
    item = item_with_texts(tmp_path, "DA_VoidStaff", "Void Staff", STAT_BLOCK, "Attacks and Abilities Shred.")
    assert item["name"] == "Void Staff"
    assert item["desc"] == "Attacks and Abilities Shred."


def test_item_with_only_a_stat_block_keeps_it(tmp_path):
    item = item_with_texts(tmp_path, "DA_Emblem", "Emblem", STAT_BLOCK)
    assert item["name"] == "Emblem"
    assert item["desc"] == STAT_BLOCK


@pytest.mark.parametrize("api_name, texts, name, desc", [
    ("DA_BrambleVest", ["Bramble Vest", STAT_BLOCK, "Take reduced damage from attacks.", "Ouch!"],
     "Bramble Vest", "Take reduced damage from attacks."),
    ("DA_NashorsToothRadiant", ["radiant nashor", "Radiant Nashor's Tooth", "Attacks grant bonus Mana to the holder."],
     "Radiant Nashor's Tooth", "Attacks grant bonus Mana to the holder."),
    ("DA_Pentakill19_PrismaticQuestItem", ["Pentakill Prismatic Quest", "Score a Pentakill!"],
     "Pentakill Prismatic Quest", "Score a Pentakill!"),
    ("DA_Mosher19_Emblem", ["Slayer Emblem", "The holder gains the Slayer trait."],
     "Slayer Emblem", "The holder gains the Slayer trait."),
])
def test_item_name_is_the_text_matching_its_asset(tmp_path, api_name, texts, name, desc):
    item = item_with_texts(tmp_path, api_name, *texts)
    assert (item["name"], item["desc"]) == (name, desc)


def test_attribute_stat_tags_count_as_a_stat_block(tmp_path):
    block = '<TFTAttribute attributeId="X.HealthCalc1" icon="icon.Health" type="stat" fallbackRow="Base_Health"/> ' + STAT_BLOCK
    item = item_with_texts(tmp_path, "DA_SteadfastHeart", "Steadfast Heart", block, "Gain 8% Durability.")
    assert item["desc"] == "Gain 8% Durability."


def test_sets_entry_is_a_separate_copy(data):
    set_entry(data, 19)["champions"][0]["name"] = "changed"
    assert data["sets"]["19"]["champions"][0]["name"] == "Kalista"


def test_recipes(files):
    assert scan_recipes(files) == {"DA_Deathblade": ["BFSword", "BFSword"]}


def emblem(names_before, identifier):
    names = names_before + [
        "/Item_Shared/Item/Component_FryingPan/DA_Component_FryingPan", "DA_Component_FryingPan",
        "/Item_Shared/Item/Component_TearOfTheGoddess/DA_Component_TearOfTheGoddess", "DA_Component_TearOfTheGoddess",
        "Item.Equippable.Item.Craftable", "Item.Equippable.Item.Emblem", "IdentifierComponent",
    ] + ([identifier] if identifier else [])
    body = texts(9) + component_references(names, "FryingPan", 1) + component_references(names, "TearOfTheGoddess", 1)
    return build_zen(names, body=body)


def test_recipe_reaches_an_item_whose_identifier_uses_another_name(tmp_path):
    build_client(tmp_path)
    write(tmp_path, f"{SET}/Traits/Mosher/Emblem/DA_Mosher19_Emblem.uasset",
          emblem(["DA_Mosher19_Emblem"], "Identifier.Item.SlayerEmblem"))
    files = ExtractedFiles(tmp_path)
    data = build_tft_data(load_assets(files, read_strings(files)), 19)
    enrich(files, data, scan_recipes(files), 19)
    item = next(i for i in data["items"] if i["apiName"] == "DA_Mosher19_Emblem")
    assert item["composition"] == ["DA_Component_FryingPan", "DA_Component_TearOfTheGoddess"]


def test_item_with_an_empty_identifier_is_typed_by_its_tags(tmp_path):
    build_client(tmp_path)
    write(tmp_path, f"{SET}/Traits/Prodigy/Emblem/DA_Prodigy19_Emblem.uasset", emblem(["DA_Prodigy19_Emblem"], None))
    files = ExtractedFiles(tmp_path)
    data = build_tft_data(load_assets(files, read_strings(files)), 19)
    enrich(files, data, scan_recipes(files), 19)
    item = next(i for i in data["items"] if i["apiName"] == "DA_Prodigy19_Emblem")
    assert item["composition"] == ["DA_Component_FryingPan", "DA_Component_TearOfTheGoddess"]
    assert "DA_Prodigy19_Emblem" in set_entry(data, 19)["items"]


def test_assets_without_an_identifier_component_stay_untyped(tmp_path):
    write(tmp_path, f"{SET}/Carousel/Items/DA_19_GlovesFull.uasset",
          build_zen(["DA_19_GlovesFull", "Item.Equippable.Item.Craftable"]))
    assert load_assets(ExtractedFiles(tmp_path)) == []


def test_enrich(files, data):
    assert enrich(files, data, scan_recipes(files), 19) == {"champions": 1, "traits": 1, "recipes": 1}
    s = set_entry(data, 19)
    kalista, = s["champions"]
    assert kalista["stats"]["damage"] == 50
    assert kalista["stats"]["damageByStar"] == [50, 75, 112.5, 168.75]
    assert kalista["ability"]["variables"] == [{"name": "Damage", "value": [200, 300, 450, 450]}]
    ranger, = s["traits"]
    assert [e["variables"] for e in ranger["effects"]] == [{"AttackSpeed": 10}, {"AttackSpeed": 25}]
    deathblade = next(i for i in data["items"] if i["apiName"] == "DA_Deathblade")
    assert deathblade["composition"] == ["DA_Component_BFSword", "DA_Component_BFSword"]
    assert data["sets"]["19"]["champions"][0]["stats"]["damage"] is None


def test_enrich_leaves_unlock_quest_tables_out_of_abilities(files, data, tmp_path):
    write(tmp_path, f"{SET}/Champions/Kalista/CT_Kalista19_Unlock.uasset", curve_table({"Streak": [(0, 4)]}))
    enrich(ExtractedFiles(tmp_path), data, {}, 19)
    kalista, = set_entry(data, 19)["champions"]
    assert [v["name"] for v in kalista["ability"]["variables"]] == ["Damage"]


def test_enrich_skips_tables_that_are_not_curves(files, data, tmp_path):
    write(tmp_path, f"{SET}/Champions/Kalista/CT_Kalista.uasset", b"\0" * 80)
    assert enrich(ExtractedFiles(tmp_path), data, {}, 19) == {"traits": 1}


def test_augment_icon_from_a_texture_with_a_lowercase_prefix():
    texture = "/Augment_Shared/CheatCode/t_augmenticon_cheatcode"
    asset = TftAsset("TFT/Plugins/GameFeatures/Augment_Shared/Content/CheatCode/DA_CheatCode.uasset",
                     build_zen(["DA_CheatCode", "Identifier.Augment.CheatCode", texture]))
    assert build_item(asset, {}, {})["icon"] == (
        "tft/plugins/gamefeatures/augment_shared/content/cheatcode/t_augmenticon_cheatcode.png")


@pytest.mark.parametrize("field, names, expected", [
    ("ability", ["T_Vayne19_Icon", "T_Vayne19_AbilityIcon"], "T_Vayne19_AbilityIcon"),
    ("ability", ["T_Malzahar19_SpellIconNew"], "T_Malzahar19_SpellIconNew"),
    ("ability", ["T_Ahri19_Ability"], "T_Ahri19_Ability"),
    ("ability", ["T_Braum19_Spellnew"], "T_Braum19_Spellnew"),
    ("ability", ["T_Yorick19_R"], "T_Yorick19_R"),
    ("ability", ["T_Olaf19Icon_new"], "T_Olaf19Icon_new"),
    ("ability", ["T_AugmentIcon_olafaugment_silver", "T_Drum19_IconTrait", "T_Sett19_Icon"], None),
    ("icon", ["T_19_AkaliTrueDamage_PC1"], "T_19_AkaliTrueDamage_PC1"),
    ("icon", ["T_Set19_Samira_ChampUnlock_adj_512x256", "T_Set19_Samira_PC_adj_256x152"],
     "T_Set19_Samira_PC_adj_256x152"),
    ("icon", ["T_19_Vayne_Mobile", "T_Set19_Vayne_Photoshop5"], "T_Set19_Vayne_Photoshop5"),
    ("squareIcon", ["T_19_Sona_Base_TeamPlannerSplash", "T_Sona19_Base_TeamPlannerPortait"],
     "T_Sona19_Base_TeamPlannerPortait"),
    ("squareIcon", ["T_Set19_Vayne_PORTRAIT_128x128", "T_19_Vayne_TeamPlanner_Portrait"],
     "T_19_Vayne_TeamPlanner_Portrait"),
    ("tileIcon", ["T_Set19_Sona_HeartsteelMOBILE_512x512__1_"], "T_Set19_Sona_HeartsteelMOBILE_512x512__1_"),
])
def test_champion_icons_by_texture_name(field, names, expected):
    asset = TftAsset("TFT/Plugins/GameFeatures/Set_19/Content/Champions/X/DA_X19.uasset",
                     build_zen(["DA_X19", "Identifier.Champion.X", *(f"/Set_19/Champions/X/{n}" for n in names)]))
    champion = build_champion(asset, {})
    icon = champion["ability"]["icon"] if field == "ability" else champion[field]
    assert icon == (expected and f"tft/plugins/gamefeatures/set_19/content/champions/x/{expected.lower()}.png")
