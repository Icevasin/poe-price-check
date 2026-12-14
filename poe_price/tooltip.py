"""หา tooltip ของเกมจากบรรทัด OCR แล้วบอกว่าบรรทัดไหนไม่ควรตีราคา (ฟังก์ชันบริสุทธิ์).

ปัญหา: กด F9 ตอนมี tooltip ค้างบนจอ — ข้อความในตัว tooltip (mod, คำอธิบาย) อาจไปตรงกับชื่อ
ไอเทม และชื่อที่ tooltip บังไปครึ่งหนึ่ง ("Greater Essence of" ที่เหลือแค่ครึ่ง) อาจจับคู่ผิดตัว.

วิธี (ไม่ต้องใช้ภาพ ใช้แค่ผล OCR):
  1. หาบรรทัด "เครื่องหมาย" ที่มีแต่ใน tooltip ไอเทม เช่น "Stack Size: 3/20", "Requires: Level 30"
  2. ขยายเป็นกลุ่ม: บรรทัดที่ต่อกันในแนวตั้งและอยู่กึ่งกลางแนวเดียวกัน (ข้อความ tooltip จัดกลาง)
  3. กรอบของกลุ่ม = กรอบ tooltip. บรรทัดบนสุดของกลุ่มคือหัว tooltip (ชื่อไอเทม) — เก็บไว้
     เพราะราคาข้างหัว tooltip มีประโยชน์ (เห็นราคาของที่ชี้อยู่)
  4. ข้าม: บรรทัดอื่นในกลุ่ม, บรรทัดที่ทับกรอบ, และบรรทัดที่จบ/เริ่มชิดขอบกรอบพอดี
     (น่าจะถูก tooltip ตัดครึ่ง)

เป็นการเดาจากรูปแบบ — ถ้าไม่เจอเครื่องหมายเลย ไม่ข้ามอะไร (ทำงานเหมือนเดิมทุกอย่าง).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .ocr.base import OcrLine

# บรรทัดที่มีแต่ใน tooltip ของไอเทม (ภาษาอังกฤษ — ต้นบรรทัด, ไม่สนตัวพิมพ์)
_MARKER = re.compile(
    r"^\s*(stack size\s*:|requires\s*:|item level\s*:|quality\s*:|place into|right click|"
    r"can be used|corrupted\s*$|unidentified\s*$|sockets?\s*:|charm slots?\s*:|limited to\s*:)",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class Tooltip:
    box: tuple[float, float, float, float]  # x0, y0, x1, y1
    members: frozenset[int]                  # index ของบรรทัดในกลุ่ม
    header: int                              # index บรรทัดหัว (บนสุด)


def is_marker(text: str) -> bool:
    return bool(_MARKER.match(text))


def _wordy(text: str) -> bool:
    """เป็นข้อความจริง (มีตัวอักษร ≥ 3 ตัว) ไม่ใช่เศษ OCR จากไอคอน เช่น "&", "7"."""
    return sum(c.isalpha() for c in text) >= 3 and not is_marker(text)


def _edges(line: OcrLine) -> tuple[float, float, float, float]:
    x, y, w, h = line.bbox
    return x, y, x + w, y + h


def _grow(lines: list[OcrLine], start: int) -> set[int]:
    """รวมบรรทัดที่ต่อกันในแนวตั้งและกึ่งกลางตรงกับกลุ่ม (tooltip จัดข้อความกึ่งกลาง)."""
    group = {start}
    x0, y0, x1, y1 = _edges(lines[start])
    line_h = max(1.0, y1 - y0)
    changed = True
    while changed:
        changed = False
        cx = (x0 + x1) / 2
        for j, line in enumerate(lines):
            if j in group or not line.text.strip():
                continue
            a0, b0, a1, b1 = _edges(line)
            gap = max(b0 - y1, y0 - b1)  # ระยะห่างแนวตั้งจากกรอบกลุ่ม (ติดลบ = ซ้อนกัน)
            if gap > line_h * 1.6:
                continue
            width = max(x1 - x0, a1 - a0)
            if abs((a0 + a1) / 2 - cx) > width * 0.15 + line_h:
                continue
            group.add(j)
            x0, y0, x1, y1 = min(x0, a0), min(y0, b0), max(x1, a1), max(y1, b1)
            changed = True
    return group


def find_tooltips(lines: list[OcrLine]) -> list[Tooltip]:
    """กลุ่มบรรทัดที่น่าจะเป็น tooltip ไอเทม (มีบรรทัดเครื่องหมายอย่างน้อยหนึ่งบรรทัด)."""
    found: list[Tooltip] = []
    used: set[int] = set()
    for i, line in enumerate(lines):
        if i in used or not is_marker(line.text):
            continue
        group = _grow(lines, i)
        used |= group
        boxes = [_edges(lines[j]) for j in group]
        box = (min(b[0] for b in boxes), min(b[1] for b in boxes),
               max(b[2] for b in boxes), max(b[3] for b in boxes))
        # หัว = บรรทัดบนสุดที่เป็นข้อความจริง (ไอคอนบนแถบหัวมักถูก OCR เป็นเศษตัวอักษรที่อยู่สูงกว่า)
        named = [j for j in group if _wordy(lines[j].text)] or list(group)
        header = min(named, key=lambda j: lines[j].bbox[1])
        found.append(Tooltip(box=box, members=frozenset(group), header=header))
    return found


def hidden_lines(lines: list[OcrLine]) -> set[int]:
    """index ของบรรทัดที่ไม่ควรตีราคา เพราะอยู่ใน tooltip (ยกเว้นหัว) หรือถูก tooltip บัง/ตัด."""
    tips = find_tooltips(lines)
    if not tips:
        return set()
    hidden: set[int] = set()
    for tip in tips:
        hidden |= set(tip.members) - {tip.header}
    for i, line in enumerate(lines):
        if i in hidden or any(i in t.members for t in tips):
            continue
        a0, b0, a1, b1 = _edges(line)
        touch = max(12.0, (b1 - b0) * 0.8)
        for tip in tips:
            x0, y0, x1, y1 = tip.box
            if b1 <= y0 or b0 >= y1:  # คนละแถวกับ tooltip
                continue
            overlaps = a0 < x1 and a1 > x0
            cut_left = abs(a1 - x0) <= touch   # ชื่อจบชิดขอบซ้ายของ tooltip
            cut_right = abs(a0 - x1) <= touch  # ชื่อเริ่มชิดขอบขวาของ tooltip
            if overlaps or cut_left or cut_right:
                hidden.add(i)
                break
    return hidden
