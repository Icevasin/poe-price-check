"""ราคาซื้อ-ขายจริงจาก Currency Exchange ของ GGG (order book) — ปิดไว้เป็นค่าเริ่มต้น.

poe.ninja ให้แค่ "ราคากลาง" — แต่ใน Exchange ของเกม ราคาที่ซื้อได้ทันที (ask) แพงกว่าราคาที่
ขายได้ทันที (bid) เสมอ. ส่วนต่างนี้คือต้นทุนจริงของการเทรด: ซื้อแล้วขายคืนทันทีจะขาดทุนเท่านี้.
ที่นี่ถาม Exchange 2 ฝั่ง (ใช้ trade API ทางการผ่าน TradeClient — rate limit/cache เดียวกัน):

  ฝั่งซื้อ:  have=[pair] want=[ของ]  -> คนที่ขาย "ของ" รับ pair  -> ราคา = pair ที่จ่าย / ของที่ได้
  ฝั่งขาย:  have=[ของ] want=[pair]  -> คนที่ซื้อ "ของ" จ่าย pair -> ราคา = pair ที่ได้ / ของที่จ่าย

pair = currency ที่แลกกับของนั้นมากสุดตาม poe.ninja (ส่วนใหญ่ exalted; ของแพง = divine).

รูปแบบ response (โครงเดียวกับ bulk exchange ของ PoE1):
  {"id": ..., "total": n, "result": {"<listing id>": {"listing": {"offers": [
      {"exchange": {"currency": "<สิ่งที่ผู้ขายอยากได้>", "amount": a},
       "item":     {"currency": "<สิ่งที่ผู้ขายให้>",     "amount": b, "stock": s}}]}}}}
ไม่เก็บชื่อบัญชี/ข้อความ whisper ของผู้ขาย — ใช้แค่อัตราแลกและสต็อก.
"""

from __future__ import annotations

import json
import time
import urllib.parse
from dataclasses import dataclass
from datetime import datetime

from .models import PriceEntry, PriceSnapshot
from .scan import format_number
from .trade import TRADE_HOST, TradeClient, TradeError, to_divine

TOP_OFFERS = 5           # โชว์/เฉลี่ยกี่รายการแรกของแต่ละฝั่ง
_QUOTES = ("exalted", "divine", "chaos")  # pair ที่แปลงเป็น divine ได้ (ด้วยอัตรา poe.ninja)


@dataclass(frozen=True, slots=True)
class Offer:
    pay_currency: str     # สิ่งที่เราจ่าย (ผู้ขายอยากได้)
    pay_amount: float
    get_currency: str     # สิ่งที่เราได้ (ผู้ขายให้)
    get_amount: float
    stock: float          # ผู้ขายมี get_currency เหลือเท่าไหร่

    @property
    def rate(self) -> float:
        """จ่ายกี่หน่วยต่อของที่ได้ 1 หน่วย."""
        return self.pay_amount / self.get_amount


def parse_offers(obj: dict, pay: str, get: str) -> list[Offer]:
    """JSON ของ Exchange -> รายการที่ "เราจ่าย pay ได้ get" (เรียงคุ้มสุดก่อน). ข้อมูลเพี้ยนข้าม."""
    raw = (obj or {}).get("result")
    entries = raw.values() if isinstance(raw, dict) else raw if isinstance(raw, list) else []
    offers: list[Offer] = []
    for entry in entries:
        listing = (entry or {}).get("listing") if isinstance(entry, dict) else None
        for off in (listing or {}).get("offers") or []:
            ex, it = (off or {}).get("exchange") or {}, (off or {}).get("item") or {}
            if ex.get("currency") != pay or it.get("currency") != get:
                continue
            a, b, stock = ex.get("amount"), it.get("amount"), it.get("stock")
            if not all(isinstance(v, (int, float)) and v > 0 for v in (a, b)):
                continue
            stock = float(stock) if isinstance(stock, (int, float)) else float(b)
            if stock < b:  # ของไม่พอแลกแม้แต่ 1 ชุด
                continue
            offers.append(Offer(pay, float(a), get, float(b), stock))
    offers.sort(key=lambda o: o.rate)
    return offers


@dataclass(frozen=True, slots=True)
class BookSide:
    """ราคาต่อ "ของ" 1 ชิ้น เป็นหน่วย pair: [(ราคา, จำนวนของที่แลกได้ที่ราคานั้น)] เรียงคุ้มสุดก่อน."""
    levels: tuple[tuple[float, float], ...]

    @property
    def best(self) -> float | None:
        return self.levels[0][0] if self.levels else None

    @property
    def depth(self) -> float:
        """จำนวนของรวมใน TOP_OFFERS รายการแรก."""
        return sum(q for _, q in self.levels[:TOP_OFFERS])


@dataclass(frozen=True, slots=True)
class OrderBook:
    key: str              # key ใน snapshot.prices
    name: str
    pair: str             # "exalted" / "divine" / "chaos"
    asks: BookSide        # ซื้อได้ทันทีที่ราคานี้ (ถูกสุดก่อน)
    bids: BookSide        # ขายได้ทันทีที่ราคานี้ (แพงสุดก่อน)
    divine_per_pair: float | None  # แปลงราคา pair -> divine (อัตรา poe.ninja)
    fetched_at: float

    @property
    def spread_pct(self) -> float | None:
        """ส่วนต่าง % (เทียบราคาซื้อ) = ขาดทุนถ้าซื้อแล้วขายคืนทันที."""
        ask, bid = self.asks.best, self.bids.best
        if ask is None or bid is None or ask <= 0:
            return None
        return (ask - bid) / ask * 100.0

    def ask_divine(self) -> float | None:
        return self._divine(self.asks.best)

    def bid_divine(self) -> float | None:
        return self._divine(self.bids.best)

    def _divine(self, value: float | None) -> float | None:
        if value is None or self.divine_per_pair is None:
            return None
        return value * self.divine_per_pair


def build_book(key: str, name: str, pair: str, buy_offers: list[Offer], sell_offers: list[Offer],
               divine_per_pair: float | None, fetched_at: float) -> OrderBook:
    """buy_offers = จ่าย pair ได้ของ; sell_offers = จ่ายของได้ pair."""
    asks = tuple((o.rate, o.stock) for o in buy_offers)
    # ขาย: จ่ายของ a ชิ้นได้ pair b -> ได้ b/a ต่อชิ้น; ผู้ซื้อมี pair = stock -> รับของได้ stock/ราคา ชิ้น
    bids = sorted(((o.get_amount / o.pay_amount, o.stock * o.pay_amount / o.get_amount)
                   for o in sell_offers), key=lambda lv: -lv[0])
    return OrderBook(key, name, pair, BookSide(asks), BookSide(tuple(bids)), divine_per_pair,
                     fetched_at)


def pick_pair(key: str, entry: PriceEntry) -> str:
    """แลกกับอะไร: ตาม poe.ninja (คู่ที่วอลุ่มสูงสุด) ถ้าแปลงเป็น divine ได้; ไม่งั้น
    ของแพง (≥ 1 div) ใช้ divine, ที่เหลือ exalted. Divine Orb เองแลกกับ exalted."""
    if entry.pair in _QUOTES and entry.pair != entry.trade_id:
        return entry.pair
    if key == "divine orb":
        return "exalted"
    return "divine" if entry.divine_value >= 1.0 else "exalted"


def _divine_per(pair: str, snapshot: PriceSnapshot) -> float | None:
    return to_divine(1.0, pair, snapshot)


def resolve_trade_id(client: TradeClient, key: str, entry: PriceEntry) -> str:
    """id ของของนี้ใน Exchange: จาก /data/static ของ GGG (ชื่อตรงกัน) ไม่งั้นใช้ id ของ poe.ninja."""
    try:
        ids = client.currency_ids()
    except TradeError:
        ids = {}
    trade_id = ids.get(key) or entry.trade_id
    if not trade_id:
        raise TradeError(f'ไม่รู้ id ของ "{entry.name or key}" ใน Currency Exchange')
    return trade_id


def order_book(client: TradeClient, league: str, snapshot: PriceSnapshot, key: str,
               clock=time.time) -> OrderBook:
    """ถาม Exchange 2 ฝั่งของ currency นี้ (2 คำขอ). ติด rate limit/403 -> TradeError ข้อความไทย."""
    entry = snapshot.prices.get(key)
    if entry is None:
        raise TradeError(f'ไม่พบ "{key}" ในราคาจาก poe.ninja')
    item_id = resolve_trade_id(client, key, entry)
    pair = pick_pair(key, entry)
    buy = parse_offers(client.exchange(league, pair, item_id), pay=pair, get=item_id)
    sell = parse_offers(client.exchange(league, item_id, pair), pay=item_id, get=pair)
    return build_book(key, entry.name or key, pair, buy, sell, _divine_per(pair, snapshot), clock())


def exchange_web_url(league: str, have: str, want: str) -> str:
    """ลิงก์หน้า Currency Exchange บนเว็บ GGG (เปิดในเบราว์เซอร์เมื่อถามผ่านโปรแกรมไม่ได้)."""
    q = json.dumps({"exchange": {"status": {"option": "online"}, "have": [have], "want": [want]}},
                   separators=(",", ":"))
    return (f"{TRADE_HOST}/trade2/exchange/poe2/{urllib.parse.quote(league)}"
            f"?q={urllib.parse.quote(q)}")


def book_text(ob, snapshot) -> str:
    """OrderBook -> ข้อความหลายบรรทัดสำหรับแสดงผล."""
    short = {"divine": "div", "exalted": "ex", "chaos": "c"}.get(ob.pair, ob.pair)
    when = datetime.fromtimestamp(ob.fetched_at).strftime("%H:%M:%S")
    lines = [f"{ob.name} — แลกกับ {ob.pair} (Currency Exchange ของ GGG, {when})"]

    def side(label, best, divine, qty_text) -> str:
        if best is None:
            return f"{label}: ไม่มีรายการ (ตอนนี้ไม่มีใครออนไลน์ตั้งไว้)"
        approx = f" (≈{format_number(divine, 3)} div)" if divine is not None and ob.pair != "divine" else ""
        return f"{label}: {format_number(best, 4)} {short}{approx} · {qty_text}"

    lines.append(side("ซื้อได้ทันที", ob.asks.best, ob.ask_divine(),
                      f"มีของ {ob.asks.depth:,.0f} ชิ้นใน 5 รายการแรก"))
    lines.append(side("ขายได้ทันที", ob.bids.best, ob.bid_divine(),
                      f"รับซื้อ {ob.bids.depth:,.0f} ชิ้นใน 5 รายการแรก"))
    tail = []
    if ob.spread_pct is not None:
        tail.append(f"ส่วนต่าง {ob.spread_pct:.1f}% — ซื้อแล้วขายคืนทันทีจะขาดทุนเท่านี้")
    entry = snapshot.prices.get(ob.key)
    if entry is not None and ob.divine_per_pair:
        tail.append(f"ราคากลาง poe.ninja {format_number(entry.divine_value / ob.divine_per_pair, 4)} {short}")
    if tail:
        lines.append(" · ".join(tail))
    return "\n".join(lines)
