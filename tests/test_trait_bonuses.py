import pytest

from tft_set_info_tools import trait_bonuses
from tft_set_info_tools.trait_bonuses import (
    SCOPES,
    STATS,
    TraitTierBonus,
    load_trait_tier_bonuses,
)


@pytest.fixture
def bonus_files(tmp_path, monkeypatch):
    monkeypatch.setattr(trait_bonuses.resources, "files", lambda package: tmp_path)
    return tmp_path


def write(folder, set_number, *lines):
    (folder / f"set{set_number}.csv").write_text(
        "\n".join(["trait_api_name,min_units,stat,scope,note", *lines]) + "\n", encoding="utf-8"
    )


def test_reads_rows_and_upper_cases_api_names(bonus_files):
    write(bonus_files, 19, "DA_Arcanist19,2,ap,team,Team AP", "DA_Arcanist19,2,ap,trait_units,More AP", "DA_Manager19,4,,,Gold")
    assert load_trait_tier_bonuses(19) == [
        TraitTierBonus("DA_ARCANIST19", 2, "ap", "team", "Team AP"),
        TraitTierBonus("DA_ARCANIST19", 2, "ap", "trait_units", "More AP"),
        TraitTierBonus("DA_MANAGER19", 4, None, None, "Gold"),
    ]


def test_selfish_only_for_trait_units():
    assert TraitTierBonus("T", 2, "ap", "trait_units", "").selfish is True
    assert TraitTierBonus("T", 2, "ap", "team", "").selfish is False
    assert TraitTierBonus("T", 2, None, None, "").selfish is None


def test_set_without_a_file_has_no_bonuses(bonus_files):
    assert load_trait_tier_bonuses(20) == []


@pytest.mark.parametrize("line, message", [
    ("T,2,speed,team,x", "unknown stat"),
    ("T,2,ap,board,x", "unknown scope"),
    ("T,2,ap,,x", "stat and scope must both be set"),
])
def test_rejects_bad_rows(bonus_files, line, message):
    write(bonus_files, 19, line)
    with pytest.raises(ValueError, match=f"line 2: {message}"):
        load_trait_tier_bonuses(19)


def test_packaged_set19_file_is_valid():
    bonuses = load_trait_tier_bonuses(19)
    assert {b.stat for b in bonuses} - {None} <= STATS
    assert {b.scope for b in bonuses} - {None} <= SCOPES
    assert len({b.trait_api_name for b in bonuses}) == 50
