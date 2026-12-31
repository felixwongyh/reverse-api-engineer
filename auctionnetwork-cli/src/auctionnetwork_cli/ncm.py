"""Ng Chan Mau & Co (ngchanmau.com) as a public cross-reference.

NCM is the auctioneer that turns up most often in AuctionNetwork's fair list, and
their own site publishes a wider listing than AN's: every card carries NCM's own
reserve price, the *previous* price when it has been reduced, whether an auction
document (POS) exists for the lot, the tenure, the built-up / land area and the
walking distances to landmarks.

Two obstacles shape this module:

1. ``/property`` is the only listing surface; every lot detail lives on
   ``/property/<id>/<slug>`` and its markup could not be captured (see below), so
   this client stops at card level - it reports what the card says and links to
   the detail page for the browser.
2. The whole domain sits behind a Cloudflare WAF that answers **403 "Sorry, you
   have been blocked"** to requests from this project's networks, including the
   ``cdn.ngchanmau.com`` image host. robots.txt itself is permissive for ``*``
   (``Allow: /``), so nothing here is disallowed - we are simply refused at the
   edge. The client surfaces that as ``SiteBlocked`` with instructions instead of
   a bare HTTP error, and never tries to get around the block (no challenge
   solving, no fingerprint spoofing). ``listing(html=...)`` / ``auction ncm ...
   --html FILE`` let a user parse a page they saved from their own browser.

Card markup (``<article data-card-url=".../property/<id>/<slug>">``):

    <p>1 Storey Terrace House, Corner Lot, Renovated</p>   ← type
    <p>Taman Ibu Kota (Taman Ibukota), Setapak, Kuala Lumpur</p>  ← area
    <button>Auc Doc</button>                                ← POS exists
    <p>Lorong Ibu Kota Kanan 2, Taman Ibu Kota, Gombak 53100, Kuala Lumpur</p>
    <span class="property-badge-text">Freehold</span> / RM322 psf / 3 / 1
    <p>Land Area: <span class="font-bold">3,097 sq.ft</span></p>
    <p class="text-red-600">To be auctioned <span>today at 9:00 AM</span></p>
    <span class="text-2xl ...">RM 1,000,000</span>            ← reserve
    <span class="text-[20px] ...">RM 1,200,000</span>        ← previous price (optional)
"""

from __future__ import annotations

import datetime as dt
import html as html_lib
import json
import re
import urllib.parse
from typing import Iterator

from .http import HttpClient, HttpError
from .match import rank
from .parse import money

BASE = "https://www.ngchanmau.com"
LIST_PATH = "/property"
SEARCH_PATH = "/property/search"
PAGE_SIZE = 12
MYT = dt.timezone(dt.timedelta(hours=8))

BLOCK_MARKERS = (
    "Attention Required! | Cloudflare",
    "you have been blocked",
    "cf-error-details",
    "Just a moment...",
)

_CARD = re.compile(r"<article\b([^>]*)>(.*?)</article>", re.S | re.I)
_CARD_URL = re.compile(r'data-card-url="([^"]+)"')
_HREF_PROPERTY = re.compile(r'href="(https?://[^"]*?/property/\d+/[^"]+)"')
_PROPERTY_ID = re.compile(r"/property/(\d+)(?:/([^/?#]+))?")
_TITLE = re.compile(r'<p class="text-lg[^"]*font-semibold[^"]*">(.*?)</p>', re.S)
_ADDRESS = re.compile(r'<p class="mt-1 mb-3[^"]*">(.*?)</p>', re.S)
_BADGE = re.compile(r'<span class="property-badge-text">(.*?)</span>', re.S)
_AREA = re.compile(r'<p class="text-\[15px\] italic text-\[#262626\][^"]*">\s*(.*?)</p>', re.S)
_WHEN = re.compile(r'<p class="text-\[15px\] italic text-red-600[^"]*">\s*(.*?)</p>', re.S)
_RESERVE = re.compile(r'<span class="text-2xl[^"]*">\s*([^<]+?)\s*</span>', re.S)
_PREVIOUS = re.compile(r'<span class="relative text-\[20px\][^"]*">\s*([^<]*?)\s*<', re.S)
_LANDMARK = re.compile(r'<i class="fa-solid fa-check[^"]*"></i>\s*<span>(.*?)</span>', re.S)
_PHOTO = re.compile(r'<img src="(https://cdn\.ngchanmau\.com/[^"]+?thumb-[^"]+)"', re.S)
_PAGE_LINK = re.compile(r"property/\?page=(\d+)")
_TIME = re.compile(r"(\d{1,2})[:.](\d{2})\s*([AaPp]\.?[Mm]\.?)?")
_RELATIVE = re.compile(r"\b(today|tomorrow)\b", re.I)
_DAY_MONTH_YEAR = re.compile(r"\b(\d{1,2})\s*(?:st|nd|rd|th)?[\s-]*([A-Za-z]{3,9})\.?[,\s-]+(\d{4})\b")
_DMY = re.compile(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b")
_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}
_SPACE = re.compile(r"[\s\xa0]+")


class SiteBlocked(RuntimeError):
    """Cloudflare refuses this client (403); we do not try to defeat it."""


def _text(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = _SPACE.sub(" ", html_lib.unescape(re.sub(r"<[^>]+>", " ", value))).strip()
    return cleaned or None


def parse_time(value: str | None) -> str | None:
    match = _TIME.search(value or "")
    if not match:
        return None
    hour, minute, meridiem = match.groups()
    hour = int(hour) % 12
    if meridiem and meridiem.lower().startswith("p"):
        hour += 12
    return f"{hour:02d}:{int(minute):02d}"


def parse_date(value: str | None, now: dt.datetime | None = None) -> str | None:
    """Resolve their relative wording (`today at 9:00 AM`) against MYT."""
    if not value:
        return None
    moment = now or dt.datetime.now(MYT)
    relative = _RELATIVE.search(value)
    if relative:
        offset = 1 if relative.group(1).lower() == "tomorrow" else 0
        return (moment + dt.timedelta(days=offset)).date().isoformat()
    day_month_year = _DAY_MONTH_YEAR.search(value)
    if day_month_year:
        day, month_name, year = day_month_year.groups()
        month = _MONTHS.get(month_name.lower()[:3])
        if month:
            try:
                return dt.date(int(year), month, int(day)).isoformat()
            except ValueError:
                return None
    dmy = _DMY.search(value)
    if dmy:
        day, month, year = dmy.groups()
        try:
            return dt.date(int(year), int(month), int(day)).isoformat()
        except ValueError:
            return None
    return None


def parse_card(chunk: str, now: dt.datetime | None = None) -> dict | None:
    url_match = _CARD_URL.search(chunk) or _HREF_PROPERTY.search(chunk)
    if not url_match:
        return None
    url = url_match.group(1)
    property_id = _PROPERTY_ID.search(url)
    if not property_id:
        return None

    titles = [_text(title) for title in _TITLE.findall(chunk)]
    badges = [_text(badge) or "" for badge in _BADGE.findall(chunk)]
    area_label = _text(_AREA.search(chunk).group(1)) if _AREA.search(chunk) else None
    when_label = _text(_WHEN.search(chunk).group(1)) if _WHEN.search(chunk) else None
    area_kind = area_value = area_unit = None
    if area_label and ":" in area_label:
        area_kind, area_value = (part.strip() for part in area_label.split(":", 1))
        size = re.match(r"([\d,\.]+)\s*(\S+)", area_value or "")
        if size:
            area_value, area_unit = size.group(1), size.group(2)
            try:
                area_value = float(area_value.replace(",", ""))
            except ValueError:
                area_value = None
    reserve = money(_RESERVE.search(chunk).group(1)) if _RESERVE.search(chunk) else None
    previous = money(_PREVIOUS.search(chunk).group(1)) if _PREVIOUS.search(chunk) else None
    photo = _PHOTO.search(chunk)

    return {
        "id": property_id.group(1),
        "slug": property_id.group(2),
        "url": url,
        "title": titles[0] if titles else None,
        "area_name": titles[1] if len(titles) > 1 else None,
        "address": _text(_ADDRESS.search(chunk).group(1)) if _ADDRESS.search(chunk) else None,
        "landmarks": [_text(item) for item in _LANDMARK.findall(chunk) if _text(item)],
        "tenure": next((badge for badge in badges if badge.lower() in ("freehold", "leasehold")), None),
        "psf_price": next((badge for badge in badges if re.match(r"RM\s?[\d,.]+\s*psf", badge, re.I)), None),
        "rooms": [badge for badge in badges if badge.isdigit()],
        "area_kind": area_kind,
        "area": area_value,
        "area_unit": area_unit,
        "auction_label": when_label,
        "auction_date": parse_date(when_label, now),
        "auction_time": parse_time(when_label),
        "reserve_price": reserve,
        "previous_price": previous,
        "has_document": "Auc Doc" in chunk,
        "photo": photo.group(1) if photo else None,
    }


def parse_listing(page: str, now: dt.datetime | None = None) -> dict:
    items = [card for card in (parse_card(attrs + chunk, now) for attrs, chunk in _CARD.findall(page)) if card]
    pages = [int(number) for number in _PAGE_LINK.findall(page)]
    return {"items": items, "total_pages": max(pages) if pages else None}


class NcmClient:
    def __init__(self, http: HttpClient | None = None) -> None:
        self.http = http or HttpClient(delay=1.0)

    def listing(
        self,
        page: int = 1,
        keyword: str | None = None,
        state: str | None = None,
        prop_type: int | None = None,
        html: str | None = None,
    ) -> dict:
        if html is None:
            html = self._fetch(keyword=keyword, state=state, prop_type=prop_type, page=page)
        data = parse_listing(html)
        data["page"] = page
        data["keyword"] = keyword
        return data

    def iter_search(
        self,
        keyword: str | None = None,
        pages: int = 2,
        state: str | None = None,
        prop_type: int | None = None,
    ) -> Iterator[dict]:
        seen: set[str] = set()
        for page in range(1, max(1, pages) + 1):
            data = self.listing(page=page, keyword=keyword, state=state, prop_type=prop_type)
            fresh = [item for item in data["items"] if item["id"] not in seen]
            if not fresh:
                return
            for item in fresh:
                seen.add(item["id"])
                yield item

    def find(
        self,
        address: str | None,
        limit: int = 3,
        pages: int = 2,
        state: str | None = None,
        html: str | None = None,
        with_detail: bool = False,
    ) -> list[dict]:
        """Their keyword filter is server-side, so probe it with address fragments."""
        if not address:
            return []
        if html is not None:
            matches = [_crossref(item) for item in rank(parse_listing(html)["items"], address, limit)]
            return self._with_details(matches) if with_detail else matches
        candidates: dict[str, dict] = {}
        for query in _queries(address):
            try:
                for item in self.iter_search(keyword=query, pages=pages, state=state):
                    candidates.setdefault(item["id"], item)
            except (HttpError, SiteBlocked):
                if not candidates:
                    raise
            if len(candidates) >= PAGE_SIZE * pages:
                break
        matches = [_crossref(item) for item in rank(candidates.values(), address, limit)]
        return self._with_details(matches) if with_detail else matches

    def _with_details(self, matches: list[dict]) -> list[dict]:
        for entry in matches:
            try:
                detail = self.detail(entry["url"])
            except (HttpError, SiteBlocked):
                continue
            entry["detail"].update(
                {
                    key: detail.get(key)
                    for key in (
                        "deposit",
                        "venue",
                        "venue_address",
                        "bedrooms",
                        "bathrooms",
                        "auction_date_label",
                        "register_url",
                        "posted",
                        "gated",
                        "member_view",
                    )
                    if detail.get(key)
                }
            )
        return matches

    def detail(self, target: str, html: str | None = None, include_member: bool = True) -> dict:
        """One lot from `/property/<id>/<slug>`; card fields plus deposit, venue, parties.

        Fetches are anonymous, so the member fields only ever appear for a page you
        saved yourself while signed in and passed through `html=`.
        """
        if html is None:
            html = self._fetch_page(detail_url(target))
        data = parse_detail(html, include_member=include_member)
        data["url"] = data.get("url") or detail_url(target)
        return data

    def _fetch_page(self, url: str) -> str:
        try:
            page_html = self.http.get(url)
        except HttpError as exc:
            if "403" in str(exc):
                raise SiteBlocked(_blocked_message()) from exc
            raise
        if any(marker in page_html for marker in BLOCK_MARKERS[:2]):
            raise SiteBlocked(_blocked_message())
        return page_html

    def _fetch(self, keyword: str | None, state: str | None, prop_type: int | None, page: int) -> str:
        if keyword:
            params = {"keyword": keyword, "state": state, "prop_type": prop_type, "page": page if page > 1 else None}
            url = f"{BASE}{SEARCH_PATH}"
        else:
            params = {"page": page if page > 1 else None, "state": state, "prop_type": prop_type}
            url = f"{BASE}{LIST_PATH}/"
        try:
            page_html = self.http.get(url, {key: value for key, value in params.items() if value is not None})
        except HttpError as exc:
            if "403" in str(exc):
                raise SiteBlocked(_blocked_message()) from exc
            raise
        if any(marker in page_html for marker in BLOCK_MARKERS[:2]):
            raise SiteBlocked(_blocked_message())
        return page_html


_LD_JSON = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.S)
_LABEL_SPLIT = re.compile(r'<p class="text-\[#535353\]">\s*(.*?)\s*</p>', re.S)
_LABEL_VALUE = re.compile(r'<p class="[^"]*font-semibold[^"]*text-\[#414141\][^"]*">\s*(.*?)\s*</p>', re.S)
_LABEL_SUB = re.compile(r'<p class="text-sm text-\[#8a8a8a\]">\s*(.*?)\s*</p>', re.S)
_RESERVE_HTML = re.compile(r'<span class="text-3xl[^"]*">\s*([^<]+?)\s*</span>', re.S)
_SCHEDULE = re.compile(r'<p class="text-3xl font-bold leading-snug text-red-700">\s*(.*?)\s*</p>', re.S)
_SCHEDULE_LINE = re.compile(r'<span class="font-semibold">(Date|Time|Venue):</span>\s*([^<]+)', re.S)
_BADGE_TEXT = re.compile(r'<span class="property-badge">(.*?)</span>', re.S)
_QUICK_FACTS = re.compile(r"<b>Quick Facts</b>(.*?)</div>", re.S)
_REGTB = re.compile(r'href="(https?://[^"]*/reg-to-bid/\d+)"')
_UNIT_PREFIX = re.compile(r"^\s*Unit\s+No\.?\s*[^,]+,\s*", re.I)


def _ld(html: str, kind: str) -> dict:
    for block in _LD_JSON.findall(html):
        try:
            data = json.loads(block)
        except ValueError:
            continue
        if data.get("@type") == kind:
            return data
    return {}


def _labels(html: str) -> dict[str, dict]:
    """Every `label / value` pair on the detail page, keyed by label.

    Splitting on the label marker (instead of scanning with a window) keeps a label
    whose value is far away - `Reserve Price` sits a whole instalment widget above
    the next label - from being swallowed by its neighbour.
    """
    parts = _LABEL_SPLIT.split(html)
    pairs: dict[str, dict] = {}
    for label, chunk in zip(parts[1::2], parts[2::2]):
        name = _text(label) or ""
        entry: dict = {}
        if "Login to view" in chunk:
            entry["gated"] = True
        else:
            value = _LABEL_VALUE.search(chunk) or _RESERVE_HTML.search(chunk)
            if value:
                entry["value"] = _text(value.group(1))
            sub = _LABEL_SUB.search(chunk)
            if sub:
                entry["sub"] = _text(sub.group(1))
        if entry:
            pairs.setdefault(name, entry)
    return pairs


def parse_detail(html: str, now: dt.datetime | None = None, include_member: bool = True) -> dict:
    """`/property/<id>/<slug>`: reserve, deposit, auction date, venue, parties.

    The card fields are repeated here, so this returns the same key names where they
    overlap. The bank / borrower / reference no. / unit no. only exist in a page saved
    from a signed-in session: `member_view` reports which kind of page this is, and
    `include_member=False` drops those four for callers that want the public view only.
    """
    listing = _ld(html, "RealEstateListing")
    entity = listing.get("mainEntity") or {}
    event = listing.get("event") or {}
    offer = listing.get("offers") or {}
    labels = _labels(html)

    url = listing.get("url") or ""
    property_id = _PROPERTY_ID.search(url)
    badges = [_text(_BADGE_TEXT.sub(lambda m: re.sub(r"<[^>]+>", " ", m.group(1)), m.group(0))) for m in _BADGE_TEXT.finditer(html)]
    badges = [badge for badge in badges if badge]
    schedule = dict(_SCHEDULE_LINE.findall(html))
    quick_facts = {}
    facts = _QUICK_FACTS.search(html)
    if facts:
        for line in re.split(r"<br\s*/?>", facts.group(1)):
            part = _text(line)
            if part and ":" in part:
                key, value = part.split(":", 1)
                quick_facts[key.strip()] = value.strip()

    start = event.get("startDate") or ""
    date_part, time_part = (start.split("T") + ["", ""])[:2] if start else ("", "")
    venue = event.get("location") or {}
    area = entity.get("floorSize") or {}
    rooms = [badge for badge in badges if re.fullmatch(r"\d+\+?\d*", badge)]
    bedrooms = rooms[0] if rooms else None
    bathrooms = rooms[1] if len(rooms) > 1 else None

    gated = sorted(name for name, entry in labels.items() if entry.get("gated"))
    # A signed-in save shows `Reference No.`, the bank and the borrower; the public page
    # says "Login to view". Those stay unread no matter which save we are handed.
    member_view = bool(labels.get("Reference No.", {}).get("value")) or "Plaintiff / Assignee" not in gated
    member = member_view and include_member
    grid_address = labels.get("Address", {}).get("value")
    address = (entity.get("address") or {}).get("streetAddress") or grid_address
    if address:
        address = _UNIT_PREFIX.sub("", address)
    psf = None
    reserve_chunk = labels.get("Reserve Price", {}).get("value")
    psf_match = re.search(r"RM\s?([\d,.]+)\s*psf", html)
    if psf_match:
        psf = psf_match.group(1)

    return {
        "id": property_id.group(1) if property_id else None,
        "slug": property_id.group(2) if property_id else None,
        "url": url or None,
        "name": listing.get("name"),
        "title": _text(entity.get("description")) or listing.get("description"),
        "address": address,
        "reserve_price": offer.get("price") or money(reserve_chunk) or _reserve_fallback(html),
        "psf_price": f"RM{psf} psf" if psf else None,
        "deposit": labels.get("Deposit", {}).get("value"),
        "tenure": next((badge for badge in badges if badge.lower() in ("freehold", "leasehold")), None),
        "bedrooms": bedrooms,
        "bathrooms": bathrooms,
        "area": area.get("value"),
        "area_unit": "sq.ft" if area.get("unitCode") == "FTK" else None,
        "area_kind": "Built Up" if labels.get("Built Up") else None,
        "auction_date": date_part or None,
        "auction_time": time_part[:5] or parse_time(schedule.get("Time")),
        "auction_date_label": _text(schedule.get("Date")) or labels.get("Auction Date & Time", {}).get("value"),
        "auction_label": _text(_SCHEDULE.search(html).group(1)) if _SCHEDULE.search(html) else None,
        "venue": _text(venue.get("name")) or labels.get("Auction Venue", {}).get("value"),
        "venue_address": _text(venue.get("address")) or labels.get("Auction Venue", {}).get("sub"),
        "plaintiff": labels.get("Plaintiff / Assignee", {}).get("value") if member else None,
        "defendant": labels.get("Defendant / Assignor", {}).get("value") if member else None,
        "reference": labels.get("Reference No.", {}).get("value") if member else None,
        "unit_address": grid_address if member else None,
        "member_view": member_view,
        "member_fields": member,
        "gated": gated,
        "pos_request": "pos-request" in html,
        "register_url": (_REGTB.search(html).group(1) if _REGTB.search(html) else None),
        "posted": listing.get("datePosted"),
        "quick_facts": quick_facts,
        "has_document": "pos-request" in html,
    }


def _reserve_fallback(html: str) -> float | None:
    match = _RESERVE_HTML.search(html)
    return money(match.group(1)) if match else None


def detail_url(target: str) -> str:
    """Accept a full URL, `<id>/<slug>` or a bare id."""
    target = (target or "").strip()
    if target.startswith("http"):
        return target
    return f"{BASE}{LIST_PATH}/{target.lstrip('/')}"


def _blocked_message() -> str:
    return (
        "ngchanmau.com 的 Cloudflare WAF 拒绝了这个网络的请求（HTTP 403, 'Sorry, you have been blocked'）。"
        "这不是 robots.txt 的限制（它对 * 是 Allow: /），而是站点防火墙按来源网络拦人，本工具不会去绕过它。"
        "请换一个没被拦的网络运行，或用 --html 指定你在浏览器里存下来的 /property 页面。"
    )


def _queries(address: str) -> list[str]:
    """Progressively looser keyword probes: the street number, then the project name."""
    cleaned = _SPACE.sub(" ", address).strip()
    words = [
        word
        for word in re.sub(r"[^A-Za-z0-9 ]+", " ", cleaned).split()
        if len(word) >= 4 and word.upper() not in {"UNIT", "TINGKAT", "BLOK", "FLOOR", "LEVEL"}
    ]
    queries: list[str] = []
    street = re.search(r"\b(?:JALAN|JLN|LORONG|PERSIARAN|LEBUH|LENGKOK)\s+([A-Za-z0-9/ ]{3,20})", cleaned, re.I)
    if street:
        queries.append(street.group(1).strip())
    queries.append(cleaned)
    queries.extend(word for word in words[:2])
    seen: set[str] = set()
    unique = []
    for query in queries:
        key = query.lower()
        if key not in seen and len(query) >= 4:
            seen.add(key)
            unique.append(query)
    return unique


def _crossref(item: dict) -> dict:
    """Shape a card like the other sources' match entries for the shared views."""
    kind = item.get("title") or ""
    if item.get("has_document"):
        kind = f"{kind} · 有 POS" if kind else "有 POS"
    return {
        "ref": f"NCM-{item['id']}",
        "url": item["url"],
        "title": kind,
        "address": item.get("address"),
        "reserve_price": item.get("reserve_price"),
        "auction_date": item.get("auction_date"),
        "auction_time": item.get("auction_time"),
        "auction_label": item.get("auction_label"),
        "score": item.get("score", 0.0),
        "detail": {
            "property_type": item.get("title"),
            "area_name": item.get("area_name"),
            "tenure": item.get("tenure"),
            "psf_price": item.get("psf_price"),
            "area": f"{item['area']:,.0f} {item['area_unit']}" if item.get("area") else None,
            "area_kind": item.get("area_kind"),
            "previous_price": item.get("previous_price"),
            "has_document": item.get("has_document"),
        },
        "card": item,
    }


def search_url(keyword: str, state: str | None = None, prop_type: int | None = None) -> str:
    params = {"keyword": keyword, "state": state, "prop_type": prop_type}
    query = urllib.parse.urlencode({key: value for key, value in params.items() if value is not None})
    return f"{BASE}{SEARCH_PATH}?{query}" if query else f"{BASE}{LIST_PATH}"
