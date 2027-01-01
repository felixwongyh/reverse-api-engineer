"""BidderWeb client: token, JSON search, detail page, POS download.

The portal is ASP.NET MVC. `Home/Index` embeds an antiforgery token; the search
itself is `POST Home/SearchAuction` returning JSON; each listing has an HTML
detail page whose inline script carries the Proclamation of Sale document id.
"""

from __future__ import annotations

import json
import math
import re

from . import forms, parse
from .http import HttpClient, HttpError

BASE = "https://elelong.kehakiman.gov.my/BidderWeb"
EFS_BASE = "https://efs.kehakiman.gov.my/EFSWeb/DocDownloader.aspx"

STATES = {
    "johor": 5,
    "kedah": 6,
    "kelantan": 7,
    "melaka": 8,
    "negeri sembilan": 9,
    "pahang": 10,
    "perak": 12,
    "perlis": 13,
    "pulau pinang": 11,
    "penang": 11,
    "selangor": 16,
    "terengganu": 17,
    "kuala lumpur": 2,
    "wp kuala lumpur": 2,
    "wilayah persekutuan kuala lumpur": 2,
    "kl": 2,
    "putrajaya": 4,
    "wilayah persekutuan putrajaya": 4,
}

LAND_USE = {"agriculture": 1, "building": 2, "commercial": 3, "residential": 4, "others": 5}
TENURE = {"freehold": 1, "leasehold": 2}
RESTRICTION = {
    "bumiputera": 1,
    "bumiputera lot": 1,
    "malay reserved": 2,
    "malay reserved land": 2,
    "others": 3,
}
PRICE_RANGES = {
    "0": 0,
    "<=500k": 500000,
    "0-500k": 500000,
    "500k-1m": 1000000,
    "1m-10m": 10000000,
    ">10m": 10000001,
}

STATE_NAMES = {5: "Johor", 6: "Kedah", 7: "Kelantan", 8: "Melaka", 9: "Negeri Sembilan",
               10: "Pahang", 11: "Pulau Pinang", 12: "Perak", 13: "Perlis", 16: "Selangor",
               17: "Terengganu", 2: "WP Kuala Lumpur", 4: "WP Putrajaya"}
LAND_USE_NAMES = {1: "Agriculture", 2: "Building", 3: "Commercial", 4: "Residential", 5: "Others"}


def _code(table: dict, value, name: str) -> int:
    if value is None or value == "":
        return 0
    if isinstance(value, int):
        return value
    text = str(value).strip().lower()
    if text.isdigit():
        return int(text)
    if text in table:
        return table[text]
    raise ValueError(f"unknown {name} {value!r}; try one of: {', '.join(sorted(table))}")


def detail_id(target: str) -> str:
    match = re.search(r"/Detail/(\d+)", str(target))
    if match:
        return match.group(1)
    text = str(target).strip()
    if text.isdigit():
        return text
    raise ValueError(f"need a listing id or a /Home/Detail/<id> URL, got {target!r}")


def _guid(value) -> str | None:
    """DocumentID from an ImageFile URL, or the bare guid if that is what we got."""
    if not value:
        return None
    match = re.search(r"DocumentID=([0-9a-fA-F-]{36})", str(value))
    if match:
        return match.group(1)
    text = str(value).strip()
    return text if re.fullmatch(r"[0-9a-fA-F-]{36}", text) else None


def photo_sources(detail: dict) -> list[tuple[str, str, str]]:
    """(document_id, url, source) for this listing only, search row first, deduplicated.

    `ImageFile` in the search JSON belongs to one auction; the detail page is a
    fallback and must already have had its Other Auctions sidebar filtered out.
    """
    sources: list[tuple[str, str, str]] = []
    row = detail.get("search_row") or {}
    if row.get("image_url"):
        sources.append((row.get("image_document_id") or "", row["image_url"], "search"))
    for document_id in detail.get("photo_document_ids") or []:
        sources.append((document_id, f"{EFS_BASE}?DocumentID={document_id}", "detail"))
    unique: list[tuple[str, str, str]] = []
    seen: set[str] = set()
    for item in sources:
        key = item[0] or item[1]
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return unique


def normalise(auction: dict) -> dict:
    properties = auction.get("Properties") or []
    first = properties[0] if properties else {}
    row_id = auction.get("RowId")
    return {
        "id": row_id,
        "case_number": auction.get("CaseNumber"),
        "court": auction.get("CourtName"),
        "state": STATE_NAMES.get(auction.get("AuctionStatecode"), auction.get("AuctionStatecode")),
        "land_use": LAND_USE_NAMES.get(auction.get("LandTitle"), auction.get("LandTitle")),
        "reserved_price": auction.get("ReservedPrice"),
        "auction_at": parse.ms_date(auction.get("AuctionDate")),
        "auction_number": auction.get("NumberOfAuction"),
        "deposit_percent": auction.get("DepositPercentage"),
        "minimum_bid": auction.get("MinimumBid"),
        "status": auction.get("Status"),
        "cancelled_reason": auction.get("CancelledReason"),
        "address": first.get("PostalAddress"),
        "property_type": first.get("PropertyType"),
        "built_up": first.get("BuiltUp"),
        "land_area": first.get("LandArea"),
        "tenure": first.get("Tenure"),
        "title_number": first.get("TitleNumber"),
        "lot_number": first.get("LotNumber"),
        "mukim": first.get("Mukim"),
        "district": first.get("District"),
        "city": first.get("City"),
        "postcode": first.get("Postcode"),
        "bank": first.get("BankName"),
        "owner": first.get("RegisterOwner"),
        "image_url": auction.get("ImageFile") or None,
        "image_document_id": _guid(auction.get("ImageFile") or auction.get("AttachmentPath")),
        "properties": properties,
        "url": f"{BASE}/Home/Detail/{row_id}",
    }


class ElelongClient:
    def __init__(self, http: HttpClient | None = None, cookie: str | None = None) -> None:
        self.http = http or HttpClient(cookie=cookie)
        self._token: str | None = None

    def home(self) -> str:
        return self.http.get(f"{BASE}/Home/Index")

    def token(self, refresh: bool = False) -> str:
        if refresh or not self._token:
            page = self.home()
            self._token = forms.hidden_fields(page).get("__RequestVerificationToken")
            if not self._token:
                raise HttpError("home page carried no __RequestVerificationToken")
        return self._token

    def search(
        self,
        state=None,
        price_range=None,
        land_use=None,
        restriction=None,
        tenure=None,
        auction_date=None,
        address=None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        data = {
            "__RequestVerificationToken": self.token(),
            "state": _code(STATES, state, "state"),
            "priceRange": _code(PRICE_RANGES, price_range, "price range"),
            "landUsed": _code(LAND_USE, land_use, "land use"),
            "restrictionInInterest": _code(RESTRICTION, restriction, "restriction"),
            "tenure": _code(TENURE, tenure, "tenure"),
            "auctionDate": auction_date or "",
            "propertyAddress": address or "",
            "pageIndex": max(0, int(page) - 1),
            "pageSize": int(page_size),
        }
        body = self.http.post_form(
            f"{BASE}/Home/SearchAuction",
            data,
            headers={
                "X-Requested-With": "XMLHttpRequest",
                "Accept": "application/json, text/javascript, */*; q=0.01",
                "Referer": f"{BASE}/Home/Index",
            },
        )
        try:
            payload = json.loads(body)
        except ValueError as exc:
            raise HttpError("search did not return JSON (session expired or blocked)") from exc
        if not isinstance(payload, dict):
            raise HttpError("unexpected search response")

        auctions = [normalise(item) for item in payload.get("auctions") or []]
        total = int(payload.get("totalCount") or 0)
        return {
            "auctions": auctions,
            "total": total,
            "page": int(page),
            "page_size": int(page_size),
            "last_page": max(1, math.ceil(total / int(page_size))),
        }

    def detail(self, target: str, enrich: bool = True) -> dict:
        """Detail page, optionally topped up with the fields only the search API returns.

        The detail page carries no court, bank or owner; the JSON search row does.
        """
        row_id = detail_id(target)
        page = self.http.get(f"{BASE}/Home/Detail/{row_id}")
        detail = parse.parse_detail(page, row_id)
        detail["id"] = row_id
        detail["url"] = f"{BASE}/Home/Detail/{row_id}"
        if enrich:
            row = self.locate(row_id, detail)
            if row:
                detail["search_row"] = row
                for key in ("court", "bank", "owner", "minimum_bid", "deposit_percent",
                            "status", "cancelled_reason", "auction_number", "land_use", "state"):
                    if not detail.get(key) and row.get(key):
                        detail[key] = row[key]
        detail["photo_count"] = len(photo_sources(detail))
        return detail

    def locate(self, row_id: str, detail: dict) -> dict | None:
        """Find the listing's own row in the search results, by mukim, district or address."""
        prop = detail.get("property") or {}
        address = str(prop.get("address") or "")
        keywords = [
            prop.get("mukim"),
            prop.get("district"),
            " ".join(address.split(",")[0].split()[:3]) if address else None,
            " ".join(address.split()[:2]) if address else None,
        ]
        tried = set()
        for keyword in keywords:
            keyword = str(keyword or "").strip()
            if len(keyword) < 3 or keyword.lower() in tried:
                continue
            tried.add(keyword.lower())
            try:
                result = self.search(address=keyword, page=1, page_size=100)
            except HttpError:
                continue
            for auction in result["auctions"]:
                if str(auction.get("id")) == str(row_id):
                    return auction
        return None

    def photos(self, target: str, limit: int | None = None) -> list[dict]:
        """The listing's own photos.

        The search JSON carries one ImageFile per auction, which is authoritative. The
        detail page is only a fallback: its Other Auctions sidebar shows five other
        listings, and scraping every <img> there returns their photos instead.
        """
        row_id = detail_id(target)
        detail = self.detail(row_id, enrich=True)

        photos: list[dict] = []
        for document_id, url, source in photo_sources(detail):
            if limit is not None and len(photos) >= limit:
                break
            try:
                body, content_type, _ = self.http.get_bytes(url, headers={"Referer": detail["url"]})
            except HttpError:
                continue
            if not body or "html" in (content_type or "").lower():
                continue
            photos.append(
                {
                    "id": detail["id"],
                    "document_id": document_id,
                    "url": url,
                    "source": source,
                    "content": body,
                    "content_type": content_type,
                    "filename": f"{detail['id']}-{len(photos) + 1}{extension(content_type)}",
                }
            )
        return photos

    def pos(self, target: str, inline: bool = False) -> dict:
        detail = self.detail(target, enrich=False)
        document_id = detail.get("pos_document_id")
        if not document_id:
            raise HttpError(f"listing {detail['id']} has no Proclamation of Sale document")
        base_url = f"{EFS_BASE}?DocumentID={document_id}"
        candidates = [f"{base_url}&Inline=true"] if inline else [base_url, f"{base_url}&Inline=true"]
        failure: HttpError | None = None
        for url in candidates:
            try:
                body, content_type, headers = self.http.get_bytes(url, headers={"Referer": detail["url"]})
            except HttpError as exc:
                failure = exc
                continue
            if not body or "html" in (content_type or "").lower():
                failure = HttpError("POS endpoint answered with a page instead of a file")
                continue
            return {
                "id": detail["id"],
                "document_id": document_id,
                "url": url,
                "content": body,
                "content_type": content_type,
                "filename": filename(detail["id"], content_type, headers),
                "detail": detail,
            }
        raise failure or HttpError("could not download the POS document")


UNSAFE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe_name(name: str) -> str:
    return UNSAFE.sub("_", name).strip(" .") or "document"


def filename(row_id: str, content_type: str, headers: dict | None = None) -> str:
    """Name the file after the listing, not after the portal's generic title.

    Every POS comes back as "Perisytiharan Jualan (…) +@001.pdf", so without the id
    two downloads into one folder would overwrite each other.
    """
    disposition = (headers or {}).get("Content-Disposition") or ""
    match = re.search(r"filename\*?=(?:UTF-8'')?\"?([^\";]+)\"?", disposition, re.I)
    if match:
        name = safe_name(match.group(1).strip())
        return name if str(row_id) in name else f"{row_id} - {name}"
    return f"POS-{row_id}{extension(content_type)}"


EXTENSIONS = {
    "application/pdf": ".pdf",
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/tiff": ".tif",
    "image/webp": ".webp",
}


def extension(content_type: str) -> str:
    return EXTENSIONS.get((content_type or "").split(";")[0].strip().lower(), ".bin")
