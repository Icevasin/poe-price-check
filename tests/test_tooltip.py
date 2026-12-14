"""เทสต์การข้ามบรรทัดใน/ใต้ tooltip ตอน F9 (offline — บรรทัด OCR สร้างเอง ตำแหน่งเลียนแบบภาพจริง
docs/bag.png และ docs/exalt.png ที่ 1920x1080)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from poe_price.models import PriceEntry, PriceSnapshot  # noqa: E402
from poe_price.ocr.base import OcrLine, OcrResult, OcrWord  # noqa: E402
from poe_price.repository import PriceRepository, keys_by_len  # noqa: E402
from poe_price.scan import scan_lines  # noqa: E402
from poe_price.tooltip import find_tooltips, hidden_lines, is_marker  # noqa: E402


def line(text, x, y, w=None, h=18):
    w = w if w is not None else 9 * len(text)
    return OcrLine(text, (OcrWord(text, x, y, w, h),))


def centered(text, cx, y, h=18):
    w = 9 * len(text)
    return line(text, cx - w / 2, y, w, h)


# tooltip ของ rune ในกระเป๋า (docs/bag.png): ข้อความจัดกลางที่ x ≈ 1340
CX = 1340
BAG_TOOLTIP = [
    centered("Greater Desert Rune", CX, 282),
    centered("Stack Size: 1/10", CX, 322),
    centered("Rune", CX, 344),
    centered("Requires: Level 30", CX, 376),
    centered("Martial Weapon: Adds 13 to 16 Fire Damage", CX, 404),
    centered("Wand or Staff: Gain 10% of Damage as Extra Fire Damage", CX, 426),
    centered("Armour: +18% to Fire Resistance", CX, 448),
    centered("Place into an empty Augment Socket in a Weapon or", CX, 482),
    centered("Armour to apply its effect to that item. Once socketed", CX, 504),
]


class TestMarkers(unittest.TestCase):
    def test_marker_lines(self):
        for text in ("Stack Size: 3/20", "Requires: Level 30", "Item Level: 81", "Quality: +20%",
                     "Corrupted", "Place into an empty Augment Socket", "Right click to remove"):
            self.assertTrue(is_marker(text), text)
        for text in ("Divine Orb", "Perfect Essence of Thawing", "Energy Shield Aura",
                     "The monster is imprisoned by powerful Essences.", "Corrupted Blood"):
            self.assertFalse(is_marker(text), text)


class TestFindTooltips(unittest.TestCase):
    def test_groups_centered_column_and_keeps_header(self):
        tips = find_tooltips(BAG_TOOLTIP)
        self.assertEqual(len(tips), 1)
        tip = tips[0]
        self.assertEqual(tip.header, 0)
        self.assertEqual(tip.members, frozenset(range(len(BAG_TOOLTIP))))
        hidden = hidden_lines(BAG_TOOLTIP)
        self.assertNotIn(0, hidden)                               # หัว tooltip เก็บไว้
        self.assertEqual(hidden, set(range(1, len(BAG_TOOLTIP))))  # ที่เหลือข้าม

    def test_icon_junk_above_header_is_not_header(self):
        # ไอคอนบนแถบหัว tooltip ถูก OCR เป็น "&" ที่อยู่สูงกว่าชื่อเล็กน้อย — หัวต้องยังเป็นชื่อไอเทม
        lines = [line("&", CX + 75, 270, w=6, h=14)] + BAG_TOOLTIP
        tip = find_tooltips(lines)[0]
        self.assertEqual(lines[tip.header].text, "Greater Desert Rune")
        self.assertNotIn(1, hidden_lines(lines))

    def test_no_marker_no_change(self):
        # แผง essence บนมอนสเตอร์ (docs/exalt.png) ไม่ใช่ tooltip ไอเทม — ต้องไม่ข้ามอะไร
        panel = [centered("Drowned Explorer", 525, 80), centered("Energy Shield Aura", 525, 114),
                 centered("Stun Resistant", 525, 131), centered("Extra Chaos Damage", 525, 148),
                 line("Perfect Essence of Thawing", 386, 190), line("Greater Essence of the Body", 386, 219),
                 line("Greater Essence of Seeking", 391, 247), line("Perfect Essence of Electricity", 378, 276),
                 centered("The monster is imprisoned by powerful Essences.", 525, 314)]
        self.assertEqual(find_tooltips(panel), [])
        self.assertEqual(hidden_lines(panel), set())

    def test_cut_and_covered_neighbours(self):
        left_edge = min(l.bbox[0] for l in BAG_TOOLTIP)
        right_edge = max(l.bbox[0] + l.bbox[2] for l in BAG_TOOLTIP)
        lines = BAG_TOOLTIP + [
            line("Greater Essence of", left_edge - 9 * 18, 430),   # ถูกตัด: จบชิดขอบซ้าย
            line("Chaos Orb", right_edge + 4, 330),                 # ถูกตัด: เริ่มชิดขอบขวา
            line("Exalted Orb", left_edge + 40, 460, w=60),        # อยู่ใต้ tooltip (ไม่จัดกลาง)
            line("Divine Orb", 200, 430),                           # แถวเดียวกันแต่ไกล — เก็บ
            line("Regal Orb", CX - 40, 700),                        # ใต้ tooltip ไกล ๆ — เก็บ
        ]
        n = len(BAG_TOOLTIP)
        hidden = hidden_lines(lines)
        self.assertIn(n, hidden)
        self.assertIn(n + 1, hidden)
        self.assertIn(n + 2, hidden)
        self.assertNotIn(n + 3, hidden)
        self.assertNotIn(n + 4, hidden)


def _repo(*names):
    prices = {n: PriceEntry(1.0, 100.0, name=n) for n in names}
    repo = PriceRepository(league="Test")
    repo._snapshot = PriceSnapshot(prices=prices, keys_by_length=keys_by_len(prices), fetched_at=0.0)
    return repo


class TestScanSkipsTooltip(unittest.TestCase):
    def test_header_priced_body_skipped(self):
        repo = _repo("divine orb", "chaos orb", "greater desert rune")
        lines = [centered("Greater Desert Rune", CX, 282), centered("Stack Size: 1/10", CX, 322),
                 centered("Chaos Orb", CX, 344),  # ข้อความในตัว tooltip ที่บังเอิญตรงชื่อไอเทม
                 centered("Requires: Level 30", CX, 376),
                 line("Divine Orb", 200, 500)]
        rows = scan_lines(repo, OcrResult(tuple(lines)))
        self.assertEqual(rows[0].result.key, "greater desert rune")
        self.assertIsNone(rows[2].result.entry)
        self.assertEqual(rows[2].result.method, "tooltip")
        self.assertEqual(rows[4].result.key, "divine orb")

    def test_without_tooltip_everything_matches(self):
        repo = _repo("divine orb", "chaos orb")
        rows = scan_lines(repo, OcrResult((line("Divine Orb", 10, 10), line("Chaos Orb", 10, 40))))
        self.assertEqual([r.result.key for r in rows], ["divine orb", "chaos orb"])


if __name__ == "__main__":
    unittest.main()
