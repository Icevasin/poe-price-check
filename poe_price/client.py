"""poe.ninja (PoE2) exchange API client.

ยิงไปที่ exchange/current/overview ทีละ "type" แล้ว parse JSON ออกมาเป็น
dict ของ {key -> PriceEntry}. ใช้ urllib จาก standard library ล้วน ไม่มี dep.

รูปร่าง response (exchange/current/overview):
  items[]      -> { id, name }            ใช้ map id -> ชื่อแสดงผล
  lines[]      -> { id, primaryValue }    ราคาในสกุล primary ของลีก
  core.primary -> "divine" | "exalted"    primaryValue คิดเป็นสกุลไหน
  core.rates   -> { exalted, divine, ... } กี่หน่วยของสกุลนั้น = 1 primary
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request

from dataclasses import dataclass, replace

from .models import ItemPrice, PriceEntry
from .normalizer import normalize

BASE_URL = "https://poe.ninja/poe2/api/economy/exchange/current/overview"
# รายชื่อลีกทั้งหมด (host เดียวกับราคา — poe.ninja เท่านั้น ตาม SECURITY.md)
LEAGUES_URL = "https://poe.ninja/poe2/api/data/index-state"

# หมวด "GENERAL" ของ poe.ninja ที่ยิง exchange API ได้จริง (ยืนยันกับลีก Runes of Aldur).
# ครอบคลุมของที่โผล่ในเกือบทุก panel รวม alloy (อยู่ในหมวด Verisium). ต้นฉบับใช้แค่ 5
# หมวด (Currency/Runes/Expedition/Verisium/UncutGems) เพราะทำเฉพาะ panel Verisium Remnant —
# เราดึงกว้างกว่าเพื่อตีราคาของทั่วไปได้. ปรับชุดได้ผ่าน PriceRepository(types=...).
# ชื่อ type ภายในของ poe.ninja ไม่ตรงกับ slug บน URL เสมอไป — ที่ต่าง:
#   slug omens          -> type "Ritual"    (omen ได้จาก Ritual)
#   slug abyssal-bones  -> type "Abyss"
#   slug breach-catalyst-> type "Breach"
#   slug liquid-emotions-> type "Delirium"
# (ที่เหลือ slug = PascalCase ของ slug ตรง ๆ). ทุก type ใช้ exchange endpoint + โครงสร้าง JSON เดียวกัน.
EXCHANGE_TYPES: tuple[str, ...] = (
    "Currency", "Fragments", "UncutGems", "LineageSupportGems", "Essences",
    "SoulCores", "Idols", "Runes", "Expedition", "Verisium",
    "Ritual", "Abyss", "Breach", "Delirium",
)

# ของแบบ "ชิ้น" (unique / tablet) ใช้อีก endpoint: stash item overview. รูปร่าง JSON ต่างจาก
# exchange (ชื่อ/base/variant อยู่ใน lines เลย) แต่ core.rates เหมือนกัน. ชื่อ unique ซ้ำกันได้
# หลาย base จึงเก็บแยกเป็น ItemPrice ทุก variant แล้วให้ matcher เลือกเอง (ดู matcher.resolve_unique).
ITEM_URL = "https://poe.ninja/poe2/api/economy/stash/current/item/overview"
UNIQUE_TYPES: tuple[str, ...] = (
    "UniqueWeapons", "UniqueArmours", "UniqueAccessories", "UniqueJewels",
    "UniqueFlasks", "UniqueCharms", "UniqueTablets",
)
# precursor tablet ราคาแยกตาม rarity (variant Normal/Magic/Rare) — เก็บแยกจาก unique
TABLET_TYPE = "PrecursorTablets"
ITEM_TYPES: tuple[str, ...] = (*UNIQUE_TYPES, TABLET_TYPE)
# ไม่ดึง UniqueRelics: ตอนนี้ poe.ninja ตอบ error สำหรับ PoE2 (ไม่มีหมวดนี้แล้ว)

# poe.ninja กรอง bot ด้วย User-Agent/Referer — เลียนแบบ browser ปกติ.
_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/148.0.0.0 Safari/537.36"
)


class PriceFetchError(RuntimeError):
    """ดึงราคาของ type หนึ่งไม่สำเร็จ (HTTP error / network / JSON เพี้ยน)."""


def build_request(league: str, exchange_type: str) -> urllib.request.Request:
    slug = league.replace(" ", "").lower()
    type_slug = exchange_type.lower()
    query = urllib.parse.urlencode({"league": league, "type": exchange_type})
    url = f"{BASE_URL}?{query}"
    headers = {
        "User-Agent": _USER_AGENT,
        "Referer": f"https://poe.ninja/poe2/economy/{slug}/{type_slug}",
        "Accept": "application/json",
    }
    return urllib.request.Request(url, headers=headers)


@dataclass(frozen=True, slots=True)
class Fetched:
    """ผลดึง 1 หมวด + ข้อมูล cache จาก header ของ poe.ninja.

    - data:      ข้อมูลที่ parse แล้ว; None = ตอบ 304 (ไม่เปลี่ยนจาก etag ที่ส่งไป -> ใช้ของเดิม)
    - etag:      ส่งกลับไปใน If-None-Match รอบหน้า (ข้อมูลไม่เปลี่ยน = ได้ 304 เบามาก)
    - fresh_for: อีกกี่วินาที cache ของ poe.ninja จะหมดอายุ (max-age - Age); None = ไม่บอก
                 (เช่น item overview ที่เป็น no-cache) — ดึงก่อนหมดอายุก็ได้ข้อมูลชุดเดิม
    """

    data: object | None
    etag: str | None = None
    fresh_for: float | None = None


_MAX_AGE = re.compile(r"max-age=(\d+)")


def cache_freshness(headers) -> float | None:
    """จาก Cache-Control: max-age + Age -> วินาทีที่ข้อมูลใน cache ยังสด. ไม่มี max-age -> None."""
    m = _MAX_AGE.search(headers.get("Cache-Control") or "")
    if not m:
        return None
    try:
        age = float(headers.get("Age") or 0)
    except ValueError:
        age = 0.0
    return max(0.0, int(m.group(1)) - age)


def _read(req: urllib.request.Request, what: str, timeout: float,
          etag: str | None = None) -> tuple[str | None, str | None, float | None]:
    """ยิง request -> (ข้อความ หรือ None ถ้า 304, etag, fresh_for)."""
    if etag:
        req.add_header("If-None-Match", etag)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            headers = resp.headers
            return resp.read().decode("utf-8"), headers.get("ETag"), cache_freshness(headers)
    except urllib.error.HTTPError as exc:
        if exc.code == 304 and etag:
            headers = exc.headers or {}
            return None, headers.get("ETag") or etag, cache_freshness(headers)
        raise PriceFetchError(f"{what}: HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise PriceFetchError(f"{what}: {exc}") from exc


def fetch_exchange(league: str, exchange_type: str, timeout: float = 30.0,
                   etag: str | None = None) -> Fetched:
    """ดึงราคา exchange 1 หมวด (ส่ง etag เดิมมาได้ -> 304 = data None). fail -> PriceFetchError."""
    raw, new_etag, fresh = _read(build_request(league, exchange_type), exchange_type, timeout, etag)
    if raw is None:
        return Fetched(None, new_etag, fresh)
    try:
        return Fetched(parse_response(raw), new_etag, fresh)
    except (ValueError, AttributeError, TypeError) as exc:
        raise PriceFetchError(f"{exchange_type}: {exc}") from exc


def fetch_type(league: str, exchange_type: str, timeout: float = 30.0) -> dict[str, PriceEntry]:
    """ดึงและ parse ราคา 1 หมวด. ถ้า fail จะ raise PriceFetchError."""
    return fetch_exchange(league, exchange_type, timeout).data


def _kebab(pascal: str) -> str:
    """UniqueArmours -> unique-armours (slug บน URL ของ poe.ninja ใช้ใส่ Referer)."""
    out = []
    for i, ch in enumerate(pascal):
        if ch.isupper() and i:
            out.append("-")
        out.append(ch.lower())
    return "".join(out)


def build_item_request(league: str, item_type: str) -> urllib.request.Request:
    slug = league.replace(" ", "").lower()
    query = urllib.parse.urlencode({"league": league, "type": item_type})
    headers = {
        "User-Agent": _USER_AGENT,
        "Referer": f"https://poe.ninja/poe2/economy/{slug}/{_kebab(item_type)}",
        "Accept": "application/json",
    }
    return urllib.request.Request(f"{ITEM_URL}?{query}", headers=headers)


def fetch_items(league: str, item_type: str, timeout: float = 30.0,
                etag: str | None = None) -> Fetched:
    """ดึงของแบบชิ้น (unique/tablet) 1 หมวด (ส่ง etag เดิมมาได้ -> 304 = data None)."""
    raw, new_etag, fresh = _read(build_item_request(league, item_type), item_type, timeout, etag)
    if raw is None:
        return Fetched(None, new_etag, fresh)
    try:
        return Fetched(parse_item_response(raw, item_type), new_etag, fresh)
    except (ValueError, AttributeError, TypeError) as exc:
        raise PriceFetchError(f"{item_type}: {exc}") from exc


def fetch_item_type(league: str, item_type: str, timeout: float = 30.0) -> list[ItemPrice]:
    """ดึงและ parse ราคาของแบบชิ้น (unique/tablet) 1 หมวด. fail จะ raise PriceFetchError."""
    return fetch_items(league, item_type, timeout).data


def fetch_league_index(timeout: float = 10.0) -> tuple[list[str], list[str]]:
    """ดึงรายชื่อลีกจาก poe.ninja -> (ลีกที่เปิดอยู่, ลีกที่ปิดไปแล้ว). fail จะ raise PriceFetchError.

    ลีกที่เปิดอยู่ใช้เติมตัวเลือกในหน้า Settings (ลีกใหม่มาไม่ต้องออกเวอร์ชันใหม่);
    ลีกที่ปิดแล้วใช้ตัดสินว่าต้องย้ายลีกใน config อัตโนมัติไหม (ดู pick_migration).
    """
    headers = {
        "User-Agent": _USER_AGENT,
        "Referer": "https://poe.ninja/poe2/economy",
        "Accept": "application/json",
    }
    req = urllib.request.Request(LEAGUES_URL, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        raise PriceFetchError(f"leagues: HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise PriceFetchError(f"leagues: {exc}") from exc
    try:
        return parse_league_index(raw)
    except (ValueError, AttributeError) as exc:  # JSON เพี้ยน/ผิดรูป
        raise PriceFetchError(f"leagues: {exc}") from exc


def fetch_leagues(timeout: float = 10.0) -> list[str]:
    """รายชื่อลีกที่เปิดอยู่ตอนนี้ (ดู fetch_league_index)."""
    return fetch_league_index(timeout)[0]


def _league_names(obj: dict, key: str) -> list[str]:
    names: list[str] = []
    for league in obj.get(key) or []:
        name = league.get("name")
        if isinstance(name, str) and name and name not in names:
            names.append(name)
    return names


def parse_league_index(raw: str) -> tuple[list[str], list[str]]:
    """แปลง JSON ของ index-state -> (economyLeagues, oldEconomyLeagues) เป็นรายชื่อ
    (คงลำดับจาก API: ลีกใหม่มาก่อน). ฟังก์ชันบริสุทธิ์ เทสต์ offline ได้."""
    obj = json.loads(raw)
    return _league_names(obj, "economyLeagues"), _league_names(obj, "oldEconomyLeagues")


def parse_leagues(raw: str) -> list[str]:
    """รายชื่อลีกที่เปิดอยู่จาก JSON ของ index-state (ดู parse_league_index)."""
    return parse_league_index(raw)[0]


# ลีกถาวร — ไม่ใช่ลีกชั่วคราวที่ควรย้ายไปหา (และไม่มีวันปิด)
_PERMANENT_LEAGUES = frozenset({"Standard", "Hardcore", "Early Access", "HC Early Access"})


def pick_migration(current: str, leagues: list[str], old_leagues: list[str]) -> str | None:
    """ถ้าลีก `current` ปิดไปแล้ว คืนลีกปัจจุบันที่ควรย้ายไป; ไม่งั้นคืน None.

    ย้ายเฉพาะลีกที่ poe.ninja บอกว่า "ปิดแล้ว" จริง (อยู่ใน old_leagues และไม่อยู่ใน leagues)
    — ชื่อลีกที่ผู้ใช้พิมพ์เอง/สะกดผิดจะไม่ถูกแตะ. คนเล่น HC ย้ายไปลีก HC ใหม่.
    ลีกปัจจุบัน = ลีกแรกตามลำดับ API (ลีกใหม่มาก่อน) ที่ไม่ใช่ลีกถาวร.
    """
    if current in leagues or current not in old_leagues:
        return None
    hardcore = current.startswith("HC ")
    for name in leagues:
        if name not in _PERMANENT_LEAGUES and name.startswith("HC ") == hardcore:
            return name
    return None


def parse_response(raw: str) -> dict[str, PriceEntry]:
    """แปลง JSON string -> {key -> PriceEntry}. แยกออกมาเป็นฟังก์ชันบริสุทธิ์
    เพื่อทดสอบได้แบบ offline โดยไม่ต้องยิงเน็ต."""
    result: dict[str, PriceEntry] = {}
    obj = json.loads(raw)

    # id -> ชื่อแสดงผล
    name_map: dict[str, str] = {}
    for item in obj.get("items") or []:
        item_id = item.get("id")
        name = item.get("name")
        if item_id is not None and name is not None:
            name_map[item_id] = name

    to_entry = _entry_maker(obj)

    for line in obj.get("lines") or []:
        line_id = line.get("id")
        if line_id is None or line_id not in name_map:
            continue
        key = normalize(name_map[line_id])
        if not key:
            continue
        primary_value = line.get("primaryValue")
        if primary_value is None:
            # poe.ninja รู้จักไอเทมแต่ยังไม่มีข้อมูลซื้อขาย — เก็บไว้แต่ mark ว่าไม่มีข้อมูล.
            result[key] = PriceEntry(0.0, 0.0, has_market_data=False, name=name_map[line_id],
                                     trade_id=str(line_id))
            continue
        entry = to_entry(float(primary_value), line.get("sparkline"),
                         line.get("volumePrimaryValue"), name=name_map[line_id])
        pair = line.get("maxVolumeCurrency")
        result[key] = replace(entry, trade_id=str(line_id),
                              pair=pair if isinstance(pair, str) and pair else None)

    return result


def sparkline_change(spark) -> tuple[float | None, int]:
    """sparkline ของ poe.ninja -> (% ที่เปลี่ยน, จำนวนวันที่ครอบคลุม).
    data = % เทียบวันแรกที่มีข้อมูล รายวัน 7 จุด (None = วันที่ยังไม่มีข้อมูล).
    มีข้อมูลน้อยกว่า 2 จุด = บอกแนวโน้มไม่ได้ -> (None, 0)."""
    if not isinstance(spark, dict):
        return None, 0
    points = [p for p in (spark.get("data") or []) if isinstance(p, (int, float))]
    change = spark.get("totalChange")
    if len(points) < 2 or not isinstance(change, (int, float)):
        return None, 0
    return float(change), len(points) - 1


def _entry_maker(obj: dict):
    """คืนฟังก์ชัน primaryValue -> PriceEntry ตาม core.rates ของ response นั้น
    (exchange กับ item overview ใช้ core รูปแบบเดียวกัน).

    rates[x] = กี่ x เท่ากับ 1 หน่วยของ primary. ถ้า primary คือ divine/exalted เอง
    rate ของมันคือ 1 โดยปริยาย (และมักไม่อยู่ใน rates)."""
    core = obj.get("core") or {}
    primary = core.get("primary") or "divine"
    rates = core.get("rates") or {}
    divine_per_primary = 1.0 if primary == "divine" else float(rates.get("divine") or 0.0)
    exalted_per_primary = 1.0 if primary == "exalted" else float(rates.get("exalted") or 1.0)
    chaos_per_primary = 1.0 if primary == "chaos" else float(rates.get("chaos") or 0.0)

    def to_entry(primary_value: float, spark=None, volume=None, name: str = "") -> PriceEntry:
        change, days = sparkline_change(spark)
        volume_divine = (float(volume) * divine_per_primary
                         if isinstance(volume, (int, float)) else None)
        return PriceEntry(
            primary_value * divine_per_primary,
            round(primary_value * exalted_per_primary, 1),
            round(primary_value * chaos_per_primary, 1),
            change_pct=change,
            change_days=days,
            volume_divine=volume_divine,
            name=name,
        )

    return to_entry


def parse_item_response(raw: str, category: str = "") -> list[ItemPrice]:
    """แปลง JSON ของ stash item overview -> list ของ ItemPrice (ฟังก์ชันบริสุทธิ์ เทสต์ offline ได้).
    ข้ามแถวที่ไม่มีชื่อ/ไม่มีราคา. ไม่รวมของ corrupted (ราคาคนละตลาดกับของปกติ)."""
    obj = json.loads(raw)
    to_entry = _entry_maker(obj)
    items: list[ItemPrice] = []
    for line in obj.get("lines") or []:
        name = line.get("name")
        value = line.get("primaryValue")
        if not isinstance(name, str) or not name or value is None or line.get("corrupted"):
            continue
        items.append(ItemPrice(
            name=name,
            base_type=line.get("baseType") or "",
            entry=to_entry(float(value), line.get("sparkLine") or line.get("sparkline")),
            listings=int(line.get("listingCount") or 0),
            variant=line.get("variant") or None,
            category=category,
        ))
    return items
