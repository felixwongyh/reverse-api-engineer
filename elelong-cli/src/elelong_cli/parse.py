"""Value helpers shared by the parsers.

Page-specific selectors are added once the real BidderWeb markup is captured;
these helpers only deal with the shapes every auction site uses (RM amounts,
Malay dates, whitespace).
"""

from __future__ import annotations

import html as htmllib
import re
from html.parser import HTMLParser
from datetime import datetime, timedelta, timezone

MONTHS_MS = {
    "jan": 1,
    "feb": 2,
    "mac": 3,
    "mar": 3,
    "apr": 4,
    "mei": 5,
    "may": 5,
    "jun": 6,
    "jul": 7,
    "ogo": 8,
    "aug": 8,
    "sep": 9,
    "okt": 10,
    "oct": 10,
    "nov": 11,
    "dis": 12,
    "dec": 12,
}


def clean(value: str | None) -> str:
    if not value:
        return ""
    text = re.sub(r"<[^>]+>", " ", value)
    return re.sub(r"\s+", " ", htmllib.unescape(text)).strip()


def money(value: str | None) -> float | None:
    """'RM 1,234,567.00' -> 1234567.0"""
    if not value:
        return None
    digits = re.sub(r"[^\d.]", "", value)
    if not digits:
        return None
    try:
        return float(digits)
    except ValueError:
        return None


def malay_date(value: str | None) -> str | None:
    """Parse the date shapes e-Lelong uses: 12/03/2027, 12-03-2027, 12 Mac 2027."""
    if not value:
        return None
    text = clean(value)
    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d/%m/%y"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    match = re.match(r"(\d{1,2})\s+([A-Za-z]{3,})\s+(\d{4})", text)
    if match:
        day, month_name, year = match.groups()
        month = MONTHS_MS.get(month_name[:3].lower())
        if month:
            return f"{int(year):04d}-{month:02d}-{int(day):02d}"
    return None


def title(page: str) -> str:
    match = re.search(r"<title[^>]*>(.*?)</title>", page, re.I | re.S)
    return clean(match.group(1)) if match else ""


DOTNET_EPOCH = "/Date("


def ms_date(value) -> str | None:
    """`/Date(1799110800000)/` -> '2027-01-05T09:00:00' (Malaysia time)."""
    if not value:
        return None
    if isinstance(value, (int, float)):
        millis = float(value)
    else:
        text = str(value)
        start = text.find(DOTNET_EPOCH)
        if start < 0:
            return None
        end = text.find(")", start)
        millis = float(text[start + len(DOTNET_EPOCH) : end])
    if millis <= 0:
        return None
    stamp = datetime.fromtimestamp(millis / 1000.0, tz=timezone.utc).replace(tzinfo=None) + timedelta(hours=8)
    return stamp.isoformat(timespec="minutes")


def english_date(value: str | None) -> str | None:
    """'Thu, 7 Jan 2027 09:00:00' -> '2027-01-07T09:00:00'."""
    if not value:
        return None
    text = clean(value)
    for fmt in ("%a, %d %b %Y %H:%M:%S", "%d %b %Y %H:%M:%S", "%a, %d %b %Y"):
        try:
            return datetime.strptime(text, fmt).isoformat(timespec="minutes")
        except ValueError:
            continue
    return None


def label_value(page: str, label: str, limit: int | None = None) -> str | None:
    """Read the value cell that follows a `<label>` with this text."""
    pattern = re.compile(
        r"<label[^>]*>\s*" + re.escape(label) + r"\s*</label>\s*<label[^>]*>(.*?)</label>",
        re.I | re.S,
    )
    match = pattern.search(page, 0, limit) if limit else pattern.search(page)
    if not match:
        return None
    value = clean(match.group(1))
    return value or None


def by_id(page: str, element_id: str) -> str | None:
    pattern = re.compile(
        rf'<[a-zA-Z]+[^>]*id="{re.escape(element_id)}"[^>]*>(.*?)</', re.S
    )
    match = pattern.search(page)
    if not match:
        return None
    value = clean(match.group(1))
    return value or None


POS_PATTERN = re.compile(r"DocDownloader\.aspx\?DocumentID=([0-9a-fA-F-]{36})([^\"'\s)]*)")


IMG_PATTERN = re.compile(r'<img[^>]+src="([^"]*DocDownloader\.aspx\?DocumentID=[0-9a-fA-F-]{36}[^"]*)"', re.I)
GUID_PATTERN = re.compile(r"DocumentID=([0-9a-fA-F-]{36})")
DETAIL_LINK = re.compile(r"/Detail/(\d+)")


class _PhotoCollector(HTMLParser):
    """Images that belong to the listing on this page, not to the Other Auctions column.

    The detail page ends with a sidebar of five other listings, each with its own
    thumbnail on the same DocDownloader endpoint. Taking every <img> on the page
    therefore returns mostly other people's properties.
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.sidebar_depth: int | None = None
        self.links: list[str | None] = []
        self.images: list[tuple[str, str | None]] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        attributes = {name.lower(): value or "" for name, value in attrs}
        if tag == "div":
            self.depth += 1
            classes = attributes.get("class", "").split()
            if self.sidebar_depth is None and any("other-auction" in name for name in classes):
                self.sidebar_depth = self.depth
        elif tag == "a":
            match = DETAIL_LINK.search(attributes.get("href", ""))
            self.links.append(match.group(1) if match else None)
        elif tag == "img" and self.sidebar_depth is None:
            match = GUID_PATTERN.search(attributes.get("src", ""))
            if match:
                self.images.append((match.group(1), self.links[-1] if self.links else None))

    def handle_endtag(self, tag: str) -> None:
        if tag == "div":
            if self.sidebar_depth is not None and self.depth == self.sidebar_depth:
                self.sidebar_depth = None
            self.depth = max(0, self.depth - 1)
        elif tag == "a" and self.links:
            self.links.pop()


def photo_document_ids(page: str, row_id: str | None = None) -> list[str]:
    """Photos of this listing only: skip the Other Auctions sidebar and their cards."""
    collector = _PhotoCollector()
    collector.feed(page)
    collector.close()
    ids: list[str] = []
    for document_id, link_id in collector.images:
        if link_id and row_id and link_id != str(row_id):
            continue
        if link_id and not row_id:
            continue
        if document_id not in ids:
            ids.append(document_id)
    return ids


def pos_document_id(page: str) -> str | None:
    """The POS document, not one of the property photos that share the endpoint.

    Photos are plain `<img src="…DocDownloader.aspx?DocumentID=…">`; the POS is the
    one the viewer iframe loads, i.e. the only one carrying `&Inline=true`.
    """
    matches = POS_PATTERN.findall(page)
    for document_id, query in matches:
        if "Inline=true" in query:
            return document_id
    return matches[0][0] if matches else None


def parse_detail(page: str, row_id: str | None = None) -> dict:
    auction_at = None
    match = re.search(r'Date\.parse\("([^"]+)"\)', page)
    if match:
        auction_at = english_date(match.group(1))

    pos_id = pos_document_id(page)

    property_fields = {
        "address": by_id(page, "prop-field-addr") or label_value(page, "Address:"),
        "property_id": by_id(page, "prop-field-id"),
        "annual_rent": money(by_id(page, "prop-annual-rent")),
        "title_number": by_id(page, "prop-field-title-no"),
        "lot_number": by_id(page, "prop-field-lot-no"),
        "parcel_number": by_id(page, "prop-field-parcel-no"),
        "storey_number": by_id(page, "prop-field-storey-no"),
        "building_number": by_id(page, "prop-field-building-no"),
        "coordinate": by_id(page, "prop-field-coordinate"),
        "state": by_id(page, "prop-field-state"),
        "mukim": by_id(page, "prop-field-mukim"),
        "district": by_id(page, "prop-field-district"),
        "property_type": by_id(page, "prop-field-type"),
        "land_title": by_id(page, "prop-field-land-title") or label_value(page, "Land Title:"),
        "tenure": by_id(page, "prop-field-tenure"),
        "built_up": by_id(page, "prop-field-built-up"),
        "land_area": by_id(page, "prop-field-land-area"),
        "land_area_m2": by_id(page, "prop-field-land-areaM2"),
        "reserved_area": by_id(page, "prop-field-reserved-area"),
        "caveat": by_id(page, "prop-field-caveat"),
        "facilities": by_id(page, "prop-field-facilities"),
        "encumbrances": by_id(page, "prop-field-remarks"),
        "restriction": by_id(page, "prop-rii"),
    }

    return {
        "case_number": label_value(page, "Case Number:"),
        "proceeding_id": label_value(page, "Proceeding ID:"),
        "reserved_price": money(label_value(page, "Reserved Price (RM):")),
        "deposit": money(label_value(page, "Deposit (Refundable):")),
        "number_of_properties": label_value(page, "Number of Properties in Auction:"),
        "number_of_auction": label_value(page, "Number of Auction:"),
        "auction_at": auction_at,
        "pos_document_id": pos_id,
        "pos_url": pos_url(pos_id) if pos_id else None,
        "photo_document_ids": photo_document_ids(page, row_id),
        "property": property_fields,
    }


EFS_BASE = "https://efs.kehakiman.gov.my/EFSWeb/DocDownloader.aspx"


def pos_url(document_id: str, inline: bool = False) -> str:
    url = f"{EFS_BASE}?DocumentID={document_id}"
    return f"{url}&Inline=true" if inline else url
