"""เทสต์ราคาราย mod ของ tablet ผ่าน trade (offline: HTTP/นาฬิกาปลอม ไม่ยิงเน็ตจริง)."""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from poe_price.item_text import parse_item_text
from poe_price.trade import (
    WHOLE_ITEM_LABEL,
    RateLimiter,
    TradeClient,
    build_query,
    build_stat_index,
    median_price,
    mod_template,
    stat_group,
    tablet_base,
    tablet_mod_quotes,
    to_divine,
)
from tests.test_item_text import MAGIC_TABLET, RARE_TABLET_ADVANCED
from tests.test_items import _snapshot

_STATS = {"result": [
    {"id": "pseudo", "entries": [
        {"id": "pseudo.x", "text": "#% increased Quantity of Items found in this Area"}]},
    {"id": "explicit", "entries": [
        {"id": "explicit.stat_qty", "text": "#% increased Quantity of Items found in this Area"},
        {"id": "explicit.stat_mirror",
         "text": "Map has #% increased chance to contain Delirium Mirrors"},
        {"id": "explicit.stat_fog_a", "text": "Delirium Fog in Map lasts # additional seconds"},
        {"id": "explicit.stat_fog_b", "text": "Delirium Fog in Map lasts # additional seconds"},
        {"id": "explicit.stat_res", "text": "+#% to [Resistances|Fire Resistance]"},
    ]},
]}


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class FakeHttp:
    """จำลอง trade2: search คืน id ตามจำนวน prices ที่ตั้งไว้ต่อ stat id แรกของ query."""

    def __init__(self, prices_by_stat, headers=None, status=200):
        self.prices_by_stat = prices_by_stat
        self.headers = headers or {}
        self.status = status
        self.calls = []

    def __call__(self, method, url, body, timeout):
        self.calls.append((method, url, json.loads(body) if body else None))
        if self.status != 200:
            return self.status, self.headers, ""
        if url.endswith("/data/stats"):
            return 200, self.headers, json.dumps(_STATS)
        if method == "POST":
            q = json.loads(body)["query"]
            ids = [f["id"] for g in q["stats"] for f in g["filters"]]
            key = "+".join(sorted(ids))
            n = len(self.prices_by_stat.get(key, []))
            return 200, self.headers, json.dumps({"id": key, "result": [f"{key}#{i}" for i in range(n)]})
        key = url.split("query=")[1]
        prices = self.prices_by_stat[key.replace("%2B", "+")]
        return 200, self.headers, json.dumps({"result": [
            {"listing": {"price": {"amount": a, "currency": c}}} for a, c in prices]})


class TestTemplates(unittest.TestCase):
    def test_numbers_signs_markup(self):
        self.assertEqual(mod_template("+12% to Fire Resistance"), "#% to fire resistance")
        self.assertEqual(mod_template("+#% to [Resistances|Fire Resistance]"), "#% to fire resistance")
        self.assertEqual(mod_template("Lasts 1,000  extra 2.5 seconds"), "lasts # extra # seconds")

    def test_stat_index_explicit_only_and_ambiguous(self):
        index = build_stat_index(_STATS)
        self.assertEqual(index["#% increased quantity of items found in this area"],
                         ("explicit.stat_qty",))
        self.assertEqual(index["delirium fog in map lasts # additional seconds"],
                         ("explicit.stat_fog_a", "explicit.stat_fog_b"))

    def test_stat_group(self):
        self.assertEqual(stat_group(("a",)), {"type": "and", "filters": [{"id": "a"}]})
        self.assertEqual(stat_group(("a", "b"))["type"], "count")

    def test_build_query(self):
        q = build_query("Delirium Tablet", "Magic", [stat_group(("a",))])
        self.assertEqual(q["query"]["type"], "Delirium Tablet")
        self.assertEqual(q["query"]["filters"]["type_filters"]["filters"]["rarity"]["option"], "magic")
        self.assertEqual(q["sort"], {"price": "asc"})


class TestPrices(unittest.TestCase):
    def setUp(self):
        self.snap = _snapshot()  # divine orb = 100 exalted = 20 chaos

    def test_to_divine(self):
        self.assertEqual(to_divine(2, "divine", self.snap), 2)
        self.assertEqual(to_divine(50, "exalted", self.snap), 0.5)
        self.assertEqual(to_divine(10, "chaos", self.snap), 0.5)
        self.assertIsNone(to_divine(1, "mirror", self.snap))

    def test_median_skips_unknown_currency(self):
        med = median_price([(1, "divine"), (100, "exalted"), (3, "divine"), (5, "mirror")], self.snap)
        self.assertEqual(med, (1.0, 3))
        self.assertIsNone(median_price([(5, "mirror")], self.snap))


class TestRateLimiter(unittest.TestCase):
    def test_default_rules_space_requests(self):
        clock = FakeClock()
        lim = RateLimiter(clock)
        lim.record()
        lim.record()  # ค่าเริ่มต้น 3 ครั้ง/10 วิ เผื่อ 1 -> ครั้งที่ 3 ต้องรอ
        self.assertGreater(lim.wait_time(), 0)
        clock.now += 10
        self.assertEqual(lim.wait_time(), 0)

    def test_reads_rules_and_penalty_from_headers(self):
        clock = FakeClock()
        lim = RateLimiter(clock)
        lim.update({"X-Rate-Limit-Rules": "Ip", "X-Rate-Limit-Ip": "8:10:60,15:60:300",
                    "X-Rate-Limit-Ip-State": "1:10:0,1:60:0"})
        self.assertEqual(lim.rules, [(8, 10.0), (15, 60.0)])
        self.assertEqual(lim.wait_time(), 0)
        lim.update({"X-Rate-Limit-Rules": "Ip", "X-Rate-Limit-Ip": "8:10:60",
                    "X-Rate-Limit-Ip-State": "9:10:60"})
        self.assertAlmostEqual(lim.wait_time(), 60)


class TestTabletModQuotes(unittest.TestCase):
    def setUp(self):
        self.snap = _snapshot()
        self.clock = FakeClock()

    def client(self, http):
        return TradeClient(http=http, clock=self.clock, sleep=self.clock.sleep)

    def test_tablet_base_from_magic_name(self):
        item = parse_item_text(MAGIC_TABLET)
        self.assertEqual(tablet_base(item, self.snap), "Delirium Tablet")

    def test_whole_item_and_per_mod(self):
        http = FakeHttp({
            "explicit.stat_mirror+explicit.stat_qty": [(2, "divine"), (3, "divine"), (4, "divine")],
            "explicit.stat_qty": [(50, "exalted"), (100, "exalted")],
            "explicit.stat_mirror": [],
        })
        updates = []
        rows = tablet_mod_quotes(self.client(http), "Test", parse_item_text(MAGIC_TABLET),
                                 self.snap, on_update=updates.append)
        self.assertEqual(rows[0].text, WHOLE_ITEM_LABEL)
        self.assertEqual((rows[0].divine, rows[0].listings), (3, 3))
        self.assertAlmostEqual(rows[1].divine, 0.75)
        self.assertEqual(rows[2].note, "ไม่มีของขาย")
        self.assertGreaterEqual(len(updates), 3)  # ทยอยส่งผลให้ UI
        search = next(c for c in http.calls if c[0] == "POST")
        self.assertIn("/search/poe2/Test", search[1])
        self.assertEqual(search[2]["query"]["type"], "Delirium Tablet")

    def test_ambiguous_mod_uses_count_group_and_unknown_mod_skipped(self):
        item = parse_item_text(RARE_TABLET_ADVANCED + "\nSome brand new modifier")
        http = FakeHttp({
            "explicit.stat_fog_a+explicit.stat_fog_b+explicit.stat_qty": [(1, "divine")],
            "explicit.stat_qty": [(1, "divine")],
            "explicit.stat_fog_a+explicit.stat_fog_b": [(2, "divine")],
        })
        rows = tablet_mod_quotes(self.client(http), "Test", item, self.snap)
        self.assertEqual(rows[2].divine, 2)
        self.assertEqual(rows[3].note, "ไม่รู้จัก mod")
        fog = [c for c in http.calls if c[0] == "POST" and len(c[2]["query"]["stats"]) == 1
               and c[2]["query"]["stats"][0]["type"] == "count"]
        self.assertEqual(len(fog), 1)

    def test_cache_avoids_repeat_requests(self):
        http = FakeHttp({"explicit.stat_mirror+explicit.stat_qty": [], "explicit.stat_qty": [],
                         "explicit.stat_mirror": []})
        client = self.client(http)
        item = parse_item_text(MAGIC_TABLET)
        tablet_mod_quotes(client, "Test", item, self.snap)
        n = len(http.calls)
        tablet_mod_quotes(client, "Test", item, self.snap)
        self.assertEqual(len(http.calls), n)

    def test_rate_limited_stops_without_retrying(self):
        http = FakeHttp({}, headers={"Retry-After": "120"}, status=429)
        rows = tablet_mod_quotes(self.client(http), "Test", parse_item_text(MAGIC_TABLET), self.snap)
        self.assertEqual(len(http.calls), 1)  # stats โดน 429 -> หยุดเลย
        self.assertIn("rate limit", rows[0].note)
        # ถามใหม่ทันที -> ต้องรอ 120 วิ เกิน MAX_WAIT -> ไม่ยิงซ้ำ
        client = self.client(http)
        client._fetch_limit.penalize(120)
        tablet_mod_quotes(client, "Test", parse_item_text(MAGIC_TABLET), self.snap)
        self.assertEqual(len(http.calls), 1)

    def test_waits_for_rate_limit_instead_of_hammering(self):
        http = FakeHttp({"explicit.stat_mirror+explicit.stat_qty": [(1, "divine")],
                         "explicit.stat_qty": [(1, "divine")],
                         "explicit.stat_mirror": [(1, "divine")]})
        start = self.clock.now
        tablet_mod_quotes(self.client(http), "Test", parse_item_text(MAGIC_TABLET), self.snap)
        # 3 searches ภายใต้กฎเริ่มต้น 3/10วิ (เผื่อ 1) -> ต้องมีการรอ
        self.assertGreater(self.clock.now, start)


if __name__ == "__main__":
    unittest.main()
