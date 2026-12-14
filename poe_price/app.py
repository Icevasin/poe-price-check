"""ตัวโปรแกรมหลัก — overlay เช็คราคา PoE2 แบบครบวงจร.

ผูกทุกชิ้นเข้าด้วยกัน:
  - PriceRepository  : ดึง/รีเฟรชราคาเบื้องหลัง
  - HotkeyListener   : F9 แสดง/ซ่อนราคา, F6 สลับหน่วยเงิน (สองปุ่มนี้เปลี่ยนได้ใน Settings),
                       F8 เปิดหน้าตั้งค่า, Ctrl+Alt+Q ออก
  - one-shot scan    : กด F9 = จับภาพ -> OCR -> จับคู่ราคา "ครั้งเดียว" แล้วค้างไว้ (ไม่วน = ไม่กะพริบ)
  - auto scan        : (ตัวเลือก ปิดไว้ก่อน) F9 = เปิด/ปิดโหมดเหลือบดูจอ -> สแกนใหม่เมื่อจอเปลี่ยนแล้วนิ่ง
  - Overlay (Tk)     : วาดราคาข้างขวาของแต่ละชิ้น
  - Ctrl+C mode      : ผู้เล่นกด Ctrl+C บนไอเทม (ฟีเจอร์ของเกม) -> อ่าน clipboard -> popup ราคาข้างเมาส์

threading: Tk อยู่ main thread เท่านั้น. hotkey/worker thread สื่อสารกลับ Tk
ผ่าน queue ที่ Tk คอยอ่านด้วย root.after — กัน race และไม่แตะ Tk ข้าม thread.

ความปลอดภัย: โปรแกรมแค่จับ "ภาพหน้าจอ" + อ่าน clipboard + คุยกับ poe.ninja ผ่าน HTTPS เท่านั้น
ไม่อ่าน/เขียนหน่วยความจำเกม ไม่ยิงคีย์/คลิกเข้าเกม ไม่ดักแพ็กเก็ต. ดู SECURITY.md
"""

from __future__ import annotations

import os
import queue
import threading
import time

from .config import AppConfig
from .hotkeys import MOD_ALT, MOD_CONTROL, HotkeyListener, key_name_to_vk
from .overlay import Overlay, OverlayItem

# id ปุ่มลัด
_HK_TOGGLE = 1
_HK_QUIT = 3
_HK_CURRENCY = 4
_HK_SETTINGS = 5
_VK_Q = 0x51
_VK_F8 = 0x77  # เปิดหน้า Settings (ปุ่มตายตัว)

# ลำดับหน่วยเงินที่สลับด้วยปุ่ม currency
_CURRENCIES = ("divine", "exalted", "chaos")


class App:
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        from .capture import set_dpi_aware
        from .repository import PriceRepository

        # สำคัญ: ตั้ง DPI aware "ก่อน" สร้าง Tk เสมอ ไม่งั้นบนจอ scale != 100%
        # พิกัด calibration/capture/overlay จะไม่ตรงกัน
        set_dpi_aware()
        self.repo = PriceRepository(league=config.league)
        # ประวัติราคาในเครื่อง (หน้าตลาด) — บันทึกทุกครั้งที่ได้ราคาชุดใหม่ (callback บน thread ของ repo)
        from .config import data_dir
        from .history import PriceHistory

        self.history = PriceHistory(os.path.join(data_dir(), "history"))
        self.repo.on_update(lambda snap: self.history.record(self.repo.league, snap))
        self._market_win = None
        self.overlay = Overlay(alpha=config.window_alpha)
        self.queue: queue.Queue = queue.Queue()
        self._engine = None
        self._hotkeys: HotkeyListener | None = None
        self._running = True
        self._showing = False       # กำลังโชว์ราคาค้างอยู่ไหม (one-shot toggle)
        self._busy = False          # กำลังสแกนอยู่ (กันกดซ้อน)
        self._last_rows = None       # ผลสแกนล่าสุด (re-render ตอนสลับหน่วยเงินโดยไม่ต้องสแกนใหม่)
        self._leagues: list[str] | None = None  # รายชื่อลีกจาก poe.ninja (None = ยังดึงไม่ได้ -> ใช้ fallback)
        # โหมด Ctrl+C: เลข sequence ของ clipboard ล่าสุดที่เห็น + popup ที่โชว์อยู่
        self._clip_seq: int | None = None
        self._quote = None              # (Quote, (x, y)) ที่โชว์อยู่ — วาดใหม่ตอนสลับหน่วยเงิน
        self._quote_hide = None         # id ของ root.after ที่จะซ่อน popup
        self._quote_token = 0           # เพิ่มทุกครั้งที่กด Ctrl+C — ผล trade ของชิ้นเก่าจะถูกทิ้ง
        self._trade = None              # TradeClient (สร้างเมื่อใช้ครั้งแรก; เก็บ cache/rate limit ไว้)
        # สแกนอัตโนมัติ — _auto_policy/_auto_key/_auto_paused ใช้บน worker thread เท่านั้น
        # (worker รันทีละตัวเพราะมี _busy กัน) ส่วน _auto_on/_auto_gen ใช้บน Tk thread
        self._auto_on = False
        self._auto_gen = 0              # เพิ่มทุกครั้งที่เปิด/ปิด — ผลของรอบเก่าจะถูกทิ้ง
        self._auto_policy = None
        self._auto_key = None
        self._auto_paused = False
        self._auto_glance = 0.5         # วินาทีถึงการเหลือบครั้งถัดไป (ปรับตามความเร็วเครื่อง)

    # ---- lifecycle ---------------------------------------------------------

    def run(self) -> None:
        self._start_hotkeys()
        # ดึงราคาครั้งแรกแบบ background (ไม่บล็อกหน้าจอ) + บอกสถานะจริงว่าได้/ไม่ได้
        # เดิมดึงแบบบล็อกก่อนเปิดจอ + ขึ้น "พร้อม" เสมอ ทำให้ถ้าดึงพลาดผู้ใช้ไม่รู้ ต้องไปกด refresh เอง
        self._status(f"กำลังดึงราคาครั้งแรก ({self.config.league})… รอสักครู่")
        self.overlay.root.after(50, self._poll)
        self.overlay.root.after(150, lambda: threading.Thread(target=self._initial_fetch, daemon=True).start())
        self.overlay.root.after(300, self._poll_clipboard)
        self.overlay.root.mainloop()

    def _initial_fetch(self) -> None:
        """ดึงราคาครั้งแรก + ตั้ง auto-refresh (ตามรอบ cache ของ poe.ninja). รายงานผลจริงผ่าน status."""
        # ดึงรายชื่อลีก "ก่อน" ราคา — ถ้าลีกใน config ปิดไปแล้ว จะได้ย้ายลีกก่อนดึงราคาลีกเก่าทิ้งเปล่า ๆ
        c = self.config
        migrated = self._fetch_leagues_and_migrate(c.league)
        note = ""
        if migrated:
            # ตั้ง repo จากตรงนี้เลย (ยังไม่เริ่ม auto-refresh) — config จะถูกอัปเดตบน Tk thread
            self.repo.league = migrated[1]
            note = f" · ลีก {migrated[0]} ปิดแล้ว ย้ายไป {migrated[1]} ให้อัตโนมัติ"
        self.repo.start_auto_refresh()
        n = self.repo.item_count
        if n > 0:
            self.queue.put(("status", f"พร้อม! ได้ราคา {n} รายการ — {c.toggle_key} แสดง/ซ่อน · "
                                       f"{c.currency_key} หน่วยเงิน · F8 ตั้งค่า{note}"))
        else:
            self.queue.put(("status", "ดึงราคาไม่ได้ (เช็คเน็ต/ชื่อลีก) — กด F8 → 'ดึงราคาใหม่ตอนนี้'"))

    def _fetch_leagues_and_migrate(self, league: str) -> tuple[str, str] | None:
        """(รันบน background thread) ดึงรายชื่อลีกไปเติมดรอปดาวน์ใน Settings และเช็คว่า
        ลีก `league` ปิดไปแล้วไหม. ถ้าปิด -> ส่ง "league_migrated" ให้ Tk thread อัปเดต config
        แล้วคืน (ลีกเก่า, ลีกใหม่); ไม่งั้นคืน None. ดึงพลาดได้ไม่เป็นไร (มี fallback)."""
        from .client import PriceFetchError, fetch_league_index, pick_migration

        try:
            current, old = fetch_league_index()
        except PriceFetchError:
            return None
        self.queue.put(("leagues", current))
        target = pick_migration(league, current, old)
        if target is None:
            return None
        print(f"[App] ลีก {league} ปิดแล้ว -> ย้ายไป {target}")
        self.queue.put(("league_migrated", (league, target)))
        return league, target

    def _start_hotkeys(self) -> None:
        """สร้าง+เริ่ม HotkeyListener จากปุ่มใน config (เรียกซ้ำได้ตอนเปลี่ยนปุ่ม)."""
        if self._hotkeys is not None:
            self._hotkeys.stop()
            self._hotkeys.join(timeout=1.5)  # รอให้ตัวเก่าปล่อยปุ่มก่อน กันชนกับปุ่มเดิม
        c = self.config
        # ลงทะเบียน "ทางออกฉุกเฉิน" (เปิด Settings = F8, ออก = Ctrl+Alt+Q) ก่อนเสมอ —
        # ถ้าผู้ใช้เผลอตั้งปุ่มอื่นชน F8 ตัวที่ลงก่อนจะชนะ -> ยังเปิด Settings ไปแก้ได้
        self._hotkeys = HotkeyListener({
            _HK_SETTINGS: (0, _VK_F8, lambda: self.queue.put(("settings", None))),
            _HK_QUIT: (MOD_CONTROL | MOD_ALT, _VK_Q, lambda: self.queue.put(("quit", None))),
            _HK_TOGGLE: (0, key_name_to_vk(c.toggle_key, 0x78),
                         lambda: self.queue.put(("toggle", None))),
            _HK_CURRENCY: (0, key_name_to_vk(c.currency_key, 0x75),
                           lambda: self.queue.put(("currency", None))),
        })
        self._hotkeys.start()
        # ถ้าจองปุ่มไหนไม่ได้ (โปรแกรมอื่นจองไว้) เตือนผู้ใช้ แทนที่จะเงียบแล้วปุ่มตาย
        self.overlay.root.after(900, self._warn_failed_hotkeys)

    def _warn_failed_hotkeys(self) -> None:
        hk = self._hotkeys
        if hk is None or not hk.wait_ready(0):
            return
        names = {
            _HK_TOGGLE: self.config.toggle_key, _HK_CURRENCY: self.config.currency_key,
            _HK_SETTINGS: "F8", _HK_QUIT: "Ctrl+Alt+Q",
        }
        bad = [names.get(i, str(i)) for i in sorted(hk.failed)]
        if bad:
            self._status("ปุ่มลัดถูกโปรแกรมอื่นใช้อยู่: " + ", ".join(bad)
                         + " — ปิดโปรแกรมที่เปิดซ้อน/แอปอื่น หรือเปลี่ยนปุ่มใน F8")

    def stop(self) -> None:
        self._running = False
        self.repo.stop()
        if self._hotkeys:
            self._hotkeys.stop()
            # รอให้ thread ปุ่มลัด "ถอนทะเบียนปุ่ม (UnregisterHotKey)" ให้เสร็จก่อน —
            # ไม่งั้นปุ่ม global อาจค้างถูกจองไว้ ทำให้เปิดรอบหน้าจองปุ่มไม่ได้/ปิดไม่ได้
            self._hotkeys.join(timeout=1.5)
        self.overlay.destroy()

    # ---- queue pump (รันบน Tk thread) -------------------------------------

    def _poll(self) -> None:
        try:
            while True:
                action, payload = self.queue.get_nowait()
                if action == "toggle":
                    self._toggle()
                elif action == "currency":
                    self._cycle_currency()
                elif action == "settings":
                    self._open_settings()
                elif action == "quit":
                    self.stop()
                    return
                elif action == "show":
                    # ผลสแกนกลับมาแล้ว — วาดค้างไว้ (one-shot ไม่วน = ไม่กะพริบเลย)
                    self._busy = False
                    self._last_rows = payload
                    self._render_rows()
                    self._showing = True
                elif action == "auto":
                    self._on_auto_result(*payload)
                elif action == "status":
                    self._status(payload)
                elif action == "leagues":
                    self._leagues = payload
                elif action == "league_migrated":
                    self._apply_league_migration(*payload)
                elif action == "quote_mods":
                    token, rows = payload
                    if self._quote is not None and token == self._quote_token:
                        from dataclasses import replace

                        quote, pos = self._quote
                        self._quote = (replace(quote, mods=rows), pos)
                        self._draw_quote()
        except queue.Empty:
            pass
        if self._running:
            self.overlay.root.after(50, self._poll)

    # ---- actions -----------------------------------------------------------

    def _toggle(self) -> None:
        if self.config.auto_scan or self._auto_on:
            self._set_auto(not self._auto_on)
            return
        # toggle one-shot: โชว์อยู่ -> ซ่อน. ไม่งั้น -> สแกนทั้งจอ "ครั้งเดียว" แล้วค้างไว้ (ไม่วน = ไม่กะพริบ)
        if self._showing:
            self.overlay.clear()
            self._showing = False
            self._status(f"ซ่อนแล้ว ({self.config.currency}) — {self.config.toggle_key} แสดงราคา")
            return
        if self._busy:
            return
        self._busy = True
        self._status("กำลังอ่าน…")
        threading.Thread(target=self._scan_once, daemon=True).start()

    def _cycle_currency(self) -> None:
        cur = self.config.currency if self.config.currency in _CURRENCIES else "divine"
        self.config.currency = _CURRENCIES[(_CURRENCIES.index(cur) + 1) % len(_CURRENCIES)]
        self.config.save()
        if self._showing and self._last_rows is not None:
            self._render_rows()  # วาดใหม่จากผลเดิม ไม่ต้องสแกนใหม่
        if self._quote is not None:
            self._draw_quote()
        self._status(f"หน่วยเงิน: {self.config.currency} — {self.config.currency_key} สลับ")

    # ---- โหมด Ctrl+C (อ่าน clipboard) ---------------------------------------

    _QUOTE_SECONDS = 10  # popup ราคาค้างกี่วินาที

    def _poll_clipboard(self) -> None:
        """(Tk thread) เช็คว่า clipboard เปลี่ยนไหม ทุก 250ms — เช็คแค่เลข sequence (ถูกมาก)
        อ่านข้อความจริงเฉพาะตอนเปลี่ยน. ครั้งแรกแค่จำเลขไว้ (ไม่ตีราคาของที่ค้างใน clipboard)."""
        try:
            from .clipboard import clipboard_sequence

            seq = clipboard_sequence()
            if self._clip_seq is not None and seq != self._clip_seq and self.config.clipboard_watch:
                self._on_clipboard_change()
            self._clip_seq = seq
        except Exception as exc:  # อย่าให้ loop นี้ตาย
            print(f"[App] clipboard: {exc}")
        if self._running:
            self.overlay.root.after(250, self._poll_clipboard)

    def _on_clipboard_change(self) -> None:
        from tkinter import TclError

        from .clipboard import cursor_pos
        from .item_text import looks_like_item, parse_item_text
        from .quote import quote_item

        try:
            text = self.overlay.root.clipboard_get()
        except TclError:
            return  # clipboard ไม่ใช่ข้อความ (รูป/ไฟล์) — ไม่สนใจ
        if not looks_like_item(text):
            return  # ไม่ใช่ไอเทมจากเกม — ไม่เก็บ ไม่ log เนื้อหา
        item = parse_item_text(text)
        if item is None:
            return
        quote = quote_item(self.repo.snapshot, item)
        self._quote_token += 1
        if (self.config.trade_lookup and item.is_tablet and item.mods
                and item.rarity in ("Magic", "Rare")):
            from dataclasses import replace

            from .quote import ModQuote
            from .trade import WHOLE_ITEM_LABEL

            placeholders = (ModQuote(WHOLE_ITEM_LABEL),) + tuple(ModQuote(m) for m in item.mods)
            quote = replace(quote, mods=placeholders)
            token = self._quote_token
            self._get_trade()  # สร้างบน Tk thread ที่เดียว (worker หลายตัวใช้ร่วมกัน)
            threading.Thread(target=self._trade_lookup, args=(token, item), daemon=True).start()
        self._quote = (quote, cursor_pos())
        self._draw_quote()

    def _trade_lookup(self, token: int, item) -> None:
        """(worker thread) ถามราคาราย mod ของ tablet แล้วส่งผลกลับ Tk ผ่าน queue ทีละขั้น."""
        from .trade import tablet_mod_quotes

        try:
            tablet_mod_quotes(
                self._trade, self.repo.league, item, self.repo.snapshot,
                on_update=lambda rows: self.queue.put(("quote_mods", (token, rows))),
                # กด Ctrl+C ชิ้นใหม่ / popup ปิดไปแล้ว -> เลิกถาม (ไม่เปลือง rate limit)
                should_stop=lambda: token != self._quote_token or self._quote is None,
            )
        except Exception as exc:  # อย่าให้ worker ตายเงียบ
            print(f"[App] trade lookup: {exc}")

    def _draw_quote(self) -> None:
        from .quote import market_line
        from .scan import format_price

        quote, (x, y) = self._quote
        unit = self.config.currency
        price = format_price(quote.result, unit, quote.quantity) if quote.priced else ""
        color = "#e8d9a8" if (quote.result.approx or quote.result.high) else "#ffd56b"
        mods = [(m.text, self._mod_price_text(m)) for m in quote.mods]
        market = market_line(quote.result) if quote.priced else None
        self.overlay.draw_quote_panel(quote.title, price, unit if price else None,
                                      list(quote.notes), mods, x, y, price_color=color,
                                      market=market)
        if self._quote_hide is not None:
            self.overlay.root.after_cancel(self._quote_hide)
        # ยังรอราคาราย mod อยู่ -> ค้างนานขึ้น (trade อาจต้องรอ rate limit)
        loading = any(m.divine is None and not m.note for m in quote.mods)
        seconds = self._QUOTE_SECONDS * (3 if loading else 1)
        self._quote_hide = self.overlay.root.after(seconds * 1000, self._hide_quote)

    def _mod_price_text(self, mod) -> str:
        """ราคาราย mod ตามหน่วยที่เลือก + จำนวนรายการที่ใช้คิด เช่น "32 ex (10)"."""
        from .scan import format_number

        if mod.note:
            return mod.note
        if mod.divine is None:
            return "…"
        unit = self.config.currency
        value = mod.divine
        divine = self.repo.snapshot.prices.get("divine orb")
        if unit != "divine" and divine is not None:
            value *= divine.exalted_value if unit == "exalted" else divine.chaos_value
        else:
            unit = "divine"
        short = {"divine": "div", "exalted": "ex", "chaos": "c"}[unit]
        return f"{format_number(value, 3)} {short} ({mod.listings})"

    def _hide_quote(self) -> None:
        self._quote_hide = None
        self._quote = None
        self.overlay.clear_quote()

    # ---- settings ----------------------------------------------------------

    def _open_settings(self) -> None:
        from .settings import open_settings

        open_settings(self.overlay.root, self.config, self._apply_settings,
                      self._refresh_now, lambda: self.queue.put(("quit", None)),
                      leagues=self._leagues, on_market=self._open_market)

    def _open_market(self) -> None:
        """หน้าต่างตลาด & เทรดสมมติ (เปิดซ้ำ = ดึงหน้าต่างเดิมขึ้นมา)."""
        from .config import data_dir
        from .market_window import open_market
        from .paper import PaperBook

        win = self._market_win
        if win is not None and win.winfo_exists():
            win.deiconify()
            win.lift()
            win.focus_force()
            return
        book = PaperBook(os.path.join(data_dir(), "paper_trades.json"))
        self._market_win = open_market(self.overlay.root, self.repo, self.history, book,
                                       self.config.currency, get_trade=self._get_trade,
                                       trade_enabled=lambda: self.config.trade_lookup)

    def _get_trade(self):
        """TradeClient ตัวเดียวทั้งแอป (rate limit/cache ร่วมกัน) — สร้างบน Tk thread เท่านั้น."""
        if self._trade is None:
            from .trade import TradeClient

            self._trade = TradeClient()
        return self._trade

    def _apply_settings(self, new: dict) -> None:
        c = self.config
        league_changed = new["league"] != c.league
        keys_changed = (
            new["toggle_key"] != c.toggle_key or new["currency_key"] != c.currency_key
        )
        c.league = new["league"]
        c.currency = new["currency"]
        c.toggle_key = new["toggle_key"]
        c.currency_key = new["currency_key"]
        c.window_alpha = new["window_alpha"]
        c.clipboard_watch = new.get("clipboard_watch", c.clipboard_watch)
        c.trade_lookup = new.get("trade_lookup", c.trade_lookup)
        c.auto_scan = new.get("auto_scan", c.auto_scan)
        c.save()
        if not c.auto_scan and self._auto_on:
            self._set_auto(False)

        self.overlay.set_alpha(c.window_alpha)
        if keys_changed:
            self._start_hotkeys()  # ลงทะเบียนปุ่มใหม่
        if league_changed:
            self.repo.league = c.league
            self._refresh_now()
        elif self._showing and self._last_rows is not None:
            self._render_rows()  # อัปเดตหน่วยเงินที่อาจเปลี่ยน
        else:
            self._status(f"บันทึกการตั้งค่าแล้ว ({c.currency})")

    def _apply_league_migration(self, old: str, new: str) -> None:
        """(Tk thread) ย้ายลีกที่ปิดแล้วไปลีกปัจจุบัน + บันทึก config."""
        if self.config.league != old:
            return  # ผู้ใช้เปลี่ยนลีกเองไปแล้วระหว่างนั้น — ไม่ทับ
        self.config.league = new
        self.config.save()
        if self.repo.league != new:
            # มาจากรอบ refresh (ราคาที่ได้ยังเป็นของลีกเก่า) — ดึงลีกใหม่ทันที
            self.repo.league = new
            self._refresh_now()

    def _refresh_now(self) -> None:
        """ดึงราคาใหม่จาก poe.ninja ทันที (ไม่ต้องรอรอบ auto-refresh). เรียกจากปุ่มใน Settings."""
        self._status(f"กำลังดึงราคาลีก {self.config.league} ใหม่…")
        threading.Thread(target=self._refetch, daemon=True).start()

    def _refetch(self) -> None:
        try:
            snap = self.repo.fetch()
            self.queue.put(("status", f"ดึงราคาใหม่แล้ว ({snap.item_count} รายการ) — "
                                       f"{self.config.toggle_key} แสดงราคา"))
        except Exception as exc:
            self.queue.put(("status", f"ดึงราคาไม่ได้: {exc}"))
        # ถ้าตอนเปิดโปรแกรมดึงรายชื่อลีกพลาด (เน็ตล่มชั่วคราว) ลองใหม่ตอนกด refresh
        # (รวมถึงเช็คย้ายลีกที่ปิดแล้วด้วย)
        if self._leagues is None:
            self._fetch_leagues_and_migrate(self.repo.league)

    # ---- สแกนอัตโนมัติ (ตัวเลือก) ---------------------------------------------

    def _set_auto(self, on: bool) -> None:
        """(Tk thread) เปิด/ปิดโหมดสแกนอัตโนมัติ."""
        self._auto_gen += 1
        self._auto_on = on
        if on:
            from .autoscan import AutoScanPolicy

            self._auto_policy = AutoScanPolicy()
            self._auto_key = None
            self._auto_paused = False
            self._status(f"สแกนอัตโนมัติ: เปิด — รอจอนิ่ง… ({self.config.toggle_key} ปิด)")
            self.overlay.root.after(50, lambda g=self._auto_gen: self._auto_tick(g))
        else:
            self.overlay.clear_labels()
            self._showing = False
            self._status(f"สแกนอัตโนมัติ: ปิด — {self.config.toggle_key} เปิดใหม่")

    def _auto_tick(self, gen: int) -> None:
        """(Tk thread) ถึงเวลาเหลือบดูจอ — ส่งงานให้ worker ถ้าไม่มีงานค้างอยู่."""
        if not self._running or not self._auto_on or gen != self._auto_gen:
            return
        if not self._busy:
            self._busy = True
            threading.Thread(target=self._auto_worker, args=(gen,), daemon=True).start()
        self.overlay.root.after(int(self._auto_glance * 1000), lambda: self._auto_tick(gen))

    def _auto_worker(self, gen: int) -> None:
        """(worker thread) เหลือบดูจอหนึ่งครั้ง; สแกนเต็มเฉพาะเมื่อ policy บอกให้สแกน.
        ส่งผลกลับเป็น ("auto", (gen, kind, rows, message)) เสมอ — Tk thread จะปลด _busy."""
        from .autoscan import HIDE, SCAN, glance_interval, is_game_title, rows_key, same_rows, signature

        def done(kind, rows=None, message=None):
            self.queue.put(("auto", (gen, kind, rows, message)))

        policy = self._auto_policy
        try:
            from .capture import capture_screen, foreground_title

            if not is_game_title(foreground_title()):
                if not self._auto_paused:
                    self._auto_paused = True
                    self._auto_key = None
                    policy.reset()
                    return done("hide", message="สแกนอัตโนมัติ: พักไว้ (เกมไม่ได้อยู่หน้าสุด)")
                return done("idle")
            if self._auto_paused:
                self._auto_paused = False
                done_msg = "สแกนอัตโนมัติ: กลับมาทำงาน"
            else:
                done_msg = None

            t0 = time.perf_counter()
            image = capture_screen()
            sig = signature(image.pixels, image.width, image.height)
            t1 = time.perf_counter()
            self._auto_glance = glance_interval(t1 - t0)
            decision = policy.glance(sig, t1)
            if decision == HIDE:
                self._auto_key = None
                return done("hide", message=done_msg)
            if decision != SCAN:
                return done("idle", message=done_msg)

            if self._engine is None:
                from .ocr import create_default_engine

                self._engine = create_default_engine()
            from .scan import scan_lines

            ocr = self._engine.recognize(image)
            t2 = time.perf_counter()
            rows = scan_lines(self.repo, ocr)
            t3 = time.perf_counter()
            policy.scanned(sig, t3 - t0, t3)
            self._dump_debug(rows, timings=(t1 - t0, t2 - t1, t3 - t2))
            key = rows_key(rows)
            if same_rows(key, self._auto_key):
                return done("idle", message=done_msg)  # ของเดิมที่เดิม — ไม่วาดใหม่ (ไม่กะพริบ)
            self._auto_key = key
            return done("show", rows, done_msg)
        except Exception as exc:
            return done("error", message=f"สแกนอัตโนมัติพลาด: {exc}")

    def _on_auto_result(self, gen: int, kind: str, rows, message: str | None) -> None:
        """(Tk thread) รับผลจาก _auto_worker."""
        self._busy = False
        if gen != self._auto_gen or not self._auto_on:
            return  # ผลของรอบที่ปิดไปแล้ว
        if kind == "show":
            self._last_rows = rows
            self._render_rows()
            self._showing = True
        elif kind == "hide":
            self.overlay.clear_labels()
            self._showing = False
            if not message:
                message = f"อัตโนมัติ · จอเปลี่ยน — รอจอนิ่ง… ({self.config.toggle_key} ปิด)"
        if message:
            self._status(message)
        if kind == "error":
            self._set_auto(False)

    # ---- worker (รันบน background thread) ----------------------------------

    def _scan_once(self) -> None:
        """สแกนทั้งจอ "ครั้งเดียว" แล้วส่งผลกลับ Tk thread. ไม่วนลูป ไม่ล้างจอซ้ำ = ไม่กะพริบ."""
        if self._engine is None:
            try:
                from .ocr import create_default_engine

                self._engine = create_default_engine()
            except Exception as exc:
                self._busy = False
                self.queue.put(("status", f"OCR ใช้ไม่ได้: {exc}"))
                return
        try:
            import time

            from .capture import capture_screen
            from .scan import scan_lines

            t0 = time.perf_counter()
            image = capture_screen()
            t1 = time.perf_counter()
            ocr = self._engine.recognize(image)
            t2 = time.perf_counter()
            rows = scan_lines(self.repo, ocr)
            t3 = time.perf_counter()
            self._dump_debug(rows, timings=(t1 - t0, t2 - t1, t3 - t2))
            self.queue.put(("show", rows))
        except Exception as exc:
            self._busy = False
            self.queue.put(("status", f"สแกนพลาด: {exc}"))

    def _dump_debug(self, rows, timings: tuple[float, float, float] | None = None) -> None:
        """เขียนผลสแกนล่าสุดลง last_scan.txt (เขียนทับทุกครั้ง) — ไว้ดูว่า OCR อ่านอะไร
        และ match อะไร เวลาราคาบางตัวไม่ขึ้น. อยู่ที่ %LOCALAPPDATA%\\PoePriceHelper\\last_scan.txt
        timings = เวลา (จับภาพ, OCR, จับคู่ราคา) เป็นวินาที — ไว้ดูว่าช้าตรงไหน."""
        try:
            import os

            from .config import data_dir
            from .scan import timing_text

            lines = []
            for r in rows:
                if r.matched:
                    e = r.result.entry
                    val = "no-market" if not e.has_market_data else f"{e.exalted_value:g}ex"
                    tag = f"-> {r.result.key} [{r.result.method}] {val}"
                elif r.result.method == "tooltip":
                    tag = "-> ข้าม (อยู่ใน/ถูกบังด้วย tooltip)"
                elif r.result.is_gem:
                    tag = "-> gem unknown (?)"
                else:
                    tag = "-> MISS"
                lines.append(f"{r.line.text!r}  {tag}")
            head = ""
            if timings is not None:
                head = timing_text(*timings) + "\n"
            with open(os.path.join(data_dir(), "last_scan.txt"), "w", encoding="utf-8") as f:
                f.write(head + f"OCR อ่านได้ {len(rows)} บรรทัด:\n\n" + "\n".join(lines) + "\n")
        except Exception:
            pass

    # ---- rendering (Tk thread) ---------------------------------------------

    def _render_rows(self) -> None:
        items = self._rows_to_items(self._last_rows, None, self.config.currency)
        self.overlay.render(items)
        rumours = self._find_rumours(self._last_rows)
        if rumours:
            top = min(line.bbox[1] for _, line in rumours)
            right = max(line.bbox[0] + line.bbox[2] for _, line in rumours)
            self.overlay.draw_rumour_panel([r for r, _ in rumours], right + 40, top)
        priced = sum(1 for r in self._last_rows if r.matched and r.result.entry.has_market_data)
        extra = f" · ข่าวลือ {len(rumours)}" if rumours else ""
        hide = "ปิดอัตโนมัติ" if self._auto_on else "ซ่อน"
        mode = "อัตโนมัติ · " if self._auto_on else ""
        self._status(f"{mode}เจอ {priced} ราคา ({self.config.currency}){extra} — {self.config.toggle_key} {hide} · "
                     f"{self.config.currency_key} หน่วยเงิน")

    def _find_rumours(self, rows):
        """หาข่าวลือ Expedition จากบรรทัด OCR. คืน list ของ (Rumour, OcrLine) ไม่ซ้ำชื่อ.
        จับเฉพาะช่วง "Island Rumours".."Requires" (กัน false positive จากหัวหน้าต่าง/
        หน้าเช็คราคา). เรียงตามตำแหน่งบนลงล่างก่อน เพื่อหาขอบเขตให้ถูก."""
        from .expedition import find_in_lines

        ordered = sorted(rows, key=lambda r: r.line.center_y)
        matches = find_in_lines([r.line.text for r in ordered])
        return [(rumour, ordered[i].line) for i, rumour in matches]

    def _rows_to_items(self, rows, region, unit) -> list[OverlayItem]:
        """แปลงผลสแกนเป็นป้ายราคา — วาด "ข้างขวาของแต่ละชิ้น" (ใช้ได้ทั้ง list และ grid).
        พิกัด OCR อิงมุมซ้ายบนของภาพที่จับ จึงบวก offset ของ region (ถ้าล็อกพื้นที่ไว้)
        ให้กลายเป็นพิกัดจอจริง."""
        from .specials import match_special

        off_x, off_y = (region[0], region[1]) if region is not None else (0, 0)
        items: list[OverlayItem] = []
        for r in rows:
            bx, by, bw, bh = r.line.bbox
            x = off_x + bx + bw + 8       # ชิดขวาของชื่อชิ้นนั้น
            y = off_y + by + bh / 2
            # ของพิเศษ/มุกปั่น ๆ (เช่น Random Currency -> กระจก, Unique -> Mageblood)
            # เช็คก่อนราคาปกติ เพราะชื่อพวกนี้ไม่มีใน poe.ninja อยู่แล้ว
            special = match_special(r.line.text)
            if special is not None:
                items.append(OverlayItem(x, y, special.text, unit=special.icon,
                                         color=special.color))
                continue
            if r.matched:
                e = r.result.entry
                if not e.has_market_data:
                    items.append(OverlayItem(x, y, "?", color="#9aa0a6"))
                    continue
                # text = ตัวเลขล้วน (ช่วง/~ สำหรับ unique-tablet), unit = ไว้ให้ overlay เลือกไอคอน
                # ราคาประมาณใช้สีอ่อนลง ให้รู้ว่าไม่ชัวร์
                color = "#e8d9a8" if (r.result.approx or r.result.high) else "#ffd56b"
                items.append(OverlayItem(x, y, r.price_text(unit), unit=unit, color=color))
            elif r.result.is_gem:
                items.append(OverlayItem(x, y, "?", color="#9aa0a6"))
        return items

    # ---- ui helper ---------------------------------------------------------

    def _status(self, text: str) -> None:
        # วาดสถานะมุมซ้ายบน (ทับของเดิมในรอบ render ถัดไปจะถูกล้าง แต่สถานะ
        # นอกพื้นที่สแกนจึงไม่ค่อยโดนทับ). ใช้ item เดียวเรียบ ๆ.
        self.overlay.canvas.delete("status")
        self.overlay.canvas.create_text(
            12, 12, text=f"PoE Price Check · {text}", anchor="nw",
            fill="#ffd56b", font=("Segoe UI", 10, "bold"), tags="status",
        )


_MUTEX_NAME = "PoePriceCheck_SingleInstance_Mutex_v1"
_ERROR_ALREADY_EXISTS = 183


def _acquire_single_instance():
    """จองชื่อ mutex ของ Windows. คืน handle ถ้าเป็นอินสแตนซ์แรก; คืน None ถ้ามี
    โปรแกรมเปิดอยู่แล้ว. ป้องกันเปิดซ้อน — ซึ่งทำให้ตัวที่ 2+ จองปุ่มลัด (รวม Ctrl+Alt+Q)
    ไม่ได้เลย แล้วกลายเป็นปิดไม่ได้ ต้องไปฆ่าใน Task Manager."""
    import ctypes

    kernel32 = ctypes.windll.kernel32
    handle = kernel32.CreateMutexW(None, False, _MUTEX_NAME)
    if not handle:
        return True  # จอง mutex ไม่ได้ด้วยเหตุผลแปลก ๆ -> อย่าบล็อก ปล่อยให้รันต่อ
    if kernel32.GetLastError() == _ERROR_ALREADY_EXISTS:
        return None
    return handle


def _warn_already_running() -> None:
    import ctypes

    ctypes.windll.user32.MessageBoxW(
        None,
        "PoE Price Check กำลังเปิดอยู่แล้ว\n\n"
        "ปิดตัวเดิมก่อน แล้วค่อยเปิดใหม่ — กด Ctrl+Alt+Q "
        "หรือกด F8 เพื่อเข้าตั้งค่าแล้วปิดโปรแกรม",
        "PoE Price Check",
        0x40,  # MB_ICONINFORMATION
    )


def main() -> int:
    import argparse
    import os
    import sys

    # โหมด --windowed (ไม่มี console) ทำให้ sys.stdout/stderr เป็น None -> print() จะพัง
    # จึง redirect ไปไฟล์ log แทน (อยู่ที่ %LOCALAPPDATA%\PoePriceHelper\log.txt) เผื่อ debug
    if sys.stdout is None or sys.stderr is None:
        try:
            from .config import data_dir
            logf = open(os.path.join(data_dir(), "log.txt"), "w", encoding="utf-8")
        except Exception:
            logf = open(os.devnull, "w")
        if sys.stdout is None:
            sys.stdout = logf
        if sys.stderr is None:
            sys.stderr = logf

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass

    parser = argparse.ArgumentParser(prog="poe_price.app", description="PoE2 price overlay")
    parser.add_argument("--league", help="ระบุชื่อลีก (ทับค่าใน config)")
    parser.add_argument("--selftest", action="store_true",
                        help="ทดสอบ capture+OCR ครั้งเดียวแล้วออก (เช็คว่า winrt ใช้ได้ โดยเฉพาะในไฟล์ .exe)")
    args = parser.parse_args()

    if args.selftest:
        from .capture import capture_screen, set_dpi_aware
        from .ocr import create_default_engine
        set_dpi_aware()
        try:
            res = create_default_engine().recognize(capture_screen())
            print(f"SELFTEST OK: OCR อ่านได้ {len(res.lines)} บรรทัด")
            return 0
        except Exception as exc:
            print(f"SELFTEST FAIL: {exc}")
            return 1

    # กันเปิดซ้อน: ถ้ามีตัวเปิดอยู่แล้ว เด้งเตือนสั้น ๆ แล้วออก (อย่าเปิดตัวที่ 2
    # ที่จองปุ่มลัดไม่ได้ -> ปิดไม่ได้ -> ค้างใน Task Manager). ถือ handle ไว้ทั้งโปรเซส
    _mutex = _acquire_single_instance()
    if _mutex is None:
        print("มีโปรแกรมเปิดอยู่แล้ว — ไม่เปิดซ้อน")
        _warn_already_running()
        return 0

    config = AppConfig.load()
    if args.league:
        config.league = args.league

    print(f"league={config.league}  (สแกนทั้งจอ)")
    print(f"เปิด overlay — {config.toggle_key} แสดง/ซ่อน · {config.currency_key} หน่วยเงิน · "
          f"F8 ตั้งค่า · Ctrl+Alt+Q ออก")
    App(config).run()

    # การันตีปิดสนิท: หลัง mainloop จบ บังคับจบโปรเซสทันที กัน native thread (message
    # loop ของปุ่มลัด ฯลฯ) ค้างจน .exe ไม่ยอมหายไปจาก Task Manager
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except Exception:
            pass
    os._exit(0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
