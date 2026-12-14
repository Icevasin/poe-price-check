"""เทสต์ประวัติราคาในเครื่อง / สรุปตลาด / เทรดสมมติ (offline: ไฟล์ชั่วคราว + นาฬิกาปลอม)."""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from poe_price.history import HistoryPoint, PriceHistory
from poe_price.market import local_change, market_rows, pct_text, rank, to_unit, vs_average
from poe_price.models import ItemPrice, PriceEntry, PriceSnapshot
from poe_price.paper import PaperBook, evaluate
from poe_price.repository import build_item_index, keys_by_len

HOUR = 3600.0
DAY = 86400.0


class Clock:
    def __init__(self, now=1_800_000_000.0):
        self.now = now

    def __call__(self):
        return self.now


def snap(divine_ex=100.0, **prices) -> PriceSnapshot:
    """snap(chance=(0.12, 50.0, 700.0)) -> currency ราคา 0.12 div, ▲50%, วอลุ่ม 700 div."""
    entries = {"divine orb": PriceEntry(1.0, divine_ex, divine_ex / 5, name="Divine Orb")}
    for key, (value, change, volume) in prices.items():
        name = key.replace("_", " ").title()
        entries[name.lower()] = PriceEntry(value, value * divine_ex, change_pct=change,
                                           change_days=3 if change is not None else 0,
                                           volume_divine=volume, name=name)
    return PriceSnapshot(prices=entries, keys_by_length=keys_by_len(entries), fetched_at=0.0)


class TestHistory(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.clock = Clock()
        self.history = PriceHistory(self.dir, clock=self.clock)

    def test_record_and_reload(self):
        self.assertTrue(self.history.record("My League", snap(chance=(0.12, None, 10.0))))
        again = PriceHistory(self.dir, clock=self.clock).points("My League")
        self.assertEqual(len(again), 1)
        self.assertEqual(again[0].prices["chance"], 0.12)
        self.assertEqual(again[0].ex_per_divine, 100.0)

    def test_same_prices_not_written_twice(self):
        self.history.record("L", snap(chance=(0.12, None, 10.0)))
        self.clock.now += HOUR
        self.assertFalse(self.history.record("L", snap(chance=(0.12, None, 10.0))))
        self.assertTrue(self.history.record("L", snap(chance=(0.13, None, 10.0))))
        self.assertEqual(len(self.history.points("L")), 2)

    def test_leagues_are_separate_files(self):
        self.history.record("A", snap(chance=(0.1, None, 1.0)))
        self.assertEqual(self.history.points("B"), [])
        self.assertNotEqual(self.history.path("A"), self.history.path("HC A"))

    def test_old_points_pruned_and_bad_lines_skipped(self):
        path = self.history.path("L")
        old = {"t": self.clock.now - 40 * DAY, "ex": 100, "c": 20, "p": {"chance": 0.1}}
        new = {"t": self.clock.now - DAY, "ex": 100, "c": 20, "p": {"chance": 0.2}}
        with open(path, "w", encoding="utf-8") as f:
            f.write(json.dumps(old) + "\n" + json.dumps(new) + "\n{broken\n")
        points = self.history.points("L")
        self.assertEqual([p.prices["chance"] for p in points], [0.2])
        with open(path, encoding="utf-8") as f:
            self.assertEqual(len(f.read().splitlines()), 1)  # เขียนไฟล์ใหม่ ตัดของเก่า/เสียทิ้ง

    def test_no_divine_price_records_nothing(self):
        empty = PriceSnapshot(prices={}, keys_by_length={}, fetched_at=0.0)
        self.assertFalse(self.history.record("L", empty))


def _points(now, key, series):
    """series = [(ชั่วโมงที่แล้ว, ราคา)]"""
    return [HistoryPoint(now - h * HOUR, 100.0, 20.0, {key: v}) for h, v in series]


class TestMarket(unittest.TestCase):
    NOW = 1_800_000_000.0

    def test_local_change_24h(self):
        pts = _points(self.NOW, "chance", [(30, 0.08), (24, 0.10), (2, 0.11)])
        self.assertAlmostEqual(local_change(pts, "chance", 0.12, self.NOW), 20.0)

    def test_local_change_needs_old_enough_data(self):
        pts = _points(self.NOW, "chance", [(10, 0.10)])
        self.assertIsNone(local_change(pts, "chance", 0.12, self.NOW))

    def test_vs_average(self):
        pts = _points(self.NOW, "chance", [(48, 0.2), (36, 0.2), (24, 0.2), (12, 0.2)])
        self.assertAlmostEqual(vs_average(pts, "chance", 0.15, self.NOW), -25.0)

    def test_vs_average_needs_enough_points_and_span(self):
        few = _points(self.NOW, "chance", [(48, 0.2), (24, 0.2)])
        self.assertIsNone(vs_average(few, "chance", 0.15, self.NOW))
        short = _points(self.NOW, "chance", [(4, 0.2), (3, 0.2), (2, 0.2), (1, 0.2)])
        self.assertIsNone(vs_average(short, "chance", 0.15, self.NOW))

    def test_rows_skip_divine_and_unpriced(self):
        s = snap(chance=(0.12, 50.0, 700.0))
        entries = dict(s.prices)
        entries["new thing"] = PriceEntry(0.0, 0.0, has_market_data=False, name="New Thing")
        s = PriceSnapshot(prices=entries, keys_by_length=keys_by_len(entries), fetched_at=0.0)
        rows = market_rows(s, [], self.NOW)
        self.assertEqual([r.name for r in rows], ["Chance"])

    def test_rank_modes_and_volume_filter(self):
        s = snap(up=(1.0, 80.0, 500.0), down=(1.0, -40.0, 900.0), flat=(1.0, 1.0, 50.0),
                 thin=(1.0, 900.0, 3.0))
        rows = market_rows(s, [], self.NOW)
        self.assertEqual([r.name for r in rank(rows, "up", 20)], ["Up", "Flat", "Down"])
        self.assertEqual([r.name for r in rank(rows, "down", 20)], ["Down", "Flat", "Up"])
        self.assertEqual([r.name for r in rank(rows, "volume", 20)], ["Down", "Up", "Flat"])
        self.assertIn("Thin", [r.name for r in rank(rows, "up", 0)])  # วอลุ่มต่ำโผล่เมื่อไม่กรอง
        self.assertEqual(rank(rows, "below_avg", 0), [])  # ไม่มีประวัติในเครื่อง
        with self.assertRaises(ValueError):
            rank(rows, "nope")

    def test_below_average_mode(self):
        s = snap(cheap=(0.15, None, 100.0), pricey=(0.30, None, 100.0))
        pts = [HistoryPoint(self.NOW - h * HOUR, 100.0, 20.0, {"cheap": 0.2, "pricey": 0.2})
               for h in (48, 36, 24, 12)]
        ranked = rank(market_rows(s, pts, self.NOW), "below_avg", 0)
        self.assertEqual([r.name for r in ranked], ["Cheap"])  # เฉพาะที่ต่ำกว่าเฉลี่ย

    def test_units_and_text(self):
        s = snap(divine_ex=120.0)
        self.assertEqual(to_unit(0.5, s, "exalted"), 60.0)
        self.assertEqual(to_unit(0.5, s, "divine"), 0.5)
        self.assertEqual(pct_text(52.4), "▲52%")
        self.assertEqual(pct_text(-3.0), "▼3%")
        self.assertEqual(pct_text(None), "—")


class TestPaperBook(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "paper.json")
        self.clock = Clock()
        self.book = PaperBook(self.path, clock=self.clock)

    def test_open_and_evaluate(self):
        t = self.book.open(snap(chance=(0.10, None, 700.0)), "L", "chance", 50)
        self.assertEqual((t.id, t.name, t.qty, t.entry_divine), (1, "Chance", 50.0, 0.10))
        self.clock.now += 2 * DAY
        # chance ขึ้น 20% เป็น divine; divine แข็งค่าจาก 100 -> 125 ex
        r = evaluate(t, snap(divine_ex=125.0, chance=(0.12, None, 700.0)), self.clock.now)
        self.assertAlmostEqual(r.cost_divine, 5.0)
        self.assertAlmostEqual(r.value_divine, 6.0)
        self.assertAlmostEqual(r.pct_vs_divine, 20.0)
        self.assertAlmostEqual(r.pct_vs_exalted, 50.0)  # 6*125 / (5*100) - 1
        self.assertAlmostEqual(r.days, 2.0)

    def test_fuzzy_name_and_rejects(self):
        s = snap(orb_of_chance=(0.10, None, 700.0))
        self.assertEqual(self.book.open(s, "L", "orb of chanse", 1).name, "Orb Of Chance")
        with self.assertRaises(ValueError):
            self.book.open(s, "L", "Nothing Like This At All", 1)
        with self.assertRaises(ValueError):
            self.book.open(s, "L", "orb of chance", 0)

    def test_unique_not_allowed(self):
        uniques, tablets = build_item_index([("UniqueArmours", [
            ItemPrice("Temporalis", "Silk Robe", PriceEntry(5.0, 500.0), listings=8)])])
        base = snap(chance=(0.1, None, 1.0))
        s = PriceSnapshot(prices=base.prices, keys_by_length=base.keys_by_length, fetched_at=0.0,
                          uniques=uniques, tablets=tablets,
                          unique_keys_by_length=keys_by_len(uniques))
        with self.assertRaises(ValueError):
            self.book.open(s, "L", "Temporalis", 1)

    def test_close_locks_result(self):
        t = self.book.open(snap(chance=(0.10, None, 1.0)), "L", "chance", 10)
        self.clock.now += DAY
        closed = self.book.close(t.id, snap(chance=(0.08, None, 1.0)))
        self.assertFalse(closed.is_open)
        later = evaluate(closed, snap(chance=(0.50, None, 1.0)), self.clock.now + 5 * DAY)
        self.assertAlmostEqual(later.pct_vs_divine, -20.0)  # ราคาหลังขายไม่กระทบ
        self.assertAlmostEqual(later.days, 1.0)
        with self.assertRaises(ValueError):
            self.book.close(t.id, snap(chance=(0.1, None, 1.0)))

    def test_persist_remove_and_league_filter(self):
        self.book.open(snap(chance=(0.1, None, 1.0)), "A", "chance", 1)
        self.book.open(snap(chance=(0.1, None, 1.0)), "B", "chance", 2)
        again = PaperBook(self.path, clock=self.clock)
        self.assertEqual([t.qty for t in again.trades("B")], [2.0])
        again.remove(1)
        self.assertEqual([t.id for t in PaperBook(self.path).trades()], [2])
        third = again.open(snap(chance=(0.1, None, 1.0)), "A", "chance", 3)
        self.assertEqual(third.id, 3)  # เลขรายการไม่ซ้ำของที่ลบไปแล้ว

    def test_missing_price_now(self):
        t = self.book.open(snap(chance=(0.1, None, 1.0)), "L", "chance", 1)
        self.assertIsNone(evaluate(t, snap(), self.clock.now))

    def test_corrupt_file_starts_empty(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{not json")
        self.assertEqual(PaperBook(self.path).trades(), [])


if __name__ == "__main__":
    unittest.main()
