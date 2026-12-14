"""Scan: จับภาพ -> OCR -> จับคู่ราคา. รวมทุกชิ้นเข้าด้วยกันเป็นฟีเจอร์เดียว.

แยกเป็น 2 ชั้น:
  - scan_lines(repo, ocr_result)  ฟังก์ชันบริสุทธิ์ (ทดสอบได้ด้วย fake OCR)
  - scan_region(...)              ห่อ capture + engine จริง

CLI:  python -m poe_price.scan [league] [--region L T W H]
"""

from __future__ import annotations

import math

import argparse
import re
import sys
from dataclasses import dataclass

from .matcher import MatchResult, pick_unique_variant, resolve
from .ocr.base import OcrEngine, OcrLine, OcrResult
from .repository import PriceRepository

# จำนวนนำหน้าชื่อ เช่น "5x Chaos Orb" / "3 Greater Vision Rune" -> แยกออกเป็น multiplier.
# token จำนวนยอมรับตัวที่ OCR มักอ่านเลขเพี้ยนด้วย (1->l/I/i/|, 0->O, 5->S, 8->B) เพราะ font
# ในเกมทำให้ "1x" กลายเป็น "lx" บ่อย ทำให้ตัดจำนวนไม่ออก -> ชื่อมี prefix เกิน -> match ไม่เจอ.
_QUANTITY = re.compile(r"^\s*([0-9lioIsSbB|]{1,3})\s*[x×]\s+(?=\D)", re.IGNORECASE)
_DIGIT_FIX = str.maketrans({
    "l": "1", "L": "1", "I": "1", "i": "1", "|": "1",
    "O": "0", "o": "0", "S": "5", "s": "5", "B": "8", "b": "8",
})


def parse_quantity(text: str) -> tuple[int, str]:
    """แยกจำนวนนำหน้าออกจากชื่อ. คืน (จำนวน, ชื่อที่เหลือ). ไม่มีจำนวน = 1.
    ทน OCR อ่านเลขเพี้ยน เช่น "lx Prismatic Alloy" -> (1, "Prismatic Alloy")."""
    m = _QUANTITY.match(text)
    if m:
        fixed = m.group(1).translate(_DIGIT_FIX)
        if fixed.isdigit():  # แปลงเป็นเลขได้จริงเท่านั้น ถึงนับเป็นจำนวน + ตัด prefix
            return max(1, int(fixed)), text[m.end():].strip()
    return 1, text.strip()


@dataclass(frozen=True, slots=True)
class ScanRow:
    """ผลของ OCR หนึ่งบรรทัด หลังจับคู่ราคาแล้ว."""

    line: OcrLine
    quantity: int
    result: MatchResult

    @property
    def matched(self) -> bool:
        return self.result.matched()

    @property
    def total_divine(self) -> float:
        return self.result.entry.divine_value * self.quantity if self.matched else 0.0

    @property
    def total_exalted(self) -> float:
        return self.result.entry.exalted_value * self.quantity if self.matched else 0.0

    @property
    def total_chaos(self) -> float:
        return self.result.entry.chaos_value * self.quantity if self.matched else 0.0

    def total(self, unit: str) -> float:
        """มูลค่ารวมตามหน่วยที่เลือก: 'divine' | 'exalted' | 'chaos'."""
        if unit == "exalted":
            return self.total_exalted
        if unit == "chaos":
            return self.total_chaos
        return self.total_divine

    def price_text(self, unit: str) -> str:
        """ข้อความราคาบนป้าย: "2x 5.6", ช่วง "0.17–0.46", ประมาณ "~0.32"."""
        return format_price(self.result, unit, self.quantity)


def entry_value(entry, unit: str) -> float:
    """ค่าของ PriceEntry ตามหน่วย 'divine' | 'exalted' | 'chaos'."""
    if unit == "exalted":
        return entry.exalted_value
    if unit == "chaos":
        return entry.chaos_value
    return entry.divine_value


def format_number(value: float, sig: int = 4) -> str:
    """ตัวเลขสั้น ๆ: ทศนิยมตาม sig แต่ค่าหลักพันขึ้นไปโชว์เป็นจำนวนเต็ม (ไม่ใช่ 1.949e+04)."""
    if abs(value) >= 10 ** sig:
        return f"{value:.0f}"
    if 0 < abs(value) < 1e-3:  # ของถูกมาก (เช่น 0.0000867 div) — ไม่เอา 8.67e-05
        digits = sig - 1 - math.floor(math.log10(abs(value)))
        return f"{value:.{digits}f}"
    return f"{value:.{sig}g}"


def format_price(result: MatchResult, unit: str, quantity: int = 1) -> str:
    """ราคาของ MatchResult เป็นข้อความสั้น ๆ (ไม่รวมชื่อหน่วย — overlay วาดไอคอนเอง)."""
    if result.entry is None:
        return "?"
    qty = f"{quantity}x " if quantity > 1 else ""
    low = entry_value(result.entry, unit) * quantity
    if result.high is not None:
        high = entry_value(result.high, unit) * quantity
        return f"{qty}{format_number(low, 3)}–{format_number(high, 3)}"
    mark = "~" if result.approx else ""
    return f"{qty}{mark}{format_number(low, 4)}"


def scan_lines(repo: PriceRepository, ocr: OcrResult) -> list[ScanRow]:
    """จับคู่ทุกบรรทัด OCR เข้ากับราคา (ฟังก์ชันบริสุทธิ์ — ไม่แตะหน้าจอ)."""
    rows: list[ScanRow] = []
    for line in ocr.lines:
        qty, name = parse_quantity(line.text)
        rows.append(ScanRow(line=line, quantity=qty, result=repo.match(name)))
    return _skip_tooltips(_pin_unique_bases(repo, rows))


def _skip_tooltips(rows: list[ScanRow]) -> list[ScanRow]:
    """ล้างผลของบรรทัดใน tooltip (ยกเว้นหัว) และบรรทัดที่ tooltip บัง/ตัดครึ่ง — ดู tooltip.py.
    ผลที่ล้างแล้วมี method "tooltip" (last_scan.txt บอกว่าข้ามเพราะอะไร)."""
    from .tooltip import hidden_lines

    hidden = hidden_lines([r.line for r in rows])
    if not hidden:
        return rows
    skipped = MatchResult(None, None, method="tooltip")
    return [ScanRow(line=r.line, quantity=r.quantity, result=skipped) if i in hidden else r
            for i, r in enumerate(rows)]


def _line_below(lines: list[OcrLine], i: int) -> int | None:
    """index ของบรรทัดที่อยู่ "ใต้" บรรทัด i ติดกัน (แบบหัว tooltip: ชื่อ แล้ว base) หรือ None."""
    x, y, w, h = lines[i].bbox
    cx, bottom = x + w / 2, y + h
    best, best_gap = None, h * 1.2
    for j, other in enumerate(lines):
        if j == i:
            continue
        ox, oy, ow, oh = other.bbox
        gap = oy - bottom
        if -h * 0.3 <= gap <= best_gap and abs((ox + ow / 2) - cx) <= max(w, ow) / 2:
            best, best_gap = j, gap
    return best


def _pin_unique_bases(repo: PriceRepository, rows: list[ScanRow]) -> list[ScanRow]:
    """unique ที่มีหลาย base: ถ้าบรรทัดถัดลงไปคือ base ของมัน (หัว tooltip / label ของ unique)
    -> ปักราคา variant นั้น แล้วล้างผลของบรรทัด base (กันโชว์ราคาซ้ำ เช่น tablet base)."""
    lines = [r.line for r in rows]
    uniques = repo.snapshot.uniques
    out = list(rows)
    for i, row in enumerate(rows):
        res = row.result
        if res.item is None or res.key not in uniques:
            continue
        j = _line_below(lines, i)
        if j is None:
            continue
        picked = pick_unique_variant(uniques[res.key], lines[j].text)
        if picked is None:
            continue
        pinned = resolve(repo.snapshot, res.key, base=lines[j].text)
        if pinned.item is not None:
            out[i] = ScanRow(line=row.line, quantity=row.quantity, result=pinned)
            out[j] = ScanRow(line=lines[j], quantity=1, result=MatchResult(None, None, method="base"))
    return out


def scan_region(
    repo: PriceRepository,
    engine: OcrEngine,
    region: tuple[int, int, int, int] | None = None,
) -> list[ScanRow]:
    """จับภาพ (region = (left, top, width, height) หรือ None = ทั้งจอ) -> OCR -> จับคู่ราคา."""
    from .capture import capture_region, capture_screen, set_dpi_aware

    set_dpi_aware()
    cap = capture_screen() if region is None else capture_region(*region)
    return scan_lines(repo, engine.recognize(cap))


def _main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass

    parser = argparse.ArgumentParser(prog="poe_price.scan", description="จับภาพหน้าจอ -> อ่านราคา PoE2")
    parser.add_argument("league", nargs="?", default="Conquerors of Wraeclast")
    parser.add_argument("--region", "-r", nargs=4, type=int, metavar=("L", "T", "W", "H"),
                        help="พื้นที่ที่จะจับ (ซ้าย บน กว้าง สูง). ไม่ใส่ = ทั้งจอ")
    parser.add_argument("--all", action="store_true", help="โชว์ทุกบรรทัดรวมที่จับคู่ไม่ได้")
    args = parser.parse_args(argv)

    print(f"ดึงราคา (league={args.league}) ...")
    repo = PriceRepository(league=args.league)
    if repo.fetch().item_count == 0:
        print("ดึงราคาไม่ได้ — เช็คชื่อลีก/อินเทอร์เน็ต", file=sys.stderr)
        return 1

    print("สร้าง OCR engine + จับภาพ ...")
    from .ocr import create_default_engine

    region = tuple(args.region) if args.region else None
    rows = scan_region(repo, create_default_engine(), region)

    shown = [r for r in rows if r.matched or args.all]
    if not shown:
        print("ไม่พบไอเทมที่มีราคาในภาพ (ลองเปิดหน้าต่าง currency/รางวัลในเกมก่อน)")
        return 0

    total_div = 0.0
    for r in sorted(shown, key=lambda r: r.line.center_y):
        x, y, _, _ = r.line.bbox
        if r.matched:
            e = r.result.entry
            qty = f"{r.quantity}x " if r.quantity > 1 else ""
            tag = "" if r.result.method == "exact" else f" [{r.result.method}]"
            if r.result.item is not None and r.result.item.base_type:
                tag += f" ({r.result.item.base_type})"
            if e.has_market_data:
                total_div += r.total_divine
                print(f"  @({int(x):>4},{int(y):>4})  {r.price_text('divine'):>9} div  "
                      f"{qty}{r.result.key}{tag}")
            else:
                print(f"  @({int(x):>4},{int(y):>4})  {'?':>9}      {qty}{r.result.key} (ไม่มีข้อมูลซื้อขาย)")
        else:
            mark = "?" if r.result.is_gem else "-"
            print(f"  @({int(x):>4},{int(y):>4})  {mark:>9}      {r.line.text!r}")

    print(f"\nรวมที่ตีราคาได้: {total_div:.4g} divine")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())


def timing_text(capture: float, ocr: float, match: float) -> str:
    """สรุปเวลาแต่ละขั้นของการสแกน (วินาที) เป็นบรรทัดเดียว พร้อมบอกขั้นที่ช้าสุด
    เช่น "เวลา: จับภาพ 0.04 s · OCR 0.31 s · จับคู่ราคา 0.05 s · รวม 0.40 s (ช้าสุด: OCR)"."""
    parts = (("จับภาพ", capture), ("OCR", ocr), ("จับคู่ราคา", match))
    slowest = max(parts, key=lambda p: p[1])[0]
    body = " · ".join(f"{name} {secs:.2f} s" for name, secs in parts)
    return f"เวลา: {body} · รวม {capture + ocr + match:.2f} s (ช้าสุด: {slowest})"
