"""Leong Auctioneer (leongauctioneer.com) as a public cross-reference.

Unlike Ehsan/Rajan/Vision, Leong keeps the Proclamation of Sale behind a request
form: every `/property-for-auction/Details/<id>` URL 302s to
`/PosRequests/Create/<id>`, where a visitor leaves name + contact and the office
emails the POS. We never fill that form - this module only reads the public
listing pages and hands out the request URL.

What is public and machine readable:

* `GET /Listing/GetMyAuctionData` - JSON auction schedule (bank, date, id)
* `GET /property-for-auction/IndexLink?page=N&state=&propertyType=&type=` - the
  address / reserve price / built-up / auction date / bank ref number ("Ref No.")
  / lot number of every listing, 15 per page
* the free-text address box is a POST that needs the form's antiforgery token,
  so `find` pages through the listings and scores them locally instead
"""

from __future__ import annotations

import html as html_lib
import json
import re
import urllib.parse
from typing import Iterator

from .client import NotFound
from .http import HttpClient
from .match import rank

BASE = "https://leongauctioneer.com"
SEARCH = "/property-for-auction/IndexLink"
AUCTIONS = "/Listing/GetMyAuctionData"
POS_REQUEST = "/PosRequests/Create/{ref}"
PAGE_SIZE = 15
MAX_PAGES = 20
TYPES = {"active": 22, "expired": 23}

# ids from the select boxes on /property-for-auction; numbers pass through unchanged
STATE_IDS = {
    "johor": 1, "kedah": 2, "kelantan": 3, "melaka": 4, "negeri sembilan": 5,
    "pahang": 6, "pulau pinang": 7, "penang": 7, "perak": 8, "perlis": 9,
    "selangor": 10, "terengganu": 11, "kuala lumpur": 14, "putrajaya": 16,
    "sabah": 115, "labuan": 116, "sarawak": 117,
}

PROPERTY_TYPE_IDS = {
    "apartment": 19, "condo": 19, "soho": 19, "factory": 80, "flat": 20,
    "hotel": 81, "resort": 81, "land": 78, "low cost flat": 140, "semi d": 18,
    "bungalow": 18, "villa": 18, "shop": 21, "office": 21, "retail": 21,
    "terrace": 17, "link": 17, "town house": 82, "townhouse": 82,
}

MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}

_TAG = re.compile(r"<[^>]+>")
_SPACE = re.compile(r"[\s\xa0]+")
_CARD = re.compile(r'<a class="media-heading" href="(/property-for-auction/Details/(\d+)-[^"]*)"')
_MONEY = re.compile(r"([\d][\d,]*(?:\.\d+)?)")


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


def property_id(target: str) -> str | None:
    match = re.search(r"/(\d+)(?:-|$)", urllib.parse.unquote(target or "").rstrip("/"))
    if match:
        return match.group(1)
    return target.strip() if re.fullmatch(r"\d+", (target or "").strip()) else None


def normalize_date(value: str | None) -> str | None:
    match = re.search(r"(\d{1,2})\s+([A-Za-z]{3})[a-z]*\s+(\d{4})", value or "")
    if not match:
        return None
    day, month_name, year = match.groups()
    month = MONTHS.get(month_name.lower())
    if not month:
        return None
    return f"{int(year):04d}-{month:02d}-{int(day):02d}"


def state_id(value: str | int | None) -> str | int | None:
    if value in (None, ""):
        return None
    if isinstance(value, int) or str(value).isdigit():
        return value
    return STATE_IDS.get(str(value).strip().lower(), value)


def property_type_id(value: str | int | None) -> str | int | None:
    if value in (None, ""):
        return None
    if isinstance(value, int) or str(value).isdigit():
        return value
    return PROPERTY_TYPE_IDS.get(str(value).strip().lower(), value)


def pos_request_url(ref: str, base: str = BASE) -> str:
    return f"{base}{POS_REQUEST.format(ref=ref)}"


def parse_list(page: str, base: str = BASE) -> dict:
    marks = [(m.start(), m.group(1), m.group(2)) for m in _CARD.finditer(page)]
    items: list[dict] = []
    seen: set[str] = set()
    for position, (start, path, ref) in enumerate(marks):
        if ref in seen:
            continue
        seen.add(ref)
        end = marks[position + 1][0] if position + 1 < len(marks) else min(len(page), start + 4000)
        block = page[start:end]
        fields = {
            label.lower(): text(value)
            for label, value in re.findall(
                r"<strong>\s*([^<:]+?)\s*:\s*</strong>\s*(.*?)</p>", block, re.S
            )
        }
        heading = re.search(r'<a class="media-heading"[^>]*>(.*?)</a>', block, re.S)
        kind = re.search(r"<h5>(.*?)</h5>", block, re.S)
        price = re.search(r"<h4>\s*<strong>\s*RM\s*([\d,.]+)\s*</strong>", block, re.S)
        items.append(
            {
                "ref": ref,
                "url": f"{base}{path}",
                "address": text(heading.group(1)) if heading else None,
                "property_type": text(kind.group(1)) if kind else None,
                "reserve_price": to_money(price.group(1)) if price else None,
                "built_up": fields.get("built up") or None,
                "auction_date": normalize_date(fields.get("auction date")),
                "bank_ref": fields.get("ref no.") or None,
                "lot": fields.get("lot") or None,
                "pos_request": pos_request_url(ref, base),
            }
        )
    found = re.search(r"(\d+)\s+Properties?\s+Found", page)
    return {"items": items, "count": len(items), "total": int(found.group(1)) if found else None}


def parse_auctions(payload: str, base: str = BASE) -> list[dict]:
    data = json.loads(payload)
    auctions = []
    for entry in data if isinstance(data, list) else []:
        ref = str(entry.get("Id") or "").strip()
        if not ref:
            continue
        auctions.append(
            {
                "ref": ref,
                "bank": (entry.get("BankCode") or entry.get("Unit") or "").strip() or None,
                "auction_date": normalize_date(entry.get("AuctionDateFormatFullCalendar"))
                or (entry.get("AuctionDateFormatFullCalendar") or "")[:10]
                or None,
                "list_url": f"{base}/property-for-auction/exportListPdf2?auctionId={ref}",
            }
        )
    return auctions


# -- client ---------------------------------------------------------------
class LeongClient:
    def __init__(self, http: HttpClient | None = None) -> None:
        self.http = http or HttpClient()

    def auctions(self) -> list[dict]:
        return parse_auctions(self.http.get(f"{BASE}{AUCTIONS}"))

    def listing(
        self,
        page: int = 1,
        state: str | int | None = None,
        property_type: str | int | None = None,
        type: str | None = None,
    ) -> dict:
        params: dict = {
            "page": page if page > 1 else None,
            "state": state,
            "propertyType": property_type,
            "type": TYPES.get(type or "active", TYPES["active"]),
        }
        clean = {k: v for k, v in params.items() if v not in (None, "")}
        result = parse_list(self.http.get(f"{BASE}{SEARCH}", clean))
        result.update({"page": page, "filters": clean})
        return result

    def iter_listings(self, max_pages: int = MAX_PAGES, **filters) -> Iterator[dict]:
        status = filters.get("type") or "active"
        seen: set[str] = set()
        for page in range(1, max_pages + 1):
            items = self.listing(page=page, **filters)["items"]
            fresh = [item for item in items if item["ref"] not in seen]
            for item in fresh:
                seen.add(item["ref"])
                yield {**item, "status": status}
            if len(items) < PAGE_SIZE or not fresh:
                break

    def show(self, target: str, include_expired: bool = False) -> dict:
        ref = property_id(target)
        if not ref:
            raise NotFound(f"cannot read a Leong id from {target!r}")
        types = ["active", "expired"] if include_expired else ["active"]
        for kind in types:
            for item in self.iter_listings(type=kind):
                if item["ref"] == ref:
                    return item
        raise NotFound(f"no Leong listing {ref} (try --expired)")

    def find(
        self,
        address: str | None,
        limit: int = 3,
        include_expired: bool = False,
        max_pages: int = MAX_PAGES,
    ) -> list[dict]:
        entries = list(self.iter_listings(max_pages=max_pages, type="active"))
        if include_expired:
            known = {entry["ref"] for entry in entries}
            entries += [e for e in self.iter_listings(max_pages=max_pages, type="expired") if e["ref"] not in known]
        return rank(entries, address, limit)

    def pos_request(self, ref: str) -> dict:
        """Leong emails the POS after a request form; we only hand out the link."""
        return {"ref": ref, "request_url": pos_request_url(ref)}
