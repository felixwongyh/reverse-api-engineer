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

Two public pages are read:

* `/events` (no trailing slash, so not covered by the `/events/` rule) — the
  event list, server-rendered, one card per upcoming event;
* `/legal-owners/cos` — the sellers' Conditions of Sale, one PDF link per bank.

And one member page, only with a session *you* exported from your browser:

* `/auctions/<id>` — robots.txt allows it, but the site itself answers guests
  with a 302 to `/login`, so there is nothing to read without your cookie. It
  is fetched only when a Praise cookie is stored, and never signed into here.

`/*.pdf` is disallowed, so no PDF is ever downloaded from this source: the
tool only ever hands out the link for you to open yourself.

The `/events` page is server-rendered and lists every upcoming event as a card:

    Event Type   Property Auction Event
    eBidding     Yes
    Ref          AMB-270106-1100
    Date / Time  Wed, Jan 6, 2027 11:00 AM
    Lots         11
    Auction Venue https://praisemillion.com.my (ONLINE BIDDING ONLY)

The reference is the useful bit: `<bank code>-<YYMMDD>-<HHMM>`, so it confirms
the bank, date and time of a round, and `Lots` tells you how big it is. What we
deliberately do *not* do:

* `/properties`, `/properties/<id>`, `/marketings` and `/events/<id>` are all
  behind `Disallow` and are never fetched, so without a session this source
  answers "which Praise Million event is this AN lot in", not "which lot";
* `/*.pdf` is disallowed, so nothing is downloaded - `/legal-owners/cos` gives
  the per-bank Conditions of Sale links, and the lot page gives the brochure
  links, both handed over as links only.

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
AUCTION_PATH = "/auctions"
COS_PATH = "/legal-owners/cos"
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


_STOP_WORDS = {
    "bank", "berhad", "bhd", "sdn", "sdn.", "malaysia", "islamic", "islam",
    "finance", "financial", "group", "the", "(m)", "m", "nasional", "national",
}
_BANK_ALIASES = {
    "MBB": ("maybank", "malayan banking"),
    "MAYBANK": ("maybank",),
    "PBB": ("public bank",),
    "PBBISLAMIC": ("public islamic", "public bank"),
    "HLB": ("hong leong",),
    "HLBB": ("hong leong",),
    "CIMB": ("cimb",),
    "AMB": ("ambank",),
    "AMISLAMIC": ("ambank islamic", "ambank"),
    "RHB": ("rhb",),
    "RHBISLAMIC": ("rhb islamic", "rhb"),
    "BSN": ("bank simpanan", "bsn"),
    "BIMB": ("bank islam", "bimb"),
    "BMMB": ("muamalat",),
    "BKRM": ("kerjasama rakyat",),
    "MBSB": ("mbsb",),
    "AFFIN": ("affin",),
    "OCBC": ("ocbc",),
    "SCB": ("standard chartered",),
    "UOB": ("united overseas", "uob"),
    "AEON": ("aeon",),
    "KUWAIT": ("kuwait finance",),
    "COM": ("com",),
}

_COS_ROW = re.compile(
    r"<li[^>]*>\s*([^<:]+?)\s*:\s*<a[^>]+href=\"([^\"]+)\"", re.S | re.I
)
_LOGIN_FORM = re.compile(r'name="password"|Forgot Your Password\?', re.I)
_ANCHOR = re.compile(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', re.S | re.I)
_LABEL_PAIRS = (
    re.compile(r"<t[hd][^>]*>\s*([^<]{2,40}?)\s*</t[hd]>\s*<t[hd][^>]*>(.*?)</t[hd]>", re.S | re.I),
    re.compile(r"<dt[^>]*>(.*?)</dt>\s*<dd[^>]*>(.*?)</dd>", re.S | re.I),
    re.compile(
        r'<div class="[^"]*font-weight-bolder[^"]*">\s*([^<]{2,40}?)\s*</div>\s*<div[^>]*>(.*?)</div>',
        re.S | re.I,
    ),
    re.compile(
        r"<(?:strong|b)>\s*([^<]{2,40}?)\s*</(?:strong|b)>\s*[:：]?\s*([^<]{1,120})", re.S | re.I
    ),
)


def _bank_terms(bank: str | None, code: str | None = None) -> list[str]:
    """Words that identify a bank, longest first, for matching their short labels."""
    terms: list[str] = []
    if code:
        terms.extend(_BANK_ALIASES.get(code.strip().upper(), ()))
        if len(code.strip()) >= 3:
            terms.append(code.strip().lower())
    for word in re.split(r"[^a-z0-9().]+", (bank or "").lower()):
        if len(word) >= 3 and word not in _STOP_WORDS:
            terms.append(word)
    if bank:
        lowered = bank.lower()
        for alias in _BANK_ALIASES.values():
            if any(part in lowered for part in alias):
                terms.extend(alias)
    seen, ordered = set(), []
    for term in terms:
        term = term.strip()
        if term and term not in seen and term not in _STOP_WORDS:
            seen.add(term)
            ordered.append(term)
    return sorted(ordered, key=len, reverse=True)


def parse_cos(page: str) -> list[dict]:
    """`/legal-owners/cos`: one `<li>BANK : <a href="...pdf">` per bank."""
    rows, seen = [], set()
    for bank, url in _COS_ROW.findall(page or ""):
        clean_bank = _clean(bank)
        link = html_lib.unescape(url.strip())
        if not clean_bank or not link or link in seen:
            continue
        seen.add(link)
        rows.append({"bank": clean_bank, "url": link})
    rows.sort(key=lambda row: row["bank"].lower())
    return rows


def login_page(page: str) -> bool:
    """A guest gets the login form instead of the page they asked for."""
    return bool(_LOGIN_FORM.search(page or ""))


def parse_auction(page: str, event: dict | None = None) -> dict:
    """Whatever `/auctions/<id>` puts in front of a signed-in member.

    The page shape is not documented anywhere and may change, so nothing here
    is assumed: label/value pairs are picked out of tables, definition lists
    and bold labels, and every link is kept as a link. No PDF is fetched.
    """
    fields: dict[str, str] = {}
    for pattern in _LABEL_PAIRS:
        for label, value in pattern.findall(page or ""):
            key = (_clean(label) or "").rstrip(":：").strip()
            text_value = _clean(value)
            if key and text_value and key.lower() not in {k.lower() for k in fields}:
                fields[key] = text_value

    documents, lots = [], []
    for href, label in _ANCHOR.findall(page or ""):
        link = html_lib.unescape(href.strip())
        text_label = _clean(label)
        if link.lower().split("?")[0].endswith(".pdf"):
            documents.append({"label": text_label or link.rsplit("/", 1)[-1], "url": link})
        elif "/properties/" in link and link not in {lot["url"] for lot in lots}:
            lots.append({"label": text_label, "url": link})

    body = re.sub(r"<(script|style|nav|footer|form)[^>]*>.*?</\1>", " ", page or "", flags=re.S | re.I)
    excerpt = _clean(body) or ""
    event = event or {}
    return {
        "ref": event.get("ref"),
        "event_id": event.get("event_id"),
        "url": f"{BASE}{AUCTION_PATH}/{event['event_id']}" if event.get("event_id") else None,
        "event": event or None,
        "fields": fields,
        "documents": documents,
        "lots": lots,
        "excerpt": excerpt[:600],
        "has_fields": bool(fields or documents or lots),
    }


# -- client ---------------------------------------------------------------
class PraiseClient:
    def __init__(self, http: HttpClient | None = None, cookie: str | None = None) -> None:
        # Crawl-delay: 10 in their robots.txt
        self.http = http or HttpClient(cookie=cookie, delay=10.0)
        self.cookie = cookie if cookie is not None else getattr(self.http, "_cookie", "") or ""
        self._events: dict | None = None
        self._fetched_at = 0.0
        self._cos: list[dict] | None = None
        self._cos_at = 0.0
        self._auctions: dict[str, tuple[float, dict]] = {}

    @property
    def signed_in(self) -> bool:
        """A stored cookie is the only way the member page opens."""
        return bool(self.cookie.strip())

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

    def cos(self, refresh: bool = False) -> list[dict]:
        """Per-bank sellers' Conditions of Sale links (public page, links only)."""
        if self._cos is not None and not refresh and time_lib.monotonic() - self._cos_at < CACHE_TTL:
            return self._cos
        self._cos = parse_cos(self.http.get(f"{BASE}{COS_PATH}"))
        self._cos_at = time_lib.monotonic()
        return self._cos

    def cos_for(self, bank: str | None, code: str | None = None) -> dict | None:
        """The COS row that belongs to a bank name or its three-letter ref code.

        Their labels are short ("MAYBANK", "RHB BANK", "BANK SIMPANAN
        NATIONAL"), so the match runs on the words that identify a bank, not
        on the full legal name.
        """
        if bank and not code and re.fullmatch(r"[A-Za-z0-9]{2,6}", bank.strip() or ""):
            code, bank = bank, None
        terms = _bank_terms(bank, code)
        if not terms:
            return None
        for row in self.cos():
            label = row["bank"].lower()
            if any(term in label or label in term for term in terms):
                return row
        return None

    def auction(self, target: str, refresh: bool = False) -> dict:
        """The member lot page for an event (`/auctions/<event id>`).

        Guests are bounced to /login, so this raises NotFound with a plain
        explanation instead of pretending the page has no data.
        """
        event = target if isinstance(target, dict) else self.event(str(target))
        event_id = event.get("event_id")
        if not event_id:
            raise NotFound("Praise Million event has no page id")
        cached = self._auctions.get(event_id)
        if cached and not refresh and time_lib.monotonic() - cached[0] < CACHE_TTL:
            return cached[1]

        page = self.http.get(f"{BASE}{AUCTION_PATH}/{event_id}")
        if login_page(page):
            raise NotFound(
                "Praise Million 的 /auctions/ 是会员页（游客会被 302 到 /login），"
                "机器人没有登录，所以读不到 lot 明细"
            )
        detail = parse_auction(page, event)
        self._auctions[event_id] = (time_lib.monotonic(), detail)
        return detail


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
