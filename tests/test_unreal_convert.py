import gzip
import json

import pytest
import time_machine

from tests.unreal_builders import build_zen, curve_table
from tests.unreal_client import ITEMS, SET, build_client, texts, write
from tft_set_info_tools.scripts.cli import main
from tft_set_info_tools.unreal.upload import ConversionError, cdragon_version, convert, trait_styles

BUILD = "rls-19.1.0.6018196"
NOW = "2026-11-24T03:00:00Z"


@pytest.fixture
def client(tmp_path):
    root = tmp_path / "extracted"
    build_client(root)
    return root


def read_capture(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def converted_items(client, tmp_path, **kwargs):
    convert([client], BUILD, tmp_path / "upload", **kwargs)
    data = read_capture(next((tmp_path / "upload").glob("*.json.gz")))
    return {i["apiName"]: i for i in data["items"]}


@time_machine.travel(NOW, tick=False)
def test_writes_capture_and_metadata(client, tmp_path):
    summary = convert([client], BUILD, tmp_path / "upload", source="https://cdn/releases/ABC.manifest")
    capture = tmp_path / "upload" / "20261124T030000Z_en_us.json.gz"
    raw = gzip.decompress(capture.read_bytes())
    assert json.loads((tmp_path / "upload" / "metadata_20261124T030000Z.json").read_text()) == {
        "mirror-target": "client-extract",
        "source-url": "https://cdn/releases/ABC.manifest",
        "captured-at": NOW,
        "sha256": summary["sha256"],
        "size-bytes": str(len(raw)),
        "channel": "live",
        "cdragon-version": "19.1.6018196+rls-19.1.0.6018196",
        "cdragon-status": f"{NOW} done",
    }
    assert summary["set"] == 19
    assert summary["shop_units"] == 1
    assert summary["unlockable_units"] == 1
    assert summary["enriched_recipes"] == 1

    data = json.loads(raw)
    assert data["build"] == BUILD
    s = data["setData"][0]
    assert [c["shopUnit"] for c in s["champions"]] == [True]
    assert [c["shopUnit"] for c in data["sets"]["19"]["champions"]] == [True]
    assert [(c["unlockable"], c["unlockCondition"]) for c in s["champions"]] == [(True, "Hold 2 items")]
    assert s["champions"][0]["stats"]["damage"] == 50
    assert [e["style"] for e in s["traits"][0]["effects"]] == [1, 4]
    assert all(item["unique"] is False for item in data["items"])
    assert s["augments"] == ["DA_CyberneticBulk"]


def test_client_tags_become_cdragon_codes(client, tmp_path):
    items = converted_items(client, tmp_path)
    assert items["DA_Deathblade"]["tags"] == ["{7ea41d13}"]
    assert items["DA_Component_BFSword"]["tags"] == ["component"]
    assert items["DA_CyberneticBulk"]["tags"] == ["{d11fd6d5}"]


@time_machine.travel(NOW, tick=False)
def test_metadata_channel_and_default_source(client, tmp_path):
    convert([client], BUILD, tmp_path / "upload", channel="pbe")
    metadata = json.loads((tmp_path / "upload" / "metadata_20261124T030000Z.json").read_text())
    assert (metadata["channel"], metadata["source-url"]) == ("pbe", "manual:tft-pbe-client-extract-set19")


def test_needs_the_champions_table(client, tmp_path):
    (client / SET / "DT_19_ChampionsTable.uasset").unlink()
    with pytest.raises(FileNotFoundError, match="DT_19_ChampionsTable"):
        convert([client], BUILD, tmp_path / "upload")


def test_set_without_champions(client, tmp_path):
    with pytest.raises(ConversionError, match="no Set 20 champions"):
        convert([client], BUILD, tmp_path / "upload", set_number=20)


def test_no_champions_at_all(client, tmp_path):
    for path in (client / SET / "Champions").rglob("DA_*.uasset"):
        path.unlink()
    with pytest.raises(ConversionError, match="no set's champions"):
        convert([client], BUILD, tmp_path / "upload")


@pytest.mark.parametrize("build", ["19.1.0.6018196", "rls-19.1.6018196", "rls-latest"])
def test_rejects_builds_without_a_version(build):
    with pytest.raises(ValueError, match="not a client build"):
        cdragon_version(build)


def test_trait_styles():
    assert trait_styles([{}, {}, {}]) == [{"style": 1}, {"style": 3}, {"style": 4}]
    assert trait_styles([]) == [{"maxUnits": 25, "minUnits": 1, "style": 6, "variables": {}}]


@time_machine.travel(NOW, tick=False)
def test_cli(client, tmp_path, capsys):
    raw = tmp_path / "debug" / "raw.json"
    assert main(["unreal", "convert", "-b", BUILD, "-s", "19", "-o", str(tmp_path / "upload"), "--channel", "pbe",
                 "--source", "manual", "--raw", str(raw), str(client)]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["file"] == "20261124T030000Z_en_us.json.gz"
    assert (summary["channel"], summary["source-url"]) == ("pbe", "manual")
    assert json.loads(raw.read_text())["items"][0]["tags"] == ["Item.Equippable.Item.Component"]


def add_tactician_and_thief_items(client):
    for name, tag in [("TacticiansCrown", "Item.Equippable.Item.Tacticians"),
                      ("ThiefsGloves", "Item.Equippable.Item.ThiefsGloves")]:
        write(client, f"{ITEMS}/{name}/DA_{name}.uasset", build_zen(
            [f"DA_{name}", f"Identifier.Item.{name}", "Item.Equippable.Item.Craftable", tag], body=texts(7)))


def test_marks_tactician_and_thief_items(client, tmp_path):
    add_tactician_and_thief_items(client)
    items = converted_items(client, tmp_path)
    assert items["DA_TacticiansCrown"]["tags"] == ["{7ea41d13}", "{d304f83b}"]
    assert items["DA_ThiefsGloves"]["tags"] == ["{7ea41d13}", "{218b53a5}"]


def test_augments_and_consumables_naming_those_items_are_not_marked(client, tmp_path):
    write(client, f"{SET}/Augments/DA_BandOfThieves.uasset", build_zen(
        ["DA_BandOfThieves", "Identifier.Augment.BandOfThieves", "Augment.Tier.Silver",
         "Item.Equippable.Item.ThiefsGloves"], body=texts(10)))
    write(client, f"{ITEMS}/Salvager/DA_ScissorSalvager.uasset", build_zen(
        ["DA_ScissorSalvager", "Identifier.Item.ScissorSalvager", "Item.Equippable.Consumable",
         "Item.Equippable.Item.Tacticians", "Item.Equippable.Item.Radiant", "Item.Equippable.Item.Emblem"],
        body=texts(7)))
    items = converted_items(client, tmp_path)
    assert items["DA_BandOfThieves"]["tags"] == ["{d11fd6d5}"]
    assert items["DA_ScissorSalvager"]["tags"] == []


def test_set_mechanic_items_are_marked_equippable(client, tmp_path):
    for name, tags in [("Bard19_UniqueItem", ["Item.Equippable.CantReforge", "Item.Equippable.Item.Set19.BardUnique"]),
                       ("IonicSpark19_SmallADConsumable", ["Item.Equippable.Consumable.IonicSparkBoost.Small"])]:
        write(client, f"{SET}/Items/DA_{name}.uasset", build_zen([f"DA_{name}", f"Identifier.Item.{name}"] + tags, body=texts(7)))
    items = converted_items(client, tmp_path)
    assert items["DA_Bard19_UniqueItem"]["tags"] == ["SetMechanicItem"]
    assert items["DA_IonicSpark19_SmallADConsumable"]["tags"] == []


def test_set_tagged_items_already_equippable_are_left_alone(client, tmp_path):
    write(client, f"{SET}/Traits/TrueDamage/DA_TrueDamage19_Emblem.uasset", build_zen(
        ["DA_TrueDamage19_Emblem", "Identifier.Item.TrueDamageEmblem", "Item.Equippable.Item.Emblem.Elusive",
         "Item.Equippable.Item.Set19.TrueDamageEmblem"], body=texts(7)))
    items = converted_items(client, tmp_path)
    assert items["DA_TrueDamage19_Emblem"]["tags"] == ["{ebcd1bac}"]


def test_an_emblem_grants_its_trait_by_api_name(client, tmp_path):
    for name, tag in [("Ranger_Emblem", "Item.Equippable.Item.Emblem.Elusive"),
                      ("RangerBow", "Item.Equippable.Item.Craftable")]:
        write(client, f"{ITEMS}/{name}/DA_{name}.uasset", build_zen(
            [f"DA_{name}", f"Identifier.Item.{name}", tag], ["/Set_19/Traits/Ranger/DA_Ranger"], body=texts(7)))
    items = converted_items(client, tmp_path)
    assert items["DA_Ranger_Emblem"]["tags"] == ["{ebcd1bac}"]
    assert items["DA_Ranger_Emblem"]["incompatibleTraits"] == ["DA_Ranger"]
    assert items["DA_RangerBow"]["incompatibleTraits"] == []


def test_augments_get_their_curve_table_effects(client, tmp_path):
    write(client, f"{SET}/Augments/CT_Bulk.uasset", curve_table({"Health": [(1, 200)]}))
    write(client, f"{SET}/Augments/DA_CyberneticBulk.uasset", build_zen(
        ["DA_CyberneticBulk", "Identifier.Augment.CyberneticBulk", "Augment.Tier.Silver", "/Set_19/Augments/CT_Bulk"],
        body=texts(10, 11)))
    assert converted_items(client, tmp_path)["DA_CyberneticBulk"]["effects"] == {"Health": 200}


def test_augments_keep_their_client_tags(client, tmp_path):
    items = converted_items(client, tmp_path)
    assert items["DA_CyberneticBulk"]["clientTags"] == ["Augment.Tier.Silver"]
    assert items["DA_CyberneticBulk"]["references"] == []
    assert "clientTags" not in items["DA_Deathblade"]


def test_items_get_their_curve_table_effects(client, tmp_path):
    names = ["DA_Plain", "Identifier.Item.Plain", "Item.Equippable.Item.Artifact", "/Item_Shared/Item/Plain/CT_Plain"]
    write(client, f"{ITEMS}/Plain/CT_Plain.uasset", curve_table({"Burn": [(1, 1)]}))
    write(client, f"{ITEMS}/Plain/DA_Plain.uasset", build_zen(names, body=texts(7, 8)))
    assert converted_items(client, tmp_path)["DA_Plain"]["effects"] == {"Burn": 1}
