"""AuctionNetwork.com.my scraping client: listings, details, fairs and flyers."""

from __future__ import annotations

import json
import os
import re
import time
import urllib.parse
from pathlib import Path
from typing import Any, Iterator

from .http import HttpClient, HttpError
from .parse import (
    as_int,
    clean_address,
    find,
    findall,
    money,
    pairs,
    parse_date,
    parse_time,
    slug_from_url,
    sizes,
    split_datetime,
    text,
)

BASE = "https://www.auctionnetwork.com.my"
SEARCH_PATH = "/explore"
SITEMAP_URL = "https://auctionnetwork.com.my/sitemap.xml"
FAIRS_PATH = "/auction-fairs"
SORT_KEYS = {
    "auction": "latest_auction",
    "listing": "latest_listing",
    "price-asc": "lowest_price",
    "price-desc": "highest_price",
}
LISTING_TYPES = ["Auction", "For Sale", "Private Treaty"]
STATES = [
    "Johor",
    "Kedah",
    "Kelantan",
    "Kuala Lumpur",
    "Labuan",
    "Melaka",
    "Negeri Sembilan",
    "Pahang",
    "Penang",
    "Perak",
    "Perlis",
    "Putrajaya",
    "Sabah",
    "Sarawak",
    "Selangor",
    "Terengganu",
]
CATEGORIES = [
    "Apartment/ Condo/ SOHO",
    "Factory/ Warehouse/ Workshop",
    "Flat",
    "Hotel/ Resort/ Clubhouse",
    "Land",
    "Semi Detached/ Bungalow/ Villa",
    "Shop/ Office/ Retail",
    "Terrace / Link / Townhouse",
]
LOOKUP_TTL = 7 * 24 * 3600
FAIR_INDEX_TTL = 24 * 3600

# `Full Auction Info` labels -> our field names. The block is members-only on
# the public pages, so anonymous visits yield the upgrade prompt instead of a
# value; both shapes are parsed.
AUCTION_INFO_FIELDS = {
    "plaintiff / assignee": "plaintiff_assignee",
    "auctioneer": "auctioneer",
    "auction venue": "auction_venue",
    "auction time": "auction_time",
    "borrower": "borrower",
    "solicitor": "solicitor",
    "description": "description",
}
GATED_MARKERS = ("upgrade membership", "members only", "upgrade to download")
DOCUMENT_SUFFIXES = (".pdf", ".doc", ".docx", ".xls", ".xlsx", ".jpg", ".jpeg", ".png", ".webp")


class NotFound(RuntimeError):
    pass


def absolute(path: str | None) -> str | None:
    if not path:
        return None
    if path.startswith("http://") or path.startswith("https://"):
        return path
    return f"{BASE}/{urllib.parse.quote(path.lstrip('/'), safe='/')}"


def _absolute_url(url: str | None) -> str | None:
    if not url:
        return None
    if url.startswith("http://") or url.startswith("https://"):
        return url
    return BASE + url


def slug_path(slug: str) -> str:
    return f"{BASE}/properties/{slug}"


def state_from_address(address: str | None) -> str | None:
    """Listings do not print the state, but the address always ends with it."""
    if not address:
        return None
    tail = address.rsplit(",", 1)[-1].strip().lower()
    for state in STATES:
        name = state.lower()
        if tail == name or tail.endswith(" " + name):
            return state
    return None


def photo_filename(url: str, slug: str, index: int) -> str:
    suffix = Path(urllib.parse.urlparse(url).path).suffix or ".jpg"
    return f"{slug}-{index}{suffix}"


def document_filename(document: dict, slug: str) -> str:
    safe_slug = re.sub(r"[^A-Za-z0-9._-]+", "_", slug.rstrip("/").rsplit("/", 1)[-1]).strip("_")
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", document.get("name") or "document").strip("_")
    if not Path(safe).suffix:
        suffix = Path(urllib.parse.urlparse(document.get("url") or "").path).suffix or ".pdf"
        safe += suffix
    return safe if not safe_slug or safe_slug in safe else f"{safe_slug}-{safe}"


def flyer_filename(entry: dict, slug: str) -> str:
    name = entry.get("name") or Path(urllib.parse.urlparse(entry["url"]).path).name
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_") or "flyer"
    if not Path(safe).suffix:
        safe += Path(urllib.parse.urlparse(entry["url"]).path).suffix or ".jpg"
    return f"{slug}-{safe}" if slug not in safe else safe


def parse_cards(page: str) -> list[dict]:
    """Parse the 12 `<article class="listing-row">` blocks of an explore page."""
    cards = []
    for article in findall(r'<article class="listing-row">(.*?)</article>', page):
        anchor = re.search(r'<a class="listing-photo[^"]*"(.*?)>', article, re.S)
        if not anchor:
            continue
        attrs = anchor.group(1)
        url = find(r'href="([^"]+)"', attrs)
        if not url:
            continue
        style = find(r"background-image:url\('([^']+)'\)", attrs)
        specs: dict[str, str] = {}
        for label, value in re.findall(
            r"<tr><th>(.*?)</th><td class=\"sep\">:</td><td>(.*?)</td></tr>", article, re.S
        ):
            specs[text(label)] = text(value)

        land, land_unit, built, built_unit = sizes(specs.get("Land Area / Built Up"))
        if "Land Area" in specs:
            land, land_unit = sizes(specs["Land Area"])[:2]
        if "Built Up" in specs:
            built, built_unit = sizes(specs["Built Up"])[:2]

        slug = slug_from_url(url, "properties")
        address = text(find(r"<h3><a[^>]*>(.*?)</a></h3>", article) or "")
        cards.append(
            {
                "slug": slug,
                "url": url,
                "address": address,
                "subtype": text(find(r'<p class="listing-subtype">(.*?)</p>', article) or ""),
                "reserved_price": money(find(r'<p class="listing-price">(.*?)</p>', article)),
                "auction_date": parse_date(specs.get("Auction Date")),
                "auction_date_label": specs.get("Auction Date"),
                "tenure": specs.get("Tenure") or None,
                "land_area": land,
                "land_area_unit": land_unit,
                "built_up": built,
                "built_up_unit": built_unit,
                "restriction": specs.get("Restriction") or None,
                "status": text(find(r'<span class="listing-ribbon[^"]*">(.*?)</span>', article) or "")
                or None,
                "state": state_from_address(address),
                "photo": absolute(style) if style else None,
                "listing": "active",
            }
        )
    return cards


def parse_search(page: str) -> dict:
    total = as_int(find(r">([\d,]+)</strong>\s*properties found", page))
    last_page = as_int(find(r'id="pagination-page"[^>]*max="(\d+)"', page)) or 1
    current = as_int(find(r'id="pagination-page"[^>]*value="(\d+)"', page)) or 1
    items = parse_cards(page)
    return {
        "current_page": current,
        "last_page": last_page,
        "per_page": len(items),
        "total": total if total is not None else len(items),
        "items": items,
    }


def _is_gated(fragment: str) -> bool:
    if "upgrade-inline" in fragment:
        return True
    lowered = text(fragment).lower()
    return any(marker in lowered for marker in GATED_MARKERS)


def parse_auction_info(page: str) -> tuple[dict, list[str]]:
    """Read the `Full Auction Info` block; returns (fields, gated labels)."""
    fragment = find(r"<h2>Full Auction Info</h2>(.*?)(?=</section>|$)", page) or ""
    block = find(r"<dl[^>]*>(.*?)</dl>", fragment) or ""
    info: dict[str, str | None] = {}
    gated: list[str] = []
    for label_html, value_html in re.findall(r"<dt>(.*?)</dt>\s*<dd[^>]*>(.*?)</dd>", block, re.S):
        key = AUCTION_INFO_FIELDS.get(text(label_html).lower())
        if not key:
            continue
        if _is_gated(value_html):
            info[key] = None
            gated.append(text(label_html))
            continue
        info[key] = text(value_html) or None
    return info, gated


def _is_document_href(href: str, attrs: str) -> bool:
    if "download=" in attrs:
        return True
    lowered = href.lower()
    if "premium-membership" in lowered or "upgrade-inline" in attrs:
        return False
    path = urllib.parse.urlparse(href).path.lower()
    return path.endswith(DOCUMENT_SUFFIXES) or "/storage/" in lowered


def parse_documents(page: str) -> tuple[list[dict], list[str]]:
    """Collect downloadable documents; gated entries only expose their labels."""
    documents: list[dict] = []
    gated: list[str] = []
    seen: set[str] = set()
    for block in findall(r'<div class="doc-actions">(.*?)(?=<section|<aside|</main>|$)', page):
        for attrs, inner in findall(r"<a\b([^>]*)>(.*?)</a>", block, re.S):
            href = find(r'href="([^"]+)"', attrs)
            if not href or not _is_document_href(href, attrs):
                continue
            url = absolute(href)
            label = text(inner)
            name = (find(r'download="([^"]*)"', attrs) or "").strip() or label
            suffix = Path(urllib.parse.urlparse(url).path).suffix
            if name and not Path(name).suffix:
                name += suffix or ".pdf"
            name = name or Path(urllib.parse.urlparse(url).path).name
            if url in seen:
                continue
            seen.add(url)
            documents.append({"url": url, "name": name, "label": label or None})
        for inner in findall(r"<button\b[^>]*data-gated-doc[^>]*>(.*?)</button>", block, re.S):
            label = text(inner)
            if label and label not in gated:
                gated.append(label)
    return documents, gated


def parse_detail(page: str, url: str) -> dict:
    basic_fragment = find(r"<h2>Property Basic Info</h2>\s*<dl[^>]*>(.*?)</dl>", page) or ""
    summary_fragment = find(r"<h2>Auction summary</h2>\s*<dl>(.*?)</dl>", page) or ""
    basic = pairs(basic_fragment)
    summary = pairs(summary_fragment)

    raw_datetime = basic.get("Auction Date & Time") or summary.get("Auction date") or ""
    auction_date, auction_time = split_datetime(raw_datetime)
    land, land_unit, built, built_unit = sizes(basic.get("Land Area / Built Up"))

    previous_fragment = find(
        r'<section class="property-facts-card previous-auctions-card">(.*?)</section>', page
    ) or ""
    previous = []
    if "No previous auctions found" not in previous_fragment:
        for row in findall(r"<tr>(.*?)</tr>", previous_fragment):
            cells = findall(r"<td[^>]*>(.*?)</td>", row)
            if len(cells) < 2:
                continue
            previous.append(
                {
                    "auction_date": parse_date(text(cells[0])),
                    "auction_date_label": text(cells[0]),
                    "reserved_price": money(text(cells[1]))
                    if "Premium" not in cells[1]
                    else None,
                }
            )
    previous.sort(key=lambda row: row.get("auction_date") or "", reverse=True)

    auction_info, auction_info_gated = parse_auction_info(page)
    documents, document_labels = parse_documents(page)
    if not auction_time and auction_info.get("auction_time"):
        auction_time = parse_time(auction_info["auction_time"])

    photos = [absolute(src) for src in findall(r'data-lightbox-src="([^"]+)"', page)]
    slug = slug_from_url(url, "properties")
    address = clean_address(find(r'<span class="property-address-text">(.*?)</span>', page))
    return {
        "slug": slug,
        "url": url,
        "title": text(find(r"<title>(.*?)</title>", page) or "").split(" | ")[0],
        "property_id": as_int(basic.get("Property ID")),
        "address": address,
        "subtype": text(find(r'<div class="property-address-type">(.*?)</div>', page) or ""),
        "property_type": summary.get("Category") or None,
        "state": summary.get("State") or state_from_address(address),
        "tenure": basic.get("Tenure") or None,
        "restriction": basic.get("Restriction") or None,
        "land_area": land,
        "land_area_unit": land_unit,
        "built_up": built,
        "built_up_unit": built_unit,
        "reserved_price": money(basic.get("Reserved Price") or summary.get("Reserve price")),
        "auction_date": auction_date,
        "auction_time": auction_time,
        "auction_date_label": raw_datetime,
        "listing_type": basic.get("Listing Type") or None,
        "status": summary.get("Status") or None,
        "photos": [src for src in photos if src],
        "previous_auctions": previous,
        "auction_info": auction_info,
        "auction_info_gated": auction_info_gated,
        "documents": documents,
        "document_labels": document_labels,
        "documents_gated": "data-gated-doc" in page,
        "premium_gated": "Premium members only" in page,
    }


def parse_fairs(page: str) -> dict:
    month_label = find(r"<h2>([A-Z][a-z]+ \d{4})</h2>", page)
    fragment = find(r'<table class="fairs-table">(.*?)</table>', page) or ""
    fairs = []
    for row in findall(r"<tr[^>]*>(.*?)</tr>", fragment):
        cells = findall(r"<td[^>]*>(.*?)</td>", row)
        if len(cells) < 5:
            continue
        date_cell = text(cells[0])
        url = find(r'href="([^"]+)"', cells[1])
        flyer_urls = findall(r'href="(/storage/auction-fairs/[^"]+)"', cells[5] if len(cells) > 5 else "")
        names = findall(r'download="([^"]+)"', cells[5] if len(cells) > 5 else "")
        date, when = split_datetime(date_cell)
        fairs.append(
            {
                "slug": slug_from_url(url, "auction-fairs") if url else None,
                "url": url,
                "date": date,
                "date_label": date_cell,
                "time": when,
                "venue": text(cells[1]),
                "auctioneer": text(cells[2]),
                "bank": text(cells[3]),
                "properties_url": _absolute_url(
                    find(r'href="([^"]*auction_fair=[^"]+)"', cells[4])
                ),
                "flyers": [
                    {"url": absolute(url), "name": names[i] if i < len(names) else None}
                    for i, url in enumerate(flyer_urls)
                ],
            }
        )
    return {"month": month_label, "fairs": fairs}


def parse_fair_detail(page: str, url: str) -> dict:
    meta_fragment = find(r'<dl class="fair-meta">(.*?)</dl>', page) or ""
    meta = pairs(meta_fragment)
    hero_date = text(find(r"<h1>.*?</h1>\s*<p>(.*?)</p>", page) or "")
    date, when = split_datetime(hero_date or meta.get("Auction date") or "")

    properties = []
    for card in findall(r'<article class="property-card">(.*?)</article>', page):
        prop_url = find(r'<h3><a href="([^"]+)"', card) or find(r'<a class="property-cover[^"]*"[^>]*href="([^"]+)"', card)
        properties.append(
            {
                "slug": slug_from_url(prop_url or "", "properties"),
                "url": prop_url,
                "address": text(find(r"<h3><a[^>]*>(.*?)</a></h3>", card) or ""),
                "property_type": text(find(r'<div class="property-type">(.*?)</div>', card) or ""),
                "area": text(find(r"<p>(.*?)</p>", card) or ""),
                "reserved_price": money(find(r"<strong>(.*?)</strong>", card)),
                "auction_date": parse_date(find(r'<span class="auction-date">.*?<span[^>]*>(.*?)</span>', card)),
            }
        )

    flyers = []
    for href, name in findall(r'<a class="flyer-link" href="([^"]+)" download="([^"]*)"', page):
        flyers.append({"url": absolute(href), "name": name or None})

    return {
        "slug": slug_from_url(url, "auction-fairs"),
        "url": url,
        "title": text(find(r"<h1>(.*?)</h1>", page) or ""),
        "date": date,
        "time": when,
        "date_label": hero_date or meta.get("Auction date"),
        "venue": meta.get("Venue") or None,
        "auctioneer": meta.get("Auctioneer") or None,
        "bank": meta.get("Bank") or None,
        "properties": properties,
        "flyers": flyers,
    }


def parse_calendar(page: str) -> list[dict]:
    days = []
    for href, day, count in findall(
        r'<a class="cal-cell cal-has-events" href="([^"]+)">\s*<span class="cal-day">(\d+)</span>'
        r'\s*<span class="cal-count">(\d+) events?</span>',
        page,
    ):
        days.append(
            {
                "date": find(r"day=([\d-]+)", href),
                "day": int(day),
                "count": int(count),
            }
        )
    return days


class AuctionNetworkClient:
    def __init__(self, http: HttpClient | None = None, cache_dir: str | os.PathLike | None = None):
        self.http = http or HttpClient()
        root = (
            cache_dir
            or os.environ.get("AUCTIONNETWORK_CACHE_DIR")
            or (Path.home() / ".cache" / "auctionnetwork-cli")
        )
        self._cache_dir = Path(root)
        self._cache_file = self._cache_dir / "lookups.json"
        self._fair_index_file = self._cache_dir / "fair-index.json"
        self._lookups: dict[str, Any] | None = None
        self.last_total: int | None = None

    # -- listings ---------------------------------------------------------
    def search(self, page: int = 1, **filters) -> dict:
        params = {key: value for key, value in filters.items() if value not in (None, "")}
        if params.get("sort"):
            params["sort"] = SORT_KEYS.get(params["sort"], params["sort"])
        if params.get("min_price"):
            params["min_price"] = _price(params.pop("min_price"))
        if params.get("max_price"):
            params["max_price"] = _price(params.pop("max_price"))
        params["page"] = page
        html = self.http.get(BASE + SEARCH_PATH, params)
        result = parse_search(html)
        self.last_total = result["total"]
        return result

    def iter_items(
        self,
        limit: int | None = None,
        pages: int | None = None,
        **filters,
    ) -> Iterator[dict]:
        page = 1
        fetched = 0
        while True:
            result = self.search(page=page, **filters)
            for item in result["items"]:
                yield item
                fetched += 1
                if limit and fetched >= limit:
                    return
            if page >= result["last_page"] or (pages and page >= pages):
                return
            page += 1

    # -- detail -----------------------------------------------------------
    def detail(self, target: str, html: str | None = None) -> dict:
        url = self.resolve_url(target)
        if html is None:
            try:
                html = self.http.get(url)
            except HttpError as exc:
                if "HTTP 404" in str(exc):
                    raise NotFound(f"no property page for {target}") from exc
                raise
        if "Property Basic Info" not in html:
            raise NotFound(f"no property detail found for {target}")
        detail = parse_detail(html, url)
        wanted = target.strip()
        if wanted.isdigit() and detail.get("property_id") and detail["property_id"] != int(wanted):
            raise NotFound(
                f"property id {wanted} not found (search matched #{detail['property_id']})"
            )
        return detail

    def sitemap(self) -> list[str]:
        """Every property URL the site advertises, newest first, past ones included."""
        xml = self.http.get(SITEMAP_URL)
        entries = []
        for block in xml.split("<url>"):
            loc = re.search(r"<loc>(.*?)</loc>", block, re.S)
            if not loc or "/properties/" not in loc.group(1):
                continue
            lastmod = re.search(r"<lastmod>(.*?)</lastmod>", block, re.S)
            entries.append((lastmod.group(1).strip() if lastmod else "", loc.group(1).strip()))
        entries.sort(reverse=True)
        return [url for _lastmod, url in entries]

    def resolve_url(self, target: str) -> str:
        target = target.strip()
        if target.startswith("http://") or target.startswith("https://"):
            return target
        if target.isdigit():
            result = self.search(q=target, page=1)
            if not result["items"]:
                raise NotFound(f"no property with id {target}")
            return result["items"][0]["url"]
        if target.startswith("/"):
            return BASE + target
        return slug_path(target)

    # -- fares ------------------------------------------------------------
    def fairs(self, month: str | None = None, day: str | None = None) -> dict:
        params = {key: value for key, value in (("month", month), ("day", day)) if value}
        html = self.http.get(BASE + FAIRS_PATH, params or None)
        return parse_fairs(html)

    def calendar(self, month: str | None = None) -> list[dict]:
        params = {"month": month} if month else None
        return parse_calendar(self.http.get(BASE + FAIRS_PATH, params))

    def fair_index(self, months: list[str] | None = None, refresh: bool = False) -> dict:
        """Map property slug -> the fair that lists it (auctioneer, bank, venue, date).

        The detail page does not link to its fair, so the only public route is
        walking the fair pages. Cached for a day because it costs one request
        per fair.
        """
        if not refresh and self._fair_index_file.exists():
            age = time.time() - self._fair_index_file.stat().st_mtime
            if age < FAIR_INDEX_TTL:
                try:
                    return json.loads(self._fair_index_file.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    pass
        index: dict[str, dict] = {}
        for month in months or [None]:
            for fair in self.fairs(month=month)["fairs"]:
                if not fair.get("slug"):
                    continue
                try:
                    detail = self.fair(fair["slug"])
                except (HttpError, NotFound):
                    continue
                entry = {
                    "fair": detail.get("slug"),
                    "title": detail.get("title"),
                    "date": detail.get("date"),
                    "time": detail.get("time"),
                    "auctioneer": detail.get("auctioneer"),
                    "bank": detail.get("bank"),
                    "venue": detail.get("venue"),
                }
                for prop in detail.get("properties") or []:
                    if prop.get("slug"):
                        index[prop["slug"]] = entry
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        try:
            self._fair_index_file.write_text(json.dumps(index, indent=1), encoding="utf-8")
        except OSError:
            pass
        return index

    def fair(self, target: str) -> dict:
        target = target.strip()
        if target.startswith("http://") or target.startswith("https://"):
            url = target
        elif target.startswith("/"):
            url = BASE + target
        else:
            url = f"{BASE}{FAIRS_PATH}/{target}"
        html = self.http.get(url)
        if "<h1>" not in html or "Auction fair" not in html:
            raise NotFound(f"no auction fair found for {target}")
        return parse_fair_detail(html, url)

    # -- files ------------------------------------------------------------
    def download(self, url: str, directory: str | os.PathLike, filename: str, force: bool = False) -> tuple[Path, bool]:
        target = Path(directory) / filename
        if target.exists() and target.stat().st_size > 0 and not force:
            return target, False
        data = self.http.get_bytes(url)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return target, True

    def download_photos(self, detail: dict, directory: str | os.PathLike, force: bool = False) -> list[dict]:
        saved = []
        for index, url in enumerate(detail.get("photos") or [], start=1):
            path, created = self.download(
                url, directory, photo_filename(url, detail.get("slug") or "property", index), force=force
            )
            saved.append({"url": url, "file": str(path), "downloaded": created})
        return saved

    def download_documents(self, detail: dict, directory: str | os.PathLike, force: bool = False) -> list[dict]:
        saved = []
        for document in detail.get("documents") or []:
            path, created = self.download(
                document["url"],
                directory,
                document_filename(document, detail.get("slug") or "property"),
                force=force,
            )
            saved.append({"url": document["url"], "file": str(path), "downloaded": created})
        return saved

    def download_flyers(self, fair: dict, directory: str | os.PathLike, force: bool = False) -> list[dict]:
        saved = []
        for entry in fair.get("flyers") or []:
            path, created = self.download(
                entry["url"], directory, flyer_filename(entry, fair.get("slug") or "fair"), force=force
            )
            saved.append({"url": entry["url"], "file": str(path), "downloaded": created})
        return saved

    # -- lookups ----------------------------------------------------------
    def states(self, refresh: bool = False) -> list[str]:
        return self._lookup("states", STATES, refresh)

    def categories(self, refresh: bool = False) -> list[str]:
        return self._lookup("categories", CATEGORIES, refresh)

    def _lookup(self, key: str, fallback: list[str], refresh: bool) -> list[str]:
        data = self._load_lookups(refresh)
        if key not in data:
            try:
                data[key] = _scrape_options(self.http.get(BASE + SEARCH_PATH), key)
            except HttpError:
                data[key] = []
            if not data[key]:
                data[key] = list(fallback)
            data["fetched_at"] = int(time.time())
            self._save_lookups(data)
        return list(data[key])

    def _load_lookups(self, refresh: bool) -> dict:
        if self._lookups is not None and not refresh:
            return self._lookups
        data: dict[str, Any] = {}
        if self._cache_file.exists() and not refresh:
            try:
                cached = json.loads(self._cache_file.read_text())
                if time.time() - cached.get("fetched_at", 0) < LOOKUP_TTL:
                    data = cached
            except (OSError, ValueError):
                data = {}
        self._lookups = data
        return data

    def _save_lookups(self, data: dict) -> None:
        try:
            self._cache_file.parent.mkdir(parents=True, exist_ok=True)
            self._cache_file.write_text(json.dumps(data))
        except OSError:
            pass


def _price(value: Any) -> str:
    if isinstance(value, (int, float)):
        return str(int(value))
    return str(value).replace(",", "").replace("RM", "").strip()


def _scrape_options(page: str, key: str) -> list[str]:
    name = "state" if key == "states" else "category"
    options = findall(
        r'<select name="' + name + r'">(.*?)</select>', page
    )
    if not options:
        return []
    values = []
    for value in findall(r'<option value="([^"]*)"', options[-1]):
        if value and value not in values:
            values.append(value)
    return values
