"""Vision Skybidz Auction Centre (vsauction.com.my) as a public cross-reference.

This is the most open of the three auctioneer sites: every lot page carries the
bank, borrower, solicitor, tenure, restriction, deposit and reserve price, and
the "POS" button links straight to the Proclamation of Sale PDF - no login, no
form. Their own search is also the only one that actually works (state,
property type, date range, price range and keyword), so `find` can query before
it scores instead of crawling everything.

Online bidding needs an account (`register_option.php`); we never touch that.
"""

from __future__ import annotations

import html as html_lib
import json
import os
import re
import urllib.parse
from pathlib import Path
from typing import Iterator

from .client import NotFound
from .http import HttpClient, HttpError
from .match import rank, tokens

BASE = "https://www.vsauction.com.my"
LISTING = "/bidding.php"
PAGE_SIZE = 9
MAX_PAGES = 12

FIELDS = {
    "auction type": "auction_type",
    "lot number": "lot",
    "property title": "title",
    "property type": "property_type",
    "state/area": "state_area",
    "address": "address",
    "restriction": "restriction",
    "tenure": "tenure",
    "auction date": "auction_date",
    "auction price": "auction_price",
    "min. bid": "min_bid",
    "size": "size",
    "deposit": "deposit",
    "bank": "bank",
    "auctioneer": "auctioneer",
    "solicitor": "solicitor",
    "borrower": "borrower",
    "description": "description",
}

_TAG = re.compile(r"<[^>]+>")
_SPACE = re.compile(r"[\s\xa0]+")
_MONEY = re.compile(r"([\d][\d,]*(?:\.\d+)?)")
_CARD = re.compile(
    r"<div class=\"[^\"]*news-left[^\"]*\"[^>]*onclick=\"location\.href='details\.php\?id=(\d+)';?\""
)
_DOC = re.compile(r"location\.href='(upload/[^']+\.pdf)'")
_PHOTO = re.compile(r"upload/[0-9a-f]{32}\.jpg")


def text(fragment: str | None) -> str:
    if not fragment:
        return ""
    return _SPACE.sub(" ", html_lib.unescape(_TAG.sub(" ", fragment))).strip()


def to_money(value: str | None) -> float | None:
    match = _MONEY.search(value or "")
    if not match:
        return None
    try:
        return float(match.group(1).replace(",", ""))
    except ValueError:
        return None


def absolute(url: str, base: str = BASE) -> str:
    url = html_lib.unescape(url.strip())
    return url if url.startswith("http") else f"{base}/{url.lstrip('/')}"


def listing_url(ref: str, base: str = BASE) -> str:
    return f"{base}/details.php?id={ref}"


def property_id(target: str) -> str | None:
    match = re.search(r"id=(\d+)", urllib.parse.unquote(target or ""))
    if match:
        return match.group(1)
    return target.strip() if re.fullmatch(r"\d+", (target or "").strip()) else None


def normalize_date(value: str | None) -> str | None:
    match = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", value or "")
    if not match:
        return None
    year, month, day = (int(part) for part in match.groups())
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return None
    return f"{year:04d}-{month:02d}-{day:02d}"


def normalize_time(value: str | None) -> str | None:
    match = re.search(r"(\d{1,2}):(\d{2})", value or "")
    if not match:
        return None
    hour, minute = int(match.group(1)), int(match.group(2))
    if hour > 23 or minute > 59:
        return None
    return f"{hour:02d}:{minute:02d}"


# -- parsing --------------------------------------------------------------
def parse_list(page: str, base: str = BASE) -> dict:
    marks = [(m.start(), m.group(1)) for m in _CARD.finditer(page)]
    items: list[dict] = []
    seen: set[str] = set()
    for position, (start, ref) in enumerate(marks):
        if ref in seen:
            continue
        seen.add(ref)
        end = marks[position + 1][0] if position + 1 < len(marks) else len(page)
        block = page[start:end]
        titles = re.findall(r"<h4>(.*?)</h4>", block, re.S)
        address = re.search(r"</h4>\s*<br>\s*(.*?)<ul>", block, re.S)
        bullets = [text(value) for value in re.findall(r"<li>\s*<span>(.*?)</span>", block, re.S)]
        date = next((b for b in bullets if b.lower().startswith("auction date")), None)
        clock = next((b for b in bullets if b.lower().startswith("auction time")), None)
        size = next((b for b in bullets if not b.lower().startswith("auction")), None)
        price = next((t for t in titles[1:] if "RM" in t.upper()), None)
        photo = _PHOTO.search(block)
        items.append(
            {
                "ref": ref,
                "url": listing_url(ref, base),
                "title": text(titles[0]) or None if titles else None,
                "address": text(address.group(1)) or None,
                "size": size,
                "auction_date": normalize_date(date),
                "auction_time": normalize_time(clock),
                "reserve_price": to_money(price),
                "photo": absolute(photo.group(0), base) if photo else None,
            }
        )
    return {"items": items, "count": len(items)}


def parse_property(page: str, url: str) -> dict:
    ref = property_id(url)
    detail: dict = {"ref": ref, "url": listing_url(ref) if ref else url}
    fields: dict[str, str] = {}
    for chunk in page.split("<strong>")[1:]:
        label, _, rest = chunk.partition("</strong>")
        key = text(label).lower()
        if key not in FIELDS:
            continue
        value = text(rest.split("<strong>")[0])
        if key == "description":
            value = re.split(r"Get in touch|Vision Skybidz Auction Centre Sdn Bhd \[", value)[0].strip()
        if value:
            fields[FIELDS[key]] = value

    detail["address"] = fields.get("address") or None
    detail["title"] = fields.get("title") or None
    detail["lot"] = fields.get("lot") or None
    state_area = fields.get("state_area") or ""
    state, _, area = state_area.partition("/")
    detail["state"] = state.strip() or None
    detail["area"] = area.strip() or None
    detail["property_type"] = fields.get("property_type") or None
    detail["auction_type"] = fields.get("auction_type") or None
    detail["tenure"] = fields.get("tenure") or None
    detail["restriction"] = fields.get("restriction") or None
    detail["size"] = fields.get("size") or None
    detail["deposit"] = fields.get("deposit") or None
    detail["bank"] = fields.get("bank") or None
    detail["borrower"] = fields.get("borrower") or None
    detail["solicitor"] = fields.get("solicitor") or None
    detail["auctioneer"] = fields.get("auctioneer") or None
    detail["description"] = fields.get("description") or None
    detail["auction_date"] = normalize_date(fields.get("auction_date"))
    detail["reserve_price"] = to_money(fields.get("auction_price"))
    detail["min_bid"] = to_money(fields.get("min_bid"))
    detail["land_area_size"] = to_money(fields.get("size")) if "metre" in (fields.get("size") or "").lower() else None

    documents = []
    for url_path in dict.fromkeys(_DOC.findall(page)):
        documents.append({"url": absolute(url_path), "name": Path(url_path).name})
    detail["documents"] = documents
    detail["photos"] = [absolute(path) for path in dict.fromkeys(_PHOTO.findall(page))]
    return detail


def document_filename(document: dict, ref: str | None) -> str:
    name = Path(document.get("name") or "POS.pdf").name
    return f"vision-{ref or 'lot'}-{name}"


# -- client ---------------------------------------------------------------
class VisionClient:
    def __init__(
        self,
        http: HttpClient | None = None,
        cache_dir: str | os.PathLike | None = None,
    ) -> None:
        self.http = http or HttpClient()
        self._cache_dir = Path(
            cache_dir or os.environ.get("AUCTIONNETWORK_CACHE_DIR") or Path.home() / ".cache" / "auctionnetwork-cli"
        )

    def listing(
        self,
        page: int = 1,
        state: str | None = None,
        property_type: str | None = None,
        keyword: str | None = None,
        price_from: int | None = None,
        price_to: int | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
    ) -> dict:
        params: dict = {"p": page if page > 1 else None}
        params.update(
            {
                "state": state,
                "property_type": property_type,
                "keyword": keyword,
                "price_from": price_from,
                "price_to": price_to,
                "auction_date_from": date_from,
                "auction_date_to": date_to,
            }
        )
        clean = {k: v for k, v in params.items() if v not in (None, "")}
        result = parse_list(self.http.get(f"{BASE}{LISTING}", clean or None))
        result.update({"page": page, "filters": clean})
        return result

    def iter_listings(self, max_pages: int = MAX_PAGES, **filters) -> Iterator[dict]:
        seen: set[str] = set()
        for page in range(1, max_pages + 1):
            items = self.listing(page=page, **filters)["items"]
            fresh = [item for item in items if item["ref"] not in seen]
            for item in fresh:
                seen.add(item["ref"])
                yield item
            if len(items) < PAGE_SIZE or not fresh:
                break

    def property(self, target: str) -> dict:
        ref = property_id(target)
        if not ref:
            raise NotFound(f"cannot read a Vision Skybidz id from {target!r}")
        url = listing_url(ref)
        detail = parse_property(self.http.get(url), url)
        if not detail.get("address") and not detail.get("bank"):
            raise NotFound(f"no Vision Skybidz listing {ref}")
        return detail

    def find(self, address: str | None, limit: int = 3, max_pages: int = MAX_PAGES) -> list[dict]:
        """Keyword-search on the address's distinctive words, then score the full addresses.

        The listing cards truncate the address at ~80 characters, so the handful
        of candidates are expanded with their detail page before scoring.
        """
        candidates: dict[str, dict] = {}
        for keyword in self._keywords(address):
            for item in self.listing(keyword=keyword)["items"]:
                candidates.setdefault(item["ref"], item)
            if len(candidates) >= limit * 4:
                break
        if not candidates:
            for item in self.iter_listings(max_pages=max_pages):
                candidates.setdefault(item["ref"], item)
        expanded = []
        for item in list(candidates.values())[:8]:
            entry = dict(item)
            try:
                detail = self.property(item["ref"])
            except (HttpError, NotFound, OSError):
                detail = None
            if detail:
                entry["detail"] = detail
                entry["address"] = detail.get("address") or entry["address"]
                entry["reserve_price"] = detail.get("reserve_price") or entry["reserve_price"]
                entry["auction_date"] = detail.get("auction_date") or entry["auction_date"]
            expanded.append(entry)
        return rank(expanded, address, limit)

    @staticmethod
    def _keywords(address: str | None) -> list[str]:
        words = [word for word in tokens(address) if not word.startswith("PC") and len(word) >= 4]
        words.sort(key=len, reverse=True)
        return words[:3]

    def download_documents(
        self,
        target: str | dict,
        directory: str | os.PathLike = ".",
        force: bool = False,
    ) -> list[dict]:
        detail = target if isinstance(target, dict) else self.property(target)
        if not detail.get("documents"):
            raise NotFound(f"Vision Skybidz listing {detail.get('ref')} has no POS document")
        saved = []
        for document in detail["documents"]:
            path = Path(directory) / document_filename(document, detail.get("ref"))
            created = False
            if force or not (path.exists() and path.stat().st_size > 0):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(self.http.get_bytes(document["url"]))
                created = True
            saved.append({"url": document["url"], "file": str(path), "downloaded": created})
        return saved

    def index(self, refresh: bool = False, max_pages: int = MAX_PAGES) -> dict:
        cache = self._cache_dir / "vision-index.json"
        if not refresh and cache.exists():
            try:
                payload = json.loads(cache.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                payload = None
            if payload and payload.get("items"):
                return payload["items"]
        items = {item["ref"]: item for item in self.iter_listings(max_pages=max_pages)}
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps({"items": items}, indent=1), encoding="utf-8")
        except OSError:
            pass
        return items
