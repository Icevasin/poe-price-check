"""สร้าง "ข้อความค้นหา" สำหรับช่องค้นหาใน stash/กระเป๋าของเกม (ไฮไลต์ waystone ที่ตรงเงื่อนไข).

ตรรกะล้วน ไม่แตะเกม/Tk — ผู้เล่นกดคัดลอกเอง แล้ววางในช่องค้นหาของเกมเอง (Ctrl+F ใน stash).
แนวคิดจาก saxe78/poe2pricer แต่เขียนใหม่เองทั้งหมด.

กติกาช่องค้นหาของเกม (ตามที่ชุมชนใช้กัน — ยังไม่ได้ลองกับ PoE2 1.0 เอง):
  - แยกคำด้วยช่องว่าง; คำในเครื่องหมายคำพูด "..." เก็บช่องว่างไว้ได้
  - ทุกคำต้องเจอ (AND); แต่ละคำเป็น regex ไม่สนตัวพิมพ์ใหญ่เล็ก เทียบกับแต่ละบรรทัดของไอเทม
  - ขึ้นต้นด้วย ! = ต้อง "ไม่" เจอ
  - ยาวได้ไม่เกิน 250 ตัวอักษร
รองรับเฉพาะเกมภาษาอังกฤษ (ชื่อบรรทัดเป็นภาษาอังกฤษ).
"""

from __future__ import annotations

from dataclasses import dataclass, field

MAX_LENGTH = 250
TIER_MIN, TIER_MAX = 1, 16

# ค่าบน waystone: key -> (ชื่อที่โชว์ในหน้าต่าง, คำค้นในเกม — ตัวพิมพ์เล็ก)
WAYSTONE_STATS: dict[str, tuple[str, str]] = {
    "item_rarity": ("Item Rarity", "item rarity"),
    "pack_size": ("Pack Size", "pack size"),
    "monster_rarity": ("Monster Rarity", "monster rarity"),
    "monster_effectiveness": ("Monster Effectiveness", "monster effectiveness"),
    "drop_chance": ("Waystone Drop Chance", "waystone drop chance"),
}


# ---- regex ของช่วงตัวเลข ------------------------------------------------------

def _digit(a: int, b: int) -> str:
    if a == b:
        return str(a)
    if a == 0 and b == 9:
        return r"\d"
    return f"[{a}-{b}]"


def _rest(k: int) -> str:
    return "" if k == 0 else (r"\d" if k == 1 else rf"\d{{{k}}}")


def _block(a: int, b: int, k: int) -> str:
    """หลักแรก a..b ตามด้วยตัวเลขอะไรก็ได้ k หลัก."""
    if a == 0 and b == 9:
        return _rest(k + 1)
    return _digit(a, b) + _rest(k)


def _same_len(lo: str, hi: str) -> list[str]:
    """regex (เป็นทางเลือกหลายอัน) ของเลขที่มีจำนวนหลักเท่ากัน lo..hi (สตริง)."""
    if len(lo) == 1:
        return [_digit(int(lo), int(hi))]
    k = len(lo) - 1
    a, b = int(lo[0]), int(hi[0])
    lo_zero, hi_nine = lo[1:] == "0" * k, hi[1:] == "9" * k
    if lo_zero and hi_nine:
        return [_block(a, b, k)]
    if a == b:
        return [lo[0] + p for p in _same_len(lo[1:], hi[1:])]
    out = [] if lo_zero else [lo[0] + p for p in _same_len(lo[1:], "9" * k)]
    first = a if lo_zero else a + 1   # หลักแรกที่ "เต็มช่วง" ได้
    last = b if hi_nine else b - 1
    if first <= last:
        out.append(_block(first, last, k))
    if not hi_nine:
        out += [hi[0] + p for p in _same_len("0" * k, hi[1:])]
    return out


def _join(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else "(" + "|".join(parts) + ")"


def range_regex(lo: int, hi: int) -> str:
    """regex ที่ตรงกับเลขจำนวนเต็ม (ไม่มี 0 นำหน้า) ตั้งแต่ lo ถึง hi พอดี."""
    if lo < 0 or hi < lo:
        raise ValueError(f"ช่วงไม่ถูกต้อง: {lo}..{hi}")
    parts: list[str] = []
    n = lo
    while n <= hi:
        top = min(hi, 10 ** len(str(n)) - 1)  # เลขที่ใหญ่สุดที่มีจำนวนหลักเท่า n
        parts += _same_len(str(n), str(top))
        n = top + 1
    return _join(parts)


def at_least(n: int) -> str:
    """regex ที่ตรงกับเลขจำนวนเต็ม (ไม่มี 0 นำหน้า) ที่ ≥ n."""
    if n <= 0:
        return r"\d+"
    digits = len(str(n))
    parts = _same_len(str(n), "9" * digits)
    parts.append(rf"[1-9]\d{{{digits},}}")
    return _join(parts)


# ---- ประกอบคำค้น ---------------------------------------------------------------

def quote(term: str) -> str:
    """ใส่เครื่องหมายคำพูดถ้าคำมีช่องว่าง (! ยังอยู่หน้าสุดในเครื่องหมายคำพูด)."""
    term = term.replace('"', "")
    return f'"{term}"' if " " in term else term


@dataclass
class WaystoneQuery:
    tier_min: int = TIER_MIN
    tier_max: int = TIER_MAX
    mins: dict[str, int] = field(default_factory=dict)  # key ใน WAYSTONE_STATS -> ขั้นต่ำ (%); 0 = ไม่สน
    corrupted: str = "any"                                # "any" | "yes" | "no"
    include: list[str] = field(default_factory=list)      # คำที่ต้องมี (เช่น ชื่อ mod)
    exclude: list[str] = field(default_factory=list)      # คำที่ห้ามมี (เช่น mod อันตราย)


@dataclass(frozen=True)
class SearchText:
    text: str
    warnings: tuple[str, ...]

    @property
    def too_long(self) -> bool:
        return len(self.text) > MAX_LENGTH


def _clean(term: str) -> str:
    return " ".join(term.replace('"', "").split()).lower()


def build_waystone(q: WaystoneQuery) -> SearchText:
    terms: list[str] = []
    warnings: list[str] = []
    lo, hi = sorted((max(TIER_MIN, q.tier_min), min(TIER_MAX, q.tier_max)))
    if (lo, hi) != (TIER_MIN, TIER_MAX):
        # "Waystone (Tier 15)" — ปิดท้ายด้วย \) กัน tier 1 ไปติด tier 15
        terms.append(quote(rf"tier {range_regex(lo, hi)}\)"))
    for key, (_label, search) in WAYSTONE_STATS.items():
        n = int(q.mins.get(key, 0) or 0)
        if n > 0:
            terms.append(quote(rf"{search}.*\+{at_least(n)}%"))
    if q.corrupted == "yes":
        terms.append("^corrupted$")
    elif q.corrupted == "no":
        terms.append("!^corrupted$")
    for t in q.include:
        t = _clean(t)
        if t:
            terms.append(quote(t))
    for t in q.exclude:
        t = _clean(t).lstrip("!")
        if t:
            terms.append(quote("!" + t))
    if not terms:
        terms.append(quote("tier"))  # ไม่มีเงื่อนไข = ไฮไลต์ waystone ทุกอัน
        warnings.append("ยังไม่ได้ตั้งเงื่อนไข — จะไฮไลต์ waystone ทุกอัน")
    text = " ".join(terms)
    if len(text) > MAX_LENGTH:
        warnings.append(f"ยาว {len(text)} ตัวอักษร เกิน {MAX_LENGTH} ที่เกมรับ — ลดเงื่อนไขลง")
    return SearchText(text, tuple(warnings))
