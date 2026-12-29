"""Saved searches and the snapshot diff that drives watch alerts."""

from __future__ import annotations

import json
import os
import secrets
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

STATE_VERSION = 1
MAX_SEEN = 500

GREEDY_FIELDS = {"keyword", "state", "property_type"}
FILTER_ALIASES = {
    "kw": "keyword",
    "keyword": "keyword",
    "state": "state",
    "type": "property_type",
    "property_type": "property_type",
    "min": "min_price",
    "price_min": "min_price",
    "max": "max_price",
    "price_max": "max_price",
    "size": "min_size",
    "sort": "sort",
    "status": "status",
    "kind": "status",
}


def parse_watch_args(text: str) -> tuple[dict, str, str | None]:
    """`state=Selangor type=Flat max=200000` -> filters dict.

    Text values keep swallowing words until the next `key=value` token, so
    `type=Terrace/Link/Townhouse max=300000` works without quoting.
    """
    filters: dict = {}
    words = (text or "").split()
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

    status = filters.pop("status", None)
    kind = "active"
    if status:
        status = status.lower()
        if status in ("active", "upcoming", "on", "在售"):
            kind = "active"
        elif status in ("past", "expired", "ended", "已结束"):
            kind = "past"
        else:
            return {}, "active", f"status 只能是 active 或 past，收到 {status}"

    for name in ("min_price", "max_price"):
        raw = filters.get(name)
        if raw is None:
            continue
        cleaned = raw.lower().replace("rm", "").replace(",", "").strip()
        try:
            filters[name] = float(cleaned)
        except ValueError:
            return {}, kind, f"{name} 要写数字，例如 max=300000（收到 {raw}）"

    if filters.get("min_price") and filters.get("max_price") and filters["min_price"] > filters["max_price"]:
        return {}, kind, "最低价不能大于最高价"

    raw_type = filters.get("property_type")
    if raw_type:
        from ..client import TYPES

        for name in sorted(TYPES.values(), key=len, reverse=True):
            if raw_type.lower().startswith(name.lower()):
                filters["property_type"] = name
                leftover = raw_type[len(name) :].strip()
                if leftover:
                    keyword.insert(0, leftover)
                break

    joined = " ".join(keyword).strip()
    if joined:
        filters["keyword"] = joined
    return filters, kind, None


def diff_snapshot(seen: dict[str, dict], items: list[dict]) -> tuple[list[dict], dict[str, dict]]:
    """Compare a fresh page of listings with the stored snapshot."""
    alerts: list[dict] = []
    new_seen: dict[str, dict] = {}

    for item in items:
        listing_id = str(item.get("id") or "")
        if not listing_id:
            continue
        price = item.get("price")
        date = item.get("auction_date")
        new_seen[listing_id] = {"price": price, "date": date}

        previous = seen.get(listing_id)
        if previous is None:
            alerts.append({"type": "new", "item": item})
        elif price and previous.get("price") and price < previous["price"] - 0.5:
            alerts.append({"type": "price_drop", "item": item, "old_price": previous["price"]})
        elif date and previous.get("date") and date != previous["date"]:
            alerts.append({"type": "rescheduled", "item": item, "old_date": previous["date"]})

    if len(new_seen) > MAX_SEEN:
        new_seen = dict(sorted(new_seen.items())[:MAX_SEEN])
    return alerts, new_seen


@dataclass
class Watch:
    id: str
    chat_id: int
    filters: dict = field(default_factory=dict)
    kind: str = "active"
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
            "kind": self.kind,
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
            kind=raw.get("kind") or "active",
            pages=int(raw.get("pages") or 2),
            seen=raw.get("seen") or {},
            created=raw.get("created") or time.time(),
            last_check=raw.get("last_check"),
            baseline=bool(raw.get("baseline")),
        )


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
            payload = {"version": STATE_VERSION, "watches": [w.to_dict() for w in self._watches.values()]}
            text = json.dumps(payload, ensure_ascii=False, indent=1)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, self.path)

    def add(self, chat_id: int, filters: dict, kind: str = "active", pages: int = 2) -> Watch:
        with self._lock:
            watch = Watch(id=self._new_id(), chat_id=chat_id, filters=dict(filters), kind=kind, pages=pages)
            self._watches[watch.id] = watch
        self.save()
        return watch

    def remove(self, watch_id: str) -> bool:
        with self._lock:
            removed = self._watches.pop(watch_id, None)
        if removed:
            self.save()
        return bool(removed)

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
            watch_id = secrets.token_hex(2)
            if watch_id not in self._watches:
                return watch_id


def describe(watch: Watch) -> str:
    parts = []
    filters = watch.filters
    if filters.get("keyword"):
        parts.append(str(filters["keyword"]))
    if filters.get("state"):
        parts.append(str(filters["state"]))
    if filters.get("property_type"):
        types = filters["property_type"]
        parts.append(", ".join(types) if isinstance(types, list) else str(types))
    if filters.get("min_price") or filters.get("max_price"):
        low = f"{filters['min_price']:,.0f}" if filters.get("min_price") else "0"
        high = f"{filters['max_price']:,.0f}" if filters.get("max_price") else "∞"
        parts.append(f"RM{low}–{high}")
    if filters.get("sort"):
        from .ui import SORT_LABELS

        parts.append(SORT_LABELS.get(filters["sort"], str(filters["sort"])))
    label = " · ".join(parts)
    if label:
        return label
    return "全部在售" if watch.kind == "active" else "全部已结束"
