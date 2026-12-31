"""Helpers that turn auctionnetwork.com.my markup into plain values."""

from __future__ import annotations

import html as html_module
import re
from datetime import date
from typing import Any

MONTHS = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}

_DATE_RE = re.compile(r"(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]+)\s+(\d{4})")
_TIME_RE = re.compile(r"(\d{1,2})[.:](\d{2})\s*([AaPp][Mm])?")
_TAG_RE = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"\s+")


def text(fragment: str | None) -> str:
    """Flatten an HTML fragment to trimmed, unescaped text."""
    if not fragment:
        return ""
    return _SPACE_RE.sub(" ", html_module.unescape(_TAG_RE.sub(" ", fragment))).strip()


_LEADING_JUNK = re.compile(r"^[\s,;:·|/\\-]+")


def clean_address(value: str | None) -> str:
    """The page's address span often starts with a stray comma."""
    return _LEADING_JUNK.sub("", text(value))


def find(pattern: str, page: str, flags: int = re.S) -> str | None:
    match = re.search(pattern, page, flags)
    return match.group(1) if match else None


def findall(pattern: str, page: str, flags: int = re.S) -> list[str]:
    return re.findall(pattern, page, flags)


def money(value: str | None) -> float | None:
    """`RM 228,000.00` -> 228000.0; `-` and blanks become None."""
    if value is None:
        return None
    cleaned = re.sub(r"[^0-9.]", "", value)
    if not cleaned or cleaned == ".":
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def parse_date(value: str | None) -> str | None:
    """`28th January 2027 (Thurs)` -> `2027-01-28`."""
    if not value:
        return None
    match = _DATE_RE.search(value)
    if not match:
        return None
    day, month_name, year = match.groups()
    month = MONTHS.get(month_name.lower())
    if not month:
        return None
    try:
        return date(int(year), month, int(day)).isoformat()
    except ValueError:
        return None


def parse_time(value: str | None) -> str | None:
    """`11.00AM` -> `11:00`, `2.30PM` -> `14:30`."""
    if not value:
        return None
    match = _TIME_RE.search(value)
    if not match:
        return None
    hour, minute, suffix = int(match.group(1)), int(match.group(2)), (match.group(3) or "").upper()
    if suffix == "PM" and hour < 12:
        hour += 12
    if suffix == "AM" and hour == 12:
        hour = 0
    if hour > 23 or minute > 59:
        return None
    return f"{hour:02d}:{minute:02d}"


def split_datetime(value: str | None) -> tuple[str | None, str | None]:
    """`28th January 2027 (Thurs), 11.00AM` -> (`2027-01-28`, `11:00`)."""
    if not value:
        return None, None
    return parse_date(value), parse_time(value)


def sizes(value: str | None) -> tuple[float | None, str | None, float | None, str | None]:
    """`1,399.00 sq. ft. / -` -> land area, land unit, built-up, built-up unit."""
    if not value:
        return None, None, None, None
    left, _, right = value.partition("/")
    land, land_unit = _size(left)
    built, built_unit = _size(right)
    return land, land_unit, built, built_unit


def _size(part: str) -> tuple[float | None, str | None]:
    part = part.strip()
    if not part or part in ("-", "–"):
        return None, None
    match = re.match(r"([\d,\.]+)\s*(.*)", part)
    if not match:
        return None, None
    return money(match.group(1)), match.group(2).strip() or None


def pairs(fragment: str) -> dict[str, str]:
    """Collect `<dt>label</dt><dd>value</dd>` rows into a dict."""
    rows: dict[str, str] = {}
    for label, value in re.findall(r"<dt>(.*?)</dt>\s*<dd[^>]*>(.*?)</dd>", fragment, re.S):
        key = text(label)
        if key and key not in rows:
            rows[key] = text(value)
    return rows


def table_rows(fragment: str) -> list[dict[str, str]]:
    """Read a `<table>` whose header cells name each column."""
    header = re.search(r"<thead>(.*?)</thead>", fragment, re.S)
    if not header:
        return []
    columns = [text(cell) for cell in re.findall(r"<th[^>]*>(.*?)</th>", header.group(1), re.S)]
    rows = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", fragment, re.S):
        cells = [text(cell) for cell in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        if len(cells) == len(columns):
            rows.append(dict(zip(columns, cells)))
    return rows


def slug_from_url(url: str, marker: str) -> str | None:
    match = re.search(r"/" + re.escape(marker) + r"/([^/?#]+)", url)
    return match.group(1) if match else None


def as_int(value: Any) -> int | None:
    try:
        return int(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None
