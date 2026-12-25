"""Sector taxonomy invariants and classification reproducibility."""

from __future__ import annotations

import pandas as pd
import pytest

from ge500.sectors.classify import classify_all
from ge500.sectors.exclusions import exclusion_for
from ge500.sectors.overrides import OVERRIDES
from ge500.sectors.rules import COMPILED, classify_name
from ge500.sectors.taxonomy import (
    CONSUMABLE_SECTORS, DURABLE_SECTORS, INTERMEDIATE_SECTORS, RESIDUAL_SECTOR, SECTORS,
)

SAMPLE = [
    (4151, "Abyssal whip", "Melee Equipment"),
    (20997, "Twisted bow", "Ranged Equipment"),
    (21006, "Kodai wand", "Magic Equipment"),
    (12817, "Elysian spirit shield", "Equipment Accessories"),
    (2434, "Prayer potion(4)", "Food & Potions"),
    (385, "Shark", "Food & Potions"),
    (565, "Blood rune", "Runes, Ammunition & Charges"),
    (892, "Rune arrow", "Runes, Ammunition & Charges"),
    (1515, "Yew logs", "Raw Materials"),
    (451, "Runite ore", "Raw Materials"),
    (2363, "Runite bar", "Raw Materials"),
    (207, "Grimy ranarr weed", "Herblore Supplies"),
    (5295, "Ranarr seed", "Farming Supplies"),
    (8783, "Mahogany plank", "Construction Materials"),
    (536, "Dragon bones", "Skilling Supplies"),
    (10344, "3rd Age amulet", "Treasure Trail & Cosmetics"),
]


@pytest.mark.parametrize("item_id,name,expected", SAMPLE)
def test_known_items_land_in_expected_sector(item_id, name, expected):
    sector, _sub, _method, _conf = classify_name(name)
    assert sector == expected, f"{name} -> {sector}, expected {expected}"


def test_every_item_gets_exactly_one_sector():
    """The classifier is total and single-valued by construction: first match wins
    and there is always a residual."""
    items = pd.DataFrame({"item_id": [i for i, _, _ in SAMPLE] + [99991, 99992],
                          "name": [n for _, n, _ in SAMPLE] + ["Zzz unknown thing", ""]})
    frame = classify_all(items)
    assert len(frame) == len(items)
    assert frame["item_id"].is_unique
    assert frame["sector"].notna().all()
    assert set(frame["sector"]) <= set(SECTORS)


def test_unmatched_items_land_in_residual_not_dropped():
    frame = classify_all(pd.DataFrame({"item_id": [99991], "name": ["Zzz unknown thing"]}))
    assert frame.iloc[0]["sector"] == RESIDUAL_SECTOR
    assert frame.iloc[0]["classification_method"] == "fallback"


def test_rune_prefix_versus_rune_suffix():
    """The single hardest lexical collision in the universe."""
    assert classify_name("Nature rune")[0] == "Runes, Ammunition & Charges"
    assert classify_name("Rune scimitar")[0] == "Melee Equipment"
    assert classify_name("Rune platebody")[0] == "Melee Equipment"
    assert classify_name("Runite ore")[0] == "Raw Materials"
    assert classify_name("Rune arrow")[0] == "Runes, Ammunition & Charges"


def test_word_boundary_traps():
    """Regressions for boundary bugs found on real data."""
    assert classify_name("Rune kiteshield")[0] == "Equipment Accessories"
    assert classify_name("Magic longbow")[0] == "Ranged Equipment"
    assert classify_name("Magic logs")[0] == "Raw Materials"
    assert classify_name("Ultracompost")[0] == "Farming Supplies"
    assert classify_name("Dragon pickaxe")[0] == "Skilling Supplies"
    assert classify_name("Granite hammer")[0] == "Melee Equipment"


def test_seeds_beat_herbs_and_crystal_seeds_beat_both():
    assert classify_name("Snapdragon seed")[0] == "Farming Supplies"
    assert classify_name("Grimy snapdragon")[0] == "Herblore Supplies"
    assert classify_name("Crystal weapon seed")[0] == "Ranged Equipment"
    assert classify_name("Crystal tool seed")[0] == "Skilling Supplies"


def test_third_age_outranks_functional_rules():
    assert classify_name("3rd Age pickaxe")[0] == "Treasure Trail & Cosmetics"
    assert classify_name("3rd Age bow")[0] == "Treasure Trail & Cosmetics"


def test_overrides_beat_rules_and_are_marked_reviewed():
    name = "Rune scimitar"                      # a rule knows what this is; the override says something else
    by_rule = classify_name(name)[0]
    item_id, (sector, sub, note, status) = next((k, v) for k, v in OVERRIDES.items() if v[0] != by_rule)
    assert by_rule in SECTORS
    frame = classify_all(pd.DataFrame({"item_id": [item_id], "name": [name]}))
    row = frame.iloc[0]
    assert row["sector"] == sector
    assert row["classification_method"] == "override"
    assert row["classification_confidence"] == 1.0
    assert row["review_status"] in ("reviewed", "ambiguous")


def test_all_override_sectors_are_in_the_taxonomy():
    for item_id, (sector, _sub, _note, status) in OVERRIDES.items():
        assert sector in SECTORS, f"override {item_id} uses unknown sector {sector}"
        assert status in ("reviewed", "ambiguous")


def test_classification_is_reproducible():
    items = pd.DataFrame({"item_id": [i for i, _, _ in SAMPLE],
                          "name": [n for _, n, _ in SAMPLE]})
    pd.testing.assert_frame_equal(classify_all(items), classify_all(items))


def test_taxonomy_partitions_into_economic_families():
    families = DURABLE_SECTORS | CONSUMABLE_SECTORS | INTERMEDIATE_SECTORS | {RESIDUAL_SECTOR}
    assert families == set(SECTORS)
    assert not (DURABLE_SECTORS & CONSUMABLE_SECTORS)
    assert not (DURABLE_SECTORS & INTERMEDIATE_SECTORS)
    assert not (CONSUMABLE_SECTORS & INTERMEDIATE_SECTORS)


def test_every_rule_compiles_and_declares_a_valid_sector():
    assert COMPILED
    for _pattern, sector, _sub, conf in COMPILED:
        assert sector in SECTORS
        assert 0.0 < conf <= 1.0


# ---- structural exclusions -------------------------------------------------------

def test_bundle_exclusion_by_name_and_by_examine():
    assert exclusion_for("Torva armour set")[0] == "bundle_double_count"
    assert exclusion_for("Ancestral robes set")[0] == "bundle_double_count"
    assert exclusion_for("Dwarf cannon set",
                         "A set containing the four parts of the Dwarf Multicannon."
                         )[0] == "bundle_double_count"


def test_components_of_a_bundle_are_not_excluded():
    assert exclusion_for("Torva full helm") is None
    assert exclusion_for("Torva platebody") is None


def test_bond_and_notes_excluded():
    assert exclusion_for("Old school bond")[0] == "monetary_instrument"
    assert exclusion_for("Rune pouch note")[0] == "noted_duplicate"


def test_ordinary_items_are_not_excluded():
    for name in ["Abyssal whip", "Shark", "Blood rune", "Yew logs"]:
        assert exclusion_for(name) is None


@pytest.mark.parametrize("name, sector, sub", [
    ("Amulet of glory(6)", "Equipment Accessories", "Jewellery"),
    ("Ring of wealth (5)", "Equipment Accessories", "Jewellery"),
    ("Prayer potion(4)", "Food & Potions", "Potions"),
    ("Armadyl godsword", "Melee Equipment", "Melee weapons"),
    ("Armadyl chestplate", "Ranged Equipment", "Ranged armour"),
    ("Bow string", "Skilling Supplies", "Fletching intermediates"),
    ("Green d'hide vambraces", "Equipment Accessories", "Hands & feet"),
    ("Bolt of cloth", "Construction Materials", "House materials"),
    ("Runite bolts", "Runes, Ammunition & Charges", "Ammunition"),
])
def test_names_that_look_like_something_else(name, sector, sub):
    assert classify_name(name)[:2] == (sector, sub)
