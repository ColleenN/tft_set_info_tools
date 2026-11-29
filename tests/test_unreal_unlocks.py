import pytest

from tests.unreal_builders import build_zen, champions_table, curve_table, text_property
from tests.unreal_client import SET, build_client, texts, write
from tft_set_info_tools.unreal.assets import ExtractedFiles, load_assets, read_strings
from tft_set_info_tools.unreal.locres import LocresFile
from tft_set_info_tools.unreal.textkeys import find_named_text_references
from tft_set_info_tools.unreal.unlocks import locked_champions, quest_condition, render, unlock_conditions


def test_locked_champions_are_the_rows_with_unlocks():
    table = champions_table(["DA_Elise19", "DA_Kobuko19", "DA_Lillia19"], {"DA_Kobuko19"})
    assert locked_champions(table) == {"DA_Kobuko19"}


def test_locked_champions_rejects_an_unknown_layout():
    table = bytearray(champions_table(["DA_Elise19", "DA_Kobuko19"], set()))
    table[table.index(b"\x80\x0d\x02", table.index(b"\x80\x0d\x02") + 1)] = 0
    with pytest.raises(ValueError, match="no champions table row"):
        locked_champions(bytes(table))


def test_render_fills_curve_values_and_drops_markup():
    text = 'A <img id="Icon.OceanSong"/> Beach Pop champion with <TFTCurveTable row="NumItems"/> items.'
    assert render(text, {"NumItems": [(1.0, 2.0)]}) == "A Beach Pop champion with 2 items."
    assert render('Deal <TFTCurveTable row="Damage"/> damage', {"Damage": [(0.0, 0.5)]}) == "Deal 0.5 damage"


def test_render_needs_every_curve_row():
    with pytest.raises(ValueError, match="NumItems"):
        render('<TFTCurveTable row="NumItems"/> items', {})


def test_named_text_keys_are_found():
    data = b"\0" * 4 + text_property("DA_Alistar19_Unlock_Description", "A Chain Vest equipped to a Caster.")
    refs = find_named_text_references(data)
    assert [(r.key, r.source) for r in refs] == [("DA_Alistar19_Unlock_Description", "A Chain Vest equipped to a Caster.")]


def test_quest_condition_skips_progress_text():
    data = text_property(f"{1:032X}", "{Value}/{RequiredValue} wins") + text_property(
        f"{2:032X}", 'Win <TFTCurveTable row="Streak"/> combats in a row')
    assert quest_condition(data, LocresFile(), {"Streak": [(0.0, 4.0)]}) == "Win 4 combats in a row"


def test_unlock_conditions_join_every_quest(tmp_path):
    build_client(tmp_path)
    rakan = f"{SET}/Champions/Rakan"
    quests = ["/Set_19/Champions/Rakan/DA_Rakan19_UnlockQuest", "/Set_19/Champions/Rakan/DA_Rakan19_UnlockQuest_LossStreak"]
    write(tmp_path, f"{rakan}/DA_Rakan19.uasset", build_zen(
        ["DA_Rakan19", "Identifier.Champion.Rakan", "TwoCost"], quests, body=texts(1)))
    for quest, row, verb in [(quests[0], "Streak", "Win"), (quests[1], "StreakLoss", "Lose")]:
        write(tmp_path, f"{rakan}/{quest.rsplit('/', 1)[1]}.uasset", build_zen(
            [quest, "/Set_19/Champions/Rakan/CT_Rakan19_Unlock"],
            body=text_property(f"{20:032X}", f'{verb} <TFTCurveTable row="{row}"/> combats in a row at Level 8+')))
    write(tmp_path, f"{rakan}/CT_Rakan19_Unlock.uasset", curve_table({"Streak": [(0, 4)], "StreakLoss": [(0, 3)]}))
    write(tmp_path, f"{SET}/DT_19_ChampionsTable.uasset",
          champions_table(["DA_Kalista19", "DA_Rakan19"], {"DA_Kalista19", "DA_Rakan19"}))
    files = ExtractedFiles(tmp_path)
    strings = read_strings(files)
    assert unlock_conditions(files, load_assets(files, strings), strings, 19) == {
        "DA_Kalista19": "Hold 2 items",
        "DA_Rakan19": "Win 4 combats in a row at Level 8+; Lose 3 combats in a row at Level 8+",
    }


def test_unlock_conditions_are_none_without_quest_text(tmp_path):
    build_client(tmp_path)
    (tmp_path / SET / "Champions/Kalista/DA_Kalista19_Unlock.uasset").unlink()
    files = ExtractedFiles(tmp_path)
    strings = read_strings(files)
    assert unlock_conditions(files, load_assets(files, strings), strings, 19) == {"DA_Kalista19": None}


def test_unlocked_champions_get_no_condition(tmp_path):
    build_client(tmp_path)
    write(tmp_path, f"{SET}/DT_19_ChampionsTable.uasset", champions_table(["DA_Kalista19"], set()))
    files = ExtractedFiles(tmp_path)
    strings = read_strings(files)
    assert unlock_conditions(files, load_assets(files, strings), strings, 19) == {}
