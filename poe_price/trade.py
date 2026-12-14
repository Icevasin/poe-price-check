"""ราคาราย mod ของ precursor tablet ผ่าน Trade API ทางการของ GGG (pathofexile.com).

poe.ninja มีแค่ราคา tablet ทั้งชิ้นตาม rarity — ไม่มีราคาแยกตาม mod. ที่นี่จึงถาม trade
ทีละ mod: "tablet base นี้ rarity นี้ ที่มี mod นี้ ขายกันเท่าไหร่" แล้วเอาค่ากลาง (median)
ของรายการที่ถูกที่สุดไม่เกิน 10 รายการ. ถามแบบ "mod ครบชุดนี้" อีกครั้งเป็นราคาทั้งชิ้นด้วย.

ข้อตกลงเพื่อความปลอดภัย/มารยาท (ดู SECURITY.md):
  - **ปิดไว้เป็นค่าเริ่มต้น** — ผู้ใช้ต้องเปิดเองในหน้าตั้งค่า
  - ถามเฉพาะตอนผู้เล่นกด Ctrl+C บน tablet magic/rare เท่านั้น (ไม่วนถามเอง)
  - เคารพ rate limit ตาม header X-Rate-Limit-* ของ GGG + Retry-After เมื่อโดน 429;
    ต้องรอนานเกินไปก็หยุดถาม (ไม่ยิงซ้ำ)
  - cache ผล 1 ชั่วโมง (tablet เดิม/mod เดิมไม่ถามซ้ำ)
  - User-Agent บอกชื่อโปรแกรมตรง ๆ, ไม่ส่ง cookie/บัญชีผู้เล่น (POESESSID) ใด ๆ

ใช้ urllib ล้วน (stdlib). ส่วนที่เป็นตรรกะ (แปลง mod เป็น stat id, สร้าง query, คิด median,
rate limiter) เป็นฟังก์ชัน/คลาสบริสุทธิ์ ฉีด HTTP/clock ปลอมเทสต์ได้ offline.

รูปแบบ API (trade2 — โครงเดียวกับ trade ของ PoE1):
  GET  /api/trade2/data/stats                     -> {result:[{id, entries:[{id, text, type}]}]}
  POST /api/trade2/search/poe2/<league>           -> {id, result:[item ids...], total}
  GET  /api/trade2/fetch/<id,id,...>?query=<id>   -> {result:[{listing:{price:{amount, currency}}}]}
  GET  /api/trade2/data/static                    -> {result:[{id, entries:[{id, text}]}]}  (id ของ currency)
  POST /api/trade2/exchange/poe2/<league>         -> Currency Exchange (ดู exchange.py)
"""

from __future__ import annotations

import json
import re
import statistics
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from dataclasses import dataclass

from . import __version__
from .item_text import ParsedItem
from .models import PriceSnapshot
from .normalizer import normalize
from .quote import ModQuote

TRADE_HOST = "https://www.pathofexile.com"
STATS_URL = f"{TRADE_HOST}/api/trade2/data/stats"
SEARCH_URL = f"{TRADE_HOST}/api/trade2/search/poe2/{{league}}"
FETCH_URL = f"{TRADE_HOST}/api/trade2/fetch/{{ids}}?query={{query}}"
STATIC_URL = f"{TRADE_HOST}/api/trade2/data/static"
EXCHANGE_URL = f"{TRADE_HOST}/api/trade2/exchange/poe2/{{league}}"
EXCHANGE_CACHE_SECONDS = 120  # ราคาใน Exchange ขยับเร็ว — cache สั้น ๆ พอกันกดซ้ำ

USER_AGENT = f"PoePriceCheck/{__version__}"

MAX_LISTINGS = 10            # เอาราคาจากรายการที่ถูกสุดกี่รายการ
CACHE_SECONDS = 60 * 60      # cache ผลต่อ query
MAX_WAIT_SECONDS = 20.0      # rate limit ให้รอนานกว่านี้ -> หยุดถาม (ไม่ค้างผู้ใช้)

# ตัวเลขในข้อความ mod: "+12", "-3", "12.5", "1,000"
_NUMBER = re.compile(r"[+-]?\d[\d,]*(?:\.\d+)?")
# markup ใน stat text บางตัว: "[Tag|ข้อความ]" -> ข้อความ, "[ข้อความ]" -> ข้อความ
_MARKUP = re.compile(r"\[(?:[^\]|]*\|)?([^\]]*)\]")
_SPACES = re.compile(r"\s+")


class TradeError(RuntimeError):
    """ถาม trade ไม่สำเร็จ (เน็ต/HTTP/รูปแบบตอบกลับ/rate limit นานเกิน)."""


# ---- แปลง mod -> stat id ----------------------------------------------------


def mod_template(text: str) -> str:
    """ข้อความ mod / stat text -> template สำหรับจับคู่: ตัวเลขเป็น "#", ตัวเล็ก, ช่องว่างเดียว.
    "+12% to Fire Resistance" กับ "+#% to Fire Resistance" ได้ "#% to fire resistance" เหมือนกัน."""
    t = _MARKUP.sub(r"\1", text)
    t = _NUMBER.sub("#", t)
    t = t.replace("+#", "#").replace("-#", "#")
    return _SPACES.sub(" ", t).strip().lower()


def build_stat_index(obj: dict, groups: tuple[str, ...] = ("explicit",)) -> dict[str, tuple[str, ...]]:
    """JSON (parse แล้ว) ของ /data/stats -> {template -> (stat id, ...)} เฉพาะกลุ่มที่ต้องการ.
    template เดียวอาจมีหลาย id (ข้อความเหมือนกันแต่เป็น stat คนละตัว) -> เก็บทั้งหมด."""
    index: dict[str, list[str]] = {}
    for group in obj.get("result") or []:
        if group.get("id") not in groups:
            continue
        for entry in group.get("entries") or []:
            stat_id, text = entry.get("id"), entry.get("text")
            if isinstance(stat_id, str) and isinstance(text, str):
                ids = index.setdefault(mod_template(text), [])
                if stat_id not in ids:
                    ids.append(stat_id)
    return {k: tuple(v) for k, v in index.items()}


def build_currency_ids(obj: dict) -> dict[str, str]:
    """/data/static -> {ชื่อ normalize แล้ว: id} ของทุกหมวด (currency, rune, essence, ...)."""
    ids: dict[str, str] = {}
    for group in (obj or {}).get("result") or []:
        for entry in (group or {}).get("entries") or []:
            text, entry_id = (entry or {}).get("text"), (entry or {}).get("id")
            if isinstance(text, str) and isinstance(entry_id, str) and entry_id:
                ids.setdefault(normalize(text), entry_id)
    return ids


def stat_group(stat_ids: tuple[str, ...]) -> dict:
    """กลุ่ม stat filter ของ query: id เดียว = "and", หลาย id (ข้อความกำกวม) = "count" อย่างน้อย 1."""
    filters = [{"id": i} for i in stat_ids]
    if len(stat_ids) == 1:
        return {"type": "and", "filters": filters}
    return {"type": "count", "value": {"min": 1}, "filters": filters}


def build_query(base_type: str, rarity: str, groups: list[dict]) -> dict:
    """query ค้น tablet base + rarity + กลุ่ม stat, เรียงราคาถูกสุดก่อน, เฉพาะคนที่ออนไลน์."""
    return {
        "query": {
            "status": {"option": "online"},
            "type": base_type,
            "stats": groups,
            "filters": {"type_filters": {"filters": {"rarity": {"option": rarity.lower()}}}},
        },
        "sort": {"price": "asc"},
    }


# ---- แปลงราคา ----------------------------------------------------------------


def to_divine(amount: float, currency: str, snapshot: PriceSnapshot) -> float | None:
    """ราคาบน trade (จำนวน + id ของ currency) -> divine โดยใช้อัตราจาก poe.ninja.
    รองรับ divine/exalted/chaos (ที่คนตั้งราคากันเกือบทั้งหมด); อื่น ๆ คืน None (ข้ามรายการนั้น)."""
    if currency == "divine":
        return amount
    divine = snapshot.prices.get("divine orb")
    if divine is None:
        return None
    per_divine = {"exalted": divine.exalted_value, "chaos": divine.chaos_value}.get(currency)
    if not per_divine:
        return None
    return amount / per_divine


def median_price(listings: list[tuple[float, str]], snapshot: PriceSnapshot) -> tuple[float, int] | None:
    """[(amount, currency)] -> (median เป็น divine, จำนวนรายการที่ใช้). ไม่มีราคาใช้ได้ -> None."""
    values = []
    for amount, currency in listings:
        value = to_divine(amount, currency, snapshot)
        if value is not None and value > 0:
            values.append(value)
    if not values:
        return None
    return statistics.median(values), len(values)


# ---- rate limit ---------------------------------------------------------------


class RateLimiter:
    """นับคำขอของตัวเองให้อยู่ใต้กฎของ GGG (อ่านจาก header) + เว้นระยะเมื่อโดนลงโทษ.

    header ตัวอย่าง:  X-Rate-Limit-Rules: Ip
                      X-Rate-Limit-Ip: 5:10:60,15:60:300       (hits:period:penalty)
                      X-Rate-Limit-Ip-State: 1:10:0,1:60:0     (hits:period:กำลังโดนลงโทษกี่วินาที)
    ก่อนได้ header ครั้งแรก ใช้กฎแบบระวังไว้ก่อน. เผื่อ 1 คำขอเสมอ (ไม่ชนเพดานพอดี)."""

    DEFAULT_RULES = ((3, 10.0), (10, 60.0))

    def __init__(self, clock=time.monotonic) -> None:
        self._clock = clock
        self.rules: list[tuple[int, float]] = list(self.DEFAULT_RULES)
        self._history: deque[float] = deque(maxlen=200)
        self.blocked_until = 0.0

    def record(self) -> None:
        self._history.append(self._clock())

    def wait_time(self) -> float:
        now = self._clock()
        wait = max(0.0, self.blocked_until - now)
        for hits, period in self.rules:
            recent = [t for t in self._history if now - t < period]
            allowed = max(1, hits - 1)
            if len(recent) >= allowed:
                wait = max(wait, recent[len(recent) - allowed] + period - now)
        return wait

    def update(self, headers) -> None:
        names = (headers.get("X-Rate-Limit-Rules") or "").split(",")
        rules: list[tuple[int, float]] = []
        now = self._clock()
        for name in (n.strip() for n in names if n.strip()):
            limit = headers.get(f"X-Rate-Limit-{name}") or ""
            state = headers.get(f"X-Rate-Limit-{name}-State") or ""
            for part in limit.split(","):
                try:
                    hits, period, _ = (int(x) for x in part.split(":"))
                    rules.append((hits, float(period)))
                except ValueError:
                    continue
            for part in state.split(","):
                try:
                    _, _, penalty = (int(x) for x in part.split(":"))
                except ValueError:
                    continue
                if penalty > 0:
                    self.blocked_until = max(self.blocked_until, now + penalty)
        if rules:
            self.rules = rules

    def penalize(self, seconds: float) -> None:
        self.blocked_until = max(self.blocked_until, self._clock() + max(1.0, seconds))


# ---- client -------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class TradePrice:
    divine: float
    listings: int


def _default_http(method: str, url: str, body: bytes | None, timeout: float):
    """ยิง HTTP จริง -> (status, headers, text). HTTPError ก็คืน status/headers (ไว้อ่าน rate limit)."""
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.headers, resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers, ""
    except (urllib.error.URLError, TimeoutError) as exc:
        raise TradeError(f"trade: {exc}") from exc


class TradeClient:
    """คุยกับ trade2 API อย่างสุภาพ: limiter แยก search/fetch, cache ผล, thread-safe (ถามทีละคำขอ).

    http/clock/sleep ฉีดของปลอมได้ (เทสต์ offline)."""

    def __init__(self, http=_default_http, clock=time.monotonic, sleep=time.sleep,
                 timeout: float = 15.0) -> None:
        self._http = http
        self._clock = clock
        self._sleep = sleep
        self._timeout = timeout
        self._lock = threading.Lock()
        self._search_limit = RateLimiter(clock)
        self._fetch_limit = RateLimiter(clock)
        self._exchange_limit = RateLimiter(clock)  # Exchange มีโควตาของตัวเอง
        self._stats: dict[str, tuple[str, ...]] | None = None
        self._currency_ids: dict[str, str] | None = None
        self._cache: dict[str, tuple[float, TradePrice | None]] = {}
        self._exchange_cache: dict[str, tuple[float, dict]] = {}

    def _call(self, limiter: RateLimiter, method: str, url: str, body: dict | None = None) -> dict:
        wait = limiter.wait_time()
        if wait > MAX_WAIT_SECONDS:
            raise TradeError(f"trade ติด rate limit — ลองใหม่ในอีก {wait:.0f} วินาที")
        if wait > 0:
            self._sleep(wait)
        limiter.record()
        data = json.dumps(body).encode("utf-8") if body is not None else None
        status, headers, text = self._http(method, url, data, self._timeout)
        if headers is not None:
            limiter.update(headers)
        if status == 429:
            retry = 60.0
            try:
                retry = float((headers or {}).get("Retry-After") or 60)
            except ValueError:
                pass
            limiter.penalize(retry)
            raise TradeError(f"trade ติด rate limit — ลองใหม่ในอีก {retry:.0f} วินาที")
        if status == 403:
            raise TradeError("GGG ปฏิเสธคำขอ (HTTP 403) — อาจติดการยืนยันตัวตนของเว็บ "
                             "ลองเปิดหน้า trade ในเบราว์เซอร์แทน")
        if status != 200:
            raise TradeError(f"trade: HTTP {status}")
        try:
            return json.loads(text)
        except ValueError as exc:
            raise TradeError(f"trade: ตอบกลับไม่ใช่ JSON ({exc})") from exc

    def stat_index(self) -> dict[str, tuple[str, ...]]:
        """ตาราง template -> stat id (ดึงครั้งเดียวต่อการเปิดโปรแกรม)."""
        with self._lock:
            if self._stats is None:
                self._stats = build_stat_index(self._call(self._fetch_limit, "GET", STATS_URL))
            return self._stats

    def currency_ids(self) -> dict[str, str]:
        """ชื่อ currency (normalize แล้ว) -> id ที่ Exchange ใช้ (ดึงครั้งเดียวต่อการเปิดโปรแกรม)."""
        with self._lock:
            if self._currency_ids is None:
                self._currency_ids = build_currency_ids(self._call(self._fetch_limit, "GET", STATIC_URL))
            return self._currency_ids

    def exchange(self, league: str, have: str, want: str) -> dict:
        """ถาม Currency Exchange: ใครให้ `want` แลกกับ `have` ของเราบ้าง (เรียงถูกสุดก่อน).
        คืน JSON ดิบ (parse ใน exchange.py). cache EXCHANGE_CACHE_SECONDS วินาที."""
        body = {"engine": "new", "sort": {"have": "asc"},
                "query": {"status": {"option": "online"}, "have": [have], "want": [want]}}
        key = f"{league}|{have}|{want}"
        with self._lock:
            hit = self._exchange_cache.get(key)
            if hit is not None and self._clock() - hit[0] < EXCHANGE_CACHE_SECONDS:
                return hit[1]
            result = self._call(self._exchange_limit, "POST",
                                EXCHANGE_URL.format(league=urllib.parse.quote(league)), body)
            self._exchange_cache[key] = (self._clock(), result)
            return result

    def price(self, league: str, query: dict, snapshot: PriceSnapshot) -> TradePrice | None:
        """ราคา median ของรายการที่ถูกสุด (≤ MAX_LISTINGS) สำหรับ query นี้. ไม่มีของขาย -> None."""
        key = league + "|" + json.dumps(query, sort_keys=True)
        with self._lock:
            hit = self._cache.get(key)
            if hit is not None and self._clock() - hit[0] < CACHE_SECONDS:
                return hit[1]
            url = SEARCH_URL.format(league=urllib.parse.quote(league))
            found = self._call(self._search_limit, "POST", url, query)
            ids = [i for i in (found.get("result") or []) if isinstance(i, str)][:MAX_LISTINGS]
            result = None
            if ids and found.get("id"):
                fetch_url = FETCH_URL.format(ids=",".join(ids),
                                             query=urllib.parse.quote(str(found["id"])))
                fetched = self._call(self._fetch_limit, "GET", fetch_url)
                listings = []
                for entry in fetched.get("result") or []:
                    price = ((entry or {}).get("listing") or {}).get("price") or {}
                    amount, currency = price.get("amount"), price.get("currency")
                    if isinstance(amount, (int, float)) and isinstance(currency, str):
                        listings.append((float(amount), currency))
                med = median_price(listings, snapshot)
                if med is not None:
                    result = TradePrice(divine=med[0], listings=med[1])
            self._cache[key] = (self._clock(), result)
            return result


# ---- ราคาราย mod ของ tablet ---------------------------------------------------

WHOLE_ITEM_LABEL = "ทั้งชิ้น (mod ชุดนี้)"
_TABLET_BASE = re.compile(r"([A-Z][\w']* Tablet)\b")


def tablet_base(item: ParsedItem, snapshot: PriceSnapshot) -> str | None:
    """ชื่อ base ของ tablet ที่ใช้ค้น trade. magic รวม affix ไว้ในชื่อ
    ("Abundant Delirium Tablet of the Hunt") จึงต้องหา base ที่ซ่อนอยู่ข้างใน."""
    padded = f" {normalize(item.base_type)} "
    for variants in snapshot.tablets.values():
        for it in variants.values():
            if it.base_type and f" {normalize(it.base_type)} " in padded:
                return it.base_type
    m = _TABLET_BASE.search(item.base_type)
    return m.group(1) if m else None


def tablet_mod_quotes(client: TradeClient, league: str, item: ParsedItem,
                      snapshot: PriceSnapshot, on_update=None,
                      should_stop=None) -> tuple[ModQuote, ...]:
    """ถามราคา tablet: แถวแรก = ทั้งชิ้น (mod ครบชุด), ถัดไป = ทีละ mod.
    เรียก on_update(tuple ของ ModQuote) ทุกครั้งที่ได้ผลเพิ่ม (ให้ UI ทยอยโชว์).
    should_stop() คืน True = เลิกถามต่อ (เช่นผู้เล่นกด Ctrl+C ชิ้นใหม่แล้ว — ไม่เปลือง rate limit).
    รันบน worker thread เท่านั้น (ยิงเน็ต + อาจรอ rate limit)."""
    rows = [ModQuote(WHOLE_ITEM_LABEL)] + [ModQuote(m) for m in item.mods]

    def publish() -> None:
        if on_update is not None:
            on_update(tuple(rows))

    base = tablet_base(item, snapshot)
    if base is None:
        rows = [ModQuote(r.text, note="ไม่รู้จัก base") for r in rows]
        publish()
        return tuple(rows)

    try:
        index = client.stat_index()
    except TradeError as exc:
        rows = [ModQuote(r.text, note=str(exc) if i == 0 else "-") for i, r in enumerate(rows)]
        publish()
        return tuple(rows)

    groups: list[dict | None] = [None]  # index 0 = แถวทั้งชิ้น (สร้างจาก known ด้านล่าง)
    for i, mod in enumerate(item.mods, start=1):
        ids = index.get(mod_template(mod))
        if ids:
            groups.append(stat_group(ids))
        else:
            groups.append(None)
            rows[i] = ModQuote(mod, note="ไม่รู้จัก mod")
    known = [g for g in groups[1:] if g is not None]
    if not known:
        rows[0] = ModQuote(WHOLE_ITEM_LABEL, note="-")
        publish()
        return tuple(rows)
    publish()

    jobs = [(0, known)] + [(i, [g]) for i, g in enumerate(groups) if i > 0 and g is not None]
    for row, job_groups in jobs:
        if should_stop is not None and should_stop():
            return tuple(rows)
        try:
            got = client.price(league, build_query(base, item.rarity, job_groups), snapshot)
        except TradeError as exc:
            # หยุดทั้งชุด (rate limit/เน็ต) — ที่เหลือบอกเหตุผล ไม่ถามต่อ
            for r in range(len(rows)):
                if rows[r].divine is None and not rows[r].note:
                    rows[r] = ModQuote(rows[r].text, note="หยุด" if r != row else str(exc))
            publish()
            return tuple(rows)
        if got is None:
            rows[row] = ModQuote(rows[row].text, note="ไม่มีของขาย")
        else:
            rows[row] = ModQuote(rows[row].text, divine=got.divine, listings=got.listings)
        publish()
    return tuple(rows)
