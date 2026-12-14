"""หน้าต่าง "ข้อความค้นหา stash" — ตั้งเงื่อนไข waystone แล้วกดคัดลอกข้อความไปวางในช่องค้นหาของเกมเอง.

โปรแกรมแค่ "คัดลอกลง clipboard" ตอนผู้เล่นกดปุ่ม — ไม่พิมพ์/วางเข้าเกมให้ (ไม่ส่ง input เข้าเกม).
ตัวสร้างข้อความอยู่ใน stash_search.py (ตรรกะล้วน มีเทสต์).
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from . import theme
from .stash_search import MAX_LENGTH, TIER_MAX, TIER_MIN, WAYSTONE_STATS, WaystoneQuery, build_waystone

_CORRUPTED = {"ไม่สน": "any", "ต้อง corrupted": "yes", "ห้าม corrupted": "no"}


def _split(text: str) -> list[str]:
    return [t.strip() for t in text.split(",") if t.strip()]


def open_search(parent: tk.Misc) -> tk.Toplevel:
    win = tk.Toplevel(parent)
    win.title("ข้อความค้นหา stash — PoE Price Check")
    win.attributes("-topmost", True)
    win.resizable(False, False)
    f = theme.apply(win)

    frm = ttk.Frame(win, padding=(22, 18, 22, 16))
    frm.pack(fill="both", expand=True)
    ttk.Label(frm, text="ข้อความค้นหา stash", style="Title.TLabel").pack(anchor="w")
    ttk.Label(frm, text="ตั้งเงื่อนไข → คัดลอก → ในเกมกด Ctrl+F ที่ stash/กระเป๋า แล้ววาง (Ctrl+V)",
              style="Sub.TLabel").pack(anchor="w", pady=(0, 12))

    def section(title: str) -> ttk.Frame:
        inner = theme.card(frm, title)
        inner.master.pack(fill="x", pady=(0, 10))
        inner.columnconfigure(1, weight=1)
        return inner

    def label(box, r, text):
        ttk.Label(box, text=text, style="Lbl.Card.TLabel").grid(row=r, column=0, sticky="w",
                                                                 padx=(0, 14), pady=4)

    variables: list[tk.Variable] = []

    def var(cls, value):
        v = cls(value=value)
        variables.append(v)
        return v

    # ---- Waystone ----------------------------------------------------------
    box = section("Waystone")
    label(box, 0, "Tier")
    tier_row = ttk.Frame(box, style="Card.TFrame", borderwidth=0)
    tier_row.grid(row=0, column=1, sticky="w")
    tier_lo = var(tk.IntVar, TIER_MIN)
    tier_hi = var(tk.IntVar, TIER_MAX)
    ttk.Spinbox(tier_row, from_=TIER_MIN, to=TIER_MAX, width=4, textvariable=tier_lo).pack(side="left")
    ttk.Label(tier_row, text="  ถึง  ", style="Dim.Card.TLabel").pack(side="left")
    ttk.Spinbox(tier_row, from_=TIER_MIN, to=TIER_MAX, width=4, textvariable=tier_hi).pack(side="left")

    stat_vars: dict[str, tk.IntVar] = {}
    for i, (key, (name, _search)) in enumerate(WAYSTONE_STATS.items(), start=1):
        label(box, i, f"{name} ขั้นต่ำ (%)")
        v = var(tk.IntVar, 0)
        stat_vars[key] = v
        ttk.Spinbox(box, from_=0, to=500, increment=5, width=6, textvariable=v).grid(
            row=i, column=1, sticky="w", pady=4)
    r = len(WAYSTONE_STATS) + 1
    label(box, r, "Corrupted")
    corr = var(tk.StringVar, "ไม่สน")
    ttk.Combobox(box, textvariable=corr, values=list(_CORRUPTED), state="readonly", width=16).grid(
        row=r, column=1, sticky="w", pady=4)
    ttk.Label(box, text="0 = ไม่สนค่านั้น", style="Dim.Card.TLabel").grid(
        row=r + 1, column=0, columnspan=2, sticky="w", pady=(2, 0))

    # ---- Mod ---------------------------------------------------------------
    box = section("Mod (คั่นด้วยจุลภาค ,)")
    label(box, 0, "ต้องมี")
    inc = var(tk.StringVar, "")
    ttk.Entry(box, textvariable=inc, width=40).grid(row=0, column=1, sticky="ew", pady=4)
    label(box, 1, "ห้ามมี")
    exc = var(tk.StringVar, "")
    ttk.Entry(box, textvariable=exc, width=40).grid(row=1, column=1, sticky="ew", pady=4)
    ttk.Label(box, text="พิมพ์บางส่วนของข้อความ mod เป็นภาษาอังกฤษ เช่น reflect, less recovery",
              style="Dim.Card.TLabel").grid(row=2, column=0, columnspan=2, sticky="w", pady=(2, 0))

    # ---- ผลลัพธ์ ----------------------------------------------------------------
    box = section("ข้อความที่จะคัดลอก")
    out = tk.Text(box, width=56, height=4, wrap="char", font=f["small"], bg=theme.FIELD,
                  fg=theme.GOLD_HI, relief="flat", bd=0, highlightthickness=0, padx=10, pady=8)
    out.grid(row=0, column=0, columnspan=2, sticky="ew")
    info = ttk.Label(box, text="", style="Dim.Card.TLabel", justify="left")
    info.grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 0))

    current = {"text": ""}

    def num(v: tk.Variable, default: int) -> int:
        try:
            return int(v.get())
        except (tk.TclError, ValueError):
            return default

    def update(*_):
        q = WaystoneQuery(
            tier_min=num(tier_lo, TIER_MIN), tier_max=num(tier_hi, TIER_MAX),
            mins={k: num(v, 0) for k, v in stat_vars.items()},
            corrupted=_CORRUPTED.get(corr.get(), "any"),
            include=_split(inc.get()), exclude=_split(exc.get()),
        )
        res = build_waystone(q)
        current["text"] = res.text
        out.configure(state="normal")
        out.delete("1.0", "end")
        out.insert("1.0", res.text)
        out.configure(state="disabled")
        lines = [f"{len(res.text)}/{MAX_LENGTH} ตัวอักษร · เกมภาษาอังกฤษเท่านั้น"] + list(res.warnings)
        info.configure(text="\n".join(lines), foreground=theme.DOWN if res.too_long else theme.DIM)
        copy_btn.state(["disabled"] if res.too_long else ["!disabled"])

    msg = ttk.Label(frm, text="", style="Lbl.TLabel")
    msg.pack(anchor="w")

    def copy() -> None:
        win.clipboard_clear()
        win.clipboard_append(current["text"])
        win.update()  # ให้ Windows รับข้อความไปเก็บก่อน (กันหายตอนปิดหน้าต่าง)
        msg.configure(text="คัดลอกแล้ว — ไปที่เกม กด Ctrl+F แล้ว Ctrl+V", foreground=theme.UP)

    btns = ttk.Frame(frm)
    btns.pack(fill="x", pady=(6, 0))
    copy_btn = ttk.Button(btns, text="📋  คัดลอก", style="Accent.TButton", command=copy)
    copy_btn.pack(side="left")
    ttk.Button(btns, text="ปิด", command=win.destroy).pack(side="right")

    for v in variables:
        v.trace_add("write", update)
    update()
    win.copy_button = copy_btn  # ให้ smoke test กดได้
    win.bind("<Escape>", lambda _e: win.destroy())
    win.bind("<Return>", lambda _e: copy() if copy_btn.instate(["!disabled"]) else None)
    return win
