"""เทรดสมมติ (paper trading) — จดว่า "ถ้าซื้อ X ตอนนี้" แล้วดูว่าถ้าขายวันนี้ได้/เสียกี่ %.

ไม่ซื้อขายจริง ไม่แตะเกม — แค่จดราคาจาก poe.ninja ลงไฟล์ในเครื่อง
(<โฟลเดอร์ข้อมูล>/paper_trades.json) แล้วคำนวณกำไร/ขาดทุนจากราคาปัจจุบัน.

กำไร/ขาดทุนวัด 2 แบบ:
  - เทียบถือ divine:  มูลค่าเป็น divine ตอนนี้ เทียบกับ divine ที่จ่ายไป
                      (บวก = ดีกว่าถือ divine เฉย ๆ)
  - เทียบถือ exalted: แบบเดียวกันแต่คิดเป็น exalted (ใช้อัตรา ex/div ตอนซื้อกับตอนนี้)
ค่าเริ่มต้นใช้ราคากลางของ poe.ninja (ยังไม่หักส่วนต่างซื้อ-ขาย). ถ้าเปิดใช้ Trade ของ GGG
จะซื้อสมมติที่ราคา "ซื้อได้ทันที" และขายที่ราคา "ขายได้ทันที" จาก Currency Exchange จริง
(exchange.py) — กำไร/ขาดทุนจึงรวมส่วนต่างแล้ว (price_source = "exchange").

stdlib ล้วน; ใช้จาก Tk thread หรือ CLI เท่านั้น (ไม่มี lock).
"""

from __future__ import annotations

import json
import os
import shutil
import time
from dataclasses import asdict, dataclass, replace

from .matcher import resolve
from .models import PriceSnapshot
from .normalizer import normalize

_DAY = 86400.0


@dataclass(frozen=True, slots=True)
class PaperTrade:
    id: int
    league: str
    key: str                     # key ใน snapshot.prices
    name: str                    # ชื่อแสดงผล
    qty: float
    entry_divine: float          # ราคาต่อชิ้นตอนซื้อ (divine)
    entry_ex_per_divine: float   # อัตรา exalted ต่อ divine ตอนซื้อ
    opened_at: float
    exit_divine: float | None = None
    exit_ex_per_divine: float | None = None
    closed_at: float | None = None
    entry_source: str = "ninja"  # "ninja" = ราคากลาง, "exchange" = ราคาซื้อได้ทันทีจาก Exchange
    exit_source: str | None = None

    @property
    def is_open(self) -> bool:
        return self.closed_at is None


@dataclass(frozen=True, slots=True)
class TradeResult:
    trade: PaperTrade
    price_divine: float          # ราคาต่อชิ้นตอนนี้ (หรือตอนขาย)
    value_divine: float          # มูลค่ารวมตอนนี้
    cost_divine: float           # ที่จ่ายไปตอนซื้อ
    pct_vs_divine: float         # % กำไร/ขาดทุน เทียบถือ divine
    pct_vs_exalted: float        # % กำไร/ขาดทุน เทียบถือ exalted
    days: float                  # ถือมากี่วัน

    @property
    def pnl_divine(self) -> float:
        return self.value_divine - self.cost_divine


def find_currency(snapshot: PriceSnapshot, name: str) -> str:
    """ชื่อ -> key ของ currency ใน snapshot.prices (ทนพิมพ์ผิดนิดหน่อย).
    ไม่เจอ / ไม่ใช่ currency (เช่น unique) / ไม่มีราคา -> ValueError ข้อความไทย."""
    key = normalize(name)
    if key not in snapshot.prices:
        result = resolve(snapshot, name)
        if result.item is not None or result.key not in snapshot.prices:
            raise ValueError(f'ไม่พบ currency ชื่อ "{name}" (เทรดสมมติได้เฉพาะของใน Currency Exchange)')
        key = result.key
    entry = snapshot.prices[key]
    if not entry.has_market_data or entry.divine_value <= 0:
        raise ValueError(f'"{entry.name or name}" ยังไม่มีราคาซื้อขาย')
    return key


def _ex_per_divine(snapshot: PriceSnapshot) -> float:
    divine = snapshot.prices.get("divine orb")
    if divine is None or divine.exalted_value <= 0:
        raise ValueError("ยังไม่มีราคา Divine Orb — รอดึงราคาให้เสร็จก่อน")
    return divine.exalted_value


def evaluate(trade: PaperTrade, snapshot: PriceSnapshot, now: float) -> TradeResult | None:
    """กำไร/ขาดทุนของรายการ. รายการที่ยังเปิดแต่ตอนนี้ไม่มีราคา (เปลี่ยนลีก ฯลฯ) -> None."""
    if trade.is_open:
        entry = snapshot.prices.get(trade.key)
        divine = snapshot.prices.get("divine orb")
        if entry is None or not entry.has_market_data or divine is None:
            return None
        price, ex_rate, end = entry.divine_value, divine.exalted_value, now
    else:
        price, ex_rate, end = trade.exit_divine, trade.exit_ex_per_divine, trade.closed_at
    cost = trade.qty * trade.entry_divine
    value = trade.qty * price
    cost_ex = cost * trade.entry_ex_per_divine
    value_ex = value * ex_rate
    return TradeResult(
        trade=trade,
        price_divine=price,
        value_divine=value,
        cost_divine=cost,
        pct_vs_divine=(value / cost - 1.0) * 100.0 if cost > 0 else 0.0,
        pct_vs_exalted=(value_ex / cost_ex - 1.0) * 100.0 if cost_ex > 0 else 0.0,
        days=max(0.0, end - trade.opened_at) / _DAY,
    )


class PaperBook:
    """สมุดจดเทรดสมมติ (เก็บเป็น JSON ไฟล์เดียว ทุกลีกรวมกัน)."""

    def __init__(self, path: str, clock=time.time) -> None:
        self.path = path
        self._clock = clock
        self._trades: list[PaperTrade] = []
        self._next_id = 1
        self._load()

    def trades(self, league: str | None = None) -> list[PaperTrade]:
        return [t for t in self._trades if league is None or t.league == league]

    def open(self, snapshot: PriceSnapshot, league: str, name: str, qty: float,
             price_divine: float | None = None) -> PaperTrade:
        """ซื้อสมมติ qty ชิ้นที่ราคาตอนนี้ (price_divine = ราคาซื้อจริงจาก Exchange ถ้ามี;
        ไม่ส่ง = ราคากลาง poe.ninja). ข้อมูลผิด -> ValueError ข้อความไทย."""
        if not qty or qty <= 0:
            raise ValueError("จำนวนต้องมากกว่า 0")
        key = find_currency(snapshot, name)
        entry = snapshot.prices[key]
        trade = PaperTrade(
            id=self._next_id, league=league, key=key, name=entry.name or name, qty=float(qty),
            entry_divine=price_divine if price_divine else entry.divine_value,
            entry_ex_per_divine=_ex_per_divine(snapshot), opened_at=self._clock(),
            entry_source="exchange" if price_divine else "ninja",
        )
        self._next_id += 1
        self._trades.append(trade)
        self._save()
        return trade

    def close(self, trade_id: int, snapshot: PriceSnapshot,
              price_divine: float | None = None) -> PaperTrade:
        """ขายสมมติที่ราคาตอนนี้ (price_divine = ราคาขายจริงจาก Exchange ถ้ามี) แล้วล็อกผลไว้."""
        trade = self._get(trade_id)
        if not trade.is_open:
            raise ValueError(f"รายการ #{trade_id} ขายไปแล้ว")
        entry = snapshot.prices.get(trade.key)
        if entry is None or not entry.has_market_data:
            raise ValueError(f'ตอนนี้ไม่มีราคา "{trade.name}" (ลีกตรงกับตอนซื้อไหม?)')
        closed = replace(trade, exit_divine=price_divine if price_divine else entry.divine_value,
                         exit_ex_per_divine=_ex_per_divine(snapshot), closed_at=self._clock(),
                         exit_source="exchange" if price_divine else "ninja")
        self._trades[self._trades.index(trade)] = closed
        self._save()
        return closed

    def remove(self, trade_id: int) -> None:
        self._trades.remove(self._get(trade_id))
        self._save()

    def _get(self, trade_id: int) -> PaperTrade:
        for trade in self._trades:
            if trade.id == trade_id:
                return trade
        raise ValueError(f"ไม่มีรายการ #{trade_id}")

    def _load(self) -> None:
        try:
            with open(self.path, encoding="utf-8") as f:
                obj = json.load(f)
            self._trades = [PaperTrade(**t) for t in obj.get("trades") or []]
            self._next_id = max([int(obj.get("next_id") or 1)] + [t.id + 1 for t in self._trades])
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            # ไฟล์เสีย — สำรองไว้เป็น .broken (เผื่อกู้) แล้วเริ่มสมุดว่าง
            print(f"[PaperBook] อ่าน {self.path} ไม่ได้: {exc}")
            try:
                shutil.copyfile(self.path, self.path + ".broken")
            except OSError:
                pass

    def _save(self) -> None:
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"next_id": self._next_id, "trades": [asdict(t) for t in self._trades]},
                      f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)  # เขียนแบบ atomic: ไฟล์ไม่เสียถ้าปิดโปรแกรมกลางคัน
