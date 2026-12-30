"""Watch subscriptions: persisted snapshots plus the diff that drives alerts.

auctionnetwork.com.my keeps one page per property and appends each new round to
its "Previous Auctions" block, so a relisted property keeps the same slug and
only its price and auction date move. That makes the slug a stable key: a new
slug is a new property, a cheaper price on a known slug is a price drop, and a
moved date is a reschedule.
"""

from __future__ import annotations

import json
import os
import secrets
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

STATE_VERSION = 1
MAX_SEEN = 400


@dataclass
class Watch:
    id: str
    chat_id: int
    filters: dict = field(default_factory=dict)
    pages: int = 2
    seen: dict = field(default_factory=dict)
    created: float = field(default_factory=time.time)
    last_check: float | None = None
    baseline: bool = False

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "chat_id": self.chat_id,
            "filters": self.filters,
            "pages": self.pages,
            "seen": self.seen,
            "created": self.created,
            "last_check": self.last_check,
            "baseline": self.baseline,
        }

    @classmethod
    def from_dict(cls, raw: dict) -> "Watch":
        return cls(
            id=raw["id"],
            chat_id=raw["chat_id"],
            filters=raw.get("filters") or {},
            pages=int(raw.get("pages") or 2),
            seen=raw.get("seen") or {},
            created=raw.get("created") or time.time(),
            last_check=raw.get("last_check"),
            baseline=bool(raw.get("baseline")),
        )


GREEDY_FIELDS = {"q", "state", "category"}

FILTER_ALIASES = {
    "kw": "q",
    "keyword": "q",
    "q": "q",
    "state": "state",
    "cat": "category",
    "category": "category",
    "type": "category",
    "min": "min_price",
    "price_min": "min_price",
    "min_price": "min_price",
    "max": "max_price",
    "price_max": "max_price",
    "max_price": "max_price",
    "sort": "sort",
    "listing": "listing_type",
    "listing_type": "listing_type",
    "fair": "auction_fair",
    "auction_fair": "auction_fair",
}


def parse_watch_args(text: str) -> tuple[dict, str | None]:
    """Turn `/watch` arguments into filters plus an error message.

    Text values keep collecting words until the next `key=value` token, so
    `type=Terrace max=300000` works without quoting. Numeric values take a
    single word, so a trailing keyword still lands in `q`.
    """
    filters: dict = {}
    words = text.split()
    keyword: list[str] = []
    key: str | None = None
    value: list[str] = []

    def flush() -> None:
        if key:
            filters[key] = " ".join(value).strip()

    for word in words:
        name, sep, rest = word.partition("=")
        alias = FILTER_ALIASES.get(name.lower()) if sep else None
        if alias:
            flush()
            key, value = alias, [rest] if rest else []
            if alias not in GREEDY_FIELDS:
                key = None
                filters[alias] = " ".join(value)
        elif key:
            value.append(word)
        else:
            keyword.append(word)
    flush()

    for name in ("min_price", "max_price"):
        raw = filters.get(name)
        if raw is None:
            continue
        cleaned = raw.lower().replace("rm", "").replace(",", "").replace("_", "").strip()
        try:
            filters[name] = float(cleaned)
        except ValueError:
            return {}, f"{name} 要写数字，例如 max=300000（收到 {raw}）"

    low, high = filters.get("min_price"), filters.get("max_price")
    if low and high and low > high:
        return {}, "最低价不能大于最高价"

    joined = " ".join(keyword).strip()
    if joined:
        filters["q"] = joined
    return filters, None


def diff_snapshot(
    seen: dict[str, dict],
    items: list[dict],
) -> tuple[list[dict], dict[str, dict]]:
    """Compare fresh listing items with the stored snapshot, keyed by slug."""
    alerts: list[dict] = []
    new_seen: dict[str, dict] = {}

    for item in items:
        slug = item.get("slug")
        if not slug:
            continue
        price = item.get("reserved_price")
        date = item.get("auction_date")
        new_seen[slug] = {"price": price, "date": date}

        previous = seen.get(slug)
        if previous is None:
            alerts.append({"type": "new", "item": item})
        elif price and previous.get("price") and price < previous["price"] - 0.5:
            alerts.append({"type": "price_drop", "item": item, "old_price": previous["price"]})
        elif date and previous.get("date") and date != previous["date"]:
            alerts.append({"type": "rescheduled", "item": item, "old_date": previous["date"]})

    if len(new_seen) > MAX_SEEN:
        ordered = sorted(new_seen.items(), key=lambda kv: kv[1].get("date") or "", reverse=True)
        new_seen = dict(ordered[:MAX_SEEN])

    return alerts, new_seen


class WatchStore:
    def __init__(self, path: str | os.PathLike | None = None) -> None:
        self.path = Path(path) if path else None
        self._lock = threading.RLock()
        self._watches: dict[str, Watch] = {}
        if self.path:
            self.load()

    def load(self) -> None:
        if not self.path or not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        for entry in raw.get("watches") or []:
            try:
                watch = Watch.from_dict(entry)
            except (KeyError, TypeError):
                continue
            self._watches[watch.id] = watch

    def save(self) -> None:
        if not self.path:
            return
        with self._lock:
            payload = {
                "version": STATE_VERSION,
                "watches": [watch.to_dict() for watch in self._watches.values()],
            }
            text = json.dumps(payload, ensure_ascii=False, indent=1)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, self.path)

    def add(self, chat_id: int, filters: dict, pages: int = 2) -> Watch:
        with self._lock:
            watch = Watch(id=self._new_id(), chat_id=chat_id, filters=dict(filters), pages=pages)
            self._watches[watch.id] = watch
        self.save()
        return watch

    def remove(self, watch_id: str) -> bool:
        with self._lock:
            removed = self._watches.pop(watch_id, None)
        if removed:
            self.save()
        return bool(removed)

    def clear(self, chat_id: int) -> int:
        with self._lock:
            ids = [w.id for w in self._watches.values() if w.chat_id == chat_id]
            for watch_id in ids:
                self._watches.pop(watch_id, None)
        if ids:
            self.save()
        return len(ids)

    def get(self, watch_id: str) -> Watch | None:
        with self._lock:
            return self._watches.get(watch_id)

    def all(self) -> list[Watch]:
        with self._lock:
            return sorted(self._watches.values(), key=lambda w: w.created)

    def for_chat(self, chat_id: int) -> list[Watch]:
        return [watch for watch in self.all() if watch.chat_id == chat_id]

    def _new_id(self) -> str:
        while True:
            watch_id = secrets.token_hex(3)
            if watch_id not in self._watches:
                return watch_id


def describe(watch: Watch) -> str:
    from .ui import SORT_PRESETS

    parts = []
    filters = watch.filters
    if filters.get("q"):
        parts.append(filters["q"])
    if filters.get("state"):
        parts.append(filters["state"])
    if filters.get("category"):
        parts.append(filters["category"])
    if filters.get("listing_type"):
        parts.append(filters["listing_type"])
    if filters.get("auction_fair"):
        parts.append(f"拍卖会 {filters['auction_fair']}")
    if filters.get("min_price") or filters.get("max_price"):
        low = f"{filters['min_price']:,.0f}" if filters.get("min_price") else "0"
        high = f"{filters['max_price']:,.0f}" if filters.get("max_price") else "∞"
        parts.append(f"RM{low}–{high}")
    sort = filters.get("sort")
    if sort and sort != "auction":
        parts.append(dict(SORT_PRESETS).get(sort, sort))
    return " · ".join(parts) or "全部在售"


def summarise(alerts: list[dict]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for alert in alerts:
        counts[alert["type"]] = counts.get(alert["type"], 0) + 1
    return counts
