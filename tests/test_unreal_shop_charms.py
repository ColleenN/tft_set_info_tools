import pytest

from tests.unreal_builders import build_locres, build_zen
from tests.unreal_client import SET, texts, write
from tft_set_info_tools.unreal.assets import ExtractedFiles, read_strings
from tft_set_info_tools.unreal.shop_charms import shop_charms

STRINGS = {"": {f"{1:032X}": '<img id="Icon.Composer"/> Cello', f"{2:032X}": "Gain the Cello",
                f"{3:032X}": "Drum", f"{4:032X}": "Gain the Drum"}}
CELLO = ["/Set_19/Cello/T_Cello_Mobile", "/Set_19/Cello/T_Cello_PC", "GA_Grant_C", "ThreeCost", "ShopComponent"]


@pytest.fixture
def client(tmp_path):
    write(tmp_path, "TFT/Content/Localization/Game/en-US/Game.locres", build_locres(STRINGS))
    write(tmp_path, f"{SET}/Cello/DA_GrantCello.uasset", build_zen(CELLO, body=texts(1, 2)))
    return tmp_path


def charms(root):
    files = ExtractedFiles(root)
    return shop_charms(files, read_strings(files), 19)


def test_reads_a_charm(client):
    assert charms(client) == [{
        "ability": "GA_Grant",
        "apiName": "DA_GrantCello",
        "cost": 3,
        "desc": "Gain the Cello",
        "icon": "tft/plugins/gamefeatures/set_19/content/cello/t_cello_pc.png",
        "name": "Cello",
    }]


def test_sorts_by_cost(client):
    write(client, f"{SET}/Drum/DA_GrantDrum.uasset", build_zen(["OneCost", "ShopComponent"], body=texts(3, 4)))
    assert [(c["name"], c["cost"], c["ability"]) for c in charms(client)] == [("Drum", 1, None), ("Cello", 3, "GA_Grant")]


@pytest.mark.parametrize("path, names", [
    (f"{SET}/Champions/DA_Unit.uasset", ["OneCost", "ShopComponent", "DragComponent"]),
    (f"{SET}/Augments/DA_Augment.uasset", ["OneCost"]),
    ("TFT/Plugins/GameFeatures/Set_18/Content/Old/DA_OldCharm.uasset", ["OneCost", "ShopComponent"]),
])
def test_leaves_out_everything_else(client, path, names):
    write(client, path, build_zen(names, body=texts(3, 4)))
    assert [c["name"] for c in charms(client)] == ["Cello"]
