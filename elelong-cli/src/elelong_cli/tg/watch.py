"""Saved searches that report new listings and price drops."""

from __future__ import annotations

import json
import pathlib
import secrets
import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Watch:
    key: str
    chat_id: int
    filters: dict
    seen: dict = field(default_factory=dict)
    primed: bool = False
    created: float = field(default_factory=time.time)

    def remember(self, auctions: list[dict]) -> list[dict]:
        """Diff a fresh result set against what this watch already knows."""
        if not self.primed:
            self.seen = {str(a.get("id")): a.get("reserved_price") for a in auctions}
            self.primed = True
            return []
        events = []
        for auction in auctions:
            row_id = str(auction.get("id"))
            price = auction.get("reserved_price")
            previous = self.seen.get(row_id)
            if previous is None:
                events.append({"kind": "new", "auction": auction})
            elif price is not None and previous is not None and float(price) < float(previous):
                events.append({"kind": "drop", "auction": auction, "old": previous})
            self.seen[row_id] = price
        return events


class Watcher:
    def __init__(self, client: Any, path: str | pathlib.Path | None = None, limit: int = 200) -> None:
        self.client = client
        self.path = pathlib.Path(path) if path else None
        self.limit = limit
        self.watches: dict[str, Watch] = {}
        self.load()

    # -- management ------------------------------------------------------
    def add(self, chat_id: int, filters: dict, prime: bool = True) -> Watch:
        key = secrets.token_hex(3)
        watch = Watch(key=key, chat_id=int(chat_id), filters=dict(filters))
        if prime:
            try:
                result = self.client.search(page=1, page_size=50, **watch.filters)
            except Exception:  # site down: the first successful check becomes the baseline
                result = None
            if result is not None:
                watch.seen = {str(a.get("id")): a.get("reserved_price") for a in result.get("auctions") or []}
                watch.primed = True
        self.watches[key] = watch
        self.save()
        return watch

    def remove(self, chat_id: int, key: str) -> bool:
        watch = self.watches.get(key)
        if not watch or watch.chat_id != int(chat_id):
            return False
        self.watches.pop(key, None)
        self.save()
        return True

    def for_chat(self, chat_id: int) -> list[Watch]:
        return [w for w in self.watches.values() if w.chat_id == int(chat_id)]

    # -- polling ---------------------------------------------------------
    def check(self, watch: Watch) -> list[dict]:
        result = self.client.search(page=1, page_size=50, **watch.filters)
        events = watch.remember(result.get("auctions") or [])
        if events:
            self.save()
        return events

    def check_all(self) -> list[tuple[Watch, list[dict]]]:
        updates = []
        for watch in list(self.watches.values()):
            try:
                events = self.check(watch)
            except Exception:  # a broken site call must not stop the other watches
                continue
            if events:
                updates.append((watch, events))
        return updates

    # -- persistence -----------------------------------------------------
    def save(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = [
            {"key": w.key, "chat_id": w.chat_id, "filters": w.filters,
             "seen": w.seen, "primed": w.primed, "created": w.created}
            for w in self.watches.values()
        ]
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")

    def load(self) -> None:
        if not self.path or not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except ValueError:
            return
        for item in data:
            watch = Watch(
                key=item.get("key") or secrets.token_hex(3),
                chat_id=int(item.get("chat_id") or 0),
                filters=item.get("filters") or {},
                seen=item.get("seen") or {},
                primed=bool(item.get("primed")),
                created=item.get("created") or time.time(),
            )
            self.watches[watch.key] = watch
