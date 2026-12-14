"""อ่านสถานะ clipboard + ตำแหน่งเมาส์ (Windows, ctypes) — "อ่านอย่างเดียว".

ใช้กับโหมด Ctrl+C: ผู้เล่นกด Ctrl+C บนไอเทมในเกมเอง (ฟีเจอร์ของเกม) แล้วโปรแกรม
เห็นว่า clipboard เปลี่ยน -> อ่านข้อความไปตีราคา. โปรแกรม **ไม่ส่งปุ่ม/ไม่จำลอง Ctrl+C**
และไม่เขียนอะไรลง clipboard.

- clipboard_sequence(): เลขที่ Windows เพิ่มทุกครั้งที่ clipboard เปลี่ยน — เช็คถูกมาก
  (ไม่ต้องเปิด clipboard) จึงวนเช็คได้บ่อย ๆ โดยไม่กวนโปรแกรมอื่น
- cursor_pos(): ตำแหน่งเมาส์ (พิกัดจอจริง เมื่อเรียก set_dpi_aware แล้ว) ไว้วาง popup ข้างไอเทม
ตัวข้อความอ่านผ่าน Tk (root.clipboard_get) บน Tk thread — ไม่ต้องเปิด clipboard เองที่นี่.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes

_user32 = ctypes.windll.user32
_user32.GetClipboardSequenceNumber.restype = wintypes.DWORD
_user32.GetClipboardSequenceNumber.argtypes = []


class _POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


_user32.GetCursorPos.argtypes = [ctypes.POINTER(_POINT)]
_user32.GetCursorPos.restype = wintypes.BOOL


def clipboard_sequence() -> int:
    """เลขลำดับการเปลี่ยนแปลงของ clipboard (เปลี่ยน = มีคนคัดลอกอะไรใหม่)."""
    return int(_user32.GetClipboardSequenceNumber())


def cursor_pos() -> tuple[int, int]:
    """ตำแหน่งเมาส์บนจอ (x, y)."""
    pt = _POINT()
    if not _user32.GetCursorPos(ctypes.byref(pt)):
        return (0, 0)
    return (pt.x, pt.y)
