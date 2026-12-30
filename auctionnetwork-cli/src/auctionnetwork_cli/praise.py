"""Praise Million Auction House (praisemillion.com.my) as a public cross-reference.

Praise Million (Kuching, Sarawak) runs its auctions on its own Laravel site, and
the auction *events* page is the one part of it a crawler is allowed to read:

    User-agent: *
    Disallow: /search
    Disallow: /admin/
    Disallow: /api/
    Disallow: /*.pdf
    Disallow: /vehicles
    Disallow: /properties
    Disallow: /marketings
    Disallow: /events/
    Disallow: /index.php
    Disallow: /*storeyard
    Crawl-delay: 10

So this module reads `/events` (no trailing slash, so not covered by the
`/events/` rule) and nothing else. That page is server-rendered and lists every
upcoming event as a card:

    Event Type   Property Auction Event
    eBidding     Yes
    Ref          AMB-270106-1100
    Date / Time  Wed, Jan 6, 2027 11:00 AM
    Lots         11
    Auction Venue https://praisemillion.com.my (ONLINE BIDDING ONLY)

The reference is the useful bit: `<bank code>-<YYMMDD>-<HHMM>`, so it confirms
the bank, date and time of a round, and `Lots` tells you how big it is. What we
deliberately do *not* do:

* the lot pages (`/properties`, `/properties/<id>` and `/events/<id>`) are all
  behind `Disallow`, so no address / reserve / bank / solicitor per lot - this
  source answers "which Praise Million event is this AN lot in", not "which lot";
* `/*.pdf` is disallowed, so there is no POS download and no POS link either -
  the brochure links live on the lot pages we never fetch.

`Crawl-delay: 10` is honoured by the client: one GET per run, cached in memory
for ten minutes so repeated bot taps do not re-request the page.
"""

from __future__ import annotations

import datetime as dt
import html as html_lib
import re
import time as time_lib
from typing import Any

from .client import NotFound
from .http import HttpClient

BASE = "https://praisemillion.com.my"
EVENTS_PATH = "/events"
CACHE_TTL = 600.0

BANK_CODES = {
    "AMB": "AmBank (M) Berhad",
    "AMISLAMIC": "AmBank Islamic Berhad",
    "ABB": "Alliance Bank Malaysia Berhad",
    "AFFIN": "Affin Bank Berhad",
    "BIMB": "Bank Islam Malaysia Berhad",
    "BSN": "Bank Simpanan Nasional",
    "CIMB": "CIMB Bank Berhad",
    "HLB": "Hong Leong Bank Berhad",
    "HLBB": "Hong Leong Bank Berhad",
    "MBB": "Malayan Banking Berhad",
    "MAYBANK": "Malayan Banking Berhad",
    "OCBC": "OCBC Bank (Malaysia) Berhad",
    "PBB": "Public Bank Berhad",
    "PBBISLAMIC": "Public Islamic Bank Berhad",
    "RHB": "RHB Bank Berhad",
    "RHBISLAMIC": "RHB Islamic Bank Berhad",
    "SCB": "Standard Chartered Bank Malaysia Berhad",
    "UOB": "United Overseas Bank (Malaysia) Bhd",
}

_CARD = '<div class="card border-secondary shadow my-3">'
_HEADER = re.compile(r"<h5[^>]*>(.*?)</h5>", re.S | re.I)
_FIELD = re.compile(
    r'<div class="small font-weight-bolder[^"]*">\s*([^<]+?)\s*</div>\s*'
    r'<div class="bg-light[^"]*">\s*(.*?)</div>',
    re.S | re.I,
)
_EVENT_HREF = re.compile(r'href="[^"]*/events/(\d+)"', re.I)
_DATE_TIME = re.compile(
    r"(\w{3}),\s+(\w{3})\s+(\d{1,2}),\s+(\d{4})\s+(\d{1,2}):(\d{2})\s*(AM|PM)", re.I
)
_TITLE_WHEN = re.compile(
    r"(Vehicle|Property)\s+Auction\s+Event\s+on\s+(\d{4})-(\d{2})-(\d{2})\s+(\d{1,2}):(\d{2})\s*([ap]m)",
    re.I,
)
_LOTS = re.compile(r"(\d+)\s*Lots?", re.I)
_SPACE = re.compile(r"[\s\xa0]+")
_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


def _clean(value: Any) -> str | None:
    if value in (None, ""):
        return None
    text = _SPACE.sub(" ", html_lib.unescape(re.sub(r"<[^>]+>", " ", str(value)))).strip()
    return text or None


def _hhmm(hour: str | int, minute: str | int, meridiem: str | None = None) -> str:
    value = int(hour) % 12
    if meridiem and meridiem.strip().lower() == "pm":
        value += 12
    return f"{value:02d}:{int(minute):02d}"


def parse_datetime(text: str | None) -> tuple[str | None, str | None, str | None]:
    """`Wed, Jan 6, 2027 11:00 AM` -> ("2027-01-06", "11:00", "Wed")."""
    if not text:
        return None, None, None
    match = _DATE_TIME.search(text)
    if not match:
        return None, None, None
    weekday, month, day, year, hour, minute, meridiem = match.groups()
    month_number = _MONTHS.get(month.lower()[:3])
    if not month_number:
        return None, None, None
    try:
        date = dt.date(int(year), month_number, int(day)).isoformat()
    except ValueError:
        return None, None, None
    return date, _hhmm(hour, minute, meridiem), weekday.title()


def parse_event(card: str) -> dict | None:
    header = _clean(_HEADER.search(card).group(1)) if _HEADER.search(card) else None
    fields: dict[str, str] = {}
    for label, value in _FIELD.findall(card):
        fields[_clean(label) or ""] = _clean(value) or ""

    when = fields.get("Date / Time")
    date, clock, weekday = parse_datetime(when)
    kind = fields.get("Event Type")
    if not date:
        # the card header repeats the schedule when the field is missing
        title = _TITLE_WHEN.search(header or "")
        if title:
            kind = kind or f"{title.group(1).title()} Auction Event"
            date = f"{title.group(2)}-{title.group(3)}-{title.group(4)}"
            clock = _hhmm(title.group(5), title.group(6), title.group(7))
    if not date and not fields:
        return None

    ref = fields.get("Ref")
    lots_value = fields.get("Lots") or ""
    lots_match = _LOTS.search(lots_value) or _LOTS.search(header or "")
    lots = int(lots_match.group(1)) if lots_match else (int(lots_value) if lots_value.isdigit() else None)
    href = _EVENT_HREF.search(card)
    code = ref.split("-")[0].upper() if ref and "-" in ref else None
    kind = "property" if (kind or "").lower().startswith("property") else "vehicle"
    return {
        "ref": ref,
        "event_id": href.group(1) if href else None,
        "kind": kind,
        "event_type": fields.get("Event Type"),
        "date": date,
        "time": clock,
        "weekday": weekday,
        "date_label": when,
        "lots": lots,
        "venue": fields.get("Auction Venue"),
        "ebidding": (fields.get("eBidding") or "").lower().startswith("yes"),
        "bank_code": code if kind == "property" else None,
        "bank": BANK_CODES.get(code or "") if kind == "property" else None,
        "url": f"{BASE}/events/{href.group(1)}" if href else None,
        "title": header,
    }


def parse_events(page: str) -> dict:
    cards = page.split(_CARD)[1:]
    events = [event for event in (parse_event(card) for card in cards) if event]
    events.sort(key=lambda event: (event.get("date") or "", event.get("time") or ""))
    return {"events": events, "count": len(events)}


# -- client ---------------------------------------------------------------
class PraiseClient:
    def __init__(self, http: HttpClient | None = None) -> None:
        # Crawl-delay: 10 in their robots.txt
        self.http = http or HttpClient(delay=10.0)
        self._events: dict | None = None
        self._fetched_at = 0.0

    def events(self, refresh: bool = False) -> dict:
        if self._events is not None and not refresh and time_lib.monotonic() - self._fetched_at < CACHE_TTL:
            return self._events
        self._events = parse_events(self.http.get(f"{BASE}{EVENTS_PATH}"))
        self._fetched_at = time_lib.monotonic()
        return self._events

    def properties(self, refresh: bool = False) -> list[dict]:
        return [event for event in self.events(refresh=refresh)["events"] if event["kind"] == "property"]

    def vehicles(self, refresh: bool = False) -> list[dict]:
        return [event for event in self.events(refresh=refresh)["events"] if event["kind"] == "vehicle"]

    def event(self, target: str) -> dict:
        """Look an event up by its reference (`AMB-270106-1100`) or its page id."""
        wanted = (target or "").strip()
        if not wanted:
            raise NotFound("no Praise Million event reference given")
        for event in self.events()["events"]:
            if wanted.lower() in {(event.get("ref") or "").lower(), event.get("event_id") or ""}:
                return event
        refs = ", ".join(event.get("ref") or "-" for event in self.events()["events"])
        raise NotFound(f"Praise Million has no upcoming event {wanted!r}; listed: {refs}")

    def match(self, date: str | None, clock: str | None = None, limit: int = 3) -> list[dict]:
        """Which of their forthcoming events a lot belongs to (same date, then time)."""
        if not date:
            return []
        wanted = _clock(clock)
        scored: list[dict] = []
        for event in self.properties():
            if event.get("date") != date:
                continue
            minutes = _minutes(event.get("time"))
            if wanted is None or minutes is None:
                value = 0.6
            else:
                gap = abs(minutes - wanted)
                value = 1.0 if gap == 0 else 0.9 if gap <= 30 else 0.6
            scored.append({**_crossref(event), "score": value})
        scored.sort(key=lambda item: (-item["score"], -(item.get("lots") or 0)))
        return scored[:limit]


def _clock(value: str | None) -> int | None:
    match = re.match(r"^(\d{1,2}):(\d{2})", (value or "").strip())
    return int(match.group(1)) * 60 + int(match.group(2)) if match else None


def _minutes(value: str | None) -> int | None:
    return _clock(value)


def _crossref(event: dict) -> dict:
    """Shape an event like the other sources' match entries for the shared views."""
    lots = event.get("lots")
    when = " ".join(part for part in (event.get("date"), event.get("time")) if part)
    return {
        "ref": event.get("ref"),
        "url": event.get("url"),
        "auction_date": event.get("date"),
        "auction_time": event.get("time"),
        "title": f"{lots} lots · {event.get('event_type')}" if lots else event.get("event_type"),
        "address": event.get("venue"),
        "event": event,
        "detail": {
            "bank": event.get("bank"),
            "auction_date": event.get("date"),
            "auction_time": event.get("time"),
            "lots": lots,
            "event_type": event.get("event_type"),
            "ebidding": event.get("ebidding"),
            "when": when,
        },
    }
