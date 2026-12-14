"""Data models สำหรับเก็บราคา."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class PriceEntry:
    """ราคาของไอเทมหนึ่งชิ้น.

    poe.ninja ตั้งราคาในสกุล "primary" ของลีกนั้น ๆ (softcore = divine,
    hardcore = exalted) เราจึงเก็บค่าทั้งสองสกุลไว้เลย เพื่อให้ฝั่งแสดงผล
    เลือกได้ว่าจะโชว์เป็น divine หรือ exalted (เวลาค่าน้อยกว่า 1 divine).

    เก็บราคาเป็น 3 สกุล (divine/exalted/chaos) เพื่อให้ผู้ใช้เลือกหน่วยแสดงผลได้ —
    คำนวณจาก primaryValue × อัตราใน core.rates ตอน parse.

    has_market_data = False หมายถึงไอเทมนี้ poe.ninja รู้จัก แต่ยังไม่มีข้อมูล
    การซื้อขาย — overlay จะได้โชว์ว่า "ไม่มีข้อมูล" แทนที่จะมองไม่เห็นไอเทม.

    ข้อมูลตลาด (จาก sparkline ของ poe.ninja; None = ไม่มีข้อมูล):
    - change_pct:    ราคาเปลี่ยนไปกี่ % ในช่วง change_days วันที่มีข้อมูล (สูงสุด 7 วัน)
    - change_days:   จำนวนวันที่ change_pct ครอบคลุม (ของใหม่/ลีกเพิ่งเปิดอาจน้อยกว่า 7)
    - volume_divine: ปริมาณซื้อขาย (เฉพาะ currency/exchange) คิดเป็น divine
    name = ชื่อแสดงผลจาก poe.ninja (key ใน snapshot เป็นชื่อที่ normalize แล้ว)
    trade_id = id ของ currency (poe.ninja ใช้ชุดเดียวกับ trade ของ GGG เช่น "alch") — ไว้ถาม Exchange
    pair = currency ที่แลกกับของนี้มากสุด ("exalted" / "divine" / "chaos") จาก poe.ninja
    """

    divine_value: float
    exalted_value: float
    chaos_value: float = 0.0
    has_market_data: bool = True
    change_pct: float | None = None
    change_days: int = 0
    volume_divine: float | None = None
    name: str = ""
    trade_id: str = ""
    pair: str | None = None


@dataclass(frozen=True, slots=True)
class ItemPrice:
    """ราคาของไอเทมแบบ "ชิ้น" จาก poe.ninja item overview (unique / tablet).

    ต่างจาก currency ตรงที่ชื่อเดียวมีได้หลายตัว — unique ชื่อเดียวกันอาจมีหลาย base
    (เช่น Treefingers บน Riveted Mitts vs Runemastered Riveted Mitts ราคาต่างกันเป็นร้อยเท่า)
    และ precursor tablet แยกราคาตาม rarity (variant = "Normal" | "Magic" | "Rare").

    listings = จำนวนของที่ลงขายบน poe.ninja — น้อย = ราคาเชื่อถือได้น้อย.
    """

    name: str
    base_type: str
    entry: PriceEntry
    listings: int = 0
    variant: str | None = None
    category: str = ""


@dataclass(frozen=True, slots=True)
class PriceSnapshot:
    """ภาพ snapshot ของราคาทั้งหมด ณ เวลาหนึ่ง.

    prices และ keys_by_length ถูกเผยแพร่พร้อมกันแบบ atomic เพื่อให้ผู้อ่าน
    (เช่น loop ของ OCR ในอนาคต) ไม่มีทางเห็น prices ใหม่คู่กับ index เก่า
    ระหว่างที่ background refresh กำลังทำงาน.

    - prices:         key (ชื่อ normalize แล้ว) -> PriceEntry
    - keys_by_length: ความยาวของ key -> รายชื่อ key ที่ยาวเท่านั้น
                      (เตรียมไว้ให้ fuzzy matcher ตอนทำ OCR ใช้ค้นเร็ว ๆ)
    - fetched_at:     epoch seconds ที่ดึงสำเร็จ (None = ยังไม่เคยดึง)
    - uniques:        ชื่อ unique (normalize แล้ว) -> ทุก variant ของชื่อนั้น (ต่าง base)
    - tablets:        base ของ precursor tablet (normalize แล้ว) -> {rarity -> ItemPrice}
    - unique_keys_by_length: แบบเดียวกับ keys_by_length แต่ของชื่อ unique (ให้ fuzzy ค้นเร็ว)
    """

    prices: dict[str, PriceEntry]
    keys_by_length: dict[int, list[str]]
    fetched_at: float | None = None
    uniques: dict[str, tuple[ItemPrice, ...]] = field(default_factory=dict)
    tablets: dict[str, dict[str, ItemPrice]] = field(default_factory=dict)
    unique_keys_by_length: dict[int, list[str]] = field(default_factory=dict)

    @property
    def item_count(self) -> int:
        """จำนวนราคาทั้งหมด (currency + unique ทุก variant + tablet ทุก rarity)."""
        return (len(self.prices)
                + sum(len(v) for v in self.uniques.values())
                + sum(len(v) for v in self.tablets.values()))
