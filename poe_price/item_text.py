"""แยกข้อความไอเทมที่เกมคัดลอกให้เมื่อกด Ctrl+C บนไอเทม (ฟีเจอร์ของเกมเอง).

ผู้เล่นเป็นคนกด Ctrl+C เอง — โปรแกรมแค่ "อ่าน" ข้อความใน clipboard มาแยก ไม่ส่งปุ่มเข้าเกม.
ข้อความแบบนี้ตรงเป๊ะกว่า OCR มาก: ได้ rarity, ชื่อ, base, จำนวนกอง, เลเวลเจม และ mod ครบ.

รูปแบบ (ภาษาอังกฤษ; แต่ละส่วนคั่นด้วย "--------"):

    Item Class: Gloves
    Rarity: Unique
    Treefingers                 <- ชื่อ (rare/unique ที่ identify แล้ว)
    Riveted Mitts               <- base
    --------
    Requirements: ...
    --------
    Item Level: 75
    --------
    +12% to Fire Resistance (implicit)
    --------
    Adds 3 to 5 Physical Damage <- explicit mod
    --------
    Corrupted

ฟังก์ชันบริสุทธิ์ทั้งหมด (stdlib ล้วน) ทดสอบ offline ได้. รองรับ Ctrl+Alt+C (advanced copy)
ด้วย: ข้ามบรรทัด "{ Prefix Modifier ... }" และตัดช่วงค่า "12(10-15)%" -> "12%".
แนวคิดการแยกส่วนอ้างอิงจาก poe2-mcp-server (sergeyklay, MIT) แต่เขียนใหม่ทั้งหมด.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

SEPARATOR = "--------"

# ป้ายท้าย mod ที่บอกชนิด (เกมพิมพ์ไว้ในวงเล็บท้ายบรรทัด)
_MOD_MARKER = re.compile(
    r"\s*\((implicit|rune|enchant|crafted|fractured|desecrated|augmented)\)\s*$", re.I
)
# ช่วงค่าของ advanced copy: "12(10-15)" -> "12"
_ROLL_RANGE = re.compile(r"(?<=\d)\((?:-?\d+(?:\.\d+)?)-(?:-?\d+(?:\.\d+)?)\)")
_STACK = re.compile(r"^Stack Size:\s*([\d,.\s]+)/")
_ITEM_LEVEL = re.compile(r"^Item Level:\s*(\d+)")
_GEM_LEVEL = re.compile(r"^Level:\s*(\d+)")
# บรรทัดคุณสมบัติแบบ "Quality: +20% (augmented)" — ฝั่งซ้ายไม่มีตัวเลข
_PROPERTY = re.compile(r"^[A-Za-z][A-Za-z' ]{0,40}:\s")
_FLAGS = {"Corrupted", "Unidentified", "Mirrored", "Split", "Unmodifiable"}
_RARITIES = {"Normal", "Magic", "Rare", "Unique", "Currency", "Gem"}


@dataclass(frozen=True, slots=True)
class ParsedItem:
    """ไอเทมหนึ่งชิ้นจากข้อความ Ctrl+C.

    - name:      ชื่อที่โชว์ (unique/rare = ชื่อเฉพาะ, magic = ชื่อเต็มรวม affix,
                 normal/currency/gem = ชื่อ base)
    - base_type: base (magic = ชื่อเต็มเหมือน name เพราะเกมรวมไว้บรรทัดเดียว)
    - mods:      explicit mod (ตัดป้าย/ช่วงค่าออกแล้ว) ตามลำดับในเกม
    - implicits: mod ที่มีป้าย (implicit)/(rune)/(enchant)/... (ตัดป้ายออกแล้ว)
    """

    item_class: str
    rarity: str
    name: str
    base_type: str
    stack: int = 1
    item_level: int | None = None
    gem_level: int | None = None
    mods: tuple[str, ...] = ()
    implicits: tuple[str, ...] = ()
    corrupted: bool = False
    unidentified: bool = False

    @property
    def is_tablet(self) -> bool:
        return "tablet" in self.item_class.lower() or self.base_type.lower().endswith("tablet")


def looks_like_item(text: str) -> bool:
    """ข้อความใน clipboard น่าจะเป็นไอเทมจากเกมไหม (เช็คถูก ๆ ก่อนแยกจริง)."""
    return text.lstrip().startswith("Item Class:")


def _sections(text: str) -> list[list[str]]:
    sections: list[list[str]] = [[]]
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw.strip()
        if line == SEPARATOR:
            sections.append([])
        elif line:
            sections[-1].append(line)
    return [s for s in sections if s]


def clean_mod(line: str) -> tuple[str, bool]:
    """ตัดป้ายท้าย/ช่วงค่าออกจาก mod. คืน (ข้อความ, มีป้าย implicit/rune/... ไหม)."""
    text = _ROLL_RANGE.sub("", line)
    marker = _MOD_MARKER.search(text)
    if marker and marker.group(1).lower() != "augmented":
        return text[: marker.start()].strip(), True
    return _MOD_MARKER.sub("", text).strip(), False


def _is_mod_line(line: str) -> bool:
    """บรรทัดนี้น่าจะเป็น mod (ไม่ใช่คุณสมบัติ/คำอธิบาย/flavour)."""
    if line in _FLAGS or line.startswith(("{", '"', "Requires", "Requirements")):
        return False
    if _PROPERTY.match(line):
        return False
    # ประโยคคำอธิบาย ("Right click to ...", "Can be used in ...") ลงท้ายด้วยจุด — mod ไม่ลงท้ายด้วยจุด
    return not line.endswith(".")


def parse_item_text(text: str) -> ParsedItem | None:
    """แยกข้อความ Ctrl+C -> ParsedItem. ไม่ใช่ไอเทม/รูปแบบไม่รู้จัก -> None."""
    if not looks_like_item(text):
        return None
    sections = _sections(text)
    header = sections[0]
    item_class = rarity = ""
    rest: list[str] = []
    for i, line in enumerate(header):
        if line.startswith("Item Class:"):
            item_class = line.split(":", 1)[1].strip()
        elif line.startswith("Rarity:"):
            rarity = line.split(":", 1)[1].strip()
            rest = header[i + 1:]
            break
    if rarity not in _RARITIES or not rest:
        return None

    if rarity in ("Rare", "Unique") and len(rest) >= 2:
        name, base = rest[0], rest[1]
    else:  # normal/magic/currency/gem หรือ rare/unique ที่ยังไม่ identify (มีแต่ base)
        name = base = rest[0]

    stack = 1
    item_level = gem_level = None
    mods: list[str] = []
    implicits: list[str] = []
    corrupted = unidentified = False
    seen_item_level = False
    is_gem = rarity == "Gem" or "gem" in item_class.lower()
    for section in sections[1:]:
        if section[0].startswith(('"', "Requirements", "Requires")):
            continue  # flavour text (ทั้งส่วน) / ส่วนความต้องการ (มี "Level: N" ที่ไม่ใช่เลเวลเจม)
        section_mods: list[str] = []
        for line in section:
            if line == "Corrupted":
                corrupted = True
            elif line == "Unidentified":
                unidentified = True
            elif (m := _STACK.match(line)):
                digits = re.sub(r"[^\d]", "", m.group(1))
                stack = max(1, int(digits)) if digits else 1
            elif (m := _ITEM_LEVEL.match(line)):
                item_level = int(m.group(1))
                seen_item_level = True
            elif is_gem and (m := _GEM_LEVEL.match(line)):
                gem_level = int(m.group(1))
            elif seen_item_level and _is_mod_line(line):
                section_mods.append(line)
        for line in section_mods:
            mod, tagged = clean_mod(line)
            (implicits if tagged else mods).append(mod)

    return ParsedItem(
        item_class=item_class, rarity=rarity, name=name, base_type=base,
        stack=stack, item_level=item_level, gem_level=gem_level,
        mods=tuple(mods), implicits=tuple(implicits),
        corrupted=corrupted, unidentified=unidentified,
    )
