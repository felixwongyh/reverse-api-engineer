"""Watch subscriptions: persisted snapshots plus the diff that drives alerts."""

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
    kind: str = "active"
    pages: int = 2
    seen: dict = field(default_factory=dict)
    properties: dict = field(default_factory=dict)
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
            "properties": self.properties,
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
            properties=raw.get("properties") or {},
            created=raw.get("created") or time.time(),
            last_check=raw.get("last_check"),
            baseline=bool(raw.get("baseline")),
        )


GREEDY_FIELDS = {"property_title", "state", "property_type"}

FILTER_ALIASES = {
    "kw": "property_title",
    "keyword": "property_title",
    "state": "state",
    "type": "property_type",
    "property_type": "property_type",
    "min": "price_min",
    "price_min": "price_min",
    "max": "price_max",
    "price_max": "price_max",
    "sort": "sort",
    "kind": "kind",
}


def parse_watch_args(text: str) -> tuple[dict, str | None, str | None]:
    """Turn `/watch` arguments into filters, an optional kind and an error.

    Text values keep collecting words until the next `key=value` token, so
    `type=Terrace House max=300000` works without quoting. Numeric values take a
    single word, so a trailing keyword still lands in `property_title`.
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

    kind = filters.pop("kind", None)
    if kind:
        kind = kind.lower()
        if kind in ("on", "sale", "live", "active", "在售"):
            kind = "active"
        elif kind in ("past", "expired", "ended", "已结束"):
            kind = "past"
        else:
            return {}, None, f"kind 只能是 active 或 past，收到 {kind}"

    for field in ("price_min", "price_max"):
        raw = filters.get(field)
        if raw is None:
            continue
        cleaned = raw.lower().replace("rm", "").replace(",", "").replace("_", "").strip()
        try:
            filters[field] = float(cleaned)
        except ValueError:
            return {}, None, f"{field} 要写数字，例如 max=300000（收到 {raw}）"

    low, high = filters.get("price_min"), filters.get("price_max")
    if low and high and low > high:
        return {}, None, "最低价不能大于最高价"

    joined = " ".join(keyword).strip()
    if joined:
        filters["property_title"] = joined
    return filters, kind, None


def diff_snapshot(
    seen: dict[str, dict],
    properties: dict[str, dict],
    items: list[dict],
) -> tuple[list[dict], dict[str, dict], dict[str, dict]]:
    """Compare fresh listing items with the stored snapshot.

    Auctions are keyed by auction id, while price drops are detected through the
    property id: bidnow relists a failed auction as a new auction with a lower
    reserve, so the same property shows up under a different id.
    """
    alerts: list[dict] = []
    new_seen: dict[str, dict] = {}
    new_properties: dict[str, dict] = dict(properties)

    for item in items:
        auction_id = str(item.get("id"))
        property_id = str(item.get("property_id") or "")
        price = item.get("reserved_price")
        date = item.get("auction_date")
        entry = {"price": price, "date": date, "property_id": property_id}
        new_seen[auction_id] = entry

        previous = seen.get(auction_id)
        if previous is None:
            prior = new_properties.get(property_id) if property_id else None
            if (
                prior
                and prior.get("price")
                and price
                and price < prior["price"] - 0.5
                and prior.get("auction_id") != auction_id
            ):
                alerts.append(
                    {
                        "type": "price_drop",
                        "item": item,
                        "old_price": prior["price"],
                        "old_date": prior.get("auction_date"),
                        "relisted": True,
                    }
                )
            else:
                alerts.append({"type": "new", "item": item, "relisted": False})
        else:
            if price and previous.get("price") and price < previous["price"] - 0.5:
                alerts.append(
                    {"type": "price_drop", "item": item, "old_price": previous["price"], "relisted": False}
                )
            elif date and previous.get("date") and date != previous["date"]:
                alerts.append(
                    {"type": "rescheduled", "item": item, "old_date": previous["date"]}
                )

        if property_id:
            current = new_properties.get(property_id)
            if not current or (date or "") >= (current.get("auction_date") or ""):
                new_properties[property_id] = {
                    "price": price,
                    "auction_date": date,
                    "auction_id": auction_id,
                }

    if len(new_seen) > MAX_SEEN:
        ordered = sorted(
            new_seen.items(), key=lambda kv: kv[1].get("date") or "", reverse=True
        )
        new_seen = dict(ordered[:MAX_SEEN])

    return alerts, new_seen, new_properties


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

    def add(self, chat_id: int, filters: dict, kind: str = "active", pages: int = 2) -> Watch:
        with self._lock:
            watch = Watch(
                id=self._new_id(),
                chat_id=chat_id,
                filters=dict(filters),
                kind=kind,
                pages=pages,
            )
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
    parts = []
    filters = watch.filters
    if filters.get("property_title"):
        parts.append(filters["property_title"])
    if filters.get("state"):
        parts.append(filters["state"])
    if filters.get("property_type"):
        parts.append(filters["property_type"])
    if filters.get("price_min") or filters.get("price_max"):
        low = f"{filters['price_min']:,.0f}" if filters.get("price_min") else "0"
        high = f"{filters['price_max']:,.0f}" if filters.get("price_max") else "∞"
        parts.append(f"RM{low}–{high}")
    sort = watch.filters.get("sort")
    if sort and sort != "new":
        from .ui import SORT_PRESETS

        parts.append(dict(SORT_PRESETS).get(sort, sort))
    label = " · ".join(parts)
    if label:
        return label
    return "全部在售" if watch.kind == "active" else "全部已结束"


def summarise(alerts: list[dict]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for alert in alerts:
        counts[alert["type"]] = counts.get(alert["type"], 0) + 1
    return counts
