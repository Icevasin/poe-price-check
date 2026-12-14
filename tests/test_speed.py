"""เทสต์ส่วนที่ทำให้สแกน F9 เร็วขึ้น: Levenshtein แบบมีเพดาน, จำผล match, สรุปเวลา.
offline ล้วน — ยืนยันว่า "เร็วขึ้นแต่ผลเหมือนเดิม"."""

import os
import random
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import poe_price.repository as repository  # noqa: E402
from poe_price.matcher import FUZZY_THRESHOLD, best_fuzzy, levenshtein  # noqa: E402
from poe_price.models import PriceEntry, PriceSnapshot  # noqa: E402
from poe_price.repository import PriceRepository, keys_by_len  # noqa: E402
from poe_price.scan import timing_text  # noqa: E402


def _brute_fuzzy(keys, name, threshold=FUZZY_THRESHOLD):
    """แบบเดิม: คิดระยะเต็มทุกคู่ (ไว้เทียบผลกับแบบมีเพดาน)."""
    best, best_score = None, threshold
    for length in range(max(0, len(name) - 3), len(name) + 4):
        for key in keys.get(length, ()):
            score = 1.0 - levenshtein(name, key) / max(len(name), len(key))
            if score > best_score:
                best, best_score = key, score
    return (best, best_score) if best is not None else None


def _snap(names) -> PriceSnapshot:
    prices = {n: PriceEntry(1.0, 100.0, name=n) for n in names}
    return PriceSnapshot(prices=prices, keys_by_length=keys_by_len(prices), fetched_at=0.0)


class TestCappedLevenshtein(unittest.TestCase):
    def test_exact_when_within_cap(self):
        self.assertEqual(levenshtein("chaos orb", "chaos orh", 3), 1)
        self.assertEqual(levenshtein("kitten", "sitting", 3), 3)

    def test_stops_above_cap(self):
        # ระยะจริง 3 แต่เพดาน 1 -> คืนค่าที่ "เกินเพดาน" (2) ไม่ต้องคิดจนจบ
        self.assertEqual(levenshtein("kitten", "sitting", 1), 2)
        # ความยาวต่างเกินเพดาน -> ตัดสินได้ทันที
        self.assertEqual(levenshtein("abc", "abcdefgh", 2), 3)

    def test_no_cap_unchanged(self):
        self.assertEqual(levenshtein("", "abc"), 3)
        self.assertEqual(levenshtein("flaw", "lawn"), 2)

    def test_random_pairs_match_full_distance(self):
        rnd = random.Random(7)
        for _ in range(400):
            a = "".join(rnd.choice("abcde ") for _ in range(rnd.randint(0, 12)))
            b = "".join(rnd.choice("abcde ") for _ in range(rnd.randint(0, 12)))
            full = levenshtein(a, b)
            for cap in range(0, 8):
                got = levenshtein(a, b, cap)
                if full <= cap:
                    self.assertEqual(got, full, (a, b, cap))
                else:
                    self.assertGreater(got, cap, (a, b, cap))


class TestFuzzySameResults(unittest.TestCase):
    def test_same_as_full_computation(self):
        names = ["divine orb", "chaos orb", "exalted orb", "greater exalted orb", "orb of annulment",
                 "orb of alchemy", "regal orb", "vaal orb", "gemcutter's prism", "perfect chaos orb",
                 "greater chaos orb", "orb of chance", "armourer's scrap", "blacksmith's whetstone",
                 "glassblower's bauble", "fracturing orb", "hinekora's lock", "preserved jawbone"]
        keys = keys_by_len(names)
        rnd = random.Random(3)
        probes = list(names) + ["Stack Size: 12/20", "requires level 60", "corrupted"]
        for n in names:  # ชื่อที่ OCR อ่านเพี้ยน: ลบ/แทน/แทรกตัวอักษร
            for _ in range(5):
                s = list(n)
                i = rnd.randrange(len(s))
                op = rnd.choice("dsi")
                if op == "d":
                    del s[i]
                elif op == "s":
                    s[i] = rnd.choice("l1I0oh")
                else:
                    s.insert(i, rnd.choice("l1I "))
                probes.append("".join(s))
        for p in probes:
            for threshold in (FUZZY_THRESHOLD, 0.88):
                self.assertEqual(best_fuzzy(keys, p, threshold), _brute_fuzzy(keys, p, threshold), p)


class TestMatchCache(unittest.TestCase):
    def test_reuses_result_until_new_snapshot(self):
        repo = PriceRepository(league="Test")
        repo._snapshot = _snap(["divine orb", "chaos orb"])
        real = repository.resolve
        with mock.patch.object(repository, "resolve", side_effect=real) as spy:
            first = repo.match("Chaos Orh")
            again = repo.match("Chaos Orh")
            self.assertIs(first, again)
            self.assertEqual(first.key, "chaos orb")
            self.assertEqual(spy.call_count, 1)

            repo._snapshot = _snap(["divine orb", "chaos orb", "chaos orh"])  # ราคาชุดใหม่
            fresh = repo.match("Chaos Orh")
            self.assertEqual(spy.call_count, 2)
            self.assertEqual(fresh.key, "chaos orh")

    def test_cache_is_bounded(self):
        repo = PriceRepository(league="Test")
        repo._snapshot = _snap(["divine orb"])
        with mock.patch.object(repository, "MATCH_CACHE_MAX", 3):
            for i in range(10):
                repo.match(f"junk line {i}")
        self.assertEqual(len(repo._match_cache[1]), 3)


class TestTimingText(unittest.TestCase):
    def test_names_slowest_stage(self):
        text = timing_text(0.04, 0.31, 0.05)
        self.assertIn("OCR 0.31 s", text)
        self.assertIn("รวม 0.40 s", text)
        self.assertTrue(text.endswith("(ช้าสุด: OCR)"))
        self.assertTrue(timing_text(0.0, 0.1, 0.5).endswith("(ช้าสุด: จับคู่ราคา)"))


if __name__ == "__main__":
    unittest.main()
