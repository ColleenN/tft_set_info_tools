import copy

import pytest

from tft_set_info_tools.set_data.changes import Change, diff_set_data, same


def capture():
    return {
        "items": [
            {"apiName": "TFT_Item_BFSword", "name": "B.F. Sword", "effects": {"AD": 10}, "composition": []},
            {"apiName": "TFT_Item_Deathblade", "name": "Deathblade", "effects": {"AD": 55.0},
             "composition": ["TFT_Item_BFSword", "TFT_Item_BFSword"]},
            {"apiName": "TFT19_Augment_Pandora", "name": "Pandora's Items", "effects": {"Rounds": 3},
             "composition": []},
        ],
        "setData": [{
            "number": 19,
            "augments": ["TFT19_Augment_Pandora"],
            "champions": [{
                "apiName": "TFT19_Jinx", "name": "Jinx", "cost": 4, "traits": ["Sniper", "Rebel"],
                "stats": {"armor": 30, "attackSpeed": 0.75, "hp": 800.0},
                "ability": {"desc": "Boom.", "variables": [{"name": "Damage", "value": [0, 200, 300, 900]}]},
            }],
            "traits": [{
                "apiName": "TFT19_Sniper", "name": "Sniper", "desc": "Range.",
                "effects": [{"minUnits": 2, "maxUnits": 3, "variables": {"Damage": 0.1}},
                            {"minUnits": 4, "maxUnits": 25, "variables": {"Damage": 0.25}}],
            }],
        }],
    }


def test_identical_captures_have_no_changes():
    assert diff_set_data(capture(), capture(), 19) == []


def test_float_noise_and_text_are_ignored():
    new = capture()
    jinx = new["setData"][0]["champions"][0]
    jinx["stats"]["attackSpeed"] = 0.75 + 1e-12
    jinx["ability"]["desc"] = "Bigger boom."
    new["setData"][0]["traits"][0]["desc"] = "More range."
    assert diff_set_data(capture(), new, 19) == []


def test_unit_stat_ability_cost_and_trait_changes():
    new = capture()
    jinx = new["setData"][0]["champions"][0]
    jinx["stats"]["armor"] = 35
    jinx["ability"]["variables"][0]["value"] = [0, 180, 270, 900]
    jinx["cost"] = 5
    jinx["traits"] = ["Rebel"]
    changes = diff_set_data(capture(), new, 19)
    assert [c.field for c in changes] == ["cost", "stats.armor", "ability.Damage", "traits"]
    assert changes[1] == Change("unit", "TFT19_Jinx", "Jinx", "stats.armor", 30, 35)
    assert changes[2].describe() == "Jinx (unit) ability.Damage: [0, 200, 300, 900] → [0, 180, 270, 900]"


def test_trait_tier_variables_and_breakpoints():
    new = capture()
    effects = new["setData"][0]["traits"][0]["effects"]
    effects[1]["variables"]["Damage"] = 0.3
    changes = diff_set_data(capture(), new, 19)
    assert changes == [Change("trait", "TFT19_Sniper", "Sniper", "tier 4.Damage", 0.25, 0.3)]

    effects.append({"minUnits": 6, "maxUnits": 25, "variables": {"Damage": 0.5}})
    effects[1]["maxUnits"] = 5
    fields = [c.field for c in diff_set_data(capture(), new, 19)]
    assert fields == ["breakpoints", "tier 4.maxUnits", "tier 4.Damage"]


def test_items_and_augments_are_told_apart():
    new = capture()
    new["items"][1]["effects"]["AD"] = 50.0
    new["items"][2]["effects"]["Rounds"] = 2
    changes = diff_set_data(capture(), new, 19)
    assert [(c.kind, c.api_name, c.field) for c in changes] == [
        ("item", "TFT_Item_Deathblade", "effects.AD"),
        ("augment", "TFT19_Augment_Pandora", "effects.Rounds"),
    ]


def test_item_stat_changes():
    old, new = capture(), capture()
    old["items"][1]["stats"], new["items"][1]["stats"] = {"ad": 0.6, "ap": 0.1}, {"ad": 0.55}
    changes = diff_set_data(old, new, 19)
    assert [(c.api_name, c.field, c.old, c.new) for c in changes] == [
        ("TFT_Item_Deathblade", "stats.ad", 0.6, 0.55), ("TFT_Item_Deathblade", "stats.ap", 0.1, None)]


@pytest.mark.parametrize("without", ["old", "new"])
@pytest.mark.parametrize("missing, reported", [("item", "augment"), ("augment", "item")])
def test_numbers_missing_from_a_whole_capture_are_not_a_change(without, missing, reported):
    captures = {"old": capture(), "new": capture()}
    captures["new"]["items"][1].update(effects={"AD": 50.0}, stats={"ad": 0.5})
    captures["old"]["items"][1]["stats"] = {"ad": 0.5}
    captures["new"]["items"][2]["effects"] = {"Rounds": 2}
    for item in captures[without]["items"]:
        if ("Augment" in item["apiName"]) == (missing == "augment"):
            item.update(effects={}, stats={"ad": 0.55})
    changes = diff_set_data(captures["old"], captures["new"], 19)
    assert {c.kind for c in changes} == {reported}


def test_one_augment_gaining_effects_is_a_change():
    old, new = capture(), capture()
    for data in (old, new):
        data["items"].append({"apiName": "TFT19_Augment_Gold", "name": "Gold", "effects": {}, "composition": []})
        data["setData"][0]["augments"].append("TFT19_Augment_Gold")
    new["items"][3]["effects"] = {"NumGold": 20}
    (change,) = diff_set_data(old, new, 19)
    assert (change.api_name, change.field, change.new) == ("TFT19_Augment_Gold", "effects.NumGold", 20)


def test_recipe_changes():
    new = capture()
    new["items"][1]["composition"] = ["TFT_Item_BFSword", "TFT_Item_Pickaxe"]
    (change,) = diff_set_data(capture(), new, 19)
    assert change.field == "recipe"


def test_added_and_removed_entries():
    new = capture()
    new["setData"][0]["champions"].append({"apiName": "TFT19_Vi", "name": "Vi", "cost": 2, "stats": {}})
    new["items"] = [i for i in new["items"] if i["apiName"] != "TFT19_Augment_Pandora"]
    changes = diff_set_data(capture(), new, 19)
    assert [c.describe() for c in changes] == ["Vi (unit) added", "Pandora's Items (augment) removed"]


def test_other_sets_are_ignored():
    old, new = capture(), capture()
    old["setData"].append({"number": 18, "champions": [{"apiName": "TFT18_A", "stats": {"hp": 1}}]})
    new["setData"].append({"number": 18, "champions": [{"apiName": "TFT18_A", "stats": {"hp": 2}}]})
    assert diff_set_data(old, new, 19) == []


@pytest.mark.parametrize("a, b, expected", [
    (1, 1.0, True), (True, 1, False), ([1, 2], [1, 2.0000000001], True), ({"a": 1}, {"a": 1, "b": 2}, False),
    (None, 0, False),
])
def test_same(a, b, expected):
    assert same(a, b) is expected


def test_inputs_are_not_modified():
    old, new = capture(), capture()
    new["setData"][0]["champions"][0]["stats"]["hp"] = 900.0
    before = copy.deepcopy((old, new))
    diff_set_data(old, new, 19)
    assert (old, new) == before
