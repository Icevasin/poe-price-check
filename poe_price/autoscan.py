"""สแกนอัตโนมัติ (ตัวเลือก — ปิดเป็นค่าเริ่มต้น) — ตรรกะล้วน ไม่แตะ Windows/Tk ทดสอบ offline ได้.

แนวคิด (เรียนจาก saxe78/poe2pricer แต่เขียนเอง): "เหลือบดู" จอถี่ ๆ แบบถูก ๆ
(สุ่มค่าความสว่างเป็นตาราง ไม่ OCR) แล้วค่อย OCR ทั้งจอเมื่อ
  1) จอ "ต่างไปจากตอนสแกนล่าสุด" พอสมควร และ
  2) จอ "นิ่งแล้ว" (เหลือบสองครั้งติดกันแทบเหมือนกัน — กำลังเดิน/เลื่อนของอยู่ไม่สแกน) และ
  3) เว้นจากการสแกนครั้งก่อนนานพอ (อย่างน้อย MIN_GAP และ GAP_FACTOR เท่าของเวลาที่สแกนจริง)
ถ้าจอเปลี่ยน "เยอะ" (เปิด/ปิดหน้าต่าง, เดินไปที่อื่น) ป้ายเก่าจะถูกซ่อนทันที ไม่ค้างผิดที่.

ทั้งหมดนี้แค่ "จับภาพหน้าจอ" เหมือน F9 — ไม่ส่งปุ่ม/คลิกเข้าเกม ไม่อ่านหน่วยความจำเกม.
ค่าตัวเลขด้านล่างตั้งจากการคาดคะเน ยังไม่ได้จูนกับเกมจริง.
"""

from __future__ import annotations

from typing import Iterable

# ---- ค่าปรับจูน ---------------------------------------------------------------
STEP = 8               # สุ่มทุก ๆ 8 px ทั้งแนวตั้ง/แนวนอน (1920x1080 -> 240x135 จุด)
TOLERANCE = 18         # ความสว่างต่างกันเกินเท่านี้ (0-255) ถึงนับว่า "จุดนี้เปลี่ยน"
CHANGED_FRAC = 0.03    # ต่างจากตอนสแกนล่าสุดเกิน 3% ของจุด = มีอะไรเปลี่ยน -> ควรสแกนใหม่
STABLE_FRAC = 0.02     # เหลือบสองครั้งติดกันต่างไม่เกิน 2% = จอนิ่งแล้ว
HIDE_FRAC = 0.30       # ต่างจากตอนสแกนเกิน 30% = เปลี่ยนฉาก/ปิดหน้าต่าง -> ซ่อนป้ายเก่าทันที
REBASE_FRAC = 0.06     # เหลือบแรกหลังสแกน ต่างไม่เกินนี้ = แค่ป้ายของเราเอง -> ยึดเป็นภาพอ้างอิงใหม่
MIN_GAP = 1.5          # วินาทีขั้นต่ำระหว่างการสแกนเต็ม (OCR)
GAP_FACTOR = 4.0       # ... และไม่ถี่กว่า 4 เท่าของเวลาที่สแกนครั้งล่าสุดใช้ (เครื่องช้า = สแกนห่างขึ้น)
MIN_GLANCE = 0.5       # วินาทีขั้นต่ำระหว่างการเหลือบ
GLANCE_FACTOR = 5.0    # ... และไม่ถี่กว่า 5 เท่าของเวลาที่เหลือบหนึ่งครั้งใช้

SCAN = "scan"
HIDE = "hide"
WAIT = "wait"


def signature(pixels: bytes, width: int, height: int, step: int = STEP) -> bytes:
    """ลายเซ็นจอแบบถูก ๆ: ค่าสีเขียว (ใกล้เคียงความสว่าง) ของทุก ๆ `step` px จากภาพ BGRA top-down.
    ใช้การตัด bytes แบบมี step (ทำใน C) จึงเร็ว — จอ 1080p ราวไม่กี่ ms."""
    if width <= 0 or height <= 0:
        return b""
    stride = width * 4
    out = bytearray()
    for y in range(step // 2, height, step):
        start = y * stride + (step // 2) * 4 + 1  # +1 = ช่อง G ของ BGRA
        out += pixels[start:(y + 1) * stride:4 * step]
    return bytes(out)


def diff_fraction(a: bytes, b: bytes, tol: int = TOLERANCE) -> float:
    """สัดส่วนจุดที่ต่างกันเกิน tol (0.0-1.0). ขนาดไม่เท่ากัน (เปลี่ยนความละเอียดจอ) = ต่างหมด."""
    if len(a) != len(b) or not a:
        return 1.0
    changed = sum(1 for x, y in zip(a, b) if x - y > tol or y - x > tol)
    return changed / len(a)


def glance_interval(cost: float) -> float:
    """เว้นกี่วินาทีก่อนเหลือบครั้งถัดไป (cost = เวลาที่เหลือบครั้งล่าสุดใช้)."""
    return max(MIN_GLANCE, GLANCE_FACTOR * cost)


def is_game_title(title: str | None) -> bool:
    """หน้าต่างที่อยู่หน้าสุดเป็นเกม Path of Exile ไหม (ดูจากชื่อหน้าต่างอย่างเดียว)."""
    return bool(title) and title.strip().lower().startswith("path of exile")


class AutoScanPolicy:
    """ตัดสินใจทีละการเหลือบว่าจะ SCAN / HIDE / WAIT. ไม่มี thread/เวลาจริงข้างใน — ส่ง now เข้ามาเอง."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._base: bytes | None = None   # ลายเซ็นตอนสแกนล่าสุด (ภาพอ้างอิง)
        self._prev: bytes | None = None   # ลายเซ็นการเหลือบครั้งก่อน
        self._last_scan = float("-inf")
        self._cost = 0.0
        self._rebase = False
        self._hidden = True               # ยังไม่มีป้ายบนจอ

    def glance(self, sig: bytes, now: float) -> str:
        prev, self._prev = self._prev, sig
        if self._base is not None and self._rebase:
            # เหลือบแรกหลังสแกน: ถ้าต่างนิดเดียว น่าจะเป็นป้ายราคาของเราเองที่เพิ่งวาด -> ยึดเป็นภาพอ้างอิง
            self._rebase = False
            if diff_fraction(sig, self._base) <= REBASE_FRAC:
                self._base = sig
                return WAIT
        changed = 1.0 if self._base is None else diff_fraction(sig, self._base)
        if changed <= CHANGED_FRAC:
            return WAIT
        stable = prev is not None and diff_fraction(sig, prev) <= STABLE_FRAC
        if not stable:
            if changed > HIDE_FRAC and not self._hidden:
                self._hidden = True
                return HIDE
            return WAIT
        if now - self._last_scan < max(MIN_GAP, GAP_FACTOR * self._cost):
            return WAIT
        return SCAN

    def scanned(self, sig: bytes, cost: float, now: float) -> None:
        """บันทึกว่าเพิ่งสแกนเต็มด้วยภาพ sig (ใช้เวลา cost วินาที)."""
        self._base = sig
        self._last_scan = now
        self._cost = cost
        self._rebase = True
        self._hidden = False


JITTER_PX = 6          # ตำแหน่งบรรทัดขยับไม่เกินนี้ (OCR แกว่ง) ถือว่าที่เดิม


def rows_key(rows: Iterable) -> tuple:
    """สรุปผลสแกน (เฉพาะบรรทัดที่มีราคา) ไว้เทียบด้วย same_rows."""
    out = []
    for r in rows:
        entry = r.result.entry
        if entry is None:
            continue
        x, y, w, _h = r.line.bbox
        out.append((x, y, w, r.result.key, r.quantity, entry.divine_value, entry.exalted_value))
    return tuple(out)


def same_rows(a: tuple | None, b: tuple | None, jitter: float = JITTER_PX) -> bool:
    """ผลสองรอบ "เหมือนเดิม" ไหม (ของเดิม ที่เดิม ราคาเดิม) — เหมือน = ไม่ต้องวาดป้ายใหม่ (กันกะพริบ)."""
    if a is None or b is None or len(a) != len(b):
        return False
    for p, q in zip(a, b):
        if p[3:] != q[3:] or any(abs(i - j) > jitter for i, j in zip(p[:3], q[:3])):
            return False
    return True
