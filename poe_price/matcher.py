"""Fuzzy matching: จับคู่ชื่อไอเทม (ที่อาจอ่านเพี้ยนจาก OCR) เข้ากับ price key.

ลำดับการ resolve (1-4 ตรงกับต้นฉบับ C# ScanEngine, unique/tablet เพิ่มเอง):
  1. Uncut gem  — ปักหมุดด้วย "ชนิด + เลเวล" แบบเป๊ะ ไม่ใช้ fuzzy เด็ดขาด
                  (เจมต่างเลเวลราคาต่างกันหลายเท่า อ่านเลขเพี้ยนตัวเดียวก็พังได้)
  2. exact      — ชื่อ normalize แล้วตรงกับ key ของ currency เป๊ะ
  2b. unique    — ชื่อ unique ตรงเป๊ะ (หรือ "ชื่อ + base" ในบรรทัดเดียว) -> เลือก variant
  2c. tablet    — precursor tablet: ชื่อ base ล้วน = ไม่รู้ rarity -> โชว์ช่วงราคา,
                  มีคำนำหน้า/ต่อท้าย (magic) -> ราคา Magic
  3. prefix     — ชื่อยาว ≥ 10 ตัว และเป็นต้นขึ้นต้นของ key currency "ตัวเดียว" เท่านั้น
                   (เช่น OCR ได้แค่ "Perfect Essence of" ซึ่งเป็นต้นของ essence หลายตัว = ไม่เดา)
  4. fuzzy      — ชื่อยาว ≥ 6 ตัว, Levenshtein หา key ที่คล้ายสุดเหนือ threshold
                  (unique ใช้เกณฑ์เข้มกว่า เพราะชื่อแรร์สุ่มอาจคล้ายชื่อ unique ได้)

ทุกอย่างเป็นฟังก์ชันบริสุทธิ์ ทดสอบได้แบบ offline ไม่ต้องมี snapshot จริง.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .models import ItemPrice, PriceEntry, PriceSnapshot
from .normalizer import normalize

# ความคล้ายขั้นต่ำ (1 - editDistance/maxLen) ที่ยอมรับว่าเป็น fuzzy match.
# 0.84 = ปล่อยให้ผิดได้ ~2 ตัวบนชื่อยาว 12+ ตัว, 1 ตัวบนชื่อ ~6 ตัว.
FUZZY_THRESHOLD = 0.84
# คะแนน ≥ ค่านี้ เชื่อถือได้เท่า exact (lock ทันทีไม่ต้องอ่านซ้ำ).
HIGH_CONFIDENCE_THRESHOLD = 0.92

_MIN_PREFIX_LEN = 10
_MIN_FUZZY_LEN = 6

# unique: fuzzy ต้องคล้ายกว่า currency + ชื่อยาวพอ (กันชื่อแรร์สุ่ม/บรรทัด mod โดนจับเป็น unique)
UNIQUE_FUZZY_THRESHOLD = 0.88  # ชื่อ ≥ 9 ตัว ผิดได้ 1 ตัว
_MIN_UNIQUE_FUZZY_LEN = 8
# ของที่ลงขายน้อยกว่านี้ = ราคาเชื่อถือได้น้อย (โชว์ ~)
MIN_RELIABLE_LISTINGS = 3
# variant ราคาต่างกันเกินกี่เท่าถึงถือว่า "ไม่รู้ว่าตัวไหน" (โชว์ ~)
_VARIANT_SPREAD = 1.5

_GEM_TYPE = re.compile(r"\b(skill|spirit|support)\b")
_GEM_LEVEL = re.compile(r"\blevel\s+(\d+)\b")


@dataclass(frozen=True, slots=True)
class MatchResult:
    """ผลการจับคู่ชื่อ -> ราคา.

    - matched()  : เจอราคาไหม
    - key        : price key ที่จับได้ (ใช้ key นี้เก็บแทน OCR ที่ noisy เพื่อให้ lock นิ่ง)
    - entry      : ราคา (None ถ้าไม่เจอ)
    - exact      : เชื่อถือได้เท่า exact หรือไม่ (fuzzy คะแนนสูงก็ True)
    - is_gem     : ถูกระบุว่าเป็น uncut gem
    - method     : "gem" | "exact" | "unique" | "tablet" | "prefix" | "fuzzy"
                   | "gem-unknown" | "miss"
    - score      : คะแนนความคล้าย (เฉพาะ fuzzy), ไม่งั้น None
    - high       : ราคาบนของช่วง (tablet ที่ไม่รู้ rarity) — None = ราคาเดียว
    - approx     : ราคาประมาณ (unique เลือก base ไม่ได้ / ของลงขายน้อย / tablet ไม่รู้ rarity)
    - item       : ItemPrice ที่เลือก (unique/tablet) — None สำหรับ currency
    """

    key: str | None
    entry: PriceEntry | None
    exact: bool = False
    is_gem: bool = False
    method: str = "miss"
    score: float | None = None
    high: PriceEntry | None = None
    approx: bool = False
    item: ItemPrice | None = None

    def matched(self) -> bool:
        return self.entry is not None


def levenshtein(a: str, b: str, max_dist: int | None = None) -> int:
    """edit distance แบบสองแถว (ประหยัดหน่วยความจำ) — ตรงกับต้นฉบับ.

    max_dist = เพดานที่ยังสนใจ: ถ้าทั้งแถวเกินเพดานแล้ว (ระยะจริงไม่มีทางต่ำกว่านั้น)
    หยุดทันทีแล้วคืน max_dist + 1 — fuzzy matcher ไม่ต้องคำนวณคู่ที่ยังไงก็แพ้จนจบ."""
    if max_dist is not None and abs(len(a) - len(b)) > max_dist:
        return max_dist + 1
    prev = list(range(len(b) + 1))
    curr = [0] * (len(b) + 1)
    for i in range(1, len(a) + 1):
        curr[0] = i
        ai = a[i - 1]
        for j in range(1, len(b) + 1):
            cost = 0 if ai == b[j - 1] else 1
            curr[j] = min(curr[j - 1] + 1, prev[j] + 1, prev[j - 1] + cost)
        if max_dist is not None and min(curr) > max_dist:
            return max_dist + 1
        prev, curr = curr, prev
    return prev[len(b)]


def best_fuzzy(
    keys_by_length: dict[int, list[str]],
    name: str,
    threshold: float = FUZZY_THRESHOLD,
) -> tuple[str, float] | None:
    """หา key ที่คล้าย name สุดด้วย Levenshtein, คืน (key, score) หรือ None.

    เช็คเฉพาะ key ที่ความยาวต่างจาก name ไม่เกิน ±3 (โดยใช้ index ตามความยาว)
    — ถูกกว่ามากเพราะไม่ต้องวนทุก key และความยาวต่างมากยังไงก็ไม่ใกล้.
    ต้องได้คะแนน "มากกว่า" threshold จริง ๆ ถึงชนะ.
    คิดระยะแบบมีเพดาน (คะแนนที่ดีที่สุดตอนนั้น) — คู่ที่แพ้แน่ ๆ หยุดคำนวณกลางทาง.
    """
    best: str | None = None
    best_score = threshold
    for length in range(max(0, len(name) - 3), len(name) + 4):
        keys = keys_by_length.get(length)
        if not keys:
            continue
        for key in keys:
            longest = max(len(name), len(key))
            # ชนะได้ต้อง 1 - dist/longest > best_score  ->  dist < (1 - best_score) * longest
            dist = levenshtein(name, key, int((1.0 - best_score) * longest))
            score = 1.0 - dist / longest
            if score > best_score:
                best_score = score
                best = key
    return (best, best_score) if best is not None else None


def try_resolve_gem_key(normalized_name: str) -> tuple[bool, str | None]:
    """ตรวจว่าเป็น uncut gem ไหม + ปักหมุด key.

    คืน (is_gem, key):
      - is_gem=True, key="uncut <type> gem level <n>"  เมื่ออ่านชนิดและเลเวลได้ครบ
      - is_gem=True, key=None                          เป็นเจมแต่อ่านเลเวลไม่ได้ -> โชว์ '?'
      - is_gem=False, key=None                         ไม่ใช่เจม

    เกณฑ์: มีคำว่า "gem" + คำชนิด (skill/spirit/support). ตัวที่ใช้แยกเจมคือ
    "ชนิด" กับ "gem" เท่านั้น คำประกอบอื่นอ่านเพี้ยน ("uncot", "levei") ไม่ทำให้พลาด.
    """
    if "gem" not in normalized_name:
        return False, None
    type_match = _GEM_TYPE.search(normalized_name)
    if not type_match:
        return False, None
    level_match = _GEM_LEVEL.search(normalized_name)
    if level_match:
        return True, f"uncut {type_match.group(1)} gem level {level_match.group(1)}"
    return True, None


def pick_unique_variant(
    variants: tuple[ItemPrice, ...], base: str | None = None
) -> tuple[ItemPrice, bool] | None:
    """เลือก variant ของ unique ชื่อเดียวกัน. คืน (ItemPrice, approx) หรือ None.

    - ระบุ base มา: ต้องตรงกับ variant ใด variant หนึ่ง (ไม่ตรง = None — ไม่ใช่ unique ตัวนี้)
    - ไม่ระบุ base: เลือกตัวที่ลงขายมากสุด (variants เรียงไว้แล้ว) — approx ถ้า variant
      ราคาต่างกันมาก (เช่น Treefingers 0.3 div vs Runemastered 60 div)
    approx เสมอถ้าของลงขายน้อยกว่า MIN_RELIABLE_LISTINGS."""
    if not variants:
        return None
    if base is not None:
        base_key = normalize(base)
        for v in variants:
            if normalize(v.base_type) == base_key:
                return v, v.listings < MIN_RELIABLE_LISTINGS
        return None
    best = variants[0]
    values = [v.entry.divine_value for v in variants if v.entry.divine_value > 0]
    spread = len(values) > 1 and max(values) > min(values) * _VARIANT_SPREAD
    return best, spread or best.listings < MIN_RELIABLE_LISTINGS


def _unique_result(key: str, picked: tuple[ItemPrice, bool], score: float | None = None,
                   method: str = "unique") -> MatchResult:
    item, approx = picked
    return MatchResult(key, item.entry, exact=score is None or score >= HIGH_CONFIDENCE_THRESHOLD,
                       method=method, score=score, approx=approx, item=item)


def resolve_unique(snapshot: PriceSnapshot, name: str, base: str | None = None) -> MatchResult | None:
    """unique แบบตรงเป๊ะ: "ชื่อ" หรือ "ชื่อ base" ในบรรทัดเดียว (name normalize แล้ว)."""
    uniques = snapshot.uniques
    variants = uniques.get(name)
    if variants:
        picked = pick_unique_variant(variants, base)
        if picked is None and base is not None:
            picked = pick_unique_variant(variants)  # base อ่านไม่ตรง -> ไม่ปัก
        return _unique_result(name, picked) if picked else None
    # "Treefingers Riveted Mitts" — ชื่อกับ base อยู่บรรทัดเดียวกัน
    words = name.split(" ")
    for i in range(1, len(words)):
        head = " ".join(words[:i])
        if head in uniques:
            picked = pick_unique_variant(uniques[head], " ".join(words[i:]))
            if picked:
                return _unique_result(head, picked)
    return None


def _tablet_result(key: str, variants: dict[str, ItemPrice], magic: bool) -> MatchResult | None:
    if magic:
        item = variants.get("Magic")
        if item is None:
            return None
        return MatchResult(key, item.entry, exact=True, method="tablet",
                           approx=item.listings < MIN_RELIABLE_LISTINGS, item=item)
    ordered = sorted(variants.values(), key=lambda it: it.entry.divine_value)
    low, high = ordered[0], ordered[-1]
    return MatchResult(key, low.entry, exact=True, method="tablet",
                       high=high.entry if high is not low else None, approx=True, item=low)


def resolve_tablet(snapshot: PriceSnapshot, name: str) -> MatchResult | None:
    """precursor tablet (name normalize แล้ว). บรรทัดที่เป็นชื่อ base ล้วนบอก rarity ไม่ได้
    (normal หรือบรรทัด base ใต้ชื่อแรร์) -> ช่วงราคา Normal..Rare. มีคำอื่นติดมา
    (magic: "Abundant Delirium Tablet of the Hunt") -> ราคา Magic."""
    padded = f" {name} "
    for key, variants in snapshot.tablets.items():
        if name == key:
            return _tablet_result(key, variants, magic=False)
        if f" {key} " in padded:
            return _tablet_result(key, variants, magic=True)
    return None


def resolve(snapshot: PriceSnapshot, raw_name: str, base: str | None = None) -> MatchResult:
    """จับคู่ชื่อดิบ (จะ normalize ให้เอง) เข้ากับราคาใน snapshot ตามลำดับ
    gem -> exact -> unique -> tablet -> prefix -> fuzzy. คืน MatchResult เสมอ (miss ก็มี result).
    base = base type ที่รู้จากบริบท (เช่นบรรทัดถัดไปใน tooltip) ใช้ปัก variant ของ unique."""
    name = normalize(raw_name)
    prices = snapshot.prices

    # 1) uncut gem — ปักหมุดเป๊ะ ไม่ fuzzy
    is_gem, gem_key = try_resolve_gem_key(name)
    if is_gem:
        if gem_key is not None and gem_key in prices:
            return MatchResult(gem_key, prices[gem_key], exact=True, is_gem=True, method="gem")
        # เป็นเจมแต่ปักราคาไม่ได้ -> '?' ไม่ตกไป fuzzy
        return MatchResult(None, None, exact=False, is_gem=True, method="gem-unknown")

    # 2) exact
    entry = prices.get(name)
    if entry is not None:
        return MatchResult(name, entry, exact=True, method="exact")

    # 2b) unique / 2c) precursor tablet
    found_item = resolve_unique(snapshot, name, base) or resolve_tablet(snapshot, name)
    if found_item is not None:
        return found_item

    # 3) prefix (เฉพาะชื่อยาวพอ)
    if len(name) >= _MIN_PREFIX_LEN:
        candidates = [k for k in prices if k.startswith(name)]
        if len(candidates) == 1:  # หลายตัว = ชื่อถูกตัดจนแยกไม่ออก -> ไม่เดา (เดิมเลือกตัวสั้นสุด = ราคาผิดได้)
            prefix_key = candidates[0]
            return MatchResult(prefix_key, prices[prefix_key], exact=False, method="prefix")

    # 4) fuzzy (เฉพาะชื่อยาวพอ) — currency / tablet base / unique เลือกตัวที่คะแนนดีสุด
    if len(name) >= _MIN_FUZZY_LEN:
        best: MatchResult | None = None
        found = best_fuzzy(snapshot.keys_by_length, name)
        if found is not None:
            fuzzy_key, score = found
            best = MatchResult(
                fuzzy_key,
                prices[fuzzy_key],
                exact=score >= HIGH_CONFIDENCE_THRESHOLD,
                method="fuzzy",
                score=score,
            )
        if snapshot.tablets:
            tab_index: dict[int, list[str]] = {}
            for k in snapshot.tablets:
                tab_index.setdefault(len(k), []).append(k)
            found = best_fuzzy(tab_index, name, threshold=best.score if best else FUZZY_THRESHOLD)
            if found is not None:
                result = _tablet_result(found[0], snapshot.tablets[found[0]], magic=False)
                if result is not None:
                    best = MatchResult(result.key, result.entry, exact=False, method="fuzzy",
                                       score=found[1], high=result.high, approx=True,
                                       item=result.item)
        if len(name) >= _MIN_UNIQUE_FUZZY_LEN and snapshot.unique_keys_by_length:
            floor = max(UNIQUE_FUZZY_THRESHOLD, best.score if best else 0.0)
            found = best_fuzzy(snapshot.unique_keys_by_length, name, threshold=floor)
            if found is not None:
                picked = pick_unique_variant(snapshot.uniques[found[0]], base)
                if picked is None:
                    picked = pick_unique_variant(snapshot.uniques[found[0]])
                if picked is not None:
                    best = _unique_result(found[0], picked, score=found[1], method="fuzzy")
        if best is not None:
            return best

    return MatchResult(None, None, method="miss")
