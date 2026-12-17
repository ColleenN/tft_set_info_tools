from tests.unreal_builders import build_zen
from tests.unreal_client import SET, build_client, write
from tft_set_info_tools.unreal.assets import ExtractedFiles, load_assets
from tft_set_info_tools.unreal.augments import add_augment_metadata, augment_references, augment_tags


def augment(root, api_name, *, names=(), imports=()):
    write(root, f"{SET}/Augments/{api_name}.uasset", build_zen(
        [api_name, f"Identifier.Augment.{api_name}", "Augment.Tier.Gold", *names], list(imports)))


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
