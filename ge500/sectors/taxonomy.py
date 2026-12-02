"""GE500 sector taxonomy.

CLASSIFICATION AXIS: primary economic use — what role the item plays in the
player economy, not what skill produces it and not which combat style it
happens to suit. Every index-eligible item receives exactly ONE primary sector.
Sub-industries are descriptive detail beneath that single sector, never a
second sector.

Why combat equipment is split by style rather than kept as one sector:
measured on the live data, a single "Combat Equipment" sector would carry the
large majority of traded value, which makes the sector meaningless (the index
would simply be that sector) and destroys any sector-rotation signal. Splitting
by the style a piece is built for is singular (a weapon is built for one style),
explainable to any player, and economically real: a Ranged rebalance or a new
Magic boss reprices one style's gear and not another's.

Style sectors contain the STYLE-DEFINING pieces: weapons and body armour built
for that style. Accessories and style-neutral defensive items (jewellery,
capes, boots, gloves, shields) sit in a single accessories sector, because
their demand is broad-based rather than tied to one style's meta.
"""

from __future__ import annotations

# Bump when sector definitions or rule semantics change in a way that alters
# labels. Historical classifications under older versions are retained.
TAXONOMY_VERSION = "v1"

SECTORS: dict[str, str] = {
    "Melee Equipment":
        "Durable equipment built for the melee combat style: melee weapons and "
        "melee body armour.",
    "Ranged Equipment":
        "Durable equipment built for the ranged combat style: bows, crossbows, "
        "thrown weapons and ranged body armour.",
    "Magic Equipment":
        "Durable equipment built for the magic combat style: staves, wands, "
        "tomes, orbs and magic robes.",
    "Equipment Accessories":
        "Durable equipment whose demand is not tied to a single combat style: "
        "jewellery, capes, boots, gloves and shields.",
    "Food & Potions":
        "Goods consumed to restore or boost a player during activity.",
    "Runes, Ammunition & Charges":
        "Resources consumed on use to power combat: spell runes, all ammunition, "
        "and equipment charge materials.",
    "Raw Materials":
        "Outputs of gathering skills and their primary refined forms: ores, "
        "bars, logs, raw fish, hides and gems.",
    "Herblore Supplies":
        "Inputs to potion production: herbs, secondary ingredients and "
        "unfinished potions.",
    "Farming Supplies":
        "Inputs to farming: seeds, saplings and growing consumables.",
    "Construction Materials":
        "Inputs to player-owned house construction.",
    "Skilling Supplies":
        "Other production inputs and intermediate goods consumed in training a "
        "skill (prayer materials, fletching and crafting intermediates, bait).",
    "Treasure Trail & Cosmetics":
        "Goods held for appearance, collection or status rather than use: clue "
        "rewards, ornament kits, discontinued rares and holiday items.",
    "Miscellaneous":
        "Goods with no dominant economic use above: teleports, containers, "
        "quest items, one-off unlocks and unclassified residue.",
}

# Sectors whose members are durable capital goods (held, resold, not consumed).
DURABLE_SECTORS = {
    "Melee Equipment", "Ranged Equipment", "Magic Equipment",
    "Equipment Accessories", "Treasure Trail & Cosmetics",
}
# Sectors whose members are flow goods (destroyed on use).
CONSUMABLE_SECTORS = {"Food & Potions", "Runes, Ammunition & Charges"}
# Sectors whose members are intermediate goods (inputs to production).
INTERMEDIATE_SECTORS = {
    "Raw Materials", "Herblore Supplies", "Farming Supplies",
    "Construction Materials", "Skilling Supplies",
}

RESIDUAL_SECTOR = "Miscellaneous"
