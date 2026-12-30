"""Heritage Auctioneers (heritageauctioneers.my) as a public cross-reference.

Unlike most of the other auctioneers we cover, Heritage publishes the borrower
name and a full "Auction Details" block on every lot page: bank, solicitor,
deposit, venue, date and time, plus an auction reference number.

The lot ids are opaque (`base64`-looking, e.g. `IudPXzF1rZ4EPnlC/wF7vw==`), so
they can only be picked up from the listing cards; the search form posts
`alamat` / `negeri` / `jenis` but the pagination links reveal the GET spelling
(`address`, `state`, `type`).

robots.txt is `User-agent: *` + `Disallow: /assets/*`, so the POS PDFs
(`assets/uploads/pos/...`), the photos and everything else under `/assets/` are
off limits for this client: we hand out the POS link and let the browser fetch
it, and we never download photos.
"""

from __future__ import annotations

import html as html_lib
import re
import urllib.parse
from typing import Iterator

from .client import NotFound
from .http import HttpClient, HttpError
from .match import THRESHOLD, score

BASE = "https://www.heritageauctioneers.my"
LIST_PATH = "/index.php"
PAGE_SIZE = 5

STATES = {
    "johor": 1008, "kedah": 1002, "kelantan": 1006, "melaka": 1010,
    "negeri sembilan": 1009, "pahang": 1007, "perak": 1001, "perlis": 1004,
    "pulau pinang": 1003, "penang": 1003, "sabah": 1011, "sarawak": 1012,
    "selangor": 1013, "terengganu": 1005, "kuala lumpur": 1014,
    "wp kuala lumpur": 1014, "labuan": 1015, "wp labuan": 1015,
    "putrajaya": 1016, "wp putrajaya": 1016,
}

TYPES = {
    "3-storey cluster house": 1031, "3-storey detached house": 1032,
    "4 storey link bungalow": 1033, "agriculture land + house": 1037,
    "apartment/ flat": 1008, "apartment": 1008, "flat": 1008,
    "bungalow": 1001, "bungalow lot": 1015, "cineplex": 1025,
    "cluster house": 1039, "condominium/ serviced residence": 1007,
    "condominium": 1007, "serviced residence": 1007,
    "detached house": 1026, "double storey cluster house": 1029,
    "double storey detached house": 1023,
    "double storey semi detached cluster house": 1034,
    "double storey semi detached house": 1035, "duplex penthouse": 1028,
    "duplex suite": 1027, "factory": 1030, "industrial": 1022,
    "land": 1021, "office suite": 1016, "others": 1010, "penthouse": 1006,
    "retail/office lot": 1017, "semi-detached (semi-d)": 1003, "semi-d": 1003,
    "serviced apartment": 1012, "serviced suite": 1036, "shop apartment": 1020,
    "shop/retail unit": 1013, "shophouse": 1009, "shopoffice": 1024,
    "single storey clustered house": 1019, "single storey detached house": 1011,
    "soho/sofo/sovo": 1014, "studio apartment": 1018,
    "terrace shop/office": 1038, "terrace/ link/ superlink": 1004,
    "terrace": 1004, "link": 1004, "superlink": 1004, "townhouse": 1005,
    "vacant residential detached plot": 1040,
}

_TAG = re.compile(r"<[^>]+>")
_SPACE = re.compile(r"[\s\xa0]+")
_CARD = re.compile(r'<div class="row content-property-list">')
_ID = re.compile(r"menu=property&amp;id=([^\"'&]+)")
_H5 = re.compile(r'<h5><a href="[^"]*">(.*?)</a></h5>', re.S)
_IMG = re.compile(r'assets/uploads/property/([0-9]+)-')
_PRICE = re.compile(r"RM\s*([\d,]+(?:\.\d{2})?)")
_MS = re.compile(r"menu=list&amp;(?:[^\"']*?)?ms=(\d+)")
_POS = re.compile(r'href="(assets/uploads/pos/[^"]+\.pdf)"')
_LASTM = re.compile(r'ms=(\d+)"[^>]*>(\d+)</a>')
_UPCOMING_ID = re.compile(r'menu=detail&amp;id=([^"&\']+)')


def text(fragment: str | None) -> str:
    if not fragment:
        return ""
    return _SPACE.sub(" ", html_lib.unescape(_TAG.sub(" ", fragment))).strip()


def to_money(value: str | None) -> float | None:
    match = _PRICE.search(value or "")
    if not match:
        return None
    try:
        return float(match.group(1).replace(",", ""))
    except ValueError:
        return None


def to_float(value: str | None) -> float | None:
    match = re.search(r"([\d][\d,]*(?:\.\d+)?)", value or "")
    if not match:
        return None
    try:
        return float(match.group(1).replace(",", ""))
    except ValueError:
        return None


def to_iso(value: str | None) -> str | None:
    match = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", value or "")
    if not match:
        return None
    day, month, year = match.groups()
    return f"{int(year):04d}-{int(month):02d}-{int(day):02d}"


def state_id(value: str | None) -> int | None:
    return STATES.get(_SPACE.sub(" ", value or "").strip().lower())


def type_id(value: str | None) -> int | None:
    key = _SPACE.sub(" ", value or "").strip().lower()
    return TYPES.get(key)


def lot_id(target: str) -> str | None:
    """Heritage ids are opaque base64-ish tokens, optionally URL-encoded."""
    if not target:
        return None
    match = re.search(r"[?&]id=([^&\"'\s]+)", target)
    raw = urllib.parse.unquote(match.group(1)) if match else target.strip()
    raw = raw.strip()
    if re.fullmatch(r"[A-Za-z0-9+/=%]+={0,2}", raw) and len(raw) >= 8:
        return raw
    return None


def detail_url(ref: str, menu: str = "property", base: str = BASE) -> str:
    # the id only resolves under the menu that produced it: listing cards hand
    # out `menu=property`, the home page carousel hands out `menu=detail`
    return f"{base}{LIST_PATH}?module=property&menu={menu}&id={urllib.parse.quote(ref, safe='')}"


# -- parsing --------------------------------------------------------------
def parse_list(page: str, base: str = BASE) -> dict:
    marks = list(_CARD.finditer(page))
    items: list[dict] = []
    seen: set[str] = set()
    for index, match in enumerate(marks):
        end = marks[index + 1].start() if index + 1 < len(marks) else len(page)
        block = page[match.start():end]
        found = _ID.search(block)
        if not found:
            continue
        ref = html_lib.unescape(found.group(1))
        if ref in seen:
            continue
        seen.add(ref)
        title = _H5.search(block)
        image = _IMG.search(block)
        price = _PRICE.search(block)
        size = re.search(r"Size:\s*<strong>([^<]*)</strong>", block)
        tenure = re.search(r"Tenure:\s*<strong>([^<]*)</strong>", block)
        views = re.search(r"Views:\s*<strong>([^<]*)</strong>", block)
        location = re.search(r"</h5>\s*<small>\s*(.*?)<br>", block, re.S)
        items.append(
            {
                "ref": ref,
                "menu": "property",
                "url": detail_url(ref, "property", base),
                "title": text(title.group(1)) if title else None,
                "match_text": " ".join(
                    part
                    for part in (text(title.group(1)) if title else None, text(location.group(1)) if location else None)
                    if part
                ),
                "location": text(location.group(1)) if location else None,
                "listing_id": image.group(1) if image else None,
                "reserve_price": to_money(price.group(0)) if price else None,
                "size_sf": to_float(text(size.group(1))) if size else None,
                "tenure": text(tenure.group(1)) if tenure else None,
                "views": int(views.group(1).replace(",", "")) if views and views.group(1).replace(",", "").isdigit() else None,
            }
        )
    pages = [int(n) for n in _MS.findall(page)]
    return {"items": items, "count": len(items), "last_page": max(pages) if pages else 1}


def _cells(fragment: str) -> list[str]:
    return [text(cell) for cell in re.findall(r"<(?:td|th)[^>]*>(.*?)</(?:td|th)>", fragment, re.S)]


def _table_fields(page: str, heading: str) -> dict:
    start = page.find(f">{heading}<")
    if start < 0:
        return {}
    body = page.find("<tbody>", start)
    end = page.find("</tbody>", body)
    if body < 0 or end < 0:
        return {}
    cells = _cells(page[body:end])
    fields: dict[str, str] = {}
    index = 0
    while index + 1 < len(cells):
        label, value = cells[index], cells[index + 1]
        if label and value and label not in fields:
            fields[label] = value
            index += 2
        else:
            index += 1
    return fields


def parse_upcoming(page: str, base: str = BASE) -> dict:
    """The home page lists the lots currently up for bidding, with date and lot no."""
    start = page.find("content-auction-property")
    if start < 0:
        return {"items": [], "count": 0}
    end = page.find("<h4>", start)
    segment = page[start:end if end > 0 else len(page)]
    items: list[dict] = []
    for chunk in segment.split('<div class="col-sm-6 col-md-4 col-xl-3">')[1:]:
        found = _UPCOMING_ID.search(chunk)
        if not found:
            continue
        ref = html_lib.unescape(found.group(1))
        title = _H5.search(chunk)
        price = _PRICE.search(chunk)
        size = re.search(r"Size:\s*<strong>([^<]*)</strong>", chunk)
        tenure = re.search(r"Tenure:\s*<strong>([^<]*)</strong>", chunk)
        views = re.search(r"Views:\s*<strong>([^<]*)</strong>", chunk)
        when = re.search(r"Auction Date:\s*<strong>([^<]*)</strong>", chunk)
        lot = re.search(r"Lot No:\s*<strong>([^<]*)</strong>", chunk)
        location = re.search(r"</h5>\s*<small>\s*(.*?)<br>", chunk, re.S)
        stamp = to_iso(when.group(1)) if when else None
        clock = re.search(r"\(([^)]+)\)", when.group(1)) if when else None
        items.append(
            {
                "ref": ref,
                "menu": "detail",
                "url": detail_url(ref, "detail", base),
                "title": text(title.group(1)) if title else None,
                "location": text(location.group(1)) if location else None,
                "reserve_price": to_money(price.group(0)) if price else None,
                "size_sf": to_float(text(size.group(1))) if size else None,
                "tenure": text(tenure.group(1)) if tenure else None,
                "views": int(views.group(1).replace(",", "")) if views and views.group(1).replace(",", "").isdigit() else None,
                "auction_date": stamp,
                "auction_time": clock.group(1).strip() if clock else None,
                "lot": text(lot.group(1)) if lot else None,
                "match_text": " ".join(
                    part
                    for part in (text(title.group(1)) if title else None, text(location.group(1)) if location else None)
                    if part
                ),
            }
        )
    return {"items": items, "count": len(items)}


def parse_detail(page: str, ref: str, menu: str = "property", base: str = BASE) -> dict:
    props = _table_fields(page, "Property Details")
    auction = _table_fields(page, "Auction Details")
    heading = re.search(r"<h4>([^<]{3,200})</h4>", page) if props else None
    title = text(heading.group(1)) if heading else None
    pos = _POS.search(page)
    return {
        "found": bool(props),
        "ref": ref,
        "menu": menu,
        "url": detail_url(ref, menu, base),
        "title": title,
        "address": props.get("Address"),
        "reserve_price": to_money(props.get("Reserved Price")),
        "property_type": props.get("Type") or auction.get("Type"),
        "tenure": props.get("Tenure"),
        "restriction": props.get("Restriction"),
        "size": props.get("Area") or props.get("Lot Area"),
        "size_sf": to_float(props.get("Area") or props.get("Lot Area")),
        "lot": props.get("Lot No."),
        "borrower": props.get("Borrower") or auction.get("Borrower"),
        "borrower_race": props.get("Borrower Race") or props.get("Owner Race"),
        "bank": auction.get("Bank Name"),
        "auction_type": auction.get("Type"),
        "auction_date": to_iso(auction.get("Date")),
        "auction_time": auction.get("Time"),
        "venue": auction.get("Venue"),
        "solicitor": auction.get("Solicitor"),
        "deposit": auction.get("Deposit"),
        "reference": auction.get("Reference No."),
        "views": props.get("Views"),
        "pos_url": absolute(pos.group(1), base) if pos else None,
        "pos_available": bool(pos),
    }


def absolute(path: str, base: str = BASE) -> str:
    return urllib.parse.urljoin(base + "/", html_lib.unescape(path))


# -- client ---------------------------------------------------------------
class HeritageClient:
    def __init__(self, http: HttpClient | None = None) -> None:
        self.http = http or HttpClient()

    def upcoming(self) -> dict:
        """Lots in the current auction round: the home page section, 8 of them."""
        return parse_upcoming(self.http.get(f"{BASE}{LIST_PATH}", {"module": "property"}))

    def search(
        self,
        address: str | None = None,
        state: str | None = None,
        property_type: str | None = None,
        page: int = 1,
    ) -> dict:
        params = {
            "module": "property",
            "menu": "list",
            "address": address,
            "state": state_id(state) if state else None,
            "type": type_id(property_type) if property_type else None,
            "ms": page,
        }
        result = parse_list(self.http.get(f"{BASE}{LIST_PATH}", params))
        filters = {
            key: params[key]
            for key in ("address", "state", "type")
            if params.get(key) not in (None, "")
        }
        result.update({"page": page, "filters": filters})
        return result

    def iter_search(self, max_pages: int = 5, **filters) -> Iterator[dict]:
        seen: set[str] = set()
        for page in range(1, max_pages + 1):
            result = self.search(page=page, **filters)
            fresh = [item for item in result["items"] if item["ref"] not in seen]
            for item in fresh:
                seen.add(item["ref"])
                yield item
            if not fresh or page >= result["last_page"]:
                break

    def property(self, target: str, menu: str | None = None) -> dict:
        ref = lot_id(target)
        if not ref:
            raise NotFound(f"cannot read a Heritage lot id from {target!r}")
        found = re.search(r"[?&]menu=(detail|property)", target or "")
        order = [menu or (found.group(1) if found else "property")]
        if menu is None:
            order.append("detail" if order[0] == "property" else "property")
        last: dict = {}
        for candidate in order:
            last = parse_detail(self.http.get(detail_url(ref, candidate)), ref, candidate)
            if last["found"]:
                return last
        raise NotFound(f"Heritage has no lot under id {ref!r}")

    def pos_link(self, target: str | dict) -> dict:
        detail = target if isinstance(target, dict) else self.property(target)
        return {
            "ref": detail.get("ref"),
            "url": detail.get("pos_url"),
            "available": bool(detail.get("pos_url")),
            "note": "POS 在 /assets/ 下，robots.txt 明确 Disallow，这里只给链接，由浏览器打开",
        }

    def find(self, address: str | None, limit: int = 3, max_pages: int = 2, max_candidates: int = 12) -> list[dict]:
        """Match on the detail address, because listing cards only show the type + town."""
        if not address:
            return []
        candidates: dict[str, dict] = {}
        try:
            for item in self.upcoming()["items"]:
                candidates.setdefault(item["ref"], item)
        except (HttpError, OSError, ValueError):
            pass
        for probe in _queries(address):
            try:
                for item in self.iter_search(max_pages=max_pages, address=probe):
                    candidates.setdefault(item["ref"], item)
            except (NotFound, HttpError, OSError, ValueError):
                continue
            if len(candidates) >= max_candidates:
                break
        scored: list[dict] = []
        for entry in list(candidates.values())[:max_candidates]:
            try:
                detail = self.property(entry["ref"], entry.get("menu") or "property")
            except (NotFound, HttpError, OSError, ValueError):
                detail = {}
            value = score(address, detail.get("address")) or score(address, entry.get("match_text"))
            if value >= THRESHOLD:
                scored.append({**entry, "detail": detail, "score": value})
        scored.sort(
            key=lambda item: (
                -item["score"],
                0 if item["detail"].get("auction_date") else 1,
                item.get("reserve_price") or 0,
            )
        )
        return scored[:limit]


def _queries(address: str) -> list[str]:
    """Their `address` box looks at the whole address, but multi-word phrases with
    punctuation come back empty, so probe with single distinctive words plus the
    town name."""
    cleaned = _SPACE.sub(" ", re.sub(r"[,\s]+", " ", address or "")).strip()
    segments = [_SPACE.sub(" ", part).strip() for part in (address or "").split(",") if part.strip()]
    skip = {"JALAN", "LORONG", "TAMAN", "BANDAR", "PERSIARAN", "MALAYSIA", "TINGKAT", "FASA"}
    words = [
        word
        for word in re.sub(r"[^A-Za-z0-9 ]+", " ", cleaned).split()
        if len(word) >= 5 and not re.fullmatch(r"\d+", word) and word.upper() not in skip
    ]
    probes = [cleaned]
    probes.extend(sorted(words, key=len, reverse=True)[:2])
    if len(segments) >= 2:
        probes.append(segments[-2])
    unique: list[str] = []
    for probe in probes:
        if probe and probe not in unique:
            unique.append(probe)
    return unique
