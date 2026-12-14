"""PriceRepository — เก็บราคาในหน่วยความจำ + cache + auto-refresh.

หน้าที่:
  - ดึงทุก exchange type + ของแบบชิ้น (unique/tablet) พร้อมกัน (concurrent) แล้ว merge เป็น snapshot เดียว
  - เผยแพร่ snapshot แบบ atomic (อ่านระหว่าง refresh ไม่เห็นข้อมูลครึ่ง ๆ กลาง ๆ)
  - auto-refresh เบื้องหลัง ตามรอบ cache ของ poe.ninja: แต่ละหมวดถูกดึงใหม่ตอน cache
    ของหมวดนั้นหมดอายุ (Cache-Control max-age - Age) ไม่บอกอายุ = ทุก 30 นาที
    ส่ง ETag เดิมไปด้วย ข้อมูลไม่เปลี่ยน = ได้ 304 (เบามาก) แล้วใช้ของเดิม
  - ค้นราคาด้วยชื่อไอเทม (normalize ให้อัตโนมัติ)

ใช้ standard library ล้วน: threading + concurrent.futures.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor

from .client import (EXCHANGE_TYPES, ITEM_TYPES, TABLET_TYPE, Fetched,
                     fetch_exchange, fetch_items)
from .matcher import MatchResult, resolve
from .models import ItemPrice, PriceEntry, PriceSnapshot
from .normalizer import normalize

DEFAULT_REFRESH_SECONDS = 30 * 60  # 30 นาที ตามต้นฉบับ (ใช้เมื่อ poe.ninja ไม่บอกอายุ cache)
MIN_REFRESH_SECONDS = 60           # ไม่ยิงถี่กว่านาทีละครั้ง ไม่ว่า header จะบอกอะไร
RETRY_SECONDS = 5 * 60             # หมวดที่ดึงพลาด ลองใหม่ใน 5 นาที (ใช้ราคาเดิมไปก่อน)
CACHE_SLACK_SECONDS = 15           # รอหลัง cache หมดอายุนิดหน่อย ให้ poe.ninja สร้างชุดใหม่ทัน
DUE_WINDOW_SECONDS = 60            # หมวดที่จะครบกำหนดในอีก <= 60 วิ ดึงไปพร้อมกันเลย
MATCH_CACHE_MAX = 5000             # จำผล match ได้กี่ข้อความต่อชุดราคา (กันโตไม่หยุด)


def refresh_delay(fresh_for: float | None, interval: float = DEFAULT_REFRESH_SECONDS) -> float:
    """อีกกี่วินาทีควรดึงหมวดนี้ใหม่: ตอน cache ของ poe.ninja หมดอายุ (+เผื่อ) แต่ไม่ถี่กว่า
    MIN_REFRESH_SECONDS และไม่ห่างกว่า interval. ไม่รู้อายุ cache -> interval."""
    if fresh_for is None:
        return interval
    return max(MIN_REFRESH_SECONDS, min(interval, fresh_for + CACHE_SLACK_SECONDS))
_EMPTY = PriceSnapshot(prices={}, keys_by_length={}, fetched_at=None)


class PriceRepository:
    def __init__(
        self,
        league: str = "Conquerors of Wraeclast",
        timeout: float = 30.0,
        types: tuple[str, ...] | None = None,
        item_types: tuple[str, ...] | None = None,
        fetch_exchange=fetch_exchange,
        fetch_items=fetch_items,
        clock=time.monotonic,
        interval: float = DEFAULT_REFRESH_SECONDS,
    ) -> None:
        self.league = league
        self.timeout = timeout
        self.types = types if types is not None else EXCHANGE_TYPES
        self.item_types = item_types if item_types is not None else ITEM_TYPES
        self._lock = threading.Lock()
        self._snapshot = _EMPTY
        self._generation = 0
        # จำผล match ของข้อความที่เคยเจอ (กด F9 ซ้ำหน้าเดิม OCR มักได้ข้อความเดิม)
        # ผูกกับ snapshot — ได้ราคาชุดใหม่ = เริ่มจำใหม่. MatchResult เป็น frozen ใช้ร่วมกันได้.
        self._match_cache: tuple[PriceSnapshot, dict[str, MatchResult]] = (_EMPTY, {})
        self._timer: threading.Timer | None = None
        self._on_update: list = []
        # ฉีดได้ในเทสต์ (offline): ตัวดึงแต่ละแบบ + นาฬิกา
        self._fetch_exchange = fetch_exchange
        self._fetch_items = fetch_items
        self._clock = clock
        self.interval = interval
        # cache ต่อหมวด: (kind, type) -> [etag, data, due] (due = เวลา clock ที่ควรดึงใหม่)
        self._cache: dict[tuple[str, str], list] = {}
        self._cache_league: str | None = None
        self._fetch_lock = threading.Lock()  # fetch ทีละรอบ (auto-refresh กับกด refresh ชนกันได้)

    # ---- อ่านสถานะ (thread-safe) -------------------------------------------

    @property
    def snapshot(self) -> PriceSnapshot:
        with self._lock:
            return self._snapshot

    @property
    def generation(self) -> int:
        """เพิ่มขึ้น 1 ทุกครั้งที่ refresh สำเร็จ — ใช้เช็คว่าราคาเปลี่ยนไหม
        (มีประโยชน์ตอนทำ OCR cache ในอนาคต)."""
        with self._lock:
            return self._generation

    @property
    def item_count(self) -> int:
        return self.snapshot.item_count

    @property
    def last_fetched_at(self) -> float | None:
        return self.snapshot.fetched_at

    def on_update(self, callback) -> None:
        """ลงทะเบียน callback ที่จะถูกเรียกหลัง refresh สำเร็จทุกครั้ง.
        callback ถูกเรียกบน background thread — ฝั่ง UI ต้อง marshal เอง."""
        self._on_update.append(callback)

    # ---- ดึงราคา -----------------------------------------------------------

    def fetch(self, only_due: bool = False) -> PriceSnapshot:
        """ดึงราคา, merge, แล้ว publish snapshot ใหม่. คืน snapshot นั้น.

        only_due=False (ค่าเริ่มต้น เช่นตอนเปิดโปรแกรม/กด refresh): ถามทุกหมวด
        only_due=True (auto-refresh): ถามเฉพาะหมวดที่ cache ของ poe.ninja หมดอายุแล้ว
        ทุกหมวดส่ง ETag เดิมไป — ข้อมูลไม่เปลี่ยน = 304 ใช้ของเดิม.
        หมวดไหน fail จะใช้ข้อมูลเดิมของหมวดนั้น (ถ้ามี) แล้วลองใหม่ใน RETRY_SECONDS."""
        with self._fetch_lock:
            if self._cache_league != self.league:  # เปลี่ยนลีก = ข้อมูลเดิมใช้ไม่ได้
                self._cache.clear()
                self._cache_league = self.league
            now = self._clock()
            jobs = [("exchange", t) for t in self.types] + [("items", t) for t in self.item_types]
            if only_due:
                jobs = [j for j in jobs if self._due(j) <= now + DUE_WINDOW_SECONDS]
            if jobs:
                with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
                    fetched = list(pool.map(self._fetch_one, jobs))
                for job, result in zip(jobs, fetched):
                    self._store(job, result, now)
            return self._publish()

    def _due(self, job: tuple[str, str]) -> float:
        entry = self._cache.get(job)
        return entry[2] if entry else float("-inf")

    def _fetch_one(self, job: tuple[str, str]) -> Fetched | None:
        kind, name = job
        entry = self._cache.get(job)
        # ส่ง etag เฉพาะเมื่อมีข้อมูลเดิมให้ใช้ตอนได้ 304
        etag = entry[0] if entry and entry[1] is not None else None
        fetcher = self._fetch_exchange if kind == "exchange" else self._fetch_items
        try:
            return fetcher(self.league, name, self.timeout, etag=etag)
        except Exception as exc:
            print(f"[PriceRepository] {exc}")
            return None

    def _store(self, job: tuple[str, str], result: Fetched | None, now: float) -> None:
        entry = self._cache.setdefault(job, [None, None, now])
        if result is None:  # fail -> ใช้ของเดิม แล้วลองใหม่เร็ว ๆ
            entry[2] = now + min(RETRY_SECONDS, self.interval)
            return
        if result.data is not None:  # 304 -> data None = ของเดิมยังใช้ได้
            entry[1] = result.data
        entry[0] = result.etag
        entry[2] = now + refresh_delay(result.fresh_for, self.interval)

    def _publish(self) -> PriceSnapshot:
        merged: dict[str, PriceEntry] = {}
        item_results: list[tuple[str, list[ItemPrice]]] = []
        for kind, name in [("exchange", t) for t in self.types]:
            data = (self._cache.get((kind, name)) or [None, None])[1]
            if data:
                merged.update(data)
        for name in self.item_types:
            data = (self._cache.get(("items", name)) or [None, None])[1]
            item_results.append((name, data or []))
        uniques, tablets = build_item_index(item_results)

        # ถ้าไม่มีข้อมูลเลยแต่เคยมีราคาแล้ว (ไม่น่าเกิดเพราะ fail ใช้ของเดิม) -> คงราคาเดิมไว้
        if not merged and not uniques and not tablets and self.item_count > 0:
            print("[PriceRepository] refresh ได้ 0 รายการ (เน็ตหลุด?) — คงราคาเดิมไว้")
            return self.snapshot

        keys_by_length: dict[int, list[str]] = {}
        for key in merged:
            keys_by_length.setdefault(len(key), []).append(key)

        snapshot = PriceSnapshot(
            prices=merged,
            keys_by_length=keys_by_length,
            fetched_at=time.time(),
            uniques=uniques,
            tablets=tablets,
            unique_keys_by_length=keys_by_len(uniques),
        )
        with self._lock:
            self._snapshot = snapshot
            self._generation += 1

        for callback in list(self._on_update):
            try:
                callback(snapshot)
            except Exception as exc:  # callback พังไม่ควรทำให้ refresh พัง
                print(f"[PriceRepository] on_update callback failed: {exc}")
        return snapshot

    def next_refresh_in(self) -> float:
        """อีกกี่วินาทีถึงรอบ auto-refresh ถัดไป (หมวดที่ครบกำหนดเร็วที่สุด)."""
        with self._fetch_lock:
            dues = [entry[2] for entry in self._cache.values()]
        if not dues:
            return self.interval
        wait = min(dues) - self._clock()
        return max(MIN_REFRESH_SECONDS, min(self.interval, wait))

    # ---- auto-refresh ------------------------------------------------------

    def start_auto_refresh(self, interval: float | None = None) -> None:
        """ดึงทันที 1 ครั้ง แล้วดึงซ้ำเบื้องหลังตามรอบ cache ของแต่ละหมวด
        (ไม่ห่างกว่า interval วินาที; ค่าเริ่มต้น 30 นาที)."""
        if interval is not None:
            self.interval = interval
        self.fetch()
        self._schedule()

    def _schedule(self) -> None:
        timer = threading.Timer(self.next_refresh_in(), self._tick)
        timer.daemon = True
        with self._lock:
            self._timer = timer
        timer.start()

    def _tick(self) -> None:
        try:
            self.fetch(only_due=True)
        finally:
            with self._lock:
                stopped = self._timer is None
            if not stopped:
                self._schedule()

    def stop(self) -> None:
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None

    # ---- ค้นราคา -----------------------------------------------------------

    def get(self, name: str) -> PriceEntry | None:
        """ค้นราคาแบบ exact ด้วยชื่อไอเทม (จะ normalize ให้เอง). คืน None ถ้าไม่เจอเป๊ะ.
        ถ้าต้องการให้ทนชื่อเพี้ยน (OCR) ใช้ match() แทน."""
        from .normalizer import normalize

        return self.snapshot.prices.get(normalize(name))

    def match(self, name: str) -> MatchResult:
        """จับคู่ชื่อไอเทมเข้ากับราคาแบบ fuzzy: gem -> exact -> prefix -> fuzzy.
        คืน MatchResult เสมอ (แม้ miss) — ดู .matched(), .entry, .method, .exact.
        ผลถูกจำไว้จนกว่าจะได้ราคาชุดใหม่ (ไม่เกิน MATCH_CACHE_MAX ข้อความ)."""
        snapshot = self.snapshot
        owner, cache = self._match_cache
        if owner is not snapshot:
            cache = {}
            self._match_cache = (snapshot, cache)
        result = cache.get(name)
        if result is None:
            result = resolve(snapshot, name)
            if len(cache) < MATCH_CACHE_MAX:
                cache[name] = result
        return result

    # ---- context manager ---------------------------------------------------

    def __enter__(self) -> PriceRepository:
        return self

    def __exit__(self, *exc) -> None:
        self.stop()


def keys_by_len(keys) -> dict[int, list[str]]:
    """จัด key ตามความยาว (index ให้ fuzzy matcher)."""
    out: dict[int, list[str]] = {}
    for key in keys:
        out.setdefault(len(key), []).append(key)
    return out


def build_item_index(
    item_results: list[tuple[str, list[ItemPrice]]],
) -> tuple[dict[str, tuple[ItemPrice, ...]], dict[str, dict[str, ItemPrice]]]:
    """จัดของแบบชิ้นเป็น index สำหรับ matcher (ฟังก์ชันบริสุทธิ์):
      - uniques: ชื่อ unique (normalize) -> ทุก variant เรียงจากของที่ลงขายมากสุด
      - tablets: base ของ precursor tablet (normalize) -> {rarity -> ItemPrice}"""
    grouped: dict[str, list[ItemPrice]] = {}
    tablets: dict[str, dict[str, ItemPrice]] = {}
    for item_type, items in item_results:
        for item in items:
            if item_type == TABLET_TYPE:
                key = normalize(item.base_type or item.name)
                if key and item.variant:
                    tablets.setdefault(key, {})[item.variant] = item
            else:
                key = normalize(item.name)
                if key:
                    grouped.setdefault(key, []).append(item)
    uniques = {
        k: tuple(sorted(v, key=lambda it: it.listings, reverse=True)) for k, v in grouped.items()
    }
    return uniques, tablets
