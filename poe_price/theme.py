"""ธีมมืดโทนทอง (เข้ากับเกม) สำหรับหน้าต่างที่คลิกได้ทั้งหมด: ตั้งค่า, วิธีใช้งาน, ตลาด.

ใช้ ttk ธีม "clam" (ตัวเดียวที่ปรับสีได้ครบบน Windows) — theme_use มีผลทั้งแอป
ซึ่งไม่เป็นไรเพราะ ttk ใช้แค่ในหน้าต่างเหล่านี้ (overlay วาดด้วย Canvas ล้วน).
เรียก apply(win) บน Tk thread ตอนสร้างหน้าต่าง แล้วใช้ชื่อ style ด้านล่าง:

  พื้นหน้าต่าง:  TFrame, TLabel, Lbl.TLabel (หนา), Dim.TLabel (จาง), Title.TLabel, Sub.TLabel
  การ์ด (พื้นสว่างกว่า): Card.TFrame, Card.TLabel, Lbl.Card.TLabel, Dim.Card.TLabel,
                         Section.Card.TLabel (หัวข้อทอง), Card.TCheckbutton
  ปุ่ม: TButton (รอง), Accent.TButton (ทอง — ปุ่มหลัก), Danger.TButton, Small.TButton
  ตาราง: Treeview + tag "odd" (แถวสลับสี), "up" (เขียว), "down" (แดง)
"""

from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

# ---- สี ----------------------------------------------------------------------
BG = "#14110e"          # พื้นหน้าต่าง
CARD = "#1f1a15"        # พื้นการ์ด / ตาราง
FIELD = "#2a231c"       # ช่องกรอก / หัวตาราง
ODD = "#1a1612"         # แถวสลับสีในตาราง
BORDER = "#3e3428"
FG = "#ece4d6"          # ตัวอักษรหลัก
DIM = "#9c907e"         # ตัวอักษรรอง
GOLD = "#c9a45c"        # สีเน้น (ปุ่มหลัก, หัวข้อ)
GOLD_HI = "#e3c47f"
GOLD_DARK = "#7a6236"
SELECT = "#4b3c22"      # แถวที่เลือก
UP = "#73d07a"
DOWN = "#ec6b60"
INFO = "#8fb4ff"

# ฟอนต์ไทยคมชัด (มีในทุก Windows; ถ้าไม่มี Tk จะ fallback ให้เอง)
FONT = "Leelawadee UI"


def fonts() -> dict[str, tkfont.Font]:
    return {
        "base": tkfont.Font(family=FONT, size=11),
        "label": tkfont.Font(family=FONT, size=11, weight="bold"),
        "small": tkfont.Font(family=FONT, size=10),
        "btn": tkfont.Font(family=FONT, size=11, weight="bold"),
        "section": tkfont.Font(family=FONT, size=12, weight="bold"),
        "head": tkfont.Font(family=FONT, size=14, weight="bold"),
        "title": tkfont.Font(family=FONT, size=18, weight="bold"),
        "big": tkfont.Font(family=FONT, size=13, weight="bold"),
    }


def apply(win: tk.Misc) -> dict[str, tkfont.Font]:
    """ตั้งธีมให้หน้าต่าง win (และ ttk ทั้งแอป). คืน dict ฟอนต์ไว้ใช้ต่อ."""
    f = fonts()
    win._theme_fonts = f  # เก็บอ้างอิงไว้ — Font ที่ถูก GC จะหายจาก Tk แล้ว style กลับเป็นฟอนต์ปกติ
    if isinstance(win, (tk.Tk, tk.Toplevel)):
        win.configure(bg=BG)
    s = ttk.Style(win)
    if s.theme_use() != "clam":
        s.theme_use("clam")

    s.configure(".", background=BG, foreground=FG, font=f["base"], bordercolor=BORDER,
                lightcolor=BORDER, darkcolor=BORDER, troughcolor=FIELD,
                fieldbackground=FIELD, selectbackground=SELECT, selectforeground=FG,
                insertcolor=FG, focuscolor=GOLD)
    s.map(".", foreground=[("disabled", DIM)])

    # ป้าย
    s.configure("TLabel", background=BG, foreground=FG)
    s.configure("Lbl.TLabel", font=f["label"])
    s.configure("Dim.TLabel", foreground=DIM, font=f["small"])
    s.configure("Title.TLabel", foreground=GOLD_HI, font=f["title"])
    s.configure("Sub.TLabel", foreground=DIM, font=f["base"])
    s.configure("Big.TLabel", font=f["big"])
    s.configure("Link.TLabel", foreground="#ff7a7a", font=f["label"])

    # การ์ด
    s.configure("Card.TFrame", background=CARD, bordercolor=BORDER, relief="solid", borderwidth=1)
    s.configure("Card.TLabel", background=CARD, foreground=FG)
    s.configure("Lbl.Card.TLabel", font=f["label"])
    s.configure("Dim.Card.TLabel", foreground=DIM, font=f["small"])
    s.configure("Section.Card.TLabel", foreground=GOLD, font=f["section"])
    s.configure("Big.Card.TLabel", font=f["big"])
    s.configure("Card.TCheckbutton", background=CARD, foreground=FG, font=f["label"],
                indicatorbackground=FIELD, indicatorforeground=GOLD_HI, indicatormargin=(0, 0, 8, 0),
                indicatorsize=16, upperbordercolor=BORDER, lowerbordercolor=BORDER)
    s.map("Card.TCheckbutton", background=[("active", CARD)],
          indicatorbackground=[("selected", GOLD_DARK), ("active", BORDER)])
    s.configure("TCheckbutton", background=BG, indicatorbackground=FIELD,
                indicatorforeground=GOLD_HI, indicatormargin=(0, 0, 8, 0), indicatorsize=16)
    s.map("TCheckbutton", background=[("active", BG)],
          indicatorbackground=[("selected", GOLD_DARK), ("active", BORDER)])

    # ปุ่ม
    s.configure("TButton", background=FIELD, foreground=FG, font=f["btn"], padding=(16, 8),
                bordercolor=BORDER, lightcolor=FIELD, darkcolor=FIELD, focuscolor=FIELD,
                relief="flat")
    s.map("TButton", background=[("pressed", BORDER), ("active", "#352c23")],
          bordercolor=[("active", GOLD_DARK)], lightcolor=[("active", "#352c23")],
          darkcolor=[("active", "#352c23")])
    s.configure("Accent.TButton", background=GOLD, foreground="#1a140c", bordercolor=GOLD,
                lightcolor=GOLD, darkcolor=GOLD, focuscolor=GOLD)
    s.map("Accent.TButton", background=[("pressed", GOLD_DARK), ("active", GOLD_HI)],
          bordercolor=[("active", GOLD_HI)], lightcolor=[("active", GOLD_HI)],
          darkcolor=[("active", GOLD_HI)])
    s.configure("Danger.TButton", foreground="#f19a92", padding=(12, 6), font=f["label"])
    s.map("Danger.TButton", background=[("pressed", "#5a2420"), ("active", "#3d1f1b")])
    s.configure("Small.TButton", padding=(10, 4), font=f["label"])

    # ช่องกรอก
    for w in ("TCombobox", "TEntry", "TSpinbox"):
        s.configure(w, fieldbackground=FIELD, foreground=FG, background=FIELD,
                    bordercolor=BORDER, lightcolor=FIELD, darkcolor=FIELD,
                    arrowcolor=GOLD, padding=(6, 4), insertcolor=FG)
        s.map(w, fieldbackground=[("readonly", FIELD), ("disabled", CARD)],
              foreground=[("readonly", FG)], bordercolor=[("focus", GOLD_DARK)],
              lightcolor=[("focus", FIELD)], background=[("active", FIELD), ("readonly", FIELD)],
              selectbackground=[("readonly", FIELD)], selectforeground=[("readonly", FG)])
    win.option_add("*TCombobox*Listbox.font", f["base"])
    win.option_add("*TCombobox*Listbox.background", FIELD)
    win.option_add("*TCombobox*Listbox.foreground", FG)
    win.option_add("*TCombobox*Listbox.selectBackground", SELECT)
    win.option_add("*TCombobox*Listbox.selectForeground", GOLD_HI)

    # สไลเดอร์ / เส้นคั่น / สกรอลบาร์
    s.configure("Horizontal.TScale", background=GOLD, troughcolor=FIELD, bordercolor=BORDER,
                lightcolor=GOLD, darkcolor=GOLD_DARK)
    s.configure("Card.Horizontal.TScale", background=GOLD)
    s.configure("TSeparator", background=BORDER)
    for orient in ("Vertical", "Horizontal"):
        s.configure(f"{orient}.TScrollbar", background=FIELD, troughcolor=CARD, bordercolor=CARD,
                    lightcolor=FIELD, darkcolor=FIELD, arrowcolor=DIM, gripcount=0)
        s.map(f"{orient}.TScrollbar", background=[("active", BORDER)])

    # ตาราง
    s.configure("Treeview", background=CARD, fieldbackground=CARD, foreground=FG,
                bordercolor=BORDER, lightcolor=CARD, darkcolor=CARD, rowheight=30, font=f["base"])
    s.map("Treeview", background=[("selected", SELECT)], foreground=[("selected", GOLD_HI)])
    s.configure("Treeview.Heading", background=FIELD, foreground=GOLD, font=f["label"],
                bordercolor=BORDER, lightcolor=FIELD, darkcolor=FIELD, relief="flat", padding=(8, 6))
    s.map("Treeview.Heading", background=[("active", "#352c23")])

    # แท็บ
    s.configure("TNotebook", background=BG, bordercolor=BORDER, lightcolor=BG, darkcolor=BG,
                tabmargins=(0, 0, 0, 0))
    s.configure("TNotebook.Tab", background=BG, foreground=DIM, font=f["section"],
                padding=(20, 8), bordercolor=BG, lightcolor=BG)
    s.map("TNotebook.Tab", background=[("selected", CARD), ("active", "#1b1713")],
          foreground=[("selected", GOLD_HI), ("active", FG)],
          bordercolor=[("selected", BORDER)], lightcolor=[("selected", GOLD)])
    return f


def card(parent: tk.Misc, title: str | None = None, padding=(16, 12)) -> ttk.Frame:
    """กล่องพื้นสว่างกว่าพร้อมหัวข้อสีทอง — คืน frame ด้านใน (ยังไม่ pack/grid ตัวกล่อง:
    ใช้ .master เพื่อวางตำแหน่ง)."""
    box = ttk.Frame(parent, style="Card.TFrame", padding=padding)
    if title:
        ttk.Label(box, text=title, style="Section.Card.TLabel").pack(anchor="w", pady=(0, 8))
    inner = ttk.Frame(box, style="Card.TFrame", borderwidth=0)
    inner.pack(fill="both", expand=True)
    return inner


def style_tree(tree: ttk.Treeview) -> None:
    """แท็กสีของแถว: odd = แถวสลับสี, up/down = ขึ้นเขียว/ลงแดง, closed = รายการที่จบแล้ว."""
    tree.tag_configure("odd", background=ODD)
    tree.tag_configure("up", foreground=UP)
    tree.tag_configure("down", foreground=DOWN)
    tree.tag_configure("closed", foreground=DIM)
    tree.tag_configure("empty", foreground=DIM)
