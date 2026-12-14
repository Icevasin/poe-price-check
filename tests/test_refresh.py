"""เทสต์การ refresh ตามรอบ cache ของ poe.ninja + ETag (offline: ตัวดึงกับนาฬิกาปลอม)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from poe_price.client import Fetched, PriceFetchError, cache_freshness
from poe_price.models import ItemPrice, PriceEntry
from poe_price.repository import (DEFAULT_REFRESH_SECONDS, MIN_REFRESH_SECONDS, RETRY_SECONDS,
                                  PriceRepository, refresh_delay)


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class FakeNinja:
    """จำลอง poe.ninja: แต่ละหมวดมี (etag, data, fresh_for); ส่ง etag ตรง = 304."""

    def __init__(self):
        self.exchange = {
            "Currency": ["e1", {"divine orb": PriceEntry(1.0, 100.0)}, 1700.0],
            "Runes": ["r1", {"iron rune": PriceEntry(0.01, 1.0)}, 100.0],
        }
        self.items = {
            "UniqueArmours": ["u1", [ItemPrice("Temporalis", "Silk Robe", PriceEntry(5.0, 500.0),
                                               listings=8)], None],
        }
        self.calls: list[tuple[str, str | None]] = []
        self.fail: set[str] = set()

    def _answer(self, table, name, etag):
        self.calls.append((name, etag))
        if name in self.fail:
            raise PriceFetchError(f"{name}: HTTP 503")
        cur_etag, data, fresh = table[name]
        if etag is not None and etag == cur_etag:
            return Fetched(None, cur_etag, fresh)
        return Fetched(data, cur_etag, fresh)

    def fetch_exchange(self, league, name, timeout, etag=None):
        return self._answer(self.exchange, name, etag)

    def fetch_items(self, league, name, timeout, etag=None):
        return self._answer(self.items, name, etag)


def _repo(ninja: FakeNinja, clock: FakeClock) -> PriceRepository:
    return PriceRepository(league="Test", types=("Currency", "Runes"),
                           item_types=("UniqueArmours",),
                           fetch_exchange=ninja.fetch_exchange, fetch_items=ninja.fetch_items,
                           clock=clock)


class TestCacheFreshness(unittest.TestCase):
    def test_max_age_minus_age(self):
        self.assertEqual(cache_freshness({"Cache-Control": "public, max-age=1800, "
                                          "stale-while-revalidate=300", "Age": "1556"}), 244.0)

    def test_no_age_header(self):
        self.assertEqual(cache_freshness({"Cache-Control": "max-age=600"}), 600.0)

    def test_no_cache(self):
        self.assertIsNone(cache_freshness({"Cache-Control": "no-cache"}))
        self.assertIsNone(cache_freshness({}))

    def test_age_older_than_max_age(self):
        self.assertEqual(cache_freshness({"Cache-Control": "max-age=60", "Age": "90"}), 0.0)


class TestRefreshDelay(unittest.TestCase):
    def test_unknown_uses_interval(self):
        self.assertEqual(refresh_delay(None), DEFAULT_REFRESH_SECONDS)

    def test_aligned_to_cache_expiry(self):
        self.assertEqual(refresh_delay(244.0), 244.0 + 15)

    def test_never_faster_than_minimum(self):
        self.assertEqual(refresh_delay(0.0), MIN_REFRESH_SECONDS)

    def test_never_slower_than_interval(self):
        self.assertEqual(refresh_delay(99999.0), DEFAULT_REFRESH_SECONDS)


class TestRepositoryRefresh(unittest.TestCase):
    def setUp(self):
        self.ninja = FakeNinja()
        self.clock = FakeClock()
        self.repo = _repo(self.ninja, self.clock)

    def test_first_fetch_gets_everything_without_etag(self):
        snap = self.repo.fetch()
        self.assertIn("divine orb", snap.prices)
        self.assertIn("iron rune", snap.prices)
        self.assertTrue(snap.uniques)
        self.assertTrue(all(etag is None for _, etag in self.ninja.calls))

    def test_only_due_fetches_expired_categories(self):
        self.repo.fetch()
        self.ninja.calls.clear()
        self.clock.now += 200  # Runes (100+15 วิ) หมดอายุแล้ว, Currency (1700) ยัง
        self.repo.fetch(only_due=True)
        self.assertEqual([name for name, _ in self.ninja.calls], ["Runes"])

    def test_304_keeps_old_data(self):
        self.repo.fetch()
        self.ninja.calls.clear()
        snap = self.repo.fetch()
        self.assertIn(("Currency", "e1"), self.ninja.calls)  # ส่ง etag เดิมไป
        self.assertIn("divine orb", snap.prices)  # ได้ 304 แต่ยังมีราคา
        self.assertEqual(snap.prices["divine orb"].divine_value, 1.0)

    def test_new_data_replaces_old(self):
        self.repo.fetch()
        self.ninja.exchange["Currency"] = ["e2", {"divine orb": PriceEntry(1.0, 120.0)}, 1800.0]
        snap = self.repo.fetch()
        self.assertEqual(snap.prices["divine orb"].exalted_value, 120.0)

    def test_failure_keeps_category_and_retries_sooner(self):
        self.repo.fetch()
        self.ninja.fail.add("Currency")
        snap = self.repo.fetch()
        self.assertIn("divine orb", snap.prices)  # ใช้ราคาเดิมของหมวดที่พลาด
        self.assertIn("iron rune", snap.prices)
        self.ninja.calls.clear()
        self.clock.now += RETRY_SECONDS + 1
        self.repo.fetch(only_due=True)
        self.assertIn("Currency", [name for name, _ in self.ninja.calls])

    def test_next_refresh_follows_earliest_due(self):
        self.repo.fetch()
        self.assertEqual(self.repo.next_refresh_in(), 100.0 + 15)

    def test_league_change_drops_cache(self):
        self.repo.fetch()
        self.ninja.calls.clear()
        self.repo.league = "Other"
        self.repo.fetch()
        self.assertTrue(all(etag is None for _, etag in self.ninja.calls))


if __name__ == "__main__":
    unittest.main()
