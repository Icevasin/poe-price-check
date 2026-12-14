"""เทสต์แยกข้อความ Ctrl+C (item_text) + ตีราคา (quote) — offline ล้วน."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from poe_price.item_text import clean_mod, looks_like_item, parse_item_text
from poe_price.models import PriceEntry
from poe_price.quote import quote_item
from tests.test_items import _snapshot

CURRENCY = """Item Class: Stackable Currency
Rarity: Currency
Divine Orb
--------
Stack Size: 3/20
--------
Randomises the numeric values of the random modifiers on an item
--------
Right click this item then left click on another item to apply it."""

UNIQUE = """Item Class: Gloves
Rarity: Unique
Treefingers
Runemastered Riveted Mitts
--------
Armour: 120
--------
Requirements:
Level: 45
Str: 30
--------
Item Level: 80
--------
+20 to Strength (rune)
--------
Adds 3 to 7 Physical Damage to Attacks
+40 to maximum Life
--------
"The forest remembers."
--------
Corrupted"""

UNIDENTIFIED_UNIQUE = """Item Class: Gloves
Rarity: Unique
Riveted Mitts
--------
Item Level: 80
--------
Unidentified"""

MAGIC_TABLET = """Item Class: Tablet
Rarity: Magic
Abundant Delirium Tablet of the Hunt
--------
Uses Remaining: 10
--------
Item Level: 79
--------
12% increased Quantity of Items found in this Area
Map has 20% increased chance to contain Delirium Mirrors
--------
Can be used in a Map Device to influence nearby Maps."""

RARE_TABLET_ADVANCED = """Item Class: Tablet
Rarity: Rare
Doom Glyph
Delirium Tablet
--------
Item Level: 81
--------
{ Prefix Modifier "Abundant" (Tier: 1) }
14(10-15)% increased Quantity of Items found in this Area
{ Suffix Modifier "of Fog" (Tier: 2) }
Delirium Fog in Map lasts 8(5-10) additional seconds"""

UNCUT_GEM = """Item Class: Uncut Skill Gems
Rarity: Currency
Uncut Skill Gem
--------
Level: 19
--------
Right click to engrave a Skill Gem."""

RARE_GEAR = """Item Class: Body Armours
Rarity: Rare
Empyrean Shelter
Vaal Regalia
--------
Requirements:
Level: 68
--------
Item Level: 74
--------
+42 to maximum Life (implicit)
--------
+92 to maximum Energy Shield
+38% to Lightning Resistance"""


class TestParse(unittest.TestCase):
    def test_not_an_item(self):
        self.assertFalse(looks_like_item("hello"))
        self.assertIsNone(parse_item_text("hello"))
        self.assertIsNone(parse_item_text("Item Class: X\nnothing else"))

    def test_currency_stack(self):
        it = parse_item_text(CURRENCY)
        self.assertEqual((it.rarity, it.base_type, it.stack), ("Currency", "Divine Orb", 3))
        self.assertEqual(it.mods, ())  # ไม่มี Item Level -> ไม่ถือคำอธิบายเป็น mod

    def test_stack_with_thousands_separator(self):
        it = parse_item_text(CURRENCY.replace("3/20", "1,250/5,000"))
        self.assertEqual(it.stack, 1250)

    def test_unique(self):
        it = parse_item_text(UNIQUE)
        self.assertEqual((it.name, it.base_type), ("Treefingers", "Runemastered Riveted Mitts"))
        self.assertEqual(it.item_level, 80)
        self.assertTrue(it.corrupted)
        self.assertEqual(it.implicits, ("+20 to Strength",))
        self.assertEqual(it.mods, ("Adds 3 to 7 Physical Damage to Attacks", "+40 to maximum Life"))

    def test_requirements_level_is_not_gem_level(self):
        self.assertIsNone(parse_item_text(UNIQUE).gem_level)

    def test_unidentified(self):
        it = parse_item_text(UNIDENTIFIED_UNIQUE)
        self.assertTrue(it.unidentified)
        self.assertEqual(it.name, it.base_type)

    def test_magic_tablet(self):
        it = parse_item_text(MAGIC_TABLET)
        self.assertTrue(it.is_tablet)
        self.assertEqual(it.rarity, "Magic")
        self.assertEqual(len(it.mods), 2)  # property/คำอธิบายไม่นับ

    def test_advanced_copy(self):
        it = parse_item_text(RARE_TABLET_ADVANCED)
        self.assertEqual(it.mods, (
            "14% increased Quantity of Items found in this Area",
            "Delirium Fog in Map lasts 8 additional seconds",
        ))

    def test_uncut_gem_level(self):
        it = parse_item_text(UNCUT_GEM)
        self.assertEqual(it.gem_level, 19)

    def test_crlf(self):
        self.assertEqual(parse_item_text(CURRENCY.replace("\n", "\r\n")).stack, 3)

    def test_clean_mod(self):
        self.assertEqual(clean_mod("+42 to maximum Life (implicit)"), ("+42 to maximum Life", True))
        self.assertEqual(clean_mod("12(10-15)% increased Rarity"), ("12% increased Rarity", False))
        self.assertEqual(clean_mod("+5% to Fire Resistance (augmented)"),
                         ("+5% to Fire Resistance", False))


class TestQuote(unittest.TestCase):
    def setUp(self):
        self.snap = _snapshot()
        self.snap.prices["uncut skill gem level 19"] = PriceEntry(0.5, 50.0, 10.0)

    def quote(self, text):
        return quote_item(self.snap, parse_item_text(text))

    def test_currency_times_stack(self):
        q = self.quote(CURRENCY)
        self.assertEqual(q.quantity, 3)
        self.assertEqual(q.result.entry.divine_value, 1.0)

    def test_unique_pinned_by_base(self):
        q = self.quote(UNIQUE)
        self.assertEqual(q.result.entry.divine_value, 60.0)
        self.assertTrue(any("corrupted" in n for n in q.notes))
        self.assertTrue(any("ลงขายแค่" in n for n in q.notes))

    def test_unique_unknown_base_falls_back(self):
        q = self.quote(UNIQUE.replace("Runemastered Riveted Mitts", "Golden Mitts"))
        self.assertEqual(q.result.item.base_type, "Riveted Mitts")
        self.assertTrue(any("ไม่มีราคาบน base" in n for n in q.notes))

    def test_unidentified_unique_range(self):
        q = self.quote(UNIDENTIFIED_UNIQUE)
        self.assertEqual(q.result.entry.divine_value, 0.3)
        self.assertIsNone(q.result.high)  # unique บน Riveted Mitts มีแค่ตัวเดียว
        self.assertTrue(q.result.approx)

    def test_magic_tablet_exact_rarity(self):
        q = self.quote(MAGIC_TABLET)
        self.assertEqual(q.result.item.variant, "Magic")
        self.assertIsNone(q.result.high)

    def test_rare_tablet(self):
        q = self.quote(RARE_TABLET_ADVANCED)
        self.assertEqual(q.result.item.variant, "Rare")
        self.assertAlmostEqual(q.result.entry.divine_value, 0.46)

    def test_uncut_gem(self):
        self.assertEqual(self.quote(UNCUT_GEM).result.entry.divine_value, 0.5)

    def test_rare_gear_not_supported(self):
        q = self.quote(RARE_GEAR)
        self.assertFalse(q.priced)
        self.assertTrue(any("rare/magic" in n for n in q.notes))


if __name__ == "__main__":
    unittest.main()
