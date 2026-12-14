"""ประวัติราคาในเครื่อง — บันทึกราคา currency ทุกครั้งที่ดึงราคาได้ชุดใหม่.

poe.ninja ให้ย้อนหลังแค่ 7 วัน (รายวัน) — เก็บเองจะได้ละเอียดกว่า (ทุกรอบ refresh)
และยาวกว่า (เก็บ KEEP_DAYS วัน) ไว้ดูแนวโน้ม 24 ชม. / เทียบค่าเฉลี่ย ในหน้าสรุปตลาด.

ไฟล์: <โฟลเดอร์ข้อมูล>/history/<ลีก>.jsonl — 1 บรรทัด = 1 ชุดราคา:
    {"t": epoch วินาที, "ex": exalted ต่อ 1 divine, "c": chaos ต่อ 1 divine,
     "p": {key: ราคาเป็น divine}}
บันทึกเฉพาะเมื่อราคาเปลี่ยน (poe.ninja ตอบชุดเดิม = ไม่เขียนซ้ำ). เก็บแค่ในเครื่อง ไม่ส่งไปไหน.

stdlib ล้วน. record() ถูกเรียกจาก thread ของ auto-refresh ส่วน points() จาก Tk thread
— ป้องกันด้วย lock.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from dataclasses import dataclass

from .models import PriceSnapshot

KEEP_DAYS = 30
_DAY = 86400.0


@dataclass(frozen=True, slots=True)
class HistoryPoint:
    t: float                    # epoch วินาที
    ex_per_divine: float        # อัตรา exalted ต่อ 1 divine ตอนนั้น
    chaos_per_divine: float
    prices: dict[str, float]    # key -> ราคาเป็น divine


def _round(value: float) -> float:
    return float(f"{value:.5g}")


def _safe_name(league: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", league).strip("_") or "league"


def point_from_snapshot(snapshot: PriceSnapshot, t: float) -> HistoryPoint | None:
    """snapshot -> HistoryPoint (เฉพาะ currency/exchange ที่มีราคา). ไม่มี divine orb -> None."""
    divine = snapshot.prices.get("divine orb")
    if divine is None or not divine.has_market_data or divine.exalted_value <= 0:
        return None
    prices = {key: _round(e.divine_value) for key, e in snapshot.prices.items()
              if e.has_market_data and e.divine_value > 0}
    return HistoryPoint(t, divine.exalted_value, divine.chaos_value, prices)


class PriceHistory:
    """ประวัติราคาแยกไฟล์ตามลีก (โหลดเมื่อใช้ครั้งแรก)."""

    def __init__(self, directory: str, clock=time.time, keep_days: float = KEEP_DAYS) -> None:
        self.directory = directory
        self._clock = clock
        self._keep = keep_days * _DAY
        self._lock = threading.Lock()
        self._points: dict[str, list[HistoryPoint]] = {}

    def path(self, league: str) -> str:
        return os.path.join(self.directory, _safe_name(league) + ".jsonl")

    def points(self, league: str) -> list[HistoryPoint]:
        with self._lock:
            return list(self._load(league))

    def record(self, league: str, snapshot: PriceSnapshot) -> bool:
        """บันทึกราคาชุดนี้ (ถ้าต่างจากชุดล่าสุด). คืน True ถ้าเขียนลงไฟล์จริง."""
        point = point_from_snapshot(snapshot, self._clock())
        if point is None:
            return False
        with self._lock:
            points = self._load(league)
            if points and points[-1].prices == point.prices:
                return False
            points.append(point)
            try:
                os.makedirs(self.directory, exist_ok=True)
                with open(self.path(league), "a", encoding="utf-8") as f:
                    f.write(_dump(point) + "\n")
            except OSError as exc:  # เขียนไม่ได้ (ดิสก์เต็ม/สิทธิ์) — แค่ไม่มีประวัติ ไม่ทำให้แอปพัง
                print(f"[PriceHistory] เขียนไฟล์ไม่ได้: {exc}")
                return False
            return True

    def _load(self, league: str) -> list[HistoryPoint]:
        """อ่านไฟล์ครั้งแรก (ต้องถือ lock อยู่). ตัดของเก่ากว่า KEEP_DAYS ทิ้ง แล้วเขียนไฟล์ใหม่."""
        if league in self._points:
            return self._points[league]
        points: list[HistoryPoint] = []
        path = self.path(league)
        cutoff = self._clock() - self._keep
        dropped = 0
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    point = _parse(line)
                    if point is None or point.t < cutoff:
                        dropped += 1
                        continue
                    points.append(point)
        except FileNotFoundError:
            pass
        except OSError as exc:
            print(f"[PriceHistory] อ่านไฟล์ไม่ได้: {exc}")
        points.sort(key=lambda p: p.t)
        if dropped:
            try:
                with open(path, "w", encoding="utf-8") as f:
                    f.writelines(_dump(p) + "\n" for p in points)
            except OSError as exc:
                print(f"[PriceHistory] เขียนไฟล์ไม่ได้: {exc}")
        self._points[league] = points
        return points


def _dump(point: HistoryPoint) -> str:
    return json.dumps({"t": round(point.t), "ex": point.ex_per_divine,
                       "c": point.chaos_per_divine, "p": point.prices},
                      ensure_ascii=False, separators=(",", ":"))


def _parse(line: str) -> HistoryPoint | None:
    """บรรทัดเสีย (ไฟล์ถูกตัดกลางคัน ฯลฯ) -> None (ข้ามไป)."""
    try:
        obj = json.loads(line)
        prices = {str(k): float(v) for k, v in obj["p"].items()}
        return HistoryPoint(float(obj["t"]), float(obj["ex"]), float(obj.get("c") or 0.0), prices)
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
