"""หน้าต่าง "ตลาด & เทรดสมมติ" — เปิดจากหน้าตั้งค่า (F8).

แท็บ 1 สรุปตลาด: currency ขึ้นแรง / ลงแรง / วอลุ่มสูง / ต่ำกว่าค่าเฉลี่ย (ประวัติในเครื่อง)
แท็บ 2 เทรดสมมติ: จด "ถ้าซื้อ X ตอนนี้" แล้วดูกำไร/ขาดทุนเทียบถือ divine / exalted
ราคาซื้อ-ขายจริง: ถาม Currency Exchange ของ GGG (exchange.py) เฉพาะเมื่อผู้ใช้เปิด
"ใช้ Trade ของ pathofexile.com" ในหน้าตั้งค่า และกดปุ่มเอง — งานเน็ตรันบน thread แยก
ผลกลับมาทาง queue (Tk อ่านด้วย after) ตามกฎ threading ของโปรเจกต์

เป็นหน้าต่าง Tk ปกติ (คลิกได้) เหมือนหน้าตั้งค่า — สร้าง/แก้บน Tk thread เท่านั้น.
อัปเดตเองเมื่อดึงราคาชุดใหม่ (เช็ค repo.generation ทุก 30 วิ). ไม่ซื้อขายจริง ไม่แตะเกม.
"""

from __future__ import annotations

import queue
import threading
import time
import tkinter as tk
import webbrowser
from datetime import datetime
from tkinter import ttk

from .exchange import book_text
from .market import DEFAULT_MIN_VOLUME, MODES, market_rows, pct_text, rank, to_unit
from .paper import evaluate
from .scan import format_number
from .settings import _FG, _fonts

_SHORT = {"divine": "div", "exalted": "ex", "chaos": "c"}
_UP = "#2d7d2d"
_DOWN = "#c0392b"
_POLL_MS = 30_000


def _tag(pct: float | None) -> str:
    if pct is None or abs(pct) < 0.5:
        return ""
    return "up" if pct > 0 else "down"


def open_market(parent: tk.Misc, repo, history, book, unit: str,
                get_trade=None, trade_enabled=lambda: False) -> tk.Toplevel:
    """repo = PriceRepository, history = PriceHistory, book = PaperBook, unit = หน่วยแสดงราคา,
    get_trade() = TradeClient (สร้างบน Tk thread), trade_enabled() = ผู้ใช้เปิด Trade ไว้ไหม."""
    win = tk.Toplevel(parent)
    win.title("ตลาด & เทรดสมมติ — PoE Price Check")
    win.attributes("-topmost", True)
    win.geometry("980x620")
    f = _fonts()

    style = ttk.Style(win)
    style.configure(".", font=f["base"])
    style.configure("Treeview", font=f["base"], rowheight=28)
    style.configure("Treeview.Heading", font=f["label"])
    style.configure("Lbl.TLabel", font=f["label"], foreground=_FG)
    style.configure("Dim.TLabel", font=f["base"], foreground="#777777")
    win.option_add("*TCombobox*Listbox.font", f["base"])

    nb = ttk.Notebook(win)
    nb.pack(fill="both", expand=True, padx=10, pady=10)
    short = _SHORT.get(unit, "div")
    state = {"generation": None}

    # ---- แท็บ 1: สรุปตลาด ---------------------------------------------------
    tab1 = ttk.Frame(nb, padding=10)
    nb.add(tab1, text="  สรุปตลาด  ")
    bar = ttk.Frame(tab1)
    bar.pack(fill="x")
    ttk.Label(bar, text="เรียงตาม", style="Lbl.TLabel").pack(side="left")
    mode_labels = list(MODES.values())
    mode_var = tk.StringVar(value=mode_labels[0])
    ttk.Combobox(bar, textvariable=mode_var, values=mode_labels, state="readonly",
                 width=30).pack(side="left", padx=(6, 18))
    ttk.Label(bar, text="วอลุ่มขั้นต่ำ (div)", style="Lbl.TLabel").pack(side="left")
    vol_var = tk.StringVar(value=f"{DEFAULT_MIN_VOLUME:g}")
    ttk.Spinbox(bar, textvariable=vol_var, from_=0, to=100000, increment=10,
                width=8).pack(side="left", padx=6)

    cols = ("name", "price", "ninja", "h24", "avg", "vol")
    heads = ("ชื่อ", f"ราคา ({short})", "poe.ninja", "24 ชม.*", "เทียบเฉลี่ย 7 วัน*", "วอลุ่ม (div)")
    widths = (300, 120, 120, 90, 150, 120)
    tree = ttk.Treeview(tab1, columns=cols, show="headings", height=14)
    for c, h, w in zip(cols, heads, widths):
        tree.heading(c, text=h)
        tree.column(c, width=w, anchor="w" if c == "name" else "e")
    tree.tag_configure("up", foreground=_UP)
    tree.tag_configure("down", foreground=_DOWN)
    tree.pack(fill="both", expand=True, pady=8)
    hist_lbl = ttk.Label(tab1, text="", style="Dim.TLabel")
    hist_lbl.pack(anchor="w")
    ttk.Label(tab1, style="Dim.TLabel", wraplength=920, justify="left", text=(
        "% วัดเป็น divine (ขึ้น = แลก divine ได้มากขึ้น) · ข้อมูลในอดีต ไม่ใช่คำทำนาย — "
        "ของที่พุ่งช่วงเปิดลีกมักร่วงเมื่อคนฟาร์มได้มากขึ้น · ราคากลางจาก poe.ninja "
        "ยังไม่หักส่วนต่างซื้อ-ขายในเกม · * = จากประวัติในเครื่อง (ต้องเปิดโปรแกรมทิ้งไว้) · "
        "ดับเบิลคลิกแถว = ไปเทรดสมมติ")).pack(anchor="w")

    def mode_key() -> str:
        label = mode_var.get()
        return next((k for k, v in MODES.items() if v == label), "up")

    def min_volume() -> float:
        try:
            return max(0.0, float(vol_var.get()))
        except ValueError:
            return DEFAULT_MIN_VOLUME

    def render_summary() -> None:
        snap = repo.snapshot
        points = history.points(repo.league)
        tree.delete(*tree.get_children())
        rows = rank(market_rows(snap, points, time.time()), mode_key(), min_volume(), top=200)
        for r in rows:
            main_pct = {"up_24h": r.change_24h, "below_avg": r.vs_avg}.get(mode_key(), r.change_pct)
            ninja = f"{pct_text(r.change_pct)} {r.change_days} วัน" if r.change_pct is not None else "—"
            tree.insert("", "end", iid=r.key, tags=(_tag(main_pct),), values=(
                r.name, format_number(to_unit(r.divine, snap, unit), 3), ninja,
                pct_text(r.change_24h), pct_text(r.vs_avg), f"{(r.volume_divine or 0):,.0f}"))
        if points:
            since = datetime.fromtimestamp(points[0].t).strftime("%d/%m %H:%M")
            hist_lbl.config(text=f"ประวัติในเครื่อง ({repo.league}): {len(points)} ชุดราคา ตั้งแต่ {since}")
        else:
            hist_lbl.config(text="ประวัติในเครื่อง: ยังไม่มี — จะเริ่มเก็บทุกครั้งที่ดึงราคา")
        if not rows:
            tree.insert("", "end", values=("(ไม่มีรายการ — ลองลดวอลุ่มขั้นต่ำ หรือรอประวัติในเครื่องสะสม)",
                                            "", "", "", "", ""))

    mode_var.trace_add("write", lambda *_: render_summary())
    vol_var.trace_add("write", lambda *_: render_summary())

    # ---- ราคาซื้อ-ขายจริงจาก Exchange (งานเน็ตบน thread แยก) -----------------
    jobs: queue.Queue = queue.Queue()

    def run_async(work, done) -> None:
        """work() รันบน thread แยก; done(ผล, error) ถูกเรียกบน Tk thread."""
        def worker() -> None:
            try:
                jobs.put((done, work(), None))
            except Exception as exc:  # ส่ง error กลับไปให้ Tk แสดง
                jobs.put((done, None, exc))
        threading.Thread(target=worker, daemon=True).start()

    def pump() -> None:
        if not win.winfo_exists():
            return
        try:
            while True:
                done, result, error = jobs.get_nowait()
                done(result, error)
        except queue.Empty:
            pass
        win.after(150, pump)

    def fetch_book(key: str, done) -> bool:
        """เริ่มถาม Exchange ของ key. ยังไม่เปิด Trade -> แจ้งแล้วคืน False."""
        if not trade_enabled() or get_trade is None:
            done(None, RuntimeError("ต้องเปิด “ใช้ Trade ของ pathofexile.com” ในหน้าตั้งค่า (F8) ก่อน"))
            return False
        from .exchange import order_book

        client, league, snap = get_trade(), repo.league, repo.snapshot
        run_async(lambda: order_book(client, league, snap, key), done)
        return True

    ex_box = ttk.Frame(tab1)
    ex_box.pack(fill="x", pady=(8, 0))
    ex_lbl = ttk.Label(tab1, text="เลือกแถวแล้วกด “ราคาซื้อขายจริง” เพื่อดูราคาที่ซื้อ/ขายได้ทันทีใน "
                                  "Currency Exchange ของเกม", style="Dim.TLabel", justify="left")
    web = {"url": None}

    def open_web() -> None:
        if web["url"]:
            webbrowser.open(web["url"])

    def show_book(ob, error) -> None:
        if error is not None:
            ex_lbl.config(text=f"ถามราคาจาก Exchange ไม่ได้: {error}", foreground=_DOWN)
            return
        ex_lbl.config(text=book_text(ob, repo.snapshot), foreground=_FG)

    def real_prices() -> None:
        sel = tree.selection()
        if not sel or sel[0] not in repo.snapshot.prices:
            ex_lbl.config(text="เลือกแถวในตารางก่อน", foreground=_DOWN)
            return
        from .exchange import exchange_web_url, pick_pair

        entry = repo.snapshot.prices[sel[0]]
        web["url"] = exchange_web_url(repo.league, pick_pair(sel[0], entry), entry.trade_id or sel[0])
        if fetch_book(sel[0], show_book):
            ex_lbl.config(text=f"กำลังถาม Exchange ของ GGG เรื่อง {entry.name} …", foreground=_FG)

    ttk.Button(ex_box, text="💱  ราคาซื้อขายจริง (แถวที่เลือก)", command=real_prices).pack(side="left")
    ttk.Button(ex_box, text="เปิดหน้า Exchange ในเบราว์เซอร์", command=open_web).pack(side="left", padx=10)
    ex_lbl.pack(anchor="w", pady=(6, 0))

    # ---- แท็บ 2: เทรดสมมติ --------------------------------------------------
    tab2 = ttk.Frame(nb, padding=10)
    nb.add(tab2, text="  เทรดสมมติ  ")
    form = ttk.Frame(tab2)
    form.pack(fill="x")
    ttk.Label(form, text="ซื้อ", style="Lbl.TLabel").pack(side="left")
    name_var = tk.StringVar()
    name_box = ttk.Combobox(form, textvariable=name_var, width=34)
    name_box.pack(side="left", padx=6)
    ttk.Label(form, text="จำนวน", style="Lbl.TLabel").pack(side="left", padx=(12, 0))
    qty_var = tk.StringVar(value="1")
    ttk.Entry(form, textvariable=qty_var, width=8).pack(side="left", padx=6)
    real_var = tk.BooleanVar(value=False)
    ttk.Checkbutton(form, text="ใช้ราคาซื้อขายจริงจาก Exchange", variable=real_var
                    ).pack(side="left", padx=(12, 0))
    msg = ttk.Label(tab2, text="", style="Lbl.TLabel")

    pcols = ("id", "name", "qty", "buy", "now", "pnl", "vsdiv", "vsex", "days")
    pheads = ("#", "ชื่อ", "จำนวน", "ราคาซื้อ (div)", "ตอนนี้ (div)", "กำไร (div)",
              "เทียบถือ divine", "เทียบถือ exalted", "ถือมา (วัน)")
    pwidths = (40, 230, 70, 110, 110, 100, 120, 120, 90)
    ptree = ttk.Treeview(tab2, columns=pcols, show="headings", height=12, selectmode="browse")
    for c, h, w in zip(pcols, pheads, pwidths):
        ptree.heading(c, text=h)
        ptree.column(c, width=w, anchor="w" if c == "name" else "e")
    ptree.tag_configure("up", foreground=_UP)
    ptree.tag_configure("down", foreground=_DOWN)
    ptree.tag_configure("closed", background="#f0f0f0")
    total_lbl = ttk.Label(tab2, text="", style="Lbl.TLabel")

    def say(text: str, ok: bool = True) -> None:
        msg.config(text=text, foreground=_UP if ok else _DOWN)

    def render_trades() -> None:
        snap = repo.snapshot
        names = sorted({e.name for k, e in snap.prices.items()
                        if e.has_market_data and e.name and k != "divine orb"})
        name_box.configure(values=names)
        ptree.delete(*ptree.get_children())
        cost = value = 0.0
        now = time.time()
        for t in book.trades(repo.league):
            r = evaluate(t, snap, now)
            tags = [] if t.is_open else ["closed"]
            name = t.name if t.is_open else f"{t.name} (ขายแล้ว)"
            if r is None:
                ptree.insert("", "end", iid=str(t.id), values=(
                    t.id, name, f"{t.qty:g}", format_number(t.entry_divine, 3), "—", "", "", "", ""))
                continue
            cost += r.cost_divine
            value += r.value_divine
            tags.append(_tag(r.pct_vs_divine))
            ptree.insert("", "end", iid=str(t.id), tags=tuple(x for x in tags if x), values=(
                t.id, name, f"{t.qty:g}", format_number(t.entry_divine, 3),
                format_number(r.price_divine, 3), f"{r.pnl_divine:+.3g}",
                f"{r.pct_vs_divine:+.1f}%", f"{r.pct_vs_exalted:+.1f}%", f"{r.days:.1f}"))
        if cost > 0:
            pct = (value / cost - 1) * 100
            total_lbl.config(text=f"รวม: จ่าย {format_number(cost, 4)} div → ตอนนี้ "
                                  f"{format_number(value, 4)} div  ({pct:+.1f}% เทียบถือ divine)",
                             foreground=_UP if pct >= 0 else _DOWN)
        else:
            total_lbl.config(text="ยังไม่มีรายการ — เลือก currency ใส่จำนวน แล้วกด “ซื้อสมมติ”",
                             foreground=_FG)

    def buy() -> None:
        try:
            qty = float(qty_var.get())
        except ValueError:
            say("จำนวนต้องเป็นตัวเลข", ok=False)
            return
        name = name_var.get().strip()

        def open_at(price) -> None:
            try:
                t = book.open(repo.snapshot, repo.league, name, qty, price_divine=price)
            except (ValueError, OSError) as exc:
                say(str(exc), ok=False)
                return
            where = "ราคาซื้อได้ทันทีใน Exchange" if price else "ราคากลาง poe.ninja"
            say(f"ซื้อสมมติ #{t.id}: {t.qty:g}x {t.name} @ {format_number(t.entry_divine, 4)} div ({where})")
            render_trades()

        if not real_var.get():
            open_at(None)
            return
        from .paper import find_currency

        try:
            key = find_currency(repo.snapshot, name)
        except ValueError as exc:
            say(str(exc), ok=False)
            return

        def done(ob, error) -> None:
            if error is not None:
                say(f"ถามราคาจาก Exchange ไม่ได้: {error}", ok=False)
            elif ob.ask_divine() is None:
                say("ตอนนี้ไม่มีใครขายใน Exchange — ยังไม่ได้ซื้อสมมติ", ok=False)
            else:
                open_at(ob.ask_divine())

        if fetch_book(key, done):
            say("กำลังถามราคาซื้อจาก Exchange …")

    def selected() -> int | None:
        sel = ptree.selection()
        return int(sel[0]) if sel else None

    def sell() -> None:
        trade_id = selected()
        if trade_id is None:
            say("เลือกรายการในตารางก่อน", ok=False)
            return
        def close_at(price) -> None:
            try:
                t = book.close(trade_id, repo.snapshot, price_divine=price)
            except (ValueError, OSError) as exc:
                say(str(exc), ok=False)
                return
            where = "ราคาขายได้ทันทีใน Exchange" if price else "ราคากลาง poe.ninja"
            say(f"ขายสมมติ #{t.id}: {t.name} @ {format_number(t.exit_divine, 4)} div ({where}) — ล็อกผลแล้ว")
            render_trades()

        trade = next((t for t in book.trades() if t.id == trade_id), None)
        if not real_var.get() or trade is None or not trade.is_open:
            close_at(None)
            return

        def done(ob, error) -> None:
            if error is not None:
                say(f"ถามราคาจาก Exchange ไม่ได้: {error}", ok=False)
            elif ob.bid_divine() is None:
                say("ตอนนี้ไม่มีใครรับซื้อใน Exchange — ยังไม่ได้ขายสมมติ", ok=False)
            else:
                close_at(ob.bid_divine())

        if fetch_book(trade.key, done):
            say("กำลังถามราคาขายจาก Exchange …")

    def remove() -> None:
        trade_id = selected()
        if trade_id is None:
            say("เลือกรายการในตารางก่อน", ok=False)
            return
        try:
            book.remove(trade_id)
        except (ValueError, OSError) as exc:
            say(str(exc), ok=False)
            return
        say(f"ลบรายการ #{trade_id} แล้ว")
        render_trades()

    ttk.Button(form, text="ซื้อสมมติ", command=buy).pack(side="left", padx=12)
    msg.pack(anchor="w", pady=(6, 0))
    ptree.pack(fill="both", expand=True, pady=8)
    total_lbl.pack(anchor="w")
    actions = ttk.Frame(tab2)
    actions.pack(fill="x", pady=(6, 0))
    ttk.Button(actions, text="ขายสมมติ (รายการที่เลือก)", command=sell).pack(side="left")
    ttk.Button(actions, text="ลบรายการ", command=remove).pack(side="left", padx=10)
    ttk.Label(tab2, style="Dim.TLabel", wraplength=920, justify="left", text=(
        "ไม่ได้ซื้อขายจริง — แค่จดราคาตอนกดไว้ในเครื่อง · “เทียบถือ divine” บวก = ดีกว่าถือ divine เฉย ๆ · "
        "ติ๊ก “ใช้ราคาซื้อขายจริง” = ซื้อที่ราคาซื้อได้ทันที / ขายที่ราคาขายได้ทันทีใน Exchange "
        "(รวมส่วนต่างแล้ว) · ไม่ติ๊ก = ราคากลาง poe.ninja (ยังไม่หักส่วนต่าง) · "
        "คอลัมน์ “ตอนนี้” ของรายการที่ยังถืออยู่ใช้ราคากลาง poe.ninja")
              ).pack(anchor="w", pady=(8, 0))

    def to_trade(_event=None) -> None:
        sel = tree.selection()
        if not sel or sel[0] not in repo.snapshot.prices:
            return
        name_var.set(repo.snapshot.prices[sel[0]].name)
        nb.select(tab2)

    tree.bind("<Double-1>", to_trade)

    # ---- อัปเดตเมื่อมีราคาชุดใหม่ -------------------------------------------
    def render_all() -> None:
        state["generation"] = repo.generation
        render_summary()
        render_trades()

    def poll() -> None:
        if not win.winfo_exists():
            return
        if repo.generation != state["generation"]:
            render_all()
        win.after(_POLL_MS, poll)

    render_all()
    win.after(_POLL_MS, poll)
    win.after(150, pump)
    win.focus_force()
    return win
