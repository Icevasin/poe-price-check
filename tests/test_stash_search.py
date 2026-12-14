"""เทสต์ข้อความค้นหา stash ของ waystone (offline — ตรวจ regex ด้วย re ของ Python).

จำลองการค้นหาของเกม: แยกคำ (เคารพเครื่องหมายคำพูด) -> ทุกคำต้องเจอในบางบรรทัด
(คำที่ขึ้นต้นด้วย ! ต้องไม่เจอเลย), ไม่สนตัวพิมพ์ใหญ่เล็ก."""

import os
import re
import shlex
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from poe_price.stash_search import (  # noqa: E402
    MAX_LENGTH, WaystoneQuery, at_least, build_waystone, quote, range_regex,
)


def game_match(search: str, item_lines: list[str]) -> bool:
    for term in shlex.split(search, posix=True):
        neg = term.startswith("!")
        pat = re.compile(term[1:] if neg else term, re.IGNORECASE)
        found = any(pat.search(line) for line in item_lines)
        if found == neg:
            return False
    return True


def waystone(tier, rarity=0, pack=0, mrarity=0, corrupted=False, mods=()):
    lines = [f"Waystone (Tier {tier})", "Revives Available: 3"]
    if rarity:
        lines.append(f"Item Rarity: +{rarity}%")
    if pack:
        lines.append(f"Pack Size: +{pack}%")
    if mrarity:
        lines.append(f"Monster Rarity: +{mrarity}%")
    lines += list(mods)
    if corrupted:
        lines.append("Corrupted")
    return lines


class TestNumberRegex(unittest.TestCase):
    def test_range_exhaustive(self):
        for lo in range(0, 60):
            for hi in range(lo, 140, 7):
                pat = re.compile(range_regex(lo, hi))
                for x in range(0, 400):
                    self.assertEqual(bool(pat.fullmatch(str(x))), lo <= x <= hi, (lo, hi, x))

    def test_at_least_exhaustive(self):
        for n in list(range(0, 130)) + [199, 200, 250, 999, 1000]:
            pat = re.compile(at_least(n))
            for x in range(0, 2500):
                self.assertEqual(bool(pat.fullmatch(str(x))), x >= n, (n, x))

    def test_bad_range(self):
        with self.assertRaises(ValueError):
            range_regex(5, 3)


class TestBuildWaystone(unittest.TestCase):
    def test_tier_range(self):
        s = build_waystone(WaystoneQuery(tier_min=14, tier_max=16)).text
        for t in range(1, 17):
            self.assertEqual(game_match(s, waystone(t)), t >= 14, (s, t))

    def test_single_digit_tier_not_confused_with_teens(self):
        s = build_waystone(WaystoneQuery(tier_min=1, tier_max=1)).text
        self.assertTrue(game_match(s, waystone(1)))
        for t in (10, 11, 15, 16):
            self.assertFalse(game_match(s, waystone(t)), t)

    def test_stats_minimum(self):
        s = build_waystone(WaystoneQuery(mins={"pack_size": 20, "item_rarity": 50})).text
        self.assertTrue(game_match(s, waystone(15, rarity=50, pack=20)))
        self.assertTrue(game_match(s, waystone(15, rarity=120, pack=35)))
        self.assertFalse(game_match(s, waystone(15, rarity=49, pack=35)))
        self.assertFalse(game_match(s, waystone(15, rarity=80, pack=5)))
        self.assertFalse(game_match(s, waystone(15, rarity=80)))           # ไม่มี pack size เลย
        # monster rarity +60% ต้องไม่ถูกนับเป็น item rarity
        self.assertFalse(game_match(s, waystone(15, mrarity=60, pack=30)))

    def test_corrupted(self):
        no = build_waystone(WaystoneQuery(corrupted="no")).text
        yes = build_waystone(WaystoneQuery(corrupted="yes")).text
        self.assertTrue(game_match(no, waystone(15)))
        self.assertFalse(game_match(no, waystone(15, corrupted=True)))
        self.assertTrue(game_match(yes, waystone(15, corrupted=True)))
        self.assertFalse(game_match(yes, waystone(15)))

    def test_include_exclude(self):
        q = WaystoneQuery(include=["Delirious"], exclude=["reflect", '  Less  "Recovery" '])
        s = build_waystone(q).text
        self.assertIn('"!less recovery"', s)
        self.assertTrue(game_match(s, waystone(15, mods=["Area is Delirious"])))
        self.assertFalse(game_match(s, waystone(15, mods=["Area is Delirious", "Monsters reflect 10%"])))
        self.assertFalse(game_match(s, waystone(15, mods=["Area is Delirious",
                                                          "Players have 40% less Recovery Rate"])))
        self.assertFalse(game_match(s, waystone(15)))

    def test_empty_query_and_length(self):
        r = build_waystone(WaystoneQuery())
        self.assertTrue(game_match(r.text, waystone(3)))
        self.assertTrue(r.warnings)
        long = build_waystone(WaystoneQuery(exclude=[f"mod number {i}" for i in range(30)]))
        self.assertTrue(long.too_long)
        self.assertGreater(len(long.text), MAX_LENGTH)
        self.assertTrue(any("250" in w for w in long.warnings))

    def test_quote(self):
        self.assertEqual(quote("abc"), "abc")
        self.assertEqual(quote("a b"), '"a b"')
        self.assertEqual(quote('a"b'), "ab")


if __name__ == "__main__":
    unittest.main()
