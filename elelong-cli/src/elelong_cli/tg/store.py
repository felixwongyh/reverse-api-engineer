"""In-memory search sessions so paging does not refetch earlier pages."""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Search:
    key: str
    filters: dict
    client: Any
    items: list = field(default_factory=list)
    total: int | None = None
    next_page: int = 1
    done: bool = False
    created: float = field(default_factory=time.time)

    def ensure(self, count: int) -> list:
        """Load result pages until at least `count` auctions are buffered."""
        while len(self.items) < count and not self.done:
            result = self.client.search(page=self.next_page, **self.filters)
            self.total = result.get("total")
            batch = result.get("auctions") or []
            self.items.extend(batch)
            last_page = result.get("last_page") or 1
            if not batch or self.next_page >= last_page:
                self.done = True
            self.next_page += 1
        return self.items


class SearchStore:
    def __init__(self, ttl: float = 900.0, max_entries: int = 100) -> None:
        self.ttl = ttl
        self.max_entries = max_entries
        self._searches: dict[str, Search] = {}

    def create(self, filters: dict, client: Any) -> Search:
        self._prune()
        key = self._new_key()
        search = Search(key=key, filters=dict(filters), client=client)
        self._searches[key] = search
        return search

    def get(self, key: str) -> Search | None:
        search = self._searches.get(key)
        if search and time.time() - search.created > self.ttl:
            self._searches.pop(key, None)
            return None
        return search

    def _new_key(self) -> str:
        while True:
            key = secrets.token_hex(3)
            if key not in self._searches:
                return key

    def _prune(self) -> None:
        now = time.time()
        stale = [key for key, search in self._searches.items() if now - search.created > self.ttl]
        for key in stale:
            self._searches.pop(key, None)
        while len(self._searches) >= self.max_entries:
            oldest = min(self._searches.items(), key=lambda kv: kv[1].created)[0]
            self._searches.pop(oldest, None)
