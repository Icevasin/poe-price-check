"""smoke test ฝั่ง Windows/Tk สำหรับ CI (ไม่ใช่ unittest — เปิดหน้าต่างจริง เลยไม่ใส่ไว้ใน tests/).

ตรวจว่าโค้ด UI ที่ unittest แตะไม่ถึงยัง "รันได้จริง" บน Windows: สร้าง App (overlay Tk),
วาดราคาจากผลสแกน, popup ราคา Ctrl+C (รวมแถวราคาราย mod), อ่าน clipboard จริง,
เปิดหน้าตั้งค่า/วิธีใช้/ตลาด & เทรดสมมติ แล้วปิด. ไม่ยิงเน็ต (ใช้ราคาปลอมจาก tests/test_items.py)
และไม่ลงทะเบียนปุ่มลัด (ไม่เรียก App.run).

รัน:  python .github/ci_smoke.py   -> พิมพ์ "SMOKE OK" และ exit 0
"""

from __future__ import annotations

import os
import sys
import tempfile
from dataclasses import replace
from tkinter import TclError

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
# config ของ smoke test เขียนลงโฟลเดอร์ชั่วคราว ไม่ไปทับของจริง
os.environ["LOCALAPPDATA"] = tempfile.mkdtemp(prefix="poe-smoke-")

from poe_price.app import App  # noqa: E402
from poe_price.config import AppConfig, data_dir  # noqa: E402
from poe_price.item_text import parse_item_text  # noqa: E402
from poe_price.models import PriceEntry  # noqa: E402
from poe_price.ocr.base import OcrLine, OcrResult, OcrWord  # noqa: E402
from poe_price.paper import PaperBook  # noqa: E402
from poe_price.quote import ModQuote, quote_item  # noqa: E402
from poe_price.scan import scan_lines  # noqa: E402
from poe_price.settings import open_help, open_settings  # noqa: E402
from tests.test_item_text import MAGIC_TABLET, UNIQUE  # noqa: E402
from poe_price.repository import keys_by_len  # noqa: E402
from tests.test_items import _snapshot  # noqa: E402


def _line(text, x, y, w=160.0, h=20.0):
    return OcrLine(text=text, words=(OcrWord(text, x, y, w, h),))


def _count(canvas, tag="all") -> int:
    return len(canvas.find_withtag(tag))


def main() -> int:
    app = App(AppConfig())
    root = app.overlay.root
    canvas = app.overlay.canvas
    app.repo._snapshot = _snapshot()
    root.update()

    # 1) ราคาจากผลสแกน (unique ปักด้วยบรรทัด base, tablet ช่วงราคา, currency)
    ocr = OcrResult(lines=(
        _line("Treefingers", 100, 100),
        _line("Runemastered Riveted Mitts", 80, 122, w=200),
        _line("Delirium Tablet", 100, 300),
        _line("3x Divine Orb", 100, 400),
    ))
    app._last_rows = scan_lines(app.repo, ocr)
    app._render_rows()
    root.update()
    assert _count(canvas) > 0, "render rows วาดไม่ขึ้น"

    # 2) popup Ctrl+C + แถวราคาราย mod (มีทั้งรอ/ได้ราคา/หมายเหตุ)
    quote = quote_item(app.repo.snapshot, parse_item_text(MAGIC_TABLET))
    quote = replace(quote, mods=(ModQuote("ทั้งชิ้น", divine=0.5, listings=8),
                                 ModQuote("mod A"), ModQuote("mod B", note="ไม่มีของขาย")))
    app._quote = (quote, (300, 300))
    app._draw_quote()
    root.update()
    assert _count(canvas, "quote") > 0, "popup ไม่ขึ้น"
    app._cycle_currency()  # วาด popup ใหม่ตามหน่วยเงิน
    root.update()
    assert _count(canvas, "quote") > 0, "popup หายหลังสลับหน่วยเงิน"
    app._hide_quote()
    assert _count(canvas, "quote") == 0, "ซ่อน popup ไม่ได้"

    # 3) clipboard จริง: ใส่ข้อความไอเทม -> ให้แอปอ่านเหมือนผู้เล่นกด Ctrl+C
    try:
        from poe_price.clipboard import clipboard_sequence, cursor_pos

        before = clipboard_sequence()
        cursor_pos()
        root.clipboard_clear()
        root.clipboard_append(UNIQUE)
        root.update()
        if clipboard_sequence() == before:
            print("SKIP clipboard: sequence ไม่เปลี่ยน (runner ไม่มี clipboard?)")
        else:
            app._on_clipboard_change()
            root.update()
            assert app._quote is not None, "อ่าน clipboard แล้วไม่ตีราคา"
            assert app._quote[0].result.entry.divine_value == 60.0, "ปัก base ผิด"
    except TclError as exc:
        print(f"SKIP clipboard: {exc}")

    # 4) หน้าตั้งค่า + วิธีใช้
    saved = []
    win = open_settings(root, app.config, saved.append, on_refresh=lambda: None,
                        on_quit=lambda: None, leagues=["Conquerors of Wraeclast", "Standard"],
                        on_market=lambda: None)
    root.update()
    win.destroy()
    help_win = open_help(root)
    root.update()
    help_win.destroy()

    # 4b) หน้าค้นหา stash — กดคัดลอกแล้ว clipboard ต้องได้ข้อความค้นหา (และโหมด Ctrl+C ต้องไม่ตีราคามัน)
    from poe_price.search_window import open_search

    search_win = open_search(root)
    root.update()
    search_win.copy_button.invoke()
    root.update()
    try:
        copied = root.clipboard_get()
        assert copied.strip() == "tier", f"คัดลอกข้อความค้นหาไม่ได้: {copied[:40]!r}"
        assert parse_item_text(copied) is None, "ข้อความค้นหาถูกมองเป็นไอเทม"
    except TclError as exc:
        print(f"SKIP search clipboard: {exc}")
    search_win.destroy()

    # 4c) สแกนอัตโนมัติ: เปิด/ปิดได้ อ่านชื่อหน้าต่างหน้าสุดได้ (ไม่ OCR จริงในรอบนี้)
    from poe_price.capture import foreground_title

    assert isinstance(foreground_title(), str)
    app.config.auto_scan = True
    app._toggle()
    root.update()
    assert app._auto_on, "เปิดสแกนอัตโนมัติไม่ได้"
    app._toggle()
    root.update()
    assert not app._auto_on, "ปิดสแกนอัตโนมัติไม่ได้"
    app.config.auto_scan = False

    # 5) หน้าตลาด + เทรดสมมติ (ไฟล์ประวัติ/สมุดเทรดอยู่ใน LOCALAPPDATA ชั่วคราว)
    snap = app.repo.snapshot
    prices = dict(snap.prices)
    prices["orb of chance"] = PriceEntry(0.12, 12.0, 2.4, change_pct=50.0, change_days=3,
                                         volume_divine=700.0, name="Orb of Chance")
    app.repo._snapshot = replace(snap, prices=prices, keys_by_length=keys_by_len(prices))
    assert app.history.record(app.repo.league, app.repo.snapshot), "บันทึกประวัติไม่ได้"
    book = PaperBook(os.path.join(data_dir(), "paper_trades.json"))
    book.open(app.repo.snapshot, app.repo.league, "Orb of Chance", 50)
    app._open_market()
    root.update()
    market_win = app._market_win
    assert market_win is not None and market_win.winfo_exists(), "หน้าตลาดไม่ขึ้น"
    app._open_market()  # เปิดซ้ำ = ใช้หน้าต่างเดิม
    root.update()
    assert app._market_win is market_win, "เปิดหน้าตลาดซ้อน"
    market_win.destroy()

    app.overlay.destroy()
    print("SMOKE OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
