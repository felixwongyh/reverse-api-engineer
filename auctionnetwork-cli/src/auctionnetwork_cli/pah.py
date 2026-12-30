"""Property Auction House (PAH) as a public cross-reference.

Property Auction House runs its property auctions on its own portal,
`ebid.auctions.com.my` (the venue line on every PAH fair says "via online
bidding at ebid.auctions.com.my"), and the portal's public API is a plain
Spring Boot JSON service under `/AuctionBackend`:

* `POST /pub/search-property-room-asset` - the lots in every active room.
  Body: `{address, fileReference, auctionDate, selectedBankUuid, currentPage,
  pageSize}`. `address` is a case-insensitive substring match, `fileReference`
  too, `auctionDate` is `YYYY-MM-DD`. 100 lots per page is accepted.
* `GET /pub/room/active-room-list` - room name, auction date, bank.
* `GET /bank-config/pub/get-active-room-bank-list` - bank UUIDs to filter on.
* `GET /asset-property/pub/download-property-pos-file?uuid=<uuid>` - the POS
  PDF, named after the lot reference in `content-disposition`.
* `GET /asset-property/pub/download-property-image?uuid=<uuid>` - lot photos.

Each lot carries bank, solicitor, reserve price, lot number, size, tenure,
property type and `propertyUploadedPOSUuid`; the POS itself (which has the
borrower's name and the auction terms) is a public download, no login.

Two things to keep in mind:

* only lots in **active / upcoming rooms** are listed - once the room runs the
  lot drops out, so this source is for what is coming up, not history;
* `auctionDate` comes back as UTC (`...T02:30:00.000+00:00`) and is shown here
  in Malaysia time (UTC+8), which is what the catalogue and the fairs use.

robots.txt on `ebid.auctions.com.my` is a bare Cloudflare content-signal
comment block - no `User-agent` rules at all, so nothing we read is disallowed.
The marketing site (`www.auctions.com.my`) is Next.js and its robots.txt does
disallow query strings and `/_next/`, so this module never touches it; the lot
pages it links to are the portal's own SPA routes.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import urllib.parse
from pathlib import Path
from typing import Any, Iterator

from .client import NotFound
from .http import HttpClient
from .match import rank

API = "https://ebid.auctions.com.my/AuctionBackend"
SEARCH_PATH = "/pub/search-property-room-asset"
ROOMS_PATH = "/pub/room/active-room-list"
BANKS_PATH = "/bank-config/pub/get-active-room-bank-list"
POS_PATH = "/asset-property/pub/download-property-pos-file"
IMAGE_PATH = "/asset-property/pub/download-property-image"
SITE = "https://ebid.auctions.com.my"
VENUE = "ebid.auctions.com.my"
LOT_ROUTE = "/#/public/property-details/{uuid}"
PAGE_SIZE = 20
MAX_PAGE_SIZE = 100
MYT = dt.timezone(dt.timedelta(hours=8))

_SPACE = re.compile(r"[\s\xa0]+")
_UUID = re.compile(r"\b([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\b", re.I)
_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


def _clean(value: Any) -> str | None:
    if value in (None, ""):
        return None
    return _SPACE.sub(" ", str(value)).strip() or None


def _money(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def myt(value: str | None) -> tuple[str | None, str | None]:
    """`2027-01-19T03:00:00.000+00:00` -> ("2027-01-19", "11:00 AM") in UTC+8."""
    if not value:
        return None, None
    text = str(value).strip().replace("Z", "+00:00")
    try:
        moment = dt.datetime.fromisoformat(text)
    except ValueError:
        return None, None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=dt.timezone.utc)
    local = moment.astimezone(MYT)
    return local.strftime("%Y-%m-%d"), local.strftime("%I:%M %p").lstrip("0")


def iso_date(value: str | None) -> str | None:
    """Accept `2027-01-19` or the catalogue's `19-01-2027`; the API wants ISO."""
    if not value:
        return None
    text = str(value).strip()
    for order in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return dt.datetime.strptime(text, order).strftime("%Y-%m-%d")
        except ValueError:
            continue
    raise ValueError(f"cannot read a date from {value!r}; use YYYY-MM-DD")


def document_url(path: str, uuid: str | None) -> str | None:
    if not uuid:
        return None
    return f"{API}{path}?uuid={urllib.parse.quote(str(uuid))}"


def document_filename(ref: str | None, suffix: str = "pos") -> str:
    stem = _SAFE_NAME.sub("-", str(ref or "lot")).strip("-") or "lot"
    return f"pah-{stem}-{suffix}.pdf"


def lot_uuid(target: str | None) -> str | None:
    match = _UUID.search(target or "")
    return match.group(1) if match else None


def lot_url(uuid: str | None) -> str | None:
    return f"{SITE}{LOT_ROUTE.format(uuid=uuid)}" if uuid else None


# -- parsing --------------------------------------------------------------
def parse_item(entry: dict) -> dict:
    room = entry.get("room") or {}
    asset = entry.get("assetProperty") or {}
    status = asset.get("status") or {}
    bank = (room.get("bank") or {})
    date, time = myt(room.get("auctionDate"))
    pos_uuid = asset.get("propertyUploadedPOSUuid")
    images = [
        document_url(IMAGE_PATH, image.get("uuid"))
        for image in asset.get("propertyImages") or []
        if image.get("uuid")
    ]
    return {
        "ref": _clean(asset.get("fileReference")),
        "uuid": entry.get("uuid") or asset.get("uuid"),
        "asset_uuid": asset.get("uuid"),
        "lot": asset.get("lotNum"),
        "room": _clean(room.get("roomName")),
        "room_uuid": room.get("uuid"),
        "auction_venue": VENUE,
        "auction_date": date,
        "auction_time": time,
        "bank": _clean(asset.get("bankName")) or _clean(bank.get("name")),
        "bank_uuid": bank.get("uuid"),
        "address": _clean(asset.get("address")),
        "property_type": _clean(asset.get("propertyType")),
        "description": _clean(asset.get("description")),
        "size": _clean(asset.get("size")),
        "size_unit": _clean(asset.get("area")),
        "tenure": _clean(asset.get("landType")),
        "reserve_price": _money(asset.get("reservePrice")),
        "solicitor": _clean(asset.get("solicitor")),
        "status": _clean(status.get("name")),
        "status_note": _clean(status.get("description")),
        "manual_bid": room.get("manualBid"),
        "pos_url": document_url(POS_PATH, pos_uuid),
        "pos_available": bool(pos_uuid),
        "images": images,
        "url": lot_url(entry.get("uuid")),
        "match_text": _clean(asset.get("address")),
    }


def parse_rooms(payload: list) -> list[dict]:
    rooms = []
    for entry in payload or []:
        date, time = myt(entry.get("auctionDate"))
        bank = entry.get("bank") or {}
        rooms.append(
            {
                "uuid": entry.get("uuid"),
                "room": _clean(entry.get("roomName")),
                "auction_date": date,
                "auction_time": time,
                "bank": _clean(bank.get("name")),
                "status": entry.get("roomStatus"),
                "paused": bool(entry.get("pause")),
            }
        )
    return rooms


def parse_banks(payload: list) -> list[dict]:
    return [
        {
            "uuid": entry.get("uuid"),
            "name": _clean(entry.get("name")),
            "short_name": _clean(entry.get("shortName")),
        }
        for entry in payload or []
        if entry.get("uuid")
    ]


# -- client ---------------------------------------------------------------
class PahClient:
    def __init__(self, http: HttpClient | None = None) -> None:
        self.http = http or HttpClient()
        self._banks: list[dict] | None = None

    # -- helpers ----------------------------------------------------------
    def _post(self, path: str, payload: dict) -> dict:
        body = json.dumps(payload).encode()
        raw = self.http.post_bytes(f"{API}{path}", body, "application/json")
        try:
            data = json.loads(raw or b"{}")
        except ValueError as exc:
            raise NotFound(f"eBid returned something that is not JSON ({exc})") from exc
        if not data.get("isSuccess", False):
            raise NotFound(f"eBid rejected the request: {data.get('message') or data}")
        return data.get("result") or {}

    def _get(self, path: str, params: dict | None = None) -> Any:
        raw = self.http.get(f"{API}{path}", params)
        try:
            data = json.loads(raw or "{}")
        except ValueError as exc:
            raise NotFound(f"eBid returned something that is not JSON ({exc})") from exc
        if not data.get("isSuccess", False):
            raise NotFound(f"eBid rejected the request: {data.get('message') or data}")
        return data.get("result")

    def banks(self, refresh: bool = False) -> list[dict]:
        if self._banks is None or refresh:
            self._banks = parse_banks(self._get(BANKS_PATH) or [])
        return self._banks

    def bank_uuid(self, name: str | None) -> str | None:
        """Their `selectedBankUuid` needs a UUID; a wrong name would be ignored."""
        if not name:
            return None
        wanted = _SPACE.sub(" ", name).strip().lower()
        banks = self.banks()
        for bank in banks:
            if wanted in {(bank.get("name") or "").lower(), (bank.get("short_name") or "").lower()}:
                return bank["uuid"]
        for bank in banks:
            if wanted in (bank.get("name") or "").lower() or wanted in (bank.get("short_name") or "").lower():
                return bank["uuid"]
        options = ", ".join(sorted({bank.get("short_name") or bank.get("name") or "" for bank in banks}))
        raise ValueError(f"unknown bank {name!r}; pick one of: {options}")

    # -- listings ---------------------------------------------------------
    def search(
        self,
        keyword: str | None = None,
        bank: str | None = None,
        auction_date: str | None = None,
        ref: str | None = None,
        page: int = 1,
        page_size: int = PAGE_SIZE,
    ) -> dict:
        payload = {
            "address": keyword or None,
            "fileReference": ref or None,
            "auctionDate": iso_date(auction_date),
            "selectedBankUuid": self.bank_uuid(bank),
            "currentPage": max(0, page - 1),
            "pageSize": max(1, min(int(page_size or PAGE_SIZE), MAX_PAGE_SIZE)),
        }
        body = self._post(SEARCH_PATH, payload)
        items = [parse_item(entry) for entry in body.get("content") or []]
        pages = body.get("totalPages") or 0
        return {
            "items": items,
            "count": len(items),
            "page": (body.get("number") or 0) + 1,
            "pages": max(1, pages),
            "total": body.get("totalElements") if body.get("totalElements") is not None else len(items),
            "page_size": body.get("size") or payload["pageSize"],
            "filters": {key: value for key, value in payload.items() if value not in (None, "", 0)},
        }

    def iter_search(self, max_pages: int = 5, **filters) -> Iterator[dict]:
        seen: set[str] = set()
        for page in range(1, max_pages + 1):
            result = self.search(page=page, **filters)
            fresh = [item for item in result["items"] if (item["uuid"] or item["ref"]) not in seen]
            for item in fresh:
                seen.add(item["uuid"] or item["ref"])
                yield item
            if not fresh or page >= result["pages"]:
                break

    def all_lots(self) -> list[dict]:
        return list(self.iter_search(max_pages=5, page_size=MAX_PAGE_SIZE))

    def rooms(self, with_counts: bool = True) -> list[dict]:
        rooms = parse_rooms(self._get(ROOMS_PATH) or [])
        if with_counts:
            counts: dict[str, int] = {}
            for lot in self.all_lots():
                key = lot.get("room_uuid") or ""
                counts[key] = counts.get(key, 0) + 1
            for room in rooms:
                room["lots"] = counts.get(room.get("uuid") or "", 0)
            rooms.sort(key=lambda room: (room.get("auction_date") or "", room.get("auction_time") or ""))
        return rooms

    def detail(self, target: str) -> dict:
        """Resolve a lot by room-asset UUID, reference (PAH42520) or portal URL."""
        uuid = lot_uuid(target)
        value = (target or "").strip()
        if uuid:
            for lot in self.all_lots():
                if uuid.lower() in {(lot.get("uuid") or "").lower(), (lot.get("asset_uuid") or "").lower()}:
                    return lot
            raise NotFound(f"eBid has no active lot with uuid {uuid}")
        if not value:
            raise NotFound("no lot reference given")
        found = self.search(ref=value, page_size=10)["items"]
        if not found:
            raise NotFound(f"eBid has no active lot with reference {value!r}")
        exact = [lot for lot in found if (lot.get("ref") or "").lower() == value.lower()]
        return exact[0] if exact else found[0]

    # -- documents --------------------------------------------------------
    def pos_link(self, target: str | dict) -> dict:
        detail = target if isinstance(target, dict) else self.detail(target)
        return {
            "ref": detail.get("ref"),
            "url": detail.get("pos_url"),
            "available": bool(detail.get("pos_url")),
            "filename": document_filename(detail.get("ref")),
        }

    def download_pos(self, target: str | dict, directory: str = ".", force: bool = False) -> dict:
        resolved = self.pos_link(target)
        if not resolved["url"]:
            raise NotFound(f"PAH lot {resolved['ref']} has no POS file")
        path = Path(directory) / resolved["filename"]
        created = False
        if force or not (path.exists() and path.stat().st_size > 0):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(self.http.get_bytes(resolved["url"]))
            created = True
        return {**resolved, "file": str(path), "downloaded": created}

    # -- matching ---------------------------------------------------------
    def find(self, address: str | None, limit: int = 3, max_pages: int = 1) -> list[dict]:
        """Their `address` box is a substring match, so probe then score in full."""
        if not address:
            return []
        candidates: dict[str, dict] = {}
        for probe in _queries(address):
            try:
                for lot in self.iter_search(max_pages=max_pages, keyword=probe, page_size=MAX_PAGE_SIZE):
                    candidates.setdefault(lot.get("uuid") or lot.get("ref") or "", lot)
            except (NotFound, OSError, ValueError):
                continue
            if len(candidates) >= MAX_PAGE_SIZE:
                break
        return rank(candidates.values(), address, limit)


def _queries(address: str) -> list[str]:
    """Progressively looser `address=` probes: full address, then its longest words."""
    cleaned = _SPACE.sub(" ", address or "").strip()
    skip = {"JALAN", "LORONG", "TAMAN", "NO", "LOT", "UNIT", "BLOCK", "TINGKAT", "PERSIARAN", "MALAYSIA"}
    words = [
        word
        for word in re.sub(r"[^A-Za-z0-9 ]+", " ", cleaned).split()
        if len(word) >= 4 and not re.fullmatch(r"\d+", word) and word.upper() not in skip
    ]
    probes = [cleaned]
    if len(words) >= 2:
        probes.append(" ".join(sorted(words, key=len, reverse=True)[:2]))
    if words:
        probes.append(max(words, key=len))
    unique: list[str] = []
    for probe in probes:
        if probe and probe not in unique:
            unique.append(probe)
    return unique
