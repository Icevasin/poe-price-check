"""เทสต์ parse_response — ป้อน JSON ตัวอย่าง ไม่ยิงเน็ตจริง."""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from poe_price.client import (parse_league_index, parse_leagues, parse_response,
                              pick_migration, sparkline_change)

# จำลองรูปร่าง response ของ poe.ninja PoE2 exchange/current/overview
# ลีกนี้ primary = divine, มี rate exalted ต่อ 1 divine.
_SAMPLE_DIVINE = json.dumps(
    {
        "items": [
            {"id": "a1", "name": "Divine Orb"},
            {"id": "a2", "name": "Exalted Orb"},
            {"id": "a3", "name": "Mirror of Kalandra"},
            {"id": "a4", "name": "Brand New Item"},  # ยังไม่มีข้อมูลซื้อขาย
        ],
        "lines": [
            {"id": "a1", "primaryValue": 1.0},
            {"id": "a2", "primaryValue": 0.005},
            {"id": "a3", "primaryValue": 250.0},
            {"id": "a4", "primaryValue": None},
        ],
        "core": {"primary": "divine", "rates": {"exalted": 200.0, "chaos": 1.0}},
    }
)

# ลีก hardcore: primary = exalted, divine แพงเกินจึงคิดราคาเป็น exalted.
_SAMPLE_EXALTED = json.dumps(
    {
        "items": [{"id": "b1", "name": "Divine Orb"}],
        "lines": [{"id": "b1", "primaryValue": 200.0}],
        "core": {"primary": "exalted", "rates": {"divine": 0.005}},
    }
)


class TestParseResponse(unittest.TestCase):
    def test_divine_primary_prices(self):
        prices = parse_response(_SAMPLE_DIVINE)
        self.assertEqual(prices["divine orb"].divine_value, 1.0)
        self.assertEqual(prices["divine orb"].exalted_value, 200.0)

    def test_exalted_value_rounding(self):
        prices = parse_response(_SAMPLE_DIVINE)
        # 0.005 divine * 200 exalted/divine = 1.0 exalted
        self.assertEqual(prices["exalted orb"].exalted_value, 1.0)
        self.assertEqual(prices["exalted orb"].divine_value, 0.005)

    def test_high_value_item(self):
        prices = parse_response(_SAMPLE_DIVINE)
        self.assertEqual(prices["mirror of kalandra"].divine_value, 250.0)

    def test_chaos_value_from_rate(self):
        prices = parse_response(_SAMPLE_DIVINE)
        # divine orb: 1.0 divine * chaos_rate(1.0) = 1.0 chaos
        self.assertEqual(prices["divine orb"].chaos_value, 1.0)
        # mirror: 250 divine * 1.0 = 250 chaos
        self.assertEqual(prices["mirror of kalandra"].chaos_value, 250.0)

    def test_null_primary_value_marked_no_market_data(self):
        prices = parse_response(_SAMPLE_DIVINE)
        entry = prices["brand new item"]
        self.assertFalse(entry.has_market_data)
        self.assertEqual(entry.divine_value, 0.0)

    def test_exalted_primary_league(self):
        prices = parse_response(_SAMPLE_EXALTED)
        # primaryValue 200 exalted -> divine = 200 * 0.005 = 1.0
        self.assertEqual(prices["divine orb"].exalted_value, 200.0)
        self.assertEqual(prices["divine orb"].divine_value, 1.0)

    def test_keys_are_normalized(self):
        prices = parse_response(_SAMPLE_DIVINE)
        self.assertIn("mirror of kalandra", prices)
        self.assertNotIn("Mirror of Kalandra", prices)


# จำลองรูปร่าง response ของ poe.ninja poe2/api/data/index-state
_SAMPLE_LEAGUES = json.dumps(
    {
        "economyLeagues": [
            {"name": "Forbidden Rites", "url": "forbiddenrites", "hardcore": False, "indexed": False},
            {"name": "Runes of Aldur", "url": "runesofaldur", "hardcore": False, "indexed": True},
            {"name": "HC Forbidden Rites", "url": "forbiddenriteshc", "hardcore": True, "indexed": False},
            {"name": "Runes of Aldur", "url": "runesofaldur-dup"},  # ชื่อซ้ำ — ต้องไม่ซ้ำในผลลัพธ์
            {"url": "no-name"},                                     # ไม่มีชื่อ — ต้องข้าม
            {"name": "", "url": "empty-name"},                      # ชื่อว่าง — ต้องข้าม
            {"name": "Standard", "url": "standard", "indexed": True},
        ]
    }
)


class TestParseLeagues(unittest.TestCase):
    def test_names_in_api_order(self):
        self.assertEqual(
            parse_leagues(_SAMPLE_LEAGUES),
            ["Forbidden Rites", "Runes of Aldur", "HC Forbidden Rites", "Standard"],
        )

    def test_unindexed_league_still_listed(self):
        # ลีกเพิ่งเปิด (indexed=False) ต้องเลือกได้ — ราคาจะตามมาเมื่อ poe.ninja เริ่มเก็บ
        self.assertIn("Forbidden Rites", parse_leagues(_SAMPLE_LEAGUES))

    def test_empty_or_missing_payload(self):
        self.assertEqual(parse_leagues("{}"), [])
        self.assertEqual(parse_leagues('{"economyLeagues": null}'), [])



# จำลอง index-state ช่วงเปลี่ยนลีก: ลีกใหม่เปิด, Forbidden Rites ย้ายไป oldEconomyLeagues
_SAMPLE_INDEX_AFTER_LAUNCH = json.dumps(
    {
        "economyLeagues": [
            {"name": "Conquerors of Wraeclast", "hardcore": False},
            {"name": "HC Conquerors of Wraeclast", "hardcore": True},
            {"name": "Standard", "hardcore": False},
            {"name": "Hardcore", "hardcore": True},
            {"name": "Early Access", "hardcore": False},
            {"name": "HC Early Access", "hardcore": True},
        ],
        "oldEconomyLeagues": [
            {"name": "Forbidden Rites"},
            {"name": "Runes of Aldur"},
            {"name": "HC Forbidden Rites"},
            {"name": "HC Runes of Aldur"},
        ],
    }
)


class TestParseLeagueIndex(unittest.TestCase):
    def test_current_and_old(self):
        current, old = parse_league_index(_SAMPLE_INDEX_AFTER_LAUNCH)
        self.assertEqual(current[0], "Conquerors of Wraeclast")
        self.assertIn("Forbidden Rites", old)
        self.assertNotIn("Forbidden Rites", current)

    def test_missing_old_section(self):
        self.assertEqual(parse_league_index(_SAMPLE_LEAGUES)[1], [])


class TestPickMigration(unittest.TestCase):
    def setUp(self):
        self.current, self.old = parse_league_index(_SAMPLE_INDEX_AFTER_LAUNCH)

    def pick(self, league):
        return pick_migration(league, self.current, self.old)

    def test_ended_softcore_moves_to_new_league(self):
        self.assertEqual(self.pick("Forbidden Rites"), "Conquerors of Wraeclast")
        self.assertEqual(self.pick("Runes of Aldur"), "Conquerors of Wraeclast")

    def test_ended_hardcore_moves_to_new_hc_league(self):
        self.assertEqual(self.pick("HC Forbidden Rites"), "HC Conquerors of Wraeclast")

    def test_active_league_untouched(self):
        for league in self.current:  # รวม Standard/Hardcore/Early Access
            self.assertIsNone(self.pick(league), league)

    def test_unknown_league_untouched(self):
        # ชื่อที่พิมพ์เอง/สะกดผิด ไม่ได้อยู่ในลีกที่ปิดแล้ว -> ไม่แตะ
        self.assertIsNone(self.pick("My Private League"))
        self.assertIsNone(self.pick("forbidden rites"))

    def test_no_temporary_league_running(self):
        # ช่วงรอยต่อที่มีแต่ลีกถาวร -> ไม่ย้าย (ไม่โยนผู้ใช้ไป Standard)
        self.assertIsNone(pick_migration("Forbidden Rites", ["Standard", "Hardcore"], ["Forbidden Rites"]))

    def test_no_new_hc_league(self):
        self.assertIsNone(pick_migration("HC Forbidden Rites", ["Conquerors of Wraeclast", "Standard"],
                                         ["HC Forbidden Rites"]))

if __name__ == "__main__":
    unittest.main()


class TestMarketData(unittest.TestCase):
    """แนวโน้ม 7 วัน (sparkline) + วอลุ่ม จาก exchange overview."""

    def _parse(self, line_extra: dict):
        raw = json.dumps({
            "items": [{"id": "a1", "name": "Divine Orb"}],
            "lines": [{"id": "a1", "primaryValue": 1.0, **line_extra}],
            "core": {"primary": "divine", "rates": {"exalted": 200.0}},
        })
        return parse_response(raw)["divine orb"]

    def test_change_and_volume(self):
        entry = self._parse({"sparkline": {"totalChange": 52.3, "data": [0, 10, 30, 52.3]},
                             "volumePrimaryValue": 473.5})
        self.assertAlmostEqual(entry.change_pct, 52.3)
        self.assertEqual(entry.change_days, 3)
        self.assertAlmostEqual(entry.volume_divine, 473.5)

    def test_missing_market_data(self):
        entry = self._parse({})
        self.assertIsNone(entry.change_pct)
        self.assertIsNone(entry.volume_divine)

    def test_sparkline_needs_two_points(self):
        self.assertEqual(sparkline_change({"totalChange": 5, "data": [None, 0]}), (None, 0))
        self.assertEqual(sparkline_change({"totalChange": 5, "data": [None, 0, 5]}), (5.0, 1))
        self.assertEqual(sparkline_change(None), (None, 0))

    def test_volume_converted_to_divine(self):
        raw = json.dumps({
            "items": [{"id": "b1", "name": "Divine Orb"}],
            "lines": [{"id": "b1", "primaryValue": 200.0, "volumePrimaryValue": 1000.0}],
            "core": {"primary": "exalted", "rates": {"divine": 0.005}},
        })
        self.assertAlmostEqual(parse_response(raw)["divine orb"].volume_divine, 5.0)
