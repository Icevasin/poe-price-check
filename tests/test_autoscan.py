"""เทสต์ตรรกะสแกนอัตโนมัติ (offline — ภาพสร้างเองเป็น bytes BGRA ไม่จับจอจริง)."""

import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from poe_price import autoscan  # noqa: E402
from poe_price.autoscan import (  # noqa: E402
    HIDE, SCAN, WAIT, AutoScanPolicy, diff_fraction, glance_interval, is_game_title, rows_key,
    same_rows, signature,
)

W, H = 320, 180


def image(fill=40, boxes=()):
    """ภาพ BGRA W×H สีเดียว + สี่เหลี่ยมสว่าง (x, y, w, h)."""
    px = bytearray(bytes((fill, fill, fill, 255)) * (W * H))
    for x0, y0, w, h in boxes:
        for y in range(y0, y0 + h):
            for x in range(x0, x0 + w):
                i = (y * W + x) * 4
                px[i:i + 3] = b"\xf0\xf0\xf0"
    return bytes(px)


def sig(**kw):
    return signature(image(**kw), W, H)


class TestSignature(unittest.TestCase):
    def test_size_and_values(self):
        s = sig()
        self.assertEqual(len(s), (W // 8) * (H // 8))
        self.assertEqual(set(s), {40})

    def test_diff_fraction(self):
        a, b = sig(), sig(boxes=[(0, 0, W // 2, H)])  # ครึ่งจอซ้ายเปลี่ยน
        self.assertEqual(diff_fraction(a, a), 0.0)
        self.assertAlmostEqual(diff_fraction(a, b), 0.5, delta=0.02)
        self.assertEqual(diff_fraction(a, a[:-1]), 1.0)          # ขนาดไม่เท่ากัน = ต่างหมด
        self.assertEqual(diff_fraction(sig(fill=40), sig(fill=50)), 0.0)  # ต่างน้อยกว่า tolerance

    def test_glance_interval_and_title(self):
        self.assertEqual(glance_interval(0.01), autoscan.MIN_GLANCE)
        self.assertAlmostEqual(glance_interval(0.2), 1.0)
        self.assertTrue(is_game_title("Path of Exile 2"))
        self.assertTrue(is_game_title("  path of exile "))
        for t in ("", None, "PoE Price Check", "Notepad - Path of Exile notes"):
            self.assertFalse(is_game_title(t), t)


class TestPolicy(unittest.TestCase):
    def setUp(self):
        self.p = AutoScanPolicy()
        self.blank = sig()
        self.stash = sig(boxes=[(20, 20, 140, 140)])          # เปิดหน้าต่างใหญ่
        self.labels = sig(boxes=[(20, 20, 140, 140), (170, 30, 16, 8)])  # + ป้ายราคาเล็ก ๆ ของเรา

    def test_scans_only_when_stable(self):
        self.assertEqual(self.p.glance(self.stash, 0.0), WAIT)   # ยังไม่รู้ว่านิ่งไหม
        self.assertEqual(self.p.glance(self.stash, 0.5), SCAN)   # นิ่งแล้ว -> สแกน

    def test_moving_screen_never_scans(self):
        frames = [sig(boxes=[(i * 20, 0, 60, H)]) for i in range(8)]  # ภาพเลื่อนตลอด
        for t, f in enumerate(frames):
            self.assertNotEqual(self.p.glance(f, t * 0.5), SCAN)

    def test_no_change_after_scan_waits(self):
        self.p.glance(self.stash, 0.0)
        self.p.scanned(self.stash, 0.3, 0.5)
        for t in range(1, 10):
            self.assertEqual(self.p.glance(self.stash, 0.5 + t), WAIT)

    def test_own_labels_are_absorbed(self):
        self.p.scanned(self.stash, 0.3, 0.0)
        self.assertEqual(self.p.glance(self.labels, 0.5), WAIT)  # เหลือบแรกเห็นป้ายเรา -> ยึดเป็นภาพอ้างอิง
        for t in range(2, 10):
            self.assertEqual(self.p.glance(self.labels, t), WAIT)

    def test_min_gap_and_cost(self):
        self.p.scanned(self.stash, 1.0, 10.0)                    # สแกนครั้งก่อนใช้ 1 วินาที
        self.p.glance(self.stash, 10.5)                          # (เหลือบแรกหลังสแกน)
        other = sig(boxes=[(170, 20, 140, 140)])
        self.assertEqual(self.p.glance(other, 11.0), HIDE)       # ยังไม่นิ่ง + เปลี่ยนเยอะ -> ซ่อนป้ายเก่า
        self.assertEqual(self.p.glance(other, 12.0), WAIT)       # นิ่งแล้ว แต่ยังไม่ครบ 4×1 s
        self.assertEqual(self.p.glance(other, 14.1), SCAN)

    def test_big_change_hides_once(self):
        self.p.scanned(self.stash, 0.2, 0.0)
        self.p.glance(self.stash, 0.5)
        moving = [sig(fill=200, boxes=[(i * 30, 0, 40, H)]) for i in range(4)]
        self.assertEqual(self.p.glance(moving[0], 1.0), HIDE)    # ฉากเปลี่ยน -> ซ่อนป้ายเก่า
        self.assertEqual(self.p.glance(moving[1], 1.5), WAIT)    # ซ่อนไปแล้ว ไม่ส่งซ้ำ
        self.assertEqual(self.p.glance(moving[1], 2.0), SCAN)    # นิ่งแล้ว -> สแกนใหม่

    def test_reset(self):
        self.p.scanned(self.stash, 0.2, 0.0)
        self.p.reset()
        self.p.glance(self.stash, 5.0)
        self.assertEqual(self.p.glance(self.stash, 5.5), SCAN)


def row(x, y, key, price=1.0, qty=1):
    entry = None if key is None else SimpleNamespace(divine_value=price, exalted_value=price * 100)
    return SimpleNamespace(line=SimpleNamespace(bbox=(x, y, 90, 18)), quantity=qty,
                           result=SimpleNamespace(entry=entry, key=key))


class TestRowsKey(unittest.TestCase):
    def test_small_jitter_same_key(self):
        a = rows_key([row(100, 200, "divine orb"), row(10, 10, None)])
        b = rows_key([row(101, 197, "divine orb")])
        self.assertTrue(same_rows(a, b))
        self.assertFalse(same_rows(a, None))

    def test_changes_detected(self):
        base = rows_key([row(100, 200, "divine orb")])
        for other in ([row(100, 260, "divine orb")],          # ย้ายที่
                      [row(100, 200, "chaos orb")],           # ของอื่น
                      [row(100, 200, "divine orb", 2.0)],     # ราคาชุดใหม่
                      [row(100, 200, "divine orb", qty=5)],   # จำนวนเปลี่ยน
                      [row(100, 200, "divine orb"), row(100, 240, "chaos orb")]):
            self.assertFalse(same_rows(base, rows_key(other)), other)


if __name__ == "__main__":
    unittest.main()
