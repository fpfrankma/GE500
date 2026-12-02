"""Human-reviewed sector decisions. These always beat the rule classifier.

Populated by reviewing the items that actually carry index weight: every item
in the top ~750 by traded value that the rules left in the residual sector or
placed questionably, plus every item flagged by the ambiguity report. Evidence
used was the item name and the in-game examine text (both stored locally); no
label here is a guess dressed up as a fact — items whose examine text genuinely
does not identify an economic role are marked 'ambiguous' with a note, and
several are deliberately left in Miscellaneous rather than invented into a
sector.

Each entry: item_id -> (sector, subindustry, review_note, review_status)
"""

from __future__ import annotations

_ACC = "Equipment Accessories"
_MELEE = "Melee Equipment"
_RANGED = "Ranged Equipment"
_MAGIC = "Magic Equipment"
_SKILL = "Skilling Supplies"
_RAW = "Raw Materials"
_FOOD = "Food & Potions"
_CHARGE = "Runes, Ammunition & Charges"
_TREASURE = "Treasure Trail & Cosmetics"
_MISC = "Miscellaneous"
_CONSTR = "Construction Materials"

OVERRIDES: dict[int, tuple[str, str | None, str | None, str]] = {
    # --- equipment components: classified into the sector of the equipment they
    # --- build, because they are near-perfect substitutes for the finished item
    25975: (_ACC, "Jewellery", "Lightbearer is a ring", "reviewed"),
    11286: (_ACC, "Equipment components",
            "Draconic visage: examine says it attaches to a shield", "reviewed"),
    12927: (_MELEE, "Equipment components",
            "Serpentine visage builds the serpentine helm (melee)", "reviewed"),
    12817: (_ACC, "Shields & offhands", "Elysian spirit shield", "reviewed"),
    12825: (_ACC, "Shields & offhands", "Arcane spirit shield", "reviewed"),
    20997: (_RANGED, "Ranged weapons", "Twisted bow", "reviewed"),
    21000: (_ACC, "Shields & offhands", "Twisted buckler is a ranged offhand, "
            "but sits with offhands per the accessories rule", "ambiguous"),
    24268: (_MELEE, "Equipment components", "Basilisk jaw builds a melee helm", "reviewed"),
    22966: (_MELEE, "Equipment components",
            "Hydra's claw builds the Dragon hunter lance (melee)", "reviewed"),
    31088: (_ACC, "Hands & feet", "Avernic treads are boots", "reviewed"),
    31106: (_ACC, "Hands & feet", "Confliction gauntlets are gloves", "reviewed"),
    23956: (_ACC, "Equipment components",
            "Crystal armour seed builds crystal armour (ranged) but trades as a "
            "component; kept with components", "ambiguous"),
    25859: (_MELEE, "Equipment components",
            "Enhanced crystal weapon seed builds the Bow of Faerdhinen (ranged)",
            "ambiguous"),
    22477: (_ACC, "Equipment components", "Avernic defender hilt builds an offhand", "reviewed"),
    24511: (_MAGIC, "Equipment components", "Harmonised orb builds a magic staff", "reviewed"),
    24517: (_MAGIC, "Equipment components", "Eldritch orb builds a magic staff", "reviewed"),
    27641: (_MAGIC, "Magic weapons", "Saturated heart is a magic boost item", "reviewed"),
    20724: (_MAGIC, "Magic weapons", "Imbued heart is a magic boost item", "reviewed"),
    26370: (_MELEE, "Equipment components", "Ancient hilt builds a godsword", "reviewed"),
    11814: (_MELEE, "Equipment components", "Saradomin hilt builds a godsword", "reviewed"),
    11816: (_MELEE, "Equipment components", "Zamorak hilt builds a godsword", "reviewed"),
    33663: (_RANGED, "Equipment components", "Venator tooth upgrades the Venator bow", "reviewed"),
    31081: (_MELEE, "Equipment components",
            "Antler guard: examine is uninformative; treated as melee armour "
            "component pending review", "ambiguous"),

    # --- named weapons/armour the name rules cannot reach ---------------------
    31248: (_MELEE, "Melee weapons",
            "Belle's folly: examine says 'a well balanced blade'", "reviewed"),
    20756: (_MELEE, "Melee weapons", "Hill giant club", "reviewed"),
    12596: (_RANGED, "Ranged armour",
            "Rangers' tunic: examine says body armour for rangers", "reviewed"),
    8921:  (_MELEE, "Melee armour", "Black mask is a melee slayer helm", "reviewed"),
    8901:  (_MELEE, "Melee armour", "Black mask (10) is a melee slayer helm", "reviewed"),

    # --- materials identified from examine text -------------------------------
    33657: (_RAW, "Mining", "Orikalkum gravel: examine says 'unrefined dragon metal'",
            "reviewed"),
    31996: (_RAW, "Smithing metal", "Dragon metal sheet is a refined metal good", "reviewed"),
    30773: (_SKILL, "Production inputs",
            "Diabolic worms: examine says bait for catching anglerfish", "reviewed"),
    7418:  (_RAW, "Hides & leather", "Mole skin is a crafting hide", "reviewed"),
    25419: (_SKILL, "Prayer materials", "Urium remains are shade remains (Prayer)", "reviewed"),
    34422: (_SKILL, "Production inputs",
            "Fire ruby: examine describes a firemaking use, not a gem", "reviewed"),
    13233: (_SKILL, "Tools", "Smouldering stone upgrades skilling tools", "reviewed"),
    32879: (_SKILL, "Tools",
            "Aquanite hopper: examine describes an autoloading contraption", "reviewed"),
    33015: (_CONSTR, "Shipbuilding & house plans",
            "Annihilation blueprints: examine says take to an estate agent to "
            "redecorate a player-owned house", "reviewed"),

    # --- food -----------------------------------------------------------------
    32352: (_FOOD, "Food", "Marlin is food", "reviewed"),
    32336: (_FOOD, "Food", "Halibut is food", "reviewed"),
    32344: (_FOOD, "Food", "Bluefin is food", "reviewed"),
    5974:  (_FOOD, "Food", "Coconut is food", "reviewed"),
    5972:  (_FOOD, "Food", "Papaya fruit is food", "reviewed"),
    1987:  (_FOOD, "Food", "Grapes are food", "reviewed"),
    23360: (_FOOD, "Food", "Ham joint is food", "reviewed"),

    # --- cosmetics ------------------------------------------------------------
    20098: (_TREASURE, "Cosmetic clothing", "Ankou top is cosmetic clothing", "reviewed"),
    20095: (_TREASURE, "Cosmetic clothing", "Ankou mask is cosmetic clothing", "reviewed"),
    20104: (_TREASURE, "Cosmetic clothing", "Ankou's leggings are cosmetic clothing",
            "reviewed"),
    23246: (_TREASURE, "Cosmetic clothing", "Fremennik kilt is cosmetic clothing", "reviewed"),
    33365: (_TREASURE, "Cosmetic kits",
            "Impish whistle unlocks cosmetic thrall overrides", "reviewed"),

    # --- deliberately left in Miscellaneous -----------------------------------
    # Examine text does not establish an economic role. Recording the decision
    # explicitly is more honest than inventing a sector for them.
    33625: (_MISC, None, "Letvek: examine is a joke and identifies nothing", "ambiguous"),
    30771: (_MISC, None, "Aether catalyst: examine is flavour text only", "ambiguous"),
    31949: (_MISC, None, "Bottled storm: sailing-era item, role unclear", "ambiguous"),
    31487: (_MISC, None, "Umbral coral: examine is flavour text only", "ambiguous"),
    31111: (_MISC, None, "Demon tear: examine is flavour text only", "ambiguous"),
    22305: (_MISC, "Gp-conversion collectibles",
            "Ancient relic: examine says emblem traders pay for it; held for "
            "gp conversion rather than use", "reviewed"),
    21813: (_MISC, "Gp-conversion collectibles",
            "Ancient statuette: sold to emblem traders", "reviewed"),
    22302: (_MISC, "Gp-conversion collectibles", "Ancient effigy: sold to emblem traders",
            "reviewed"),
    22299: (_MISC, "Gp-conversion collectibles", "Ancient medallion: sold to emblem traders",
            "reviewed"),
    24187: (_MISC, "Consumable unlocks & teleports",
            "Trouver parchment protects an item on death", "reviewed"),
    21270: (_MISC, "Consumable unlocks & teleports",
            "Eternal gem is a Slayer unlock", "reviewed"),
}
