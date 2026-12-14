"""สรุปตลาด currency — ขึ้นแรง / ลงแรง / วอลุ่มสูง / ต่ำกว่าค่าเฉลี่ย + เทรดสมมติ (CLI).

ใช้ข้อมูล 2 แหล่ง (ทั้งคู่ไม่ต้องติดต่อเว็บเพิ่ม):
  - poe.ninja: ราคา, % เปลี่ยน 7 วัน (sparkline), วอลุ่มซื้อขาย
  - ประวัติในเครื่อง (history.py): % เปลี่ยน 24 ชม. และราคาตอนนี้เทียบค่าเฉลี่ย 7 วัน
    — ต้องเปิดโปรแกรมทิ้งไว้สักพักถึงจะมีข้อมูล

ทุก % วัดเป็น divine (ของที่ "ขึ้น" = แลก divine ได้มากขึ้น). เป็นข้อมูลไว้ดูประกอบ
ไม่ใช่คำทำนาย — ราคาที่ขึ้นมาแล้วไม่ได้แปลว่าจะขึ้นต่อ.

CLI:
  py -m poe_price.market                          สรุปตลาด (ขึ้นแรง/ลงแรง/ต่ำกว่าเฉลี่ย)
  py -m poe_price.market --mode volume --min-volume 100 --top 20 --unit exalted
  py -m poe_price.market buy "Orb of Chance" 50   ซื้อสมมติ 50 ชิ้นที่ราคาตอนนี้
  py -m poe_price.market trades                   ดูกำไร/ขาดทุนของเทรดสมมติ
  py -m poe_price.market sell 3                   ขายสมมติรายการ #3 ที่ราคาตอนนี้
  py -m poe_price.market remove 3                 ลบรายการ #3
  py -m poe_price.market book "Orb of Chance"     ราคาซื้อ/ขายได้ทันทีใน Currency Exchange ของ GGG
  py -m poe_price.market buy "Orb of Chance" 50 --real   ซื้อสมมติที่ราคาซื้อได้ทันทีใน Exchange
  py -m poe_price.market sell 3 --real            ขายสมมติที่ราคาขายได้ทันทีใน Exchange
  (book / --real ถาม pathofexile.com — สั่งเองทีละครั้ง ไม่วนถาม)
"""

from __future__ import annotations

import os
import sys
import time
from dataclasses import dataclass
from statistics import fmean

from .history import HistoryPoint
from .models import PriceSnapshot

_HOUR = 3600.0
_DAY = 86400.0

MODES = {
    "up": "ขึ้นแรง (7 วัน)",
    "down": "ลงแรง (7 วัน)",
    "volume": "วอลุ่มสูงสุด",
    "below_avg": "ต่ำกว่าค่าเฉลี่ย 7 วัน (ในเครื่อง)",
    "up_24h": "ขึ้นแรง (24 ชม. ในเครื่อง)",
}
DEFAULT_MIN_VOLUME = 20.0   # divine — ต่ำกว่านี้ราคาเชื่อได้น้อย ขายออกยาก
MIN_AVG_POINTS = 4          # ต้องมีอย่างน้อยกี่ชุดราคาถึงจะคิดค่าเฉลี่ย
MIN_AVG_SPAN = 12 * _HOUR   # และต้องครอบคลุมอย่างน้อย 12 ชม.


@dataclass(frozen=True, slots=True)
class MarketRow:
    key: str
    name: str
    divine: float                       # ราคาตอนนี้ (divine)
    change_pct: float | None            # % เปลี่ยนจาก poe.ninja (change_days วัน)
    change_days: int
    volume_divine: float | None
    change_24h: float | None = None     # % เปลี่ยน 24 ชม. จากประวัติในเครื่อง
    vs_avg: float | None = None         # ราคาตอนนี้เทียบค่าเฉลี่ย 7 วันในเครื่อง (%)


def local_change(points: list[HistoryPoint], key: str, current: float, now: float,
                 hours: float = 24.0) -> float | None:
    """% เปลี่ยนเทียบราคาเมื่อ ~hours ชม.ก่อน (ใช้ชุดที่ใกล้เวลานั้นสุด แต่ต้องเก่าอย่างน้อย 80%)."""
    target = now - hours * _HOUR
    old = [p for p in points if p.t <= now - hours * _HOUR * 0.8 and key in p.prices]
    if not old or current <= 0:
        return None
    base = min(old, key=lambda p: abs(p.t - target)).prices[key]
    return (current / base - 1.0) * 100.0 if base > 0 else None


def vs_average(points: list[HistoryPoint], key: str, current: float, now: float,
               days: float = 7.0) -> float | None:
    """ราคาตอนนี้สูง/ต่ำกว่าค่าเฉลี่ย days วันล่าสุดกี่ % (ข้อมูลไม่พอ -> None)."""
    window = [p for p in points if p.t >= now - days * _DAY and key in p.prices]
    if len(window) < MIN_AVG_POINTS or now - window[0].t < MIN_AVG_SPAN:
        return None
    avg = fmean(p.prices[key] for p in window)
    return (current / avg - 1.0) * 100.0 if avg > 0 else None


def market_rows(snapshot: PriceSnapshot, points: list[HistoryPoint], now: float) -> list[MarketRow]:
    """ทุก currency ที่มีราคา (ยกเว้น Divine Orb ซึ่งเป็นหน่วยวัด)."""
    points = sorted(points, key=lambda p: p.t)
    rows = []
    for key, e in snapshot.prices.items():
        if key == "divine orb" or not e.has_market_data or e.divine_value <= 0:
            continue
        rows.append(MarketRow(
            key=key, name=e.name or key.title(), divine=e.divine_value,
            change_pct=e.change_pct, change_days=e.change_days, volume_divine=e.volume_divine,
            change_24h=local_change(points, key, e.divine_value, now),
            vs_avg=vs_average(points, key, e.divine_value, now),
        ))
    return rows


def rank(rows: list[MarketRow], mode: str = "up", min_volume: float = DEFAULT_MIN_VOLUME,
         top: int = 15) -> list[MarketRow]:
    """เรียง/กรองตาม mode (ดู MODES). ตัดของที่วอลุ่มต่ำกว่า min_volume divine ออก."""
    rows = [r for r in rows if (r.volume_divine or 0.0) >= min_volume]
    if mode == "up":
        rows = sorted((r for r in rows if r.change_pct is not None), key=lambda r: -r.change_pct)
    elif mode == "down":
        rows = sorted((r for r in rows if r.change_pct is not None), key=lambda r: r.change_pct)
    elif mode == "volume":
        rows = sorted(rows, key=lambda r: -(r.volume_divine or 0.0))
    elif mode == "below_avg":
        rows = sorted((r for r in rows if r.vs_avg is not None and r.vs_avg < 0),
                      key=lambda r: r.vs_avg)
    elif mode == "up_24h":
        rows = sorted((r for r in rows if r.change_24h is not None), key=lambda r: -r.change_24h)
    else:
        raise ValueError(f"ไม่รู้จัก mode: {mode}")
    return rows[:top]


def to_unit(divine: float, snapshot: PriceSnapshot, unit: str) -> float:
    """ราคา divine -> หน่วยที่เลือก (divine/exalted/chaos) ตามอัตราตอนนี้."""
    d = snapshot.prices.get("divine orb")
    if unit == "divine" or d is None:
        return divine
    return divine * (d.exalted_value if unit == "exalted" else d.chaos_value)


def pct_text(pct: float | None) -> str:
    if pct is None:
        return "—"
    arrow = "▲" if pct >= 0.5 else "▼" if pct <= -0.5 else "■"
    return f"{arrow}{abs(pct):.0f}%"


# ---- CLI --------------------------------------------------------------------

def _paths() -> tuple[str, str]:
    from .config import data_dir

    return os.path.join(data_dir(), "history"), os.path.join(data_dir(), "paper_trades.json")


def _print_summary(snapshot, points, args) -> None:
    from .scan import format_number

    short = {"divine": "div", "exalted": "ex", "chaos": "c"}[args.unit]
    rows = market_rows(snapshot, points, time.time())
    modes = [args.mode] if args.mode else ["up", "down", "below_avg"]
    for mode in modes:
        ranked = rank(rows, mode, args.min_volume, args.top)
        print(f"\n== {MODES[mode]} — วอลุ่ม ≥ {args.min_volume:g} div ==")
        if not ranked:
            hint = " (ประวัติในเครื่องยังไม่พอ — เปิดโปรแกรมทิ้งไว้สักพัก)" if "ในเครื่อง" in MODES[mode] else ""
            print(f"  (ไม่มีรายการ){hint}")
            continue
        print(f"  {'ชื่อ':32} {'ราคา':>10}  {'poe.ninja':>10}  {'24 ชม.':>7}  {'เทียบเฉลี่ย':>9}  วอลุ่ม")
        for r in ranked:
            days = f" {r.change_days}ว" if r.change_pct is not None else "   "
            price = f"{format_number(to_unit(r.divine, snapshot, args.unit), 3)} {short}"
            print(f"  {r.name[:32]:32} {price:>10}  {pct_text(r.change_pct) + days:>10}  "
                  f"{pct_text(r.change_24h):>7}  {pct_text(r.vs_avg):>9}  "
                  f"{(r.volume_divine or 0):,.0f} div")
    print("\n% วัดเป็น divine · ข้อมูลในอดีต ไม่ใช่คำทำนาย · ยังไม่หักส่วนต่างซื้อ-ขายในเกม")


def _print_trades(book, snapshot, league) -> None:
    from .paper import evaluate
    from .scan import format_number

    trades = book.trades(league)
    if not trades:
        print(f'ยังไม่มีเทรดสมมติในลีก {league} — ลอง: py -m poe_price.market buy "Orb of Chance" 50')
        return
    now = time.time()
    total_cost = total_value = 0.0
    print(f"  {'#':>3} {'ชื่อ':28} {'จำนวน':>7} {'ซื้อ (div)':>10} {'ตอนนี้':>10} "
          f"{'เทียบถือ div':>12} {'เทียบถือ ex':>11} {'วัน':>5}")
    for t in trades:
        r = evaluate(t, snapshot, now)
        status = "" if t.is_open else "  (ขายแล้ว)"
        if r is None:
            print(f"  {t.id:>3} {t.name[:28]:28} {t.qty:>7g}  — ไม่มีราคาตอนนี้")
            continue
        total_cost += r.cost_divine
        total_value += r.value_divine
        print(f"  {t.id:>3} {t.name[:28]:28} {t.qty:>7g} {format_number(t.entry_divine, 3):>10} "
              f"{format_number(r.price_divine, 3):>10} {r.pct_vs_divine:>+11.1f}% "
              f"{r.pct_vs_exalted:>+10.1f}% {r.days:>5.1f}{status}")
    if total_cost > 0:
        print(f"\nรวม: จ่าย {format_number(total_cost, 4)} div -> ตอนนี้ {format_number(total_value, 4)} div "
              f"({(total_value / total_cost - 1) * 100:+.1f}% เทียบถือ divine)")
    print("ราคากลาง poe.ninja — ยังไม่หักส่วนต่างซื้อ-ขายในเกม")


def main(argv: list[str] | None = None) -> int:
    import argparse

    from .history import PriceHistory
    from .paper import PaperBook
    from .repository import PriceRepository
    from .trade import TradeError

    for stream in (sys.stdout, sys.stderr):  # console Windows (cp874/cp1252) พิมพ์ไทย/▲ ไม่ได้
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass

    p = argparse.ArgumentParser(prog="py -m poe_price.market",
                                description="สรุปตลาด currency + เทรดสมมติ (ไม่ซื้อขายจริง)")
    p.add_argument("action", nargs="?", default="summary",
                   choices=["summary", "buy", "trades", "sell", "remove", "book"])
    p.add_argument("args", nargs="*", help='buy: ชื่อ จำนวน · sell/remove: เลขรายการ')
    p.add_argument("--league", "-l", default=None, help="ลีก (ดีฟอลต์ = ลีกในหน้าตั้งค่า)")
    p.add_argument("--mode", "-m", choices=list(MODES), default=None)
    p.add_argument("--min-volume", type=float, default=DEFAULT_MIN_VOLUME)
    p.add_argument("--top", "-n", type=int, default=15)
    p.add_argument("--unit", "-u", choices=["divine", "exalted", "chaos"], default="divine")
    p.add_argument("--real", action="store_true",
                   help="buy/sell ที่ราคาจริงใน Currency Exchange ของ GGG (แทนราคากลาง poe.ninja)")
    args = p.parse_args(argv)

    if args.league is None:
        from .config import AppConfig

        args.league = AppConfig.load().league
    history_dir, book_path = _paths()
    book = PaperBook(book_path)

    if args.action == "remove":
        try:
            book.remove(_trade_id(args.args))
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
        print("ลบแล้ว")
        return 0

    print(f"กำลังดึงราคาจาก poe.ninja (league={args.league}) ...")
    snapshot = PriceRepository(league=args.league).fetch()
    if snapshot.item_count == 0:
        print("ดึงราคาไม่ได้เลย — เช็คชื่อลีกหรือการเชื่อมต่ออินเทอร์เน็ต", file=sys.stderr)
        return 1
    history = PriceHistory(history_dir)
    history.record(args.league, snapshot)

    def exchange_book(key: str):
        from .exchange import order_book
        from .trade import TradeClient

        return order_book(TradeClient(), args.league, snapshot, key)

    try:
        if args.action == "book":
            if not args.args:
                p.error('book ต้องมีชื่อ เช่น book "Orb of Chance"')
            from .exchange import book_text
            from .paper import find_currency

            print(book_text(exchange_book(find_currency(snapshot, " ".join(args.args))), snapshot))
        elif args.action == "summary":
            _print_summary(snapshot, history.points(args.league), args)
        elif args.action == "buy":
            if len(args.args) < 2:
                p.error('buy ต้องมีชื่อและจำนวน เช่น buy "Orb of Chance" 50')
            name = " ".join(args.args[:-1])
            try:
                qty = float(args.args[-1])
            except ValueError:
                raise ValueError(f'จำนวนต้องเป็นตัวเลข (ได้ "{args.args[-1]}")') from None
            price = None
            if args.real:
                from .paper import find_currency

                price = exchange_book(find_currency(snapshot, name)).ask_divine()
                if price is None:
                    raise ValueError("ตอนนี้ไม่มีใครขายใน Exchange — ยังไม่ได้ซื้อสมมติ")
            t = book.open(snapshot, args.league, name, qty, price_divine=price)
            print(f"ซื้อสมมติ #{t.id}: {t.qty:g}x {t.name} @ {t.entry_divine:.4g} div "
                  f"(รวม {t.qty * t.entry_divine:.4g} div)")
        elif args.action == "sell":
            trade_id = _trade_id(args.args)
            price = None
            if args.real:
                trade = next((t for t in book.trades() if t.id == trade_id), None)
                if trade is not None and trade.is_open:
                    price = exchange_book(trade.key).bid_divine()
                    if price is None:
                        raise ValueError("ตอนนี้ไม่มีใครรับซื้อใน Exchange — ยังไม่ได้ขายสมมติ")
            t = book.close(trade_id, snapshot, price_divine=price)
            print(f"ขายสมมติ #{t.id}: {t.name} @ {t.exit_divine:.4g} div")
            _print_trades(book, snapshot, args.league)
        else:
            _print_trades(book, snapshot, args.league)
    except (ValueError, TradeError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


def _trade_id(values: list[str]) -> int:
    try:
        return int(values[0].lstrip("#"))
    except (IndexError, ValueError):
        raise SystemExit("ต้องระบุเลขรายการ เช่น sell 3") from None


if __name__ == "__main__":
    raise SystemExit(main())
