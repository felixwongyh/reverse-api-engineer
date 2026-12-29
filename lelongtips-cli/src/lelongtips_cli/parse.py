"""Turn lelongtips.com.my HTML into plain dicts.

The site is server-rendered Bootstrap markup, so everything here is a handful of
regexes over class names that have been stable across the captures we have.
"""

from __future__ import annotations

import html as htmllib
import re
from datetime import datetime

BASE = "https://www.lelongtips.com.my"
PER_PAGE = 12

_CARD_SPLIT = '<div class="col listing-col bg-white">'
_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")
_ORDINAL = re.compile(r"(\d+)(st|nd|rd|th)\b", re.I)


def clean(value: str | None) -> str:
    if not value:
        return ""
    return _WS.sub(" ", htmllib.unescape(_TAG.sub(" ", value))).strip()


def first(pattern: str, text: str, group: int = 1, flags: int = re.S) -> str | None:
    match = re.search(pattern, text, flags)
    if not match:
        return None
    return clean(match.group(group))


def money(value: str | None) -> float | None:
    """Parse 'RM230,900.00'. Returns None for masked prices such as RM1,42x,xxx."""
    if not value:
        return None
    digits = re.sub(r"[^\d.]", "", value)
    if not digits or "x" in value.lower():
        return None
    try:
        return float(digits)
    except ValueError:
        return None


def is_masked(value: str | None) -> bool:
    return bool(value) and "x" in value.lower()


def parse_datetime(value: str | None) -> tuple[str | None, str | None]:
    """'5th Jan 2027 (Tue), 10.30AM' -> ('2027-01-05', '10:30')."""
    if not value:
        return None, None
    text = _ORDINAL.sub(r"\1", value)
    text = re.sub(r"\([A-Za-z]{3}\)", "", text).strip()
    date_part, _, time_part = text.partition(",")
    day = None
    for fmt in ("%d %b %Y", "%d %B %Y", "%Y-%m-%d", "%d/%m/%Y", "%d %b %y"):
        try:
            day = datetime.strptime(date_part.strip(), fmt).date().isoformat()
            break
        except ValueError:
            continue
    clock = None
    time_part = time_part.strip().replace(".", ":")
    if time_part:
        try:
            clock = datetime.strptime(time_part.upper(), "%I:%M%p").strftime("%H:%M")
        except ValueError:
            clock = None
    return day, clock


def parse_search(page_html: str, page: int = 1) -> dict:
    blocks = page_html.split(_CARD_SPLIT)[1:]
    items = [parse_card(block) for block in blocks]
    items = [item for item in items if item["url"]]
    return {
        "items": items,
        "page": page,
        "per_page": PER_PAGE,
        "last_page": last_page(page_html),
        "total": total_from_pages(page_html, len(items)),
        "masked": any(item["price_masked"] for item in items),
    }


def parse_card(block: str) -> dict:
    url = first(r'href="(https://www\.lelongtips\.com\.my/property/[^"]+)"', block)
    raw_price = first(r"Auction Price</small></span>\s*([^<]+?)\s*</h4>", block)
    raw_date = first(r"Auction Date</small></span>\s*<div[^>]*>([^<]+)</div>", block)
    auction_date, auction_time = parse_datetime(raw_date)
    return {
        "id": first(r'data-listing-id="(\d+)"', block),
        "url": url,
        "token": url.split("/property/")[1].split("/")[0] if url and "/property/" in url else None,
        "title": first(r'<h5 class="fw-bold crop-text-3 mb-0">\s*(.*?)\s*</h5>', block),
        "subtitle": first(r'<p class="text-muted mb-0 text-truncate">(.*?)</p>', block),
        "property_type": first(r'<p class="text-[a-z]+ crop-text-2 list-none mb-2">\s*(.*?)\s*</p>', block),
        "price": money(raw_price),
        "price_text": clean(raw_price),
        "price_masked": is_masked(raw_price),
        "auction_date": auction_date,
        "auction_time": auction_time,
        "auction_date_text": clean(raw_date),
        "built_up": first(r'<small class="text-muted">Built-up</small>\s*<br\s*/?>\s*<strong[^>]*>(.*?)</strong>', block),
        "land_area": first(r'<small class="text-muted">Land Area</small>\s*<br\s*/?>\s*<strong[^>]*>(.*?)</strong>', block),
        "discount": first(r'bg-danger small shadow">(.*?)</span>', block),
        "image": first(r'(https://cdn\.lelongtips\.com\.my/images/listings/[^"]+)', block),
        "laca": ">LACA<" in block,
    }


def last_page(page_html: str) -> int:
    pages = [int(number) for number in re.findall(r"[?&](?:amp;)?page=(\d+)", page_html)]
    return max(pages) if pages else 1


def total_from_pages(page_html: str, items_on_page: int) -> int:
    """The site never prints a total, so estimate it from the last page number."""
    pages = last_page(page_html)
    if pages <= 1:
        return items_on_page
    return (pages - 1) * PER_PAGE + 1


def parse_detail(page_html: str) -> dict:
    url = first(r'<meta property="og:url" content="([^"]+)"', page_html) or ""
    token = url.split("/property/")[1].split("/")[0] if "/property/" in url else None
    raw_price = first(r"Auction Price</span>\s*<h4[^>]*>\s*(.*?)\s*</h4>", page_html)
    raw_when = first(r"Auction Date &amp; Time</span>\s*<h4[^>]*>\s*(.*?)\s*</h4>", page_html)
    auction_date, auction_time = parse_datetime(raw_when)
    past_price = first(r"Past Auction Price:</small>\s*<br\s*/?>\s*<strong>\s*([^<]+?)\s*<span", page_html)
    past_when = first(r"Past Auction Price:</small>\s*<br\s*/?>\s*<strong>.*?<span[^>]*>\((.*?)\)</span>", page_html)
    reduced_pct = first(r"Reduced By:</small>\s*<br\s*/?>\s*<strong class=\"text-danger\">\s*([^<]+?)\s*<span", page_html)
    reduced_rm = first(r"Reduced By:</small>\s*<br\s*/?>\s*<strong class=\"text-danger\">.*?<span[^>]*>\((.*?)\)</span>", page_html)

    return {
        "id": first(r'data-listing-id="(\d+)"', page_html),
        "url": url,
        "token": token,
        "property_type": first(r'<p class="h3 text-primary">\s*(.*?)\s*</p>', page_html),
        "address": first(r'<h3 class="fw-bold mb-1">\s*(.*?)\s*</h3>', page_html),
        "badges": [clean(b) for b in re.findall(r'bg-info-50">(.*?)</span>', page_html, re.S)][:6],
        "price": money(raw_price),
        "price_text": clean(raw_price),
        "price_masked": is_masked(raw_price),
        "auction_date": auction_date,
        "auction_time": auction_time,
        "auction_date_text": clean(raw_when),
        "past_price": money(past_price),
        "past_price_text": clean(past_price),
        "past_price_date": clean(past_when),
        "reduced_percent": clean(reduced_pct),
        "reduced_amount": money(reduced_rm),
        "built_up": first(r"Built Up</span>\s*<h5[^>]*>\s*(.*?)\s*</h5>", page_html),
        "land_area": first(r"Land Area</span>\s*<h5[^>]*>\s*(.*?)\s*</h5>", page_html),
        "tenure": first(r"Tenure</span>\s*<h5[^>]*>\s*(.*?)\s*<a", page_html)
        or first(r"Tenure</span>\s*<h5[^>]*>\s*(.*?)\s*</h5>", page_html),
        "tenure_expiry": first(r'Tenure</span>\s*<h5[^>]*>.*?title="([\d-]+)"', page_html),
        "deposit": first(r"Deposit</span>\s*<h5[^>]*>\s*(.*?)\s*</h5>", page_html),
        "views": first(r"fa-eye me-2\"></i>\s*(\d+)", page_html),
        "locked_fields": re.findall(
            r'<span class="text-secondary border-bottom d-block pb-1 mb-2">([^<]+)</span>\s*<h5[^>]*>\s*<span class="fas fa-lock',
            page_html,
        ),
        "pos_request_only": "req-pos" in page_html,
        "image": first(r'(https://cdn\.lelongtips\.com\.my/images/listings/[^"]+)', page_html),
    }
