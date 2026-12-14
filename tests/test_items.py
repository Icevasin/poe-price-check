"""เทสต์ราคาของแบบชิ้น (unique / precursor tablet) — parse, index, matcher, scan.
offline ล้วน: ใช้ JSON จำลองรูปร่างเดียวกับ poe.ninja stash item overview."""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from poe_price.client import parse_item_response
from poe_price.matcher import pick_unique_variant, resolve
from poe_price.models import PriceEntry, PriceSnapshot
from poe_price.ocr.base import OcrLine, OcrResult, OcrWord
from poe_price.repository import PriceRepository, build_item_index, keys_by_len
from poe_price.quote import market_line
from poe_price.scan import format_price, scan_lines

_CORE = {"primary": "divine", "rates": {"exalted": 100.0, "chaos": 20.0}}


def _line(name, base, value, listings, variant=None, corrupted=False):
    d = {"name": name, "baseType": base, "primaryValue": value,
         "listingCount": listings, "corrupted": corrupted}
    if variant:
        d["variant"] = variant
    return d


_ARMOURS = json.dumps({"core": _CORE, "lines": [
    _line("Treefingers", "Riveted Mitts", 0.3, 473),
    _line("Treefingers", "Runemastered Riveted Mitts", 60.0, 1),
    _line("Temporalis", "Silk Robe", 450.0, 8),
    _line("Bones of Ullr", "Silk Slippers", 2.0, 40),
    _line("Bones of Ullr", "Silk Slippers", 9.0, 3, corrupted=True),   # corrupted -> ข้าม
    _line("", "Nameless", 1.0, 5),                                       # ไม่มีชื่อ -> ข้าม
    {"name": "No Price", "baseType": "Hood"},                            # ไม่มีราคา -> ข้าม
]})

_UNIQUE_TABLETS = json.dumps({"core": _CORE, "lines": [
    _line("The Grand Project", "Irradiated Tablet", 1.5, 74),
]})

_PRECURSOR = json.dumps({"core": _CORE, "lines": [
    _line("Delirium Tablet", "Delirium Tablet", 0.17, 31, variant="Normal"),
    _line("Delirium Tablet", "Delirium Tablet", 0.28, 194, variant="Magic"),
    _line("Delirium Tablet", "Delirium Tablet", 0.46, 172, variant="Rare"),
    _line("Irradiated Tablet", "Irradiated Tablet", 0.1, 50, variant="Normal"),
    _line("Irradiated Tablet", "Irradiated Tablet", 0.14, 2, variant="Magic"),
]})


def _snapshot() -> PriceSnapshot:
    uniques, tablets = build_item_index([
        ("UniqueArmours", parse_item_response(_ARMOURS, "UniqueArmours")),
        ("UniqueTablets", parse_item_response(_UNIQUE_TABLETS, "UniqueTablets")),
        ("PrecursorTablets", parse_item_response(_PRECURSOR, "PrecursorTablets")),
    ])
    prices = {"divine orb": PriceEntry(1.0, 100.0, 20.0)}
    return PriceSnapshot(prices=prices, keys_by_length=keys_by_len(prices), fetched_at=0.0,
                         uniques=uniques, tablets=tablets,
                         unique_keys_by_length=keys_by_len(uniques))


def _repo() -> PriceRepository:
    repo = PriceRepository(league="Test")
    repo._snapshot = _snapshot()
    return repo


class TestParseItemResponse(unittest.TestCase):
    def test_fields_and_rates(self):
        items = parse_item_response(_ARMOURS, "UniqueArmours")
        temporalis = next(i for i in items if i.name == "Temporalis")
        self.assertEqual(temporalis.base_type, "Silk Robe")
        self.assertEqual(temporalis.listings, 8)
        self.assertEqual(temporalis.category, "UniqueArmours")
        self.assertAlmostEqual(temporalis.entry.divine_value, 450.0)
        self.assertEqual(temporalis.entry.exalted_value, 45000.0)
        self.assertEqual(temporalis.entry.chaos_value, 9000.0)

    def test_skips_corrupted_nameless_unpriced(self):
        names = [(i.name, i.base_type) for i in parse_item_response(_ARMOURS)]
        self.assertEqual(names.count(("Bones of Ullr", "Silk Slippers")), 1)
        self.assertNotIn("No Price", [n for n, _ in names])
        self.assertNotIn("", [n for n, _ in names])

    def test_variant(self):
        items = parse_item_response(_PRECURSOR)
        self.assertEqual({i.variant for i in items}, {"Normal", "Magic", "Rare"})


class TestBuildItemIndex(unittest.TestCase):
    def test_uniques_grouped_most_listed_first(self):
        snap = _snapshot()
        variants = snap.uniques["treefingers"]
        self.assertEqual([v.base_type for v in variants],
                         ["Riveted Mitts", "Runemastered Riveted Mitts"])
        self.assertIn("the grand project", snap.uniques)

    def test_tablets_keyed_by_base_and_rarity(self):
        snap = _snapshot()
        self.assertEqual(set(snap.tablets["delirium tablet"]), {"Normal", "Magic", "Rare"})
        self.assertNotIn("delirium tablet", snap.uniques)

    def test_item_count_includes_items(self):
        # 1 currency + 4 unique variants + 1 unique tablet + 5 precursor
        self.assertEqual(_snapshot().item_count, 11)


class TestPickUniqueVariant(unittest.TestCase):
    def setUp(self):
        self.variants = _snapshot().uniques["treefingers"]

    def test_base_pins_variant(self):
        item, approx = pick_unique_variant(self.variants, "Runemastered Riveted Mitts")
        self.assertEqual(item.entry.divine_value, 60.0)
        self.assertTrue(approx)  # ลงขายแค่ 1 ชิ้น

    def test_wrong_base_is_none(self):
        self.assertIsNone(pick_unique_variant(self.variants, "Silk Robe"))

    def test_no_base_most_listed_but_approx_when_prices_spread(self):
        item, approx = pick_unique_variant(self.variants)
        self.assertEqual(item.base_type, "Riveted Mitts")
        self.assertTrue(approx)

    def test_single_well_listed_variant_not_approx(self):
        item, approx = pick_unique_variant(_snapshot().uniques["temporalis"])
        self.assertFalse(approx)


class TestResolveItems(unittest.TestCase):
    def setUp(self):
        self.snap = _snapshot()

    def test_unique_exact(self):
        r = resolve(self.snap, "Temporalis")
        self.assertEqual(r.method, "unique")
        self.assertEqual(r.entry.divine_value, 450.0)
        self.assertFalse(r.approx)

    def test_unique_name_and_base_on_one_line(self):
        r = resolve(self.snap, "Treefingers Runemastered Riveted Mitts")
        self.assertEqual(r.method, "unique")
        self.assertEqual(r.entry.divine_value, 60.0)

    def test_unique_with_base_argument(self):
        r = resolve(self.snap, "Treefingers", base="Riveted Mitts")
        self.assertEqual(r.entry.divine_value, 0.3)

    def test_unique_fuzzy_one_typo(self):
        r = resolve(self.snap, "Temporalls")
        self.assertEqual(r.method, "fuzzy")
        self.assertEqual(r.item.name, "Temporalis")

    def test_unique_fuzzy_is_strict(self):
        # ผิด 2 ตัวในชื่อสั้น ๆ ต้องไม่เดาเป็น unique
        self.assertFalse(resolve(self.snap, "Tempoxalls").matched())

    def test_currency_wins_over_items(self):
        self.assertEqual(resolve(self.snap, "Divine Orb").method, "exact")

    def test_tablet_base_only_gives_range(self):
        r = resolve(self.snap, "Delirium Tablet")
        self.assertEqual(r.method, "tablet")
        self.assertAlmostEqual(r.entry.divine_value, 0.17)
        self.assertAlmostEqual(r.high.divine_value, 0.46)
        self.assertTrue(r.approx)

    def test_magic_tablet_name(self):
        r = resolve(self.snap, "Abundant Delirium Tablet of the Hunt")
        self.assertEqual(r.item.variant, "Magic")
        self.assertIsNone(r.high)
        self.assertFalse(r.approx)

    def test_magic_tablet_low_listings_is_approx(self):
        self.assertTrue(resolve(self.snap, "Glowing Irradiated Tablet").approx)

    def test_tablet_fuzzy(self):
        r = resolve(self.snap, "Deliriurn Tablet")
        self.assertIsNotNone(r.high)
        self.assertEqual(r.key, "delirium tablet")

    def test_unique_tablet_by_name(self):
        r = resolve(self.snap, "The Grand Project")
        self.assertEqual(r.method, "unique")
        self.assertEqual(r.entry.divine_value, 1.5)


def _ocr_line(text, x, y, w=160.0, h=20.0):
    return OcrLine(text=text, words=(OcrWord(text, x, y, w, h),))


class TestScanPinsBase(unittest.TestCase):
    def test_name_then_base_line(self):
        ocr = OcrResult(lines=(
            _ocr_line("Treefingers", 100, 100),
            _ocr_line("Runemastered Riveted Mitts", 80, 122, w=200),
        ))
        rows = scan_lines(_repo(), ocr)
        self.assertEqual(rows[0].result.entry.divine_value, 60.0)
        self.assertFalse(rows[1].matched)  # บรรทัด base ไม่โชว์ราคาซ้ำ

    def test_unique_tablet_base_line_not_double_priced(self):
        ocr = OcrResult(lines=(
            _ocr_line("The Grand Project", 100, 100),
            _ocr_line("Irradiated Tablet", 100, 122),
        ))
        rows = scan_lines(_repo(), ocr)
        self.assertEqual(rows[0].result.entry.divine_value, 1.5)
        self.assertFalse(rows[1].matched)

    def test_far_away_line_not_used_as_base(self):
        ocr = OcrResult(lines=(
            _ocr_line("Treefingers", 100, 100),
            _ocr_line("Runemastered Riveted Mitts", 900, 600, w=200),
        ))
        rows = scan_lines(_repo(), ocr)
        self.assertEqual(rows[0].result.item.base_type, "Riveted Mitts")
        self.assertTrue(rows[0].result.approx)


class TestFormatPrice(unittest.TestCase):
    def setUp(self):
        self.snap = _snapshot()

    def test_range(self):
        self.assertEqual(format_price(resolve(self.snap, "Delirium Tablet"), "divine"), "0.17–0.46")

    def test_approx_mark(self):
        self.assertEqual(format_price(resolve(self.snap, "Treefingers"), "divine"), "~0.3")

    def test_large_values_not_scientific(self):
        self.assertEqual(format_price(resolve(self.snap, "Temporalis"), "exalted"), "45000")

    def test_quantity(self):
        self.assertEqual(format_price(resolve(self.snap, "Divine Orb"), "divine", 3), "3x 3")

    def test_miss(self):
        self.assertEqual(format_price(resolve(self.snap, "zzzz"), "divine"), "?")


if __name__ == "__main__":
    unittest.main()


class TestMarketLine(unittest.TestCase):
    """บรรทัดแนวโน้ม/จำนวนลงขายใต้ราคาใน popup."""

    def test_item_sparkline_and_listings(self):
        raw = json.dumps({"core": _CORE, "lines": [
            {**_line("Temporalis", "Silk Robe", 450.0, 8),
             "sparkLine": {"totalChange": 52.4, "data": [0, 20, 52.4]}},
        ]})
        item = parse_item_response(raw, "UniqueArmours")[0]
        self.assertAlmostEqual(item.entry.change_pct, 52.4)
        uniques, _ = build_item_index([("UniqueArmours", [item])])
        snap = PriceSnapshot(prices={}, keys_by_length={}, fetched_at=0.0, uniques=uniques,
                             unique_keys_by_length=keys_by_len(uniques))
        self.assertEqual(market_line(resolve(snap, "Temporalis")), "▲52% ใน 2 วัน · ลงขาย 8")

    def test_currency_volume_and_drop(self):
        entry = PriceEntry(1.0, 100.0, change_pct=-12.6, change_days=7, volume_divine=27349.2)
        snap = PriceSnapshot(prices={"divine orb": entry},
                             keys_by_length=keys_by_len({"divine orb": entry}), fetched_at=0.0)
        self.assertEqual(market_line(resolve(snap, "Divine Orb")), "▼13% ใน 7 วัน · วอลุ่ม 27,349 div")

    def test_flat_change(self):
        entry = PriceEntry(1.0, 100.0, change_pct=0.2, change_days=3)
        snap = PriceSnapshot(prices={"divine orb": entry},
                             keys_by_length=keys_by_len({"divine orb": entry}), fetched_at=0.0)
        self.assertEqual(market_line(resolve(snap, "Divine Orb")), "■0% ใน 3 วัน")

    def test_no_data_and_ranges(self):
        snap = _snapshot()
        self.assertIsNone(market_line(resolve(snap, "Delirium Tablet")))  # ช่วงราคา -> ไม่โชว์
        self.assertEqual(market_line(resolve(snap, "Temporalis")), "ลงขาย 8")
        self.assertIsNone(market_line(resolve(snap, "Divine Orb")))  # ไม่มีข้อมูลตลาด
