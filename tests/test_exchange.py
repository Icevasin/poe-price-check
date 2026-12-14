"""เทสต์ราคาซื้อ-ขายจริงจาก Currency Exchange (offline: HTTP ปลอม)."""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from poe_price.exchange import (build_book, exchange_web_url, order_book, parse_offers, pick_pair,
                                resolve_trade_id)
from poe_price.models import PriceEntry, PriceSnapshot
from poe_price.paper import PaperBook, evaluate
from poe_price.repository import keys_by_len
from poe_price.trade import TradeClient, TradeError, build_currency_ids


def offer(pay, a, get, b, stock):
    return {"listing": {"account": {"name": "someone"}, "whisper": "@x hi",
                        "offers": [{"exchange": {"currency": pay, "amount": a},
                                    "item": {"currency": get, "amount": b, "stock": stock}}]}}


def book_json(*offers):
    return {"id": "q", "total": len(offers), "result": {f"l{i}": o for i, o in enumerate(offers)}}


STATIC = {"result": [{"id": "Currency", "entries": [
    {"id": "chance", "text": "Orb of Chance"}, {"id": "exalted", "text": "Exalted Orb"},
    {"id": "divine", "text": "Divine Orb"}, {"id": "chaos", "text": "Chaos Orb"}]}]}


def snapshot() -> PriceSnapshot:
    prices = {
        "divine orb": PriceEntry(1.0, 100.0, 20.0, name="Divine Orb", trade_id="divine", pair="chaos"),
        "orb of chance": PriceEntry(0.12, 12.0, 2.4, name="Orb of Chance", trade_id="chance",
                                    pair="exalted"),
        "mirror of kalandra": PriceEntry(400.0, 40000.0, name="Mirror of Kalandra",
                                         trade_id="mirror", pair=None),
    }
    return PriceSnapshot(prices=prices, keys_by_length=keys_by_len(prices), fetched_at=0.0)


class FakeExchange:
    """จำลอง trade2: /data/static + exchange ตาม (have, want)."""

    def __init__(self, books, status=200, static_status=200):
        self.books = books
        self.status = status
        self.static_status = static_status
        self.calls = []

    def __call__(self, method, url, body, timeout):
        self.calls.append((method, url, json.loads(body) if body else None))
        if url.endswith("/data/static"):
            return self.static_status, {}, json.dumps(STATIC) if self.static_status == 200 else ""
        if self.status != 200:
            return self.status, {"Retry-After": "30"}, ""
        q = json.loads(body)["query"]
        self.last_query = q
        return 200, {}, json.dumps(self.books.get((q["have"][0], q["want"][0]), book_json()))


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class TestParse(unittest.TestCase):
    def test_parse_sorted_and_filtered(self):
        obj = book_json(offer("exalted", 13, "chance", 1, 50),
                        offer("exalted", 25, "chance", 2, 500),     # 12.5 ต่อชิ้น — ถูกกว่า
                        offer("exalted", 12, "chance", 1, 0),       # ของหมด -> ข้าม
                        offer("divine", 1, "chance", 9, 90),        # คนละ pair -> ข้าม
                        {"listing": {"offers": [{"exchange": {"currency": "exalted"}}]}})  # เพี้ยน
        offers = parse_offers(obj, pay="exalted", get="chance")
        self.assertEqual([o.rate for o in offers], [12.5, 13.0])
        self.assertEqual(offers[0].stock, 500)

    def test_parse_garbage(self):
        self.assertEqual(parse_offers({}, "exalted", "chance"), [])
        self.assertEqual(parse_offers({"result": "nope"}, "exalted", "chance"), [])

    def test_build_book_spread(self):
        buy = parse_offers(book_json(offer("exalted", 25, "chance", 2, 500),
                                     offer("exalted", 13, "chance", 1, 40)), "exalted", "chance")
        # คนซื้อ chance: จ่าย chance 10 ได้ 110 ex (11 ex/ชิ้น), มี ex 1100 -> รับได้ 100 ชิ้น
        sell = parse_offers(book_json(offer("chance", 10, "exalted", 110, 1100),
                                      offer("chance", 1, "exalted", 10, 100)), "chance", "exalted")
        book = build_book("orb of chance", "Orb of Chance", "exalted", buy, sell, 0.01, 0.0)
        self.assertEqual(book.asks.best, 12.5)
        self.assertEqual(book.bids.best, 11.0)
        self.assertAlmostEqual(book.bids.levels[0][1], 100.0)
        self.assertAlmostEqual(book.spread_pct, 12.0)
        self.assertAlmostEqual(book.ask_divine(), 0.125)
        self.assertAlmostEqual(book.bid_divine(), 0.11)
        self.assertEqual(book.asks.depth, 540)

    def test_empty_side(self):
        book = build_book("k", "K", "exalted", [], [], 0.01, 0.0)
        self.assertIsNone(book.spread_pct)
        self.assertIsNone(book.ask_divine())


class TestPair(unittest.TestCase):
    def test_pick_pair(self):
        s = snapshot()
        self.assertEqual(pick_pair("orb of chance", s.prices["orb of chance"]), "exalted")
        self.assertEqual(pick_pair("divine orb", s.prices["divine orb"]), "chaos")
        self.assertEqual(pick_pair("mirror of kalandra", s.prices["mirror of kalandra"]), "divine")
        cheap = PriceEntry(0.01, 1.0, trade_id="x", pair="weird")
        self.assertEqual(pick_pair("x", cheap), "exalted")
        self.assertEqual(pick_pair("divine orb", PriceEntry(1.0, 100.0, trade_id="divine")), "exalted")

    def test_currency_ids_from_static(self):
        ids = build_currency_ids(STATIC)
        self.assertEqual(ids["orb of chance"], "chance")

    def test_trade_id_falls_back_to_ninja(self):
        client = TradeClient(http=FakeExchange({}, static_status=403), sleep=lambda s: None)
        s = snapshot()
        self.assertEqual(resolve_trade_id(client, "orb of chance", s.prices["orb of chance"]),
                         "chance")
        with self.assertRaises(TradeError):
            resolve_trade_id(client, "x", PriceEntry(1.0, 1.0))


class TestOrderBook(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.http = FakeExchange({
            ("exalted", "chance"): book_json(offer("exalted", 13, "chance", 1, 50)),
            ("chance", "exalted"): book_json(offer("chance", 1, "exalted", 11, 1000)),
        })
        self.client = TradeClient(http=self.http, clock=self.clock, sleep=lambda s: None)

    def test_order_book_two_requests_and_cache(self):
        book = order_book(self.client, "My League", snapshot(), "orb of chance")
        self.assertEqual((book.pair, book.asks.best, book.bids.best), ("exalted", 13.0, 11.0))
        self.assertAlmostEqual(book.ask_divine(), 0.13)  # 13 ex / 100 ex ต่อ div
        posts = [c for c in self.http.calls if c[0] == "POST"]
        self.assertEqual(len(posts), 2)
        self.assertIn("/exchange/poe2/My%20League", posts[0][1])
        self.assertEqual(posts[0][2]["query"]["status"], {"option": "online"})
        order_book(self.client, "My League", snapshot(), "orb of chance")  # cache 2 นาที
        self.assertEqual(len([c for c in self.http.calls if c[0] == "POST"]), 2)
        self.clock.now += 200
        order_book(self.client, "My League", snapshot(), "orb of chance")
        self.assertEqual(len([c for c in self.http.calls if c[0] == "POST"]), 4)

    def test_rate_limited_and_forbidden(self):
        for status, words in ((429, "rate limit"), (403, "403")):
            client = TradeClient(http=FakeExchange({}, status=status), clock=self.clock,
                                 sleep=lambda s: None)
            with self.assertRaises(TradeError) as ctx:
                order_book(client, "L", snapshot(), "orb of chance")
            self.assertIn(words, str(ctx.exception))

    def test_unknown_key(self):
        with self.assertRaises(TradeError):
            order_book(self.client, "L", snapshot(), "nothing")

    def test_web_url(self):
        url = exchange_web_url("My League", "exalted", "chance")
        self.assertTrue(url.startswith("https://www.pathofexile.com/trade2/exchange/poe2/My%20League?q="))


class TestPaperWithExchange(unittest.TestCase):
    def test_spread_counts_in_pnl(self):
        book = PaperBook(os.path.join(tempfile.mkdtemp(), "p.json"))
        s = snapshot()
        t = book.open(s, "L", "Orb of Chance", 100, price_divine=0.13)  # ซื้อที่ ask
        self.assertEqual((t.entry_divine, t.entry_source), (0.13, "exchange"))
        closed = book.close(t.id, s, price_divine=0.11)                 # ขายทันทีที่ bid
        self.assertEqual(closed.exit_source, "exchange")
        r = evaluate(closed, s, 0.0)
        self.assertAlmostEqual(r.pct_vs_divine, (0.11 / 0.13 - 1) * 100)  # ขาดทุนเท่าส่วนต่าง

    def test_old_files_without_source_still_load(self):
        path = os.path.join(tempfile.mkdtemp(), "p.json")
        old = {"next_id": 2, "trades": [{"id": 1, "league": "L", "key": "orb of chance",
                                         "name": "Orb of Chance", "qty": 1.0, "entry_divine": 0.1,
                                         "entry_ex_per_divine": 100.0, "opened_at": 0.0,
                                         "exit_divine": None, "exit_ex_per_divine": None,
                                         "closed_at": None}]}
        with open(path, "w", encoding="utf-8") as f:
            json.dump(old, f)
        self.assertEqual(PaperBook(path).trades()[0].entry_source, "ninja")


if __name__ == "__main__":
    unittest.main()


class TestBookText(unittest.TestCase):
    def test_text(self):
        from poe_price.exchange import book_text

        buy = parse_offers(book_json(offer("exalted", 13, "chance", 1, 50)), "exalted", "chance")
        sell = parse_offers(book_json(offer("chance", 1, "exalted", 11, 1100)), "chance", "exalted")
        text = book_text(build_book("orb of chance", "Orb of Chance", "exalted", buy, sell, 0.01, 0.0),
                         snapshot())
        self.assertIn("ซื้อได้ทันที: 13 ex (≈0.13 div)", text)
        self.assertIn("ขายได้ทันที: 11 ex", text)
        self.assertIn("ส่วนต่าง 15.4%", text)
        self.assertIn("ราคากลาง poe.ninja 12 ex", text)
        empty = book_text(build_book("orb of chance", "Orb of Chance", "exalted", [], [], 0.01, 0.0),
                          snapshot())
        self.assertIn("ไม่มีรายการ", empty)
