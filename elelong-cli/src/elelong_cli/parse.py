"""Value helpers shared by the parsers.

Page-specific selectors are added once the real BidderWeb markup is captured;
these helpers only deal with the shapes every auction site uses (RM amounts,
Malay dates, whitespace).
"""

from __future__ import annotations

import html as htmllib
import re
from datetime import datetime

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
