"""Ehsan Auctioneers (ehsanauctioneers.com) as a public cross-reference.

Their property pages publish the bank, borrower, reserve price, auction
date/time and venue that auctionnetwork.com.my puts behind its membership wall.
Proclamation-of-Sale documents are not published: the site says they are
"available upon request", so this module never pretends to fetch them.
"""

from __future__ import annotations

import html as html_lib
import json
import os
import re
import time
import urllib.parse
from pathlib import Path
from typing import Any, Iterator

from .client import NotFound
from .http import HttpClient

BASE = "https://www.ehsanauctioneers.com"
PAGE_SIZE = 15
INDEX_TTL = 24 * 3600

SOURCES = {
    "all": "/Page/allProperty",
    "maybank": "/Page/maybankProperty",
    "rhb": "/Page/rhbProperty",
    "hlbb": "/Page/hlbbProperty",
    "affin": "/Page/affinProperty",
    "ambank": "/Page/ambankProperty",
    "cimb": "/Page/cimbProperty",
    "dual": "/Page/dualBidProperty",
}

DETAIL_FIELDS = {
    "state": "state",
    "tenure": "tenure",
    "type": "category",
    "size": "size",
    "auction type": "auction_type",
    "our ref": "our_ref",
    "bank name": "bank",
    "deposit": "deposit",
    "borrower": "borrower",
    "auction date": "auction_date",
    "auction time": "auction_time",
    "auction venue": "auction_venue",
}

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
    "TAMAN",
    "JALAN",
    "LORONG",
    "PERSIARAN",
    "BATU",
}

_TAG = re.compile(r"<[^>]+>")
_SPACE = re.compile(r"\s+")


def text(fragment: str | None) -> str:
    if not fragment:
        return ""
    cleaned = html_lib.unescape(_TAG.sub(" ", fragment))
    return _SPACE.sub(" ", cleaned).strip()


def to_money(value: str | None) -> float | None:
    if not value:
        return None
    digits = re.sub(r"[^0-9.]", "", value)
    try:
        return float(digits)
    except ValueError:
        return None


def to_number(value: str | None) -> float | None:
    if not value:
        return None
    digits = re.sub(r"[^0-9.]", "", value)
    try:
        return float(digits)
    except ValueError:
        return None


def clock(value: str | None) -> str | None:
    """'9:00 am' -> '09:00', '2.30PM' -> '14:30'."""
    if not value:
        return None
    match = re.search(r"(\d{1,2})[.:]?(\d{2})?\s*([ap]\.?m\.?)?", value, re.I)
    if not match:
        return None
    hour = int(match.group(1))
    minute = int(match.group(2) or 0)
    suffix = (match.group(3) or "").lower().replace(".", "")
    if suffix.startswith("p") and hour < 12:
        hour += 12
    elif suffix.startswith("a") and hour == 12:
        hour = 0
    if hour > 23 or minute > 59:
        return None
    return f"{hour:02d}:{minute:02d}"


# -- parsing --------------------------------------------------------------
def parse_list(page: str, base: str = BASE) -> dict:
    items = []
    for block in re.split(r'<div class="thumbnail thumbnail-property">', page)[1:]:
        ref = re.search(r"[Pp]rojectDetails/([A-Za-z0-9]+)", block)
        if not ref:
            continue
        address = re.search(r'<p class="text3lines">(.*?)</p>', block, re.S)
        summary = re.search(r'<span class="type">\s*<a[^>]*>(.*?)</a>', block, re.S)
        lot = re.search(r'<span class="notify-badge">(.*?)</span>', block, re.S)
        price = re.search(r'<div class="thumbnail-ratings">\s*RM\s*([\d,.]+)', block)
        photo = re.search(r'<img src="([^"]+)"', block)
        items.append(
            {
                "ref": ref.group(1),
                "url": f"{base}/Page/projectDetails/{ref.group(1)}",
                "lot": text(lot.group(1)) if lot else None,
                "address": text(address.group(1)) if address else None,
                "summary": text(summary.group(1)) if summary else None,
                "reserve_price": to_money(price.group(1)) if price else None,
                "photo": urllib.parse.urljoin(base + "/", photo.group(1)) if photo else None,
            }
        )
    total_match = re.search(r'<div class="count">\s*([\d,]+)\s+Results?', page, re.I)
    total = int(total_match.group(1).replace(",", "")) if total_match else None
    last_offset = max((int(n) for n in re.findall(r"Property/(\d+)", page)), default=0)
    last_page = None
    if total:
        last_page = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    elif last_offset:
        last_page = last_offset // PAGE_SIZE + 1
    return {"items": items, "total": total, "last_page": last_page}


def parse_property(page: str, url: str) -> dict:
    address = re.search(r'<h1 class="title">(.*?)</h1>', page, re.S)
    price = re.search(r'<div class="ratings">\s*RM\s*([\d,.]+)', page)
    category = re.search(r'<div class="types">(.*?)</div>', page, re.S)
    photos = []
    for src in re.findall(r'<img[^>]+src="([^"]*/upload/propertyMain/[^"]+)"', page):
        full = urllib.parse.urljoin(url, src)
        if full not in photos:
            photos.append(full)

    fields: dict[str, str] = {}
    labels = list(re.finditer(r'<h4 class="title">(.*?)</h4>', page, re.S))
    for index, label in enumerate(labels):
        key = text(label.group(1)).lower().rstrip(":")
        end = labels[index + 1].start() if index + 1 < len(labels) else len(page)
        chunk = page[label.end() : end]
        value = re.search(r"<div>\s*:\s*(.*?)</div>", chunk, re.S)
        if value and key not in fields:
            fields[key] = text(value.group(1))

    ref = None
    match = re.search(r"[Pp]rojectDetails/([A-Za-z0-9]+)", url)
    if match:
        ref = match.group(1)

    detail: dict[str, Any] = {
        "ref": ref or fields.get("our ref"),
        "url": url,
        "address": text(address.group(1)) if address else None,
        "reserve_price": to_money(price.group(1)) if price else None,
        "property_type": text(category.group(1)) if category else None,
        "photos": photos,
        "auctioneer": "Ehsan Auctioneers Sdn Bhd",
        "pos": "on-request",
    }
    for label, key in DETAIL_FIELDS.items():
        value = fields.get(label)
        if value:
            detail[key] = value
    detail["auction_date"] = detail.get("auction_date") or None
    detail["auction_time"] = clock(detail.get("auction_time"))
    detail["size"] = to_number(detail.get("size"))
    return detail


# -- matching -------------------------------------------------------------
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
    base = len(shared) / len(left)
    if any(token.startswith("PC") for token in shared):
        base = min(1.0, base + 0.15)
    return round(base, 3)


# -- client ---------------------------------------------------------------
class EhsanClient:
    def __init__(self, http: HttpClient | None = None, cache_dir: str | os.PathLike | None = None):
        self.http = http or HttpClient(delay=0.5, timeout=40)
        root = (
            cache_dir
            or os.environ.get("AUCTIONNETWORK_CACHE_DIR")
            or (Path.home() / ".cache" / "auctionnetwork-cli")
        )
        self._cache_dir = Path(root)
        self._index_file = self._cache_dir / "ehsan-index.json"

    def listing(self, page: int = 1, source: str = "all") -> dict:
        path = SOURCES.get(source)
        if not path:
            raise ValueError(f"unknown source {source!r} (choose from {', '.join(SOURCES)})")
        url = f"{BASE}{path}" if page <= 1 else f"{BASE}{path}/{(page - 1) * PAGE_SIZE}"
        result = parse_list(self.http.get(url))
        result["page"] = page
        result["source"] = source
        return result

    def iter_listings(self, source: str = "all", max_pages: int | None = None) -> Iterator[dict]:
        page = 1
        while True:
            result = self.listing(page=page, source=source)
            for item in result["items"]:
                yield item
            last = result.get("last_page")
            if not result["items"] or (last and page >= last) or (max_pages and page >= max_pages):
                return
            page += 1

    def property(self, target: str) -> dict:
        ref = target
        if "://" in target:
            match = re.search(r"[Pp]rojectDetails/([A-Za-z0-9]+)", target)
            ref = match.group(1) if match else target
        url = f"{BASE}/Page/projectDetails/{ref}"
        page = self.http.get(url)
        detail = parse_property(page, url)
        if not detail.get("address") and not detail.get("bank"):
            raise NotFound(f"Ehsan property {ref} not found")
        return detail

    def index(self, refresh: bool = False, max_pages: int | None = None) -> dict:
        if max_pages is None and not refresh and self._index_file.exists():
            if time.time() - self._index_file.stat().st_mtime < INDEX_TTL:
                try:
                    return json.loads(self._index_file.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    pass
        index: dict[str, dict] = {}
        for item in self.iter_listings("all", max_pages=max_pages):
            index[item["ref"]] = item
        if max_pages is not None:
            return index
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        try:
            self._index_file.write_text(json.dumps(index, indent=1), encoding="utf-8")
        except OSError:
            pass
        return index

    def find(
        self,
        address: str | None,
        limit: int = 3,
        refresh: bool = False,
        max_pages: int | None = None,
    ) -> list[dict]:
        index = self.index(refresh=refresh, max_pages=max_pages)
        ranked = []
        for item in index.values():
            value = score(address, item.get("address"))
            if value >= 0.5:
                ranked.append({**item, "score": value})
        ranked.sort(key=lambda entry: (-entry["score"], entry.get("reserve_price") or 0))
        return ranked[:limit]
