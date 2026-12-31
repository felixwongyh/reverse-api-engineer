"""Address matching shared by the auctioneer cross-reference modules.

Every auctioneer spells the same lot differently ("UNIT NO. A-20-22, BLOCK A,
RESIDENSI BUKIT TIARA" vs "Residensi Bukit Tiara, Jalan Karunmas 10"), so the
comparison is token overlap on the address with a bonus for a shared postcode.
"""

from __future__ import annotations

import re

STOPWORDS = {
    "NO",
    "NO.",
    "LOT",
    "UNIT",
    "BLOCK",
    "LEVEL",
    "THE",
    "AND",
    "DAN",
    "JALAN",
    "LORONG",
    "TAMAN",
    "PERSIARAN",
    "OFF",
    "AT",
    "OF",
    "MALAYSIA",
    "DARUL",
    "EHSAN",
}

THRESHOLD = 0.5

STREET_PREFIXES = {"JALAN", "JLN", "LORONG", "LRG", "PERSIARAN", "PSN", "LEBUH", "LENGKOK"}


def tokens(value: str | None) -> set[str]:
    if not value:
        return set()
    raw = re.sub(r"[^A-Za-z0-9 ]+", " ", value.upper())
    words = {word for word in raw.split() if len(word) >= 3 and word not in STOPWORDS}
    postcode = re.search(r"\b\d{5}\b", value)
    if postcode:
        words.add(f"PC{postcode.group(0)}")
    return words


def streets(value: str | None) -> set[str]:
    """The token right after JALAN / LORONG / PERSIARAN, e.g. {ANGGERIK}."""
    return {name for name, _ in street_parts(value)}


def street_parts(value: str | None) -> list[tuple[str, str | None]]:
    """Street name plus the first number after it: `JALAN ANGGERIK 4/12` -> (ANGGERIK, 4)."""
    words = re.sub(r"[^A-Za-z0-9 ]+", " ", (value or "").upper()).split()
    found: list[tuple[str, str | None]] = []
    for index, word in enumerate(words[:-1]):
        if word not in STREET_PREFIXES:
            continue
        rest = [w for w in words[index + 1 : index + 3] if w not in STOPWORDS]
        if not rest or len(rest[0]) < 3 or rest[0].isdigit():
            continue
        found.append((rest[0], rest[1] if len(rest) > 1 else None))
    return found


def _street_conflict(left: list[tuple[str, str | None]], right: list[tuple[str, str | None]]) -> bool:
    for name_a, sub_a in left:
        for name_b, sub_b in right:
            if name_a == name_b and sub_a and sub_b and sub_a != sub_b:
                # Jalan Nusaputra 1/2E is not Jalan Nusaputra 4/1C
                return True
    return False


def score(query: str | None, candidate: str | None) -> float:
    left, right = tokens(query), tokens(candidate)
    if not left or not right:
        return 0.0
    shared = left & right
    if not shared:
        return 0.0
    union = left | right
    base = len(shared) / len(union)
    if any(token.startswith("PC") for token in shared):
        base = min(1.0, base + 0.15)
    left_parts, right_parts = street_parts(query), street_parts(candidate)
    left_street = {name for name, _ in left_parts}
    right_street = {name for name, _ in right_parts}
    if left_street and right_street and not (left_street & right_street):
        # same taman, different road: never let that pass as the same lot
        base = min(base, 0.45)
    elif _street_conflict(left_parts, right_parts):
        base = min(base, 0.45)
    return round(base, 3)


def rank(entries, query: str | None, limit: int = 3) -> list[dict]:
    ranked = []
    for entry in entries:
        # `match_text` is for sources whose listing card carries the project name
        # and city instead of a full address
        value = score(query, entry.get("address") or entry.get("match_text"))
        if value >= THRESHOLD:
            ranked.append({**entry, "score": value})
    ranked.sort(key=lambda item: (-item["score"], item.get("reserve_price") or 0))
    return ranked[:limit]
