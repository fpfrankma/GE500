"""Deterministic sector rules.

Rules are an ORDERED list; the FIRST match wins. That ordering is what
guarantees the "exactly one primary sector" invariant, and it is why the
specific patterns (ammunition, runes, herbs) must precede the broad
equipment patterns: "Rune arrow" is ammunition, "Rune scimitar" is a melee
weapon, and only ordering plus anchoring distinguishes them.

Each rule is (pattern, sector, subindustry, confidence). Patterns are
case-insensitive regexes matched against the item NAME. The examine text is only
used by people, for the reviewed overrides, and to recognise sets (exclusions.py).

Confidence convention:
    0.95  unambiguous lexical signature (e.g. "... logs", "Grimy ...")
    0.85  strong but not airtight
    0.65  heuristic / broad family match
    0.20  fallback (no rule matched)
"""

from __future__ import annotations

import re

Rule = tuple[str, str, str, float]

# --- vocabulary fragments -------------------------------------------------------

_HERBS = (r"guam|marrentill|tarromin|harralander|ranarr|toadflax|irit|avantoe|"
          r"kwuarm|snapdragon|cadantine|lantadyme|dwarf weed|torstol|huasca")
_METALS = r"bronze|iron|steel|black|white|mithril|adamant(?:ite)?|rune|runite|dragon"
_LOG_TYPES = r"logs"
_GEMS = (r"sapphire|emerald|ruby|diamond|dragonstone|onyx|zenyte|opal|jade|"
         r"topaz|amethyst")

RULES: list[Rule] = [
    # ================= monetary / structural (kept out of goods sectors) =======
    (r"^Old school bond$", "Miscellaneous", "Monetary instrument", 0.95),

    # ================= bundles (excluded from the index, still classified) =====
    (r"(armour|armor|robes?|weapon) set$|^.+ set \(.+\)$|"
     r"^(Lumberjack|Graceful|Angler|Prospector|Rogue|Farmer's|Pyromancer) .*set",
     "Miscellaneous", "Equipment bundle", 0.90),

    # 3rd Age is an unambiguous clue-reward family and must outrank the
    # functional rules ("3rd Age pickaxe" is a collectible, not a mining tool).
    (r"^3rd Age ", "Treasure Trail & Cosmetics", "Clue rewards", 0.95),

    # Crystal "seeds" are equipment components, not farming seeds; they must be
    # taken before the seed rule.
    (r"\bcrystal (weapon|armour) seed\b", "Ranged Equipment", "Equipment components", 0.90),
    (r"\bcrystal tool seed\b", "Skilling Supplies", "Tools", 0.90),
    (r"\bcrystal teleport seed\b", "Miscellaneous", "Consumable unlocks & teleports", 0.90),

    # Named equipment components that build a specific piece; classified with
    # the equipment they build because they are near-substitutes for it.
    (r"\b(blood shard|zenyte shard|venator shard|primordial crystal|"
     r"(ultor|magus|bellator|venator) vestige|dragon metal lump)\b",
     "Equipment Accessories", "Equipment components", 0.85),
    (r"weapon scroll$|\b(armageddon|dragon trophy)\b",
     "Treasure Trail & Cosmetics", "Cosmetic kits", 0.85),

    # ================= ammunition (before metals/equipment) ====================
    (r"\b(arrows?|bolts?(?! of cloth)|darts?|javelins?|knives|knife|throwing axe|"
     r"chinchompas?|cannonball|blessed bolt)\b(?!.*\b(tips?|shafts?|heads?|pack)\b)",
     "Runes, Ammunition & Charges", "Ammunition", 0.90),
    (r"\batlatl dart\b", "Runes, Ammunition & Charges", "Ammunition", 0.90),

    # ================= spell runes (anchored: 'Nature rune', not 'Rune scim') ==
    (r"\brunes?$", "Runes, Ammunition & Charges", "Spell runes", 0.95),
    (r"^(Rune|Pure) essence$", "Raw Materials", "Runecraft input", 0.90),

    # ================= charges (consumed to power equipment) ===================
    (r"\b(soaked|soiled|searing|burnt) page\b", "Runes, Ammunition & Charges", "Charges", 0.85),
    (r"\b(revenant ether|sunfire splinters|blighted|"
     r"scales? of|zulrah's scales|chinchompa$)\b",
     "Runes, Ammunition & Charges", "Charges", 0.80),

    # ================= crafting/fletching intermediates ========================
    (r"\b(arrowtips?|bolt tips?|dart tips?|javelin tips?|arrow shafts?|"
     r"javelin heads?|bow ?string|crossbow string|unstrung|limbs?)\b",
     "Skilling Supplies", "Fletching intermediates", 0.90),
    # skilling tools: named explicitly so "Granite hammer" (a melee weapon) and
    # "Dragon pickaxe" (a mining tool) cannot collide on a shared suffix
    (r"\b(pickaxe|hatchet|harpoon|fishing rod|lobster pot|small fishing net|"
     r"tinderbox|chisel|needle|secateurs|watering can|rake|trowel|"
     r"seed dibber|spade|knife$|butterfly net|magnifying glass|"
     r"crystal saw|saw$|amulet of chemistry|imcando)\b",
     "Skilling Supplies", "Tools", 0.85),
    (r"\b(bones|ashes)\b|^Ashes$", "Skilling Supplies", "Prayer materials", 0.90),
    (r"\b(molten glass|soda ash|seaweed|swamp tar|bucket of sand|"
     r"cake tin|empty vial|vial$|bird nest|crushed nest|fishing bait|"
     r"feather|wool|ball of wool|flax|papyrus|spirit shard)\b",
     "Skilling Supplies", "Production inputs", 0.85),
    (r"\b(soft clay|clay)$", "Skilling Supplies", "Production inputs", 0.80),
    (r"\b(ensouled .* head|ancient essence|blood essence|dynamite|"
     r"crushed infernal shale|marlin scales)\b|"
     r"\bshale$|\bscales$", "Skilling Supplies", "Production inputs", 0.75),

    # ================= farming (before herbs: "Ranarr seed" is a seed) =========
    (r"\b(seeds?|sapling|seedling)$", "Farming Supplies", "Seeds & saplings", 0.90),
    (r"compost\b|\b(saltpetre|plant cure)\b",
     "Farming Supplies", "Growing consumables", 0.85),

    # ================= herblore ================================================
    (r"^Grimy ", "Herblore Supplies", "Herbs", 0.95),
    (rf"^(Clean )?({_HERBS})\b", "Herblore Supplies", "Herbs", 0.90),
    (r"\b(unf|\(unf\))$|unfinished potion", "Herblore Supplies", "Unfinished potions", 0.90),
    (r"\b(eye of newt|unicorn horn|snape grass|limpwurt root|red spiders' eggs|"
     r"white berries|wine of zamorak|potato cactus|mort myre fungus|"
     r"dragon scale dust|blue dragon scale|zulrah's scales|aldarium|"
     r"araxyte venom sac|vial of blood|vial of water|amylase|"
     r"crushed superior dragon bones|goat horn dust|cactus spine|"
     r"nihil dust|chinchompa \(caught\)|volcanic ash|ashes of|"
     r"lava scale|crystal dust|silver dust)\b",
     "Herblore Supplies", "Secondaries", 0.85),

    # ================= food & potions ==========================================
    # charged jewellery carries its charges the way a potion carries its doses
    (r"\b(amulet|necklace|ring|bracelet|pendant)\b.*\(\d\)$",
     "Equipment Accessories", "Jewellery", 0.90),
    (r"\(\d\)$|\(m\d\)$", "Food & Potions", "Potions", 0.90),   # e.g. "Prayer potion(4)"
    (r"\b(potion|brew|mix|antidote|antifire|antipoison|restore|serum|"
     r"elixir|tonic|dose)\b", "Food & Potions", "Potions", 0.85),
    (r"^Raw ", "Raw Materials", "Raw fish & meat", 0.90),
    (r"\b(shark|anglerfish|monkfish|karambwan|lobster|tuna|swordfish|"
     r"manta ray|sea turtle|dark crab|bass|salmon|trout|pike|herring|"
     r"sardine|anchovies|cod|mackerel|shrimps|cooked)\b",
     "Food & Potions", "Food", 0.85),
    (r"\b(pie|cake|bread|stew|curry|pizza|kebab|wine|beer|gnomebowl|"
     r"baguette|chocolate|potato with|jug of wine|purple sweets|"
     r"summer sq'irkjuice)\b", "Food & Potions", "Food", 0.80),

    # ================= farming =================================================
    (r"\b(seeds?|sapling|seedling)$", "Farming Supplies", "Seeds & saplings", 0.90),
    (r"compost\b|\b(saltpetre|plant cure)\b",
     "Farming Supplies", "Growing consumables", 0.85),

    # ================= construction ============================================
    (r"\bplanks?$", "Construction Materials", "Planks", 0.95),
    (r"\b(keel|hull|bow section|stern|rigging|figurehead) parts?\b|"
     r"\bblueprints?$", "Construction Materials", "Shipbuilding & house plans", 0.85),
    (r"\b(limestone brick|marble block|magic stone|gold leaf|bolt of cloth|"
     r"steel nails|nails|torn page|clockwork|house teleport|"
     r"repair kit|dragon hook|salvaging hook)\b",
     "Construction Materials", "House materials", 0.85),

    # ================= raw materials ===========================================
    (rf"\b({_LOG_TYPES})$", "Raw Materials", "Woodcutting", 0.95),
    (r"\bores?$|^Coal$|\bcoal$", "Raw Materials", "Mining", 0.95),
    (r"\bbars?$", "Raw Materials", "Smithing metal", 0.95),
    (rf"\b(uncut ({_GEMS}))\b", "Raw Materials", "Gems", 0.95),
    (rf"^({_GEMS})$", "Raw Materials", "Gems", 0.85),
    (r"\b(dragonhide|dragon leather|d'?hide)\b(?!.*\b(body|chaps|vamb|vambraces|coif|"
     r"shield|top|bottom)\b)", "Raw Materials", "Hides & leather", 0.85),
    (r"\b(leather|hide)$", "Raw Materials", "Hides & leather", 0.80),

    # ================= treasure trail, cosmetics, discontinued =================
    (r"^3rd Age ", "Treasure Trail & Cosmetics", "Clue rewards", 0.95),
    (r"\bornament kit\b|\bkit \(", "Treasure Trail & Cosmetics", "Cosmetic kits", 0.95),
    (r"\b(party hat|partyhat|santa hat|half wine|disk of returning|"
     r"hween mask|h'ween mask|bunny ears|scythe$|yo-yo)\b",
     "Treasure Trail & Cosmetics", "Discontinued rares", 0.90),
    (r"\((t|g|or|lt|dark|light|deadman)\)$",
     "Treasure Trail & Cosmetics", "Trimmed & cosmetic variants", 0.85),
    (r"\b(god page|page \d|holy elixir|robin hood hat|ranger boots|"
     r"boater|headband|bandana|cavalier|pantaloons|flared trousers|"
     r"sleeping cap|beret|blue wizard|frog|briefcase|blessing)\b",
     "Treasure Trail & Cosmetics", "Clue rewards", 0.80),

    # ================= accessories & style-neutral defensive ===================
    # NOTE: no leading \b on shield/buckler — "kiteshield" must match.
    (r"shield\b|buckler\b|\b(ward|defender|book|tome|sigil)\b",
     "Equipment Accessories", "Shields & offhands", 0.85),
    (r"\b(amulet|necklace|ring|bracelet|pendant|ammulet)\b",
     "Equipment Accessories", "Jewellery", 0.90),
    (r"\b(cape|cloak|quiver)\b", "Equipment Accessories", "Capes", 0.85),
    (r"\b(boots|gloves|gauntlets|vambraces|bracers|treads)\b",
     "Equipment Accessories", "Hands & feet", 0.85),

    # ================= magic equipment =========================================
    (r"\b(staff|stave|battlestaff|wand|orb|sceptre|trident|"
     r"kodai|nightmare staff|harmonised|eldritch|volatile|"
     r"tumeken's shadow|eye of ayak|saturated heart|imbued heart|"
     r"soulflame horn|nihil horn|searing page|burnt page|"
     r"accursed sceptre|warped sceptre)\b",
     "Magic Equipment", "Magic weapons", 0.90),
    (r"\b(mystic|ancestral|virtus|ahrim's|infinity|splitbark|bloodbark|"
     r"skeletal|dagon'hai|enchanted|wizard|zuriel's|"
     r"blue moon|elder chaos|vestment)\b",
     "Magic Equipment", "Magic armour", 0.85),
    (r"\brobe (top|bottom|skirt)\b|\brobetop\b|\brobeskirt\b|\bhood$",
     "Magic Equipment", "Magic armour", 0.75),

    # ================= ranged equipment ========================================
    # NOTE: no leading \b on bow — "longbow"/"shortbow" must match.
    (r"bow\b|\b(blowpipe|ballista|atlatl|tonalztics)\b",
     "Ranged Equipment", "Ranged weapons", 0.90),
    # The Armadyl godsword is a melee weapon in a ranged god's name.
    (r"\b(godsword|armadyl hilt)\b", "Melee Equipment", "Melee weapons", 0.95),
    # The three "Moons of Peril" sets split by style: Blood=melee (melee rule),
    # Blue=magic (magic rule), Eclipse=ranged.
    (r"\b(masori|armadyl|karil's|d'?hide (body|chaps|vamb)|coif|"
     r"black d'?hide|eclipse moon|crystal (body|helm|legs)|"
     r"pegasian|ava's|hueycoatl hide|toktz-xil|spiked manacles)\b",
     "Ranged Equipment", "Ranged armour", 0.85),

    # ================= melee equipment =========================================
    (r"\b(scimitar|longsword|shortsword|dagger|mace|chainmace|warhammer|maul|"
     r"battleaxe|halberd|spear|hasta|claws?|whip|rapier|godsword|sword|"
     r"sabre|anchor|bludgeon|tentacle|sickle|katana|cutlass|axe|"
     r"blade|lance|flail|scythe of|voidwaker|kisten|synapse|fang|"
     r"bulwark|hammer|macuahuitl|hallowfell|jaw|club|hilt)\b",
     "Melee Equipment", "Melee weapons", 0.90),
    (r"\b(platebody|chestplate|cuirass|chausses|platelegs|plateskirt|"
     r"chainbody|full helm|med helm|toktz-ket|"
     r"tassets|torva|bandos|inquisitor's|justiciar|obsidian|dharok's|"
     r"guthan's|torag's|verac's|bloodmoon|blood moon|oathplate|"
     r"proselyte|initiate|fighter torso|neitiznot|serpentine|"
     r"black mask|sunfire fanatic|blood moon|"
     r"faceguard|hauberk|helm)\b",
     "Melee Equipment", "Melee armour", 0.80),

    # ================= miscellaneous (explicit, before fallback) ===============
    (r"\bimpling jar$|\bjar$", "Miscellaneous", "Hunter loot containers", 0.85),
    (r"\b(teleport|scroll|tablet|tab$|waystone|contract|key|casket|"
     r"pouch|barrel|crystal|shard|clue|charter|deed|voucher|"
     r"mysterious emblem|ancient emblem|totem|bowl|imbue)\b",
     "Miscellaneous", "Consumable unlocks & teleports", 0.70),
]

COMPILED: list[tuple[re.Pattern, str, str, float]] = [
    (re.compile(p, re.IGNORECASE), sector, sub, conf) for p, sector, sub, conf in RULES
]


def classify_name(name: str) -> tuple[str, str | None, str, float]:
    """Return (sector, subindustry, method, confidence) for an item name."""
    from ge500.sectors.taxonomy import RESIDUAL_SECTOR

    for pattern, sector, sub, conf in COMPILED:
        if pattern.search(name):
            return sector, sub, "rule", conf
    return RESIDUAL_SECTOR, None, "fallback", 0.20
