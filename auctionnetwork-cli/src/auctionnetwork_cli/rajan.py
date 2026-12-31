"""Rajan Auctioneers (rajanauctioneers.com) as a public cross-reference.

Rajan runs its own PHP site and, unlike the other two sources, publishes the
whole picture without a login: bank, defendant/assignor, deposit, reserve price,
auction date/time, venue - and a downloadable Proclamation of Sale PDF.

What it does NOT have is a working search: their ``search.php`` template has the
results loop commented out, so only the pages that still render cards
(``index.php`` featured, ``current.php``, ``completed.php``) can be listed. The
detail pages themselves are stable (``viewdetails.php?Id=N``), which is what
matters for pulling the POS.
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
from .match import rank

BASE = "https://www.rajanauctioneers.com"
INDEX_TTL = 6 * 3600

SOURCES = {
    "featured": "/index.php",
    "current": "/current.php",
    "completed": "/completed.php",
    "search": "/search.php",
}

DETAIL_FIELDS = {
    "lot number": "lot",
    "market value": "market_value",
    "reserve price": "reserve_price",
    "land area": "land_area",
    "address": "address",
    "tenure": "tenure",
    "category of land": "land_category",
    "property type": "property_type",
    "bank name": "bank",
    "type of auction": "auction_type",
    "defendant / assignors": "borrower",
    "defendant/assignors": "borrower",
    "deposit": "deposit",
    "auction date & time": "auction_datetime",
    "auction venue": "auction_venue",
    "property viewed": "views",
}

_TAG = re.compile(r"<[^>]+>")
_COMMENT = re.compile(r"<!--.*?-->", re.S)
_SPACE = re.compile(r"\s+")
_MONEY = re.compile(r"([\d][\d,]*(?:\.\d+)?)")


def text(fragment: str | None) -> str:
    if not fragment:
        return ""
    cleaned = html_lib.unescape(_TAG.sub(" ", _COMMENT.sub(" ", fragment)))
    return _SPACE.sub(" ", cleaned).strip()


def to_money(value: str | None) -> float | None:
    match = _MONEY.search(value or "")
    if not match:
        return None
    try:
        return float(match.group(1).replace(",", ""))
    except ValueError:
        return None


def to_number(value: str | None) -> float | None:
    return to_money(value)


def absolute(url: str, base: str = BASE) -> str:
    url = html_lib.unescape(url.strip())
    if url.startswith("http"):
        return url
    return f"{base}/{url.lstrip('/')}"


def listing_url(ref: str, base: str = BASE) -> str:
    return f"{base}/viewdetails.php?Id={ref}"


def property_id(target: str) -> str | None:
    match = re.search(r"(?:Id=|/)(\d+)\s*$", urllib.parse.unquote(target or "").strip())
    if match:
        return match.group(1)
    if re.fullmatch(r"\d+", (target or "").strip()):
        return target.strip()
    return None


def normalize_datetime(value: str | None) -> tuple[str | None, str | None]:
    """'04-01-2027 03:00 PM' -> ('2027-01-04', '15:00')."""
    if not value:
        return None, None
    date = re.search(r"(\d{1,2})[-/](\d{1,2})[-/](\d{4})", value)
    if not date:
        return None, None
    day, month, year = (int(part) for part in date.groups())
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return None, None
    clock_match = re.search(r"(\d{1,2}):(\d{2})\s*([APap]\.?[Mm]\.?)?", value)
    hour = minute = None
    if clock_match:
        hour, minute = int(clock_match.group(1)), int(clock_match.group(2))
        suffix = (clock_match.group(3) or "").lower().replace(".", "")
        if suffix.startswith("p") and hour < 12:
            hour += 12
        elif suffix.startswith("a") and hour == 12:
            hour = 0
        if hour > 23 or minute > 59:
            hour = minute = None
    day_part = f"{year:04d}-{month:02d}-{day:02d}"
    return day_part, (f"{hour:02d}:{minute:02d}" if hour is not None else None)


# -- parsing --------------------------------------------------------------
_MARKERS = re.compile(
    r"<div class=['\"][^'\"]*(?:row list-box|agile_top_brands_grids|details-grid-w3lsagile)[^'\"]*['\"]"
)

_TYPE = (
    re.compile(r"<h4[^>]*itemprop=['\"]name['\"][^>]*>(.*?)</h4>", re.S),
    re.compile(r"class=['\"]card-title['\"][^>]*>(.*?)</", re.S),
    re.compile(r"<h4[^>]*>(.*?)</h4>", re.S),
)
_ADDRESS = (
    re.compile(r"itemprop=['\"]address['\"][^>]*>\s*<a[^>]*>(.*?)</a>", re.S),
    re.compile(r"text-muted[^>]*>(.*?)</p>", re.S),
    re.compile(r"text-truncate['\"][^>]*>(.*?)</p>", re.S),
)
_PRICE = (
    re.compile(r"itemprop=['\"]price['\"]\s+content=['\"]([\d,.]+)['\"]"),
    re.compile(r"(?:&#82;&#77;|RM)\s*([\d,.]+)"),
)


def _first(patterns, block: str) -> str | None:
    for pattern in patterns:
        found = pattern.search(block)
        if found:
            return found.group(1)
    return None


def parse_list(page: str, base: str = BASE) -> dict:
    """Rajan renders listings from three templates; all three carry schema-ish cards."""
    page = _COMMENT.sub(" ", page)
    marks = [match.start() for match in _MARKERS.finditer(page)]
    items: list[dict] = []
    seen: set[str] = set()
    for position, start in enumerate(marks):
        end = marks[position + 1] if position + 1 < len(marks) else len(page)
        block = page[start:end]
        ref = re.search(r"viewdetails\.php\?Id=(\d+)", block)
        if not ref or ref.group(1) in seen:
            continue
        seen.add(ref.group(1))
        when = re.search(r"<p>\s*Date:\s*([0-9-]+)\s+([0-9:]+)", block)
        status = re.search(r"<i class=['\"]btn btn-primary['\"][^>]*>([^<]+)</i>", block)
        photo = re.search(r"src=['\"]?(images/propertyimage/[^'\" >]+)", block)
        address = _first(_ADDRESS, block)
        kind = _first(_TYPE, block)
        price = _first(_PRICE, block)
        items.append(
            {
                "ref": ref.group(1),
                "url": listing_url(ref.group(1), base),
                "address": text(address) or None,
                "property_type": text(kind) or None,
                "reserve_price": to_money(price),
                "auction_date": when.group(1) if when else None,
                "auction_time": (when.group(2)[:5] or None) if when else None,
                "photo": absolute(photo.group(1), base) if photo else None,
                "status": (text(status.group(1)) or None) if status else None,
            }
        )
    count = re.search(r"Total\s+(\d+)\s+auction listing", page)
    return {"items": items, "count": int(count.group(1)) if count else len(items)}


def parse_property(page: str, url: str) -> dict:
    ref = property_id(url)
    kind = re.search(r'<h3[^>]*class=["\']page-header["\'][^>]*>\s*<strong[^>]*>(.*?)</strong>', page, re.S)
    detail: dict[str, Any] = {
        "ref": ref,
        "url": listing_url(ref) if ref else url,
        "property_type": text(kind.group(1)) if kind else None,
    }

    photos: list[str] = []
    for photo in re.findall(r"href=['\"](images/propertyimage/[^'\"]+)['\"]", page):
        value = absolute(photo)
        if value not in photos:
            photos.append(value)
    detail["photos"] = photos

    fields: dict[str, str] = {}
    for label, value in re.findall(r"<td[^>]*>(.*?)</td>\s*<th[^>]*>(.*?)</th>", page, re.S):
        key = text(label).lower()
        if key in DETAIL_FIELDS:
            fields[DETAIL_FIELDS[key]] = text(value)

    detail["address"] = fields.get("address") or None
    detail["lot"] = fields.get("lot") or None
    detail["market_value"] = fields.get("market_value") or None
    detail["reserve_price"] = to_money(fields.get("reserve_price"))
    detail["land_area"] = fields.get("land_area") or None
    detail["land_area_size"] = to_number(fields.get("land_area"))
    detail["tenure"] = fields.get("tenure") or None
    detail["land_category"] = fields.get("land_category") or None
    detail["property_type"] = detail["property_type"] or fields.get("property_type") or None
    detail["bank"] = fields.get("bank") or None
    detail["auction_type"] = fields.get("auction_type") or None
    detail["borrower"] = fields.get("borrower") or None
    detail["deposit"] = fields.get("deposit") or None
    detail["auction_venue"] = fields.get("auction_venue") or None
    detail["views"] = to_number(fields.get("views"))
    auction_date, auction_time = normalize_datetime(fields.get("auction_datetime"))
    detail["auction_date"] = auction_date
    detail["auction_time"] = auction_time
    detail["auction_datetime_label"] = fields.get("auction_datetime") or None

    pos = re.search(r"dl-pos[^>]*href=['\"]?([^'\" >]+)", page)
    detail["pos_url"] = absolute(pos.group(1)) if pos else None
    detail["pos_filename"] = (
        re.sub(r"[^A-Za-z0-9._-]+", "_", Path(urllib.parse.unquote(detail["pos_url"])).name).strip("_")
        if detail["pos_url"]
        else None
    )
    return detail


def pos_filename(detail: dict) -> str:
    name = detail.get("pos_filename") or "POS.pdf"
    stem = Path(name).stem
    suffix = Path(name).suffix or ".pdf"
    return f"rajan-{detail.get('ref') or 'lot'}-{stem}{suffix}"


# -- client ---------------------------------------------------------------
class RajanClient:
    def __init__(
        self,
        http: HttpClient | None = None,
        cache_dir: str | os.PathLike | None = None,
    ) -> None:
        self.http = http or HttpClient()
        self._cache_dir = Path(
            cache_dir or os.environ.get("AUCTIONNETWORK_CACHE_DIR") or Path.home() / ".cache" / "auctionnetwork-cli"
        )
        self._index_file = self._cache_dir / "rajan-index.json"

    def listing(self, source: str = "featured", state: str | None = None) -> dict:
        if source not in SOURCES:
            raise ValueError(f"unknown source {source!r}; pick one of {', '.join(SOURCES)}")
        url = f"{BASE}{SOURCES[source]}"
        if state:
            url = f"{url}?state={urllib.parse.quote(state)}"
        result = parse_list(self.http.get(url))
        result["source"] = source
        result["state"] = state
        return result

    def iter_listings(self, sources: list[str] | None = None) -> Iterator[dict]:
        seen: set[str] = set()
        for source in sources or list(SOURCES):
            for item in self.listing(source)["items"]:
                if item["ref"] in seen:
                    continue
                seen.add(item["ref"])
                yield {**item, "source": source}

    def property(self, target: str) -> dict:
        ref = property_id(target)
        if not ref:
            raise NotFound(f"cannot read a Rajan listing id from {target!r}")
        url = listing_url(ref)
        detail = parse_property(self.http.get(url), url)
        if not detail.get("address") and not detail.get("bank"):
            raise NotFound(f"no Rajan listing {ref}")
        return detail

    def index(self, refresh: bool = False) -> dict:
        if not refresh and self._index_file.exists():
            try:
                payload = json.loads(self._index_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                payload = None
            if payload and time.time() - payload.get("built", 0) < INDEX_TTL:
                return payload.get("items") or {}
        items = {item["ref"]: item for item in self.iter_listings()}
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        try:
            self._index_file.write_text(
                json.dumps({"built": time.time(), "items": items}, indent=1), encoding="utf-8"
            )
        except OSError:
            pass
        return items

    def find(self, address: str | None, limit: int = 3, refresh: bool = False) -> list[dict]:
        return rank(self.index(refresh=refresh).values(), address, limit)

    def download_pos(
        self,
        target: str | dict,
        directory: str | os.PathLike = ".",
        force: bool = False,
    ) -> dict:
        detail = target if isinstance(target, dict) else self.property(target)
        if not detail.get("pos_url"):
            raise NotFound(f"Rajan listing {detail.get('ref')} has no Proclamation of Sale")
        path = Path(directory) / pos_filename(detail)
        if path.exists() and path.stat().st_size > 0 and not force:
            return {"url": detail["pos_url"], "file": str(path), "downloaded": False}
        data = self.http.get_bytes(detail["pos_url"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return {"url": detail["pos_url"], "file": str(path), "downloaded": True}
