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


def tokens(value: str | None) -> set[str]:
    if not value:
        return set()
    raw = re.sub(r"[^A-Za-z0-9 ]+", " ", value.upper())
    words = {word for word in raw.split() if len(word) >= 3 and word not in STOPWORDS}
    postcode = re.search(r"\b\d{5}\b", value)
    if postcode:
        words.add(f"PC{postcode.group(0)}")
    return words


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
    return round(base, 3)


def rank(entries, query: str | None, limit: int = 3) -> list[dict]:
    ranked = []
    for entry in entries:
        value = score(query, entry.get("address"))
        if value >= THRESHOLD:
            ranked.append({**entry, "score": value})
    ranked.sort(key=lambda item: (-item["score"], item.get("reserve_price") or 0))
    return ranked[:limit]
