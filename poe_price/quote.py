"""ตีราคาไอเทมจากข้อความ Ctrl+C (ParsedItem) — ใช้ราคาชุดเดียวกับ overlay (PriceSnapshot).

ต่างจากการจับคู่ OCR ตรงที่รู้ rarity/base/จำนวนกอง/เลเวลเจมแน่นอน จึงปักราคาได้เป๊ะกว่า:
  - currency / ของกอง  -> ราคา x จำนวนในกอง
  - uncut gem          -> ปักชนิด + เลเวล
  - unique             -> ปัก variant ด้วย base จริง; ยังไม่ identify -> ช่วงราคา unique ทุกตัวบน base นั้น
  - precursor tablet   -> ราคาตาม rarity จริง (Normal/Magic/Rare)
  - ของ rare/magic อื่น ๆ -> ยังตีราคาไม่ได้ (บอกเหตุผลใน note)

ฟังก์ชันบริสุทธิ์ (stdlib ล้วน) ทดสอบ offline ได้.
"""

from __future__ import annotations

from dataclasses import dataclass

from .item_text import ParsedItem
from .matcher import (
    MIN_RELIABLE_LISTINGS,
    MatchResult,
    pick_unique_variant,
    resolve,
    resolve_tablet,
)
from .models import PriceSnapshot
from .normalizer import normalize

_MISS = MatchResult(None, None, method="miss")


@dataclass(frozen=True, slots=True)
class ModQuote:
    """ราคาของ mod หนึ่งตัว (เติมโดย trade lookup — ดู trade.py). divine = None ยังไม่รู้/หาไม่เจอ."""

    text: str
    divine: float | None = None
    listings: int = 0
    note: str = ""


@dataclass(frozen=True, slots=True)
class Quote:
    """ผลตีราคาไอเทมหนึ่งชิ้น สำหรับโชว์ใน popup.

    - title:    ชื่อที่โชว์ (เช่น "Treefingers — Riveted Mitts")
    - result:   ราคา (entry/high/approx) แบบเดียวกับผลจับคู่ OCR
    - quantity: จำนวนในกอง (ราคารวม = ราคา x quantity)
    - notes:    หมายเหตุสั้น ๆ (corrupted, ยังไม่ identify, ยังไม่รองรับ ฯลฯ)
    - mods:     ราคาราย mod (ว่างไว้ก่อน — trade lookup เติมทีหลัง)
    """

    title: str
    result: MatchResult
    quantity: int = 1
    notes: tuple[str, ...] = ()
    mods: tuple[ModQuote, ...] = ()

    @property
    def priced(self) -> bool:
        return self.result.matched()


def market_line(result: MatchResult) -> str | None:
    """บรรทัดข้อมูลตลาดใต้ราคา เช่น "▲52% ใน 7 วัน · ลงขาย 473" (ไม่มีข้อมูลเลย -> None).
    ช่วงราคา (tablet ไม่รู้ rarity / unique ไม่ identify) ไม่โชว์ — ไม่รู้ว่าเป็นตัวไหน."""
    entry = result.entry
    if entry is None or result.high is not None:
        return None
    parts: list[str] = []
    if entry.change_pct is not None:
        pct = entry.change_pct
        arrow = "▲" if pct >= 0.5 else "▼" if pct <= -0.5 else "■"
        parts.append(f"{arrow}{abs(pct):.0f}% ใน {entry.change_days} วัน")
    if result.item is not None:
        parts.append(f"ลงขาย {result.item.listings}")
    elif entry.volume_divine is not None:
        parts.append(f"วอลุ่ม {entry.volume_divine:,.0f} div")
    return " · ".join(parts) or None


def _unique_on_base(snapshot: PriceSnapshot, base: str) -> MatchResult:
    """unique ที่ยังไม่ identify: เห็นแค่ base -> ช่วงราคาของ unique ทุกตัวที่ใช้ base นี้."""
    key = normalize(base)
    found = [it for variants in snapshot.uniques.values() for it in variants
             if normalize(it.base_type) == key]
    if not found:
        return _MISS
    found.sort(key=lambda it: it.entry.divine_value)
    low, high = found[0], found[-1]
    return MatchResult(key, low.entry, method="unique", approx=True, item=low,
                       high=high.entry if high is not low else None)


def _quote_unique(snapshot: PriceSnapshot, item: ParsedItem) -> tuple[MatchResult, list[str]]:
    if item.unidentified or item.name == item.base_type:
        result = _unique_on_base(snapshot, item.base_type)
        return result, ["ยังไม่ identify — ช่วงราคา unique บน base นี้"] if result.matched() else []
    variants = snapshot.uniques.get(normalize(item.name))
    if not variants:
        return _MISS, []
    picked = pick_unique_variant(variants, item.base_type)
    notes: list[str] = []
    if picked is None:  # base ไม่ตรงกับที่ poe.ninja มี -> ใช้ตัวที่ลงขายมากสุดแทน
        picked = pick_unique_variant(variants)
        notes.append(f"ไม่มีราคาบน base นี้ — ใช้ราคา {picked[0].base_type}")
    it, approx = picked
    if it.listings < MIN_RELIABLE_LISTINGS:
        notes.append(f"ลงขายแค่ {it.listings} ชิ้น — ราคาอาจคลาด")
    return MatchResult(normalize(item.name), it.entry, exact=True, method="unique",
                       approx=approx, item=it), notes


def _quote_tablet(snapshot: PriceSnapshot, item: ParsedItem) -> MatchResult:
    """precursor tablet: หา base จากชื่อ (magic รวม affix ไว้ในชื่อ) แล้วเลือกตาม rarity จริง."""
    key_text = normalize(item.base_type)
    for key, variants in snapshot.tablets.items():
        if key == key_text or f" {key} " in f" {key_text} ":
            it = variants.get(item.rarity)
            if it is not None:
                return MatchResult(key, it.entry, exact=True, method="tablet",
                                   approx=it.listings < MIN_RELIABLE_LISTINGS, item=it)
    found = resolve_tablet(snapshot, key_text)
    return found if found is not None else _MISS


def quote_item(snapshot: PriceSnapshot, item: ParsedItem) -> Quote:
    """ParsedItem -> Quote. คืน Quote เสมอ (ตีราคาไม่ได้ก็มี notes บอกเหตุผล)."""
    notes: list[str] = []
    quantity = 1
    title = item.name if item.name == item.base_type else f"{item.name} — {item.base_type}"

    if item.rarity == "Unique":
        result, extra = _quote_unique(snapshot, item)
        notes.extend(extra)
    elif item.is_tablet:
        result = _quote_tablet(snapshot, item)
        title = f"{item.name} ({item.rarity})"
    elif item.base_type.lower().startswith("uncut") and item.gem_level is not None:
        result = resolve(snapshot, f"{item.base_type} Level {item.gem_level}")
        title = f"{item.base_type} (Level {item.gem_level})"
    elif item.rarity in ("Currency", "Gem", "Normal"):
        result = resolve(snapshot, item.base_type)
        quantity = item.stack
    else:
        result = _MISS

    if not result.matched():
        if item.rarity in ("Rare", "Magic") and not item.is_tablet:
            notes.append("ของ rare/magic ทั่วไปยังตีราคาไม่ได้")
        else:
            notes.append("ไม่พบราคาบน poe.ninja")
    if item.corrupted and item.rarity == "Unique":
        notes.append("corrupted — ราคาที่โชว์เป็นของไม่ corrupted")

    return Quote(title=title, result=result, quantity=quantity, notes=tuple(notes))
