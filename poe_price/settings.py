"""หน้าต่างตั้งค่า (Settings) + หน้าวิธีใช้งาน (Help).

เป็นหน้าต่าง Tk ปกติ (มีกรอบ คลิกได้) แยกจาก overlay ที่คลิกทะลุ. เปิดด้วยปุ่ม F8.
ธีมมืดโทนทองจาก theme.py (ฟอนต์ Leelawadee UI ไทยคมชัด).
"""

from __future__ import annotations

import tkinter as tk
import webbrowser
from tkinter import ttk

from . import __version__, theme
from .config import AppConfig
from .hotkeys import KEY_ORDER

_CURRENCIES = ["divine", "exalted", "chaos"]
# fallback เมื่อยังดึงรายชื่อลีกจาก poe.ninja ไม่ได้ (เพิ่งเปิด/เน็ตพัง) —
# ปกติรายการจริงมาจาก client.fetch_leagues() ผ่านพารามิเตอร์ leagues ของ open_settings
_LEAGUE_SUGGESTIONS = ["Conquerors of Wraeclast", "HC Conquerors of Wraeclast", "Standard", "Hardcore"]

# ลิงก์สนับสนุน (YouTube membership) — เปิดในเบราว์เซอร์ ไม่ล็อกฟีเจอร์ใด ๆ
SUPPORT_URL = "https://www.youtube.com/c/NokrangerChannel/join"


def _key_line(txt: tk.Text, key: str, desc: str) -> None:
    txt.insert("end", "  ")
    txt.insert("end", f" {key} ", "key")
    txt.insert("end", f"   {desc}\n")


def open_help(parent: tk.Misc) -> tk.Toplevel:
    """หน้าต่าง 'วิธีใช้งาน' — อธิบายการใช้งานเป็นภาษาไทยชัด ๆ."""
    win = tk.Toplevel(parent)
    win.title("วิธีใช้งาน — PoE Price Check")
    win.attributes("-topmost", True)
    win.resizable(False, True)
    f = theme.apply(win)

    head = ttk.Frame(win, padding=(24, 18, 24, 6))
    head.pack(fill="x")
    ttk.Label(head, text="วิธีใช้งาน", style="Title.TLabel").pack(anchor="w")
    ttk.Label(head, text="PoE Price Check — ราคาของในเกมแบบไม่ต้องสลับจอ",
              style="Sub.TLabel").pack(anchor="w")

    body = ttk.Frame(win, style="Card.TFrame", padding=1)
    body.pack(fill="both", expand=True, padx=24, pady=(10, 0))
    txt = tk.Text(body, width=58, height=30, wrap="word", font=f["base"],
                  bg=theme.CARD, fg=theme.FG, padx=20, pady=14, relief="flat", bd=0,
                  highlightthickness=0, cursor="arrow", spacing1=2, spacing3=2)
    bar = ttk.Scrollbar(body, orient="vertical", command=txt.yview)
    txt.configure(yscrollcommand=bar.set)
    bar.pack(side="right", fill="y")
    txt.pack(side="left", fill="both", expand=True)
    txt.tag_configure("h", font=f["section"], foreground=theme.GOLD, spacing1=14, spacing3=6)
    txt.tag_configure("b", font=f["label"])
    txt.tag_configure("dim", foreground=theme.DIM, font=f["small"], lmargin1=28, lmargin2=28)
    txt.tag_configure("step", lmargin1=6, lmargin2=28)
    txt.tag_configure("bul", lmargin1=6, lmargin2=22)
    txt.tag_configure("key", background=theme.FIELD, foreground=theme.GOLD_HI, font=f["label"])

    def add(text: str, tag: str | None = None):
        txt.insert("end", text + "\n", tag) if tag else txt.insert("end", text + "\n")

    add("เริ่มใช้ 4 ขั้นตอน", "h")
    add("①  ตั้งเกมเป็นโหมด Windowed หรือ Borderless", "step")
    add("ห้าม Fullscreen เด็ดขาด — ไม่งั้นจอดำ ราคาไม่ขึ้น", "dim")
    add("②  เปิดโปรแกรม รอมุมซ้ายบนขึ้น “พร้อม! ได้ราคา…”", "step")
    add("③  ในเกม เปิดหน้าต่างของ / ค่าเงิน / รางวัล", "step")
    add("④  กด F9 → ราคาโผล่ข้างของแต่ละชิ้น (กดอีกครั้ง = ซ่อน)", "step")

    add("เช็คราคาทีละชิ้น (Ctrl+C)", "h")
    add("ชี้เมาส์ที่ไอเทมในเกม แล้วกด Ctrl+C (ฟีเจอร์คัดลอกของเกมเอง) → ราคาโผล่ข้างเมาส์ ~10 วินาที")
    add("แม่นกว่า F9 เพราะรู้ base / rarity / จำนวนกองแน่นอน · ใช้ได้กับ currency, unique, tablet, uncut gem",
        "dim")
    add("•  ติ๊ก “ใช้ Trade ของ pathofexile.com” = ถามราคาแยกทีละ mod จาก Trade ของ GGG", "bul")
    add("ช้ากว่า เพราะ trade จำกัดจำนวนคำขอ — ถ้าขึ้นให้รอ ก็รอตามที่บอก", "dim")

    add("ตลาด & เทรดสมมติ", "h")
    add("F8 → “📈 ตลาด & เทรดสมมติ” — ดู currency ขึ้นแรง / ลงแรง / วอลุ่ม และลอง “ซื้อสมมติ” "
        "ไว้ดูกำไร/ขาดทุนภายหลัง")
    add("ไม่ซื้อขายจริง ไม่แตะเกม — แค่จดราคาไว้ในเครื่อง", "dim")
    add("•  “💱 ราคาซื้อขายจริง” = ราคาที่ซื้อ/ขายได้ทันทีใน Currency Exchange ของเกม + ส่วนต่าง", "bul")
    add("ต้องติ๊ก “ใช้ Trade ของ pathofexile.com” ก่อน", "dim")

    add("ค้นหา stash (waystone)", "h")
    add("F8 → “🔎 ค้นหา stash” — ตั้ง tier / ค่าขั้นต่ำ / mod ที่ห้ามมี แล้วกด “คัดลอก” "
        "→ ในเกมกด Ctrl+F ที่ stash แล้ววาง")
    add("โปรแกรมแค่คัดลอกข้อความ ไม่วางเข้าเกมให้ · เกมภาษาอังกฤษเท่านั้น", "dim")

    add("สแกนอัตโนมัติ (ทดลอง)", "h")
    add("ติ๊กในหน้าตั้งค่า → F9 จะเป็นปุ่มเปิด/ปิดโหมดที่สแกนใหม่เองเมื่อจอเปลี่ยนแล้วนิ่ง")
    add("ทำงานเฉพาะตอนเกมอยู่หน้าสุด · ระหว่างเดินไม่สแกน · ป้ายตามหลังจอ ~1–2 วินาที", "dim")

    add("ปุ่มลัด", "h")
    _key_line(txt, "F9", "แสดง / ซ่อนราคา (หรือเปิด/ปิดสแกนอัตโนมัติ)")
    _key_line(txt, "F6", "สลับหน่วยเงิน (divine / exalted / chaos)")
    _key_line(txt, "F8", "เปิดหน้าตั้งค่า")
    _key_line(txt, "Ctrl+C", "บนไอเทมในเกม = ราคาชิ้นนั้น")
    _key_line(txt, "Ctrl+Alt+Q", "ปิดโปรแกรม")

    add("เคล็ดลับ", "h")
    add("•  เลื่อนหน้า/เปลี่ยนของ แล้วกด F9 ใหม่ เพื่ออ่านอีกรอบ", "bul")
    add("•  เปลี่ยนลีกได้ในช่อง League (เช่น HC Conquerors of Wraeclast)", "bul")
    add("•  ราคาอัปเดตเองตามรอบของ poe.ninja (ไม่เกิน ~30 นาที) — อยากได้ทันทีกด “ดึงราคาใหม่”", "bul")

    add("ราคาไม่ขึ้น? เช็คนี่", "h")
    add("•  เกมต้องเป็น Windowed / Borderless", "bul")
    add("•  ถ้าขึ้น “ดึงราคาไม่ได้” → กด “ดึงราคาใหม่” ในหน้าตั้งค่า", "bul")
    add("•  ราคามี ~ นำหน้า = ราคาประมาณ (เช่น unique ที่ไม่รู้ base) — ใช้ Ctrl+C จะแม่นกว่า", "bul")
    add("•  ของ rare ทั่วไป / เจมตัด ยังไม่รองรับ", "bul")

    txt.configure(state="disabled")

    foot = ttk.Frame(win, padding=(24, 14, 24, 18))
    foot.pack(fill="x")
    ttk.Button(foot, text="เข้าใจแล้ว", style="Accent.TButton",
               command=win.destroy).pack(side="right")

    win.transient(parent)
    win.grab_set()
    win.focus_force()
    win.update_idletasks()
    return win


def open_settings(parent: tk.Misc, config: AppConfig, on_save, on_refresh=None, on_quit=None,
                  leagues: list[str] | None = None, on_market=None) -> tk.Toplevel:
    win = tk.Toplevel(parent)
    win.title("PoE Price Check — ตั้งค่า (Settings)")
    win.attributes("-topmost", True)
    win.resizable(False, False)
    theme.apply(win)

    frm = ttk.Frame(win, padding=(22, 18, 22, 16))
    frm.pack(fill="both", expand=True)

    # หัว: ชื่อโปรแกรม + เวอร์ชัน
    head = ttk.Frame(frm)
    head.pack(fill="x")
    ttk.Label(head, text="PoE Price Check", style="Title.TLabel").pack(side="left")
    ttk.Label(head, text=f"v{__version__}", style="Dim.TLabel").pack(side="left", padx=(10, 0), pady=(10, 0))
    ttk.Label(frm, text="ตั้งค่า · กด F8 เพื่อเปิดหน้านี้ได้ทุกเมื่อ", style="Sub.TLabel").pack(anchor="w")

    # ปุ่มวิธีใช้งาน (เด่นบนสุด — คนไม่อ่านหน้าเว็บจะได้เห็นในแอป) + ปุ่มหน้าตลาด
    top = ttk.Frame(frm)
    top.pack(fill="x", pady=(14, 12))
    ttk.Button(top, text="📖  วิธีใช้งาน",
               command=lambda: open_help(win)).pack(side="left", fill="x", expand=True)
    if on_market is not None:
        def market() -> None:
            win.destroy()  # หน้าตั้งค่าจับ input ไว้ (grab) — ปิดก่อน หน้าตลาดจะได้คลิกได้
            on_market()

        ttk.Button(top, text="📈  ตลาด & เทรดสมมติ", command=market
                   ).pack(side="left", fill="x", expand=True, padx=(10, 0))

    def stash_search() -> None:
        from .search_window import open_search

        win.destroy()  # ปิดหน้าตั้งค่า (grab) ก่อน หน้าค้นหาจะได้คลิกได้
        open_search(parent)

    ttk.Button(top, text="🔎  ค้นหา stash", command=stash_search
               ).pack(side="left", fill="x", expand=True, padx=(10, 0))

    def section(title: str) -> ttk.Frame:
        inner = theme.card(frm, title)
        inner.master.pack(fill="x", pady=(0, 10))
        inner.columnconfigure(1, weight=1)
        return inner

    def row(box: ttk.Frame, r: int, text: str) -> None:
        ttk.Label(box, text=text, style="Lbl.Card.TLabel").grid(row=r, column=0, sticky="w",
                                                               padx=(0, 16), pady=5)

    # ---- ราคา: ลีก + หน่วยเงิน -------------------------------------------------
    box = section("ราคา")
    # ลีก — รายการจาก poe.ninja (ถ้าดึงได้) ไม่งั้นใช้ fallback; ยังพิมพ์ชื่อเองได้เสมอ
    row(box, 0, "ลีก (League)")
    league_values = list(leagues) if leagues else list(_LEAGUE_SUGGESTIONS)
    if config.league not in league_values:
        league_values.insert(0, config.league)
    league_var = tk.StringVar(value=config.league)
    ttk.Combobox(box, textvariable=league_var, width=28,
                 values=league_values).grid(row=0, column=1, sticky="ew", pady=5)
    if on_refresh is not None:
        ttk.Button(box, text="⟳  ดึงราคาใหม่", style="Small.TButton",
                   command=lambda: (on_refresh(),
                                    msg.config(text="กำลังดึงราคาใหม่… (refreshing)",
                                               foreground=theme.UP))
                   ).grid(row=0, column=2, padx=(8, 0), pady=5)
    row(box, 1, "หน่วยเงิน (Currency)")
    currency_var = tk.StringVar(value=config.currency)
    ttk.Combobox(box, textvariable=currency_var, width=28, state="readonly",
                 values=_CURRENCIES).grid(row=1, column=1, sticky="ew", pady=5)

    # ---- ปุ่มลัด ---------------------------------------------------------------
    box = section("ปุ่มลัด")
    toggle_var = tk.StringVar(value=config.toggle_key)
    currkey_var = tk.StringVar(value=config.currency_key)
    for r, (label, var) in enumerate([
        ("แสดง / ซ่อนราคา", toggle_var),
        ("สลับหน่วยเงิน", currkey_var),
    ]):
        row(box, r, label)
        ttk.Combobox(box, textvariable=var, width=10, state="readonly",
                     values=KEY_ORDER).grid(row=r, column=1, sticky="w", pady=5)
    ttk.Label(box, text="F8 = หน้านี้ · Ctrl+Alt+Q = ปิดโปรแกรม (เปลี่ยนไม่ได้)",
              style="Dim.Card.TLabel").grid(row=2, column=0, columnspan=3, sticky="w", pady=(4, 0))

    # ---- การแสดงผล -------------------------------------------------------------
    box = section("การแสดงผล")
    row(box, 0, "ความทึบพื้นหลังราคา")
    alpha_var = tk.IntVar(value=config.window_alpha)
    alpha_lbl = ttk.Label(box, width=5, anchor="e", style="Lbl.Card.TLabel")

    def show_alpha(*_):
        alpha_lbl.config(text=f"{round(int(float(alpha_var.get())) / 255 * 100)}%")

    ttk.Scale(box, from_=60, to=255, variable=alpha_var, orient="horizontal",
              command=lambda _v: show_alpha()).grid(row=0, column=1, sticky="ew", pady=5)
    alpha_lbl.grid(row=0, column=2, padx=(8, 0))
    show_alpha()

    # ---- ฟีเจอร์: Ctrl+C + Trade ของ GGG (ปิดไว้ก่อน) --------------------------
    box = section("ฟีเจอร์")
    clip_var = tk.BooleanVar(value=config.clipboard_watch)
    ttk.Checkbutton(box, text="โชว์ราคาเมื่อกด Ctrl+C บนไอเทมในเกม", variable=clip_var,
                    style="Card.TCheckbutton").grid(row=0, column=0, columnspan=3, sticky="w")
    ttk.Label(box, text="ป๊อปอัปราคาข้างเมาส์ ~10 วินาที — แม่นกว่า F9",
              style="Dim.Card.TLabel").grid(row=1, column=0, columnspan=3, sticky="w",
                                            padx=(26, 0), pady=(0, 8))
    trade_var = tk.BooleanVar(value=config.trade_lookup)
    ttk.Checkbutton(box, text="ใช้ Trade ของ pathofexile.com", variable=trade_var,
                    style="Card.TCheckbutton").grid(row=2, column=0, columnspan=3, sticky="w")
    ttk.Label(box, text="ราคาราย mod ของ Tablet + ราคาซื้อขายจริงใน Currency Exchange\n"
                        "ถามเฉพาะตอนคุณกดเอง · อ่านอย่างเดียว ไม่ส่งคำสั่งซื้อขาย",
              style="Dim.Card.TLabel", justify="left").grid(row=3, column=0, columnspan=3,
                                                             sticky="w", padx=(26, 0), pady=(0, 8))
    auto_var = tk.BooleanVar(value=config.auto_scan)
    ttk.Checkbutton(box, text="สแกนอัตโนมัติ (ทดลอง)", variable=auto_var,
                    style="Card.TCheckbutton").grid(row=4, column=0, columnspan=3, sticky="w")
    ttk.Label(box, text=f"{config.toggle_key} = เปิด/ปิดโหมดนี้ · สแกนใหม่เองเมื่อจอเปลี่ยนแล้วนิ่ง\n"
                        "ทำงานเฉพาะตอนเกมอยู่หน้าสุด · กินเครื่องมากกว่ากด F9 เอง",
              style="Dim.Card.TLabel", justify="left").grid(row=5, column=0, columnspan=3,
                                                             sticky="w", padx=(26, 0))

    msg = ttk.Label(frm, text="", style="Lbl.TLabel", foreground=theme.DOWN)
    msg.pack(anchor="w")

    def save() -> None:
        if "F8" in (toggle_var.get(), currkey_var.get()):
            msg.config(text="F8 สงวนไว้สำหรับเปิดหน้านี้ — เลือกปุ่มอื่น  (F8 is reserved)",
                       foreground=theme.DOWN)
            return
        if toggle_var.get() == currkey_var.get():
            msg.config(text="ปุ่มลัดซ้ำกัน — เลือกไม่ให้ซ้ำ  (duplicate keys)", foreground=theme.DOWN)
            return
        result = {
            "league": league_var.get().strip() or config.league,
            "currency": currency_var.get(),
            "toggle_key": toggle_var.get(),
            "currency_key": currkey_var.get(),
            "window_alpha": int(float(alpha_var.get())),
            "clipboard_watch": bool(clip_var.get()),
            "trade_lookup": bool(trade_var.get()),
            "auto_scan": bool(auto_var.get()),
        }
        win.destroy()
        on_save(result)

    btns = ttk.Frame(frm)
    btns.pack(fill="x", pady=(6, 0))
    ttk.Button(btns, text="บันทึก", style="Accent.TButton", command=save
               ).pack(side="right")
    ttk.Button(btns, text="ยกเลิก", command=win.destroy).pack(side="right", padx=(0, 10))
    if on_quit is not None:
        def quit_app() -> None:
            win.destroy()
            on_quit()

        ttk.Button(btns, text="⏻  ปิดโปรแกรม", style="Danger.TButton",
                   command=quit_app).pack(side="left")

    ttk.Separator(frm, orient="horizontal").pack(fill="x", pady=(16, 10))
    foot = ttk.Frame(frm)
    foot.pack(fill="x")
    support = ttk.Label(foot, text="❤  สนับสนุนผู้พัฒนา — สมัครสมาชิกช่อง Nokranger",
                        cursor="hand2", style="Link.TLabel")
    support.pack(side="left")
    support.bind("<Button-1>", lambda _e: webbrowser.open(SUPPORT_URL))
    ttk.Label(foot, text="ข้อมูลราคา: poe.ninja", style="Dim.TLabel").pack(side="right")

    win.bind("<Return>", lambda _e: save())
    win.bind("<Escape>", lambda _e: win.destroy())
    win.transient(parent)
    win.grab_set()
    win.focus_force()
    win.update_idletasks()
    return win
