"""Thin client for the lelongtips.com.my search and property pages."""

from __future__ import annotations

import os

import re

from . import parse
from .http import HttpClient, HttpError

BASE = "https://www.lelongtips.com.my"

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

STATE_ALIASES = {"kl": "Kuala Lumpur", "kl+sel": "kl_sel", "kl_sel": "kl_sel", "klang valley": "kl_sel"}

TYPES = {
    1: "Apartment/Condo/SOHO",
    2: "Flat",
    3: "Terrace/Link/Townhouse",
    4: "Semi D/Bungalow/Villa",
    5: "Shop/Shop Office/Retail Space/Office",
    6: "Hotel/Resort/Clubhouse",
    7: "Factory/Warehouse",
    8: "Land",
}

TYPE_ALIASES = {
    "condo": 1,
    "condominium": 1,
    "apartment": 1,
    "soho": 1,
    "serviced apartment": 1,
    "flat": 2,
    "terrace": 3,
    "terrace house": 3,
    "townhouse": 3,
    "link house": 3,
    "semi d": 4,
    "semi-d": 4,
    "bungalow": 4,
    "villa": 4,
    "shop": 5,
    "shop lot": 5,
    "office": 5,
    "retail": 5,
    "hotel": 6,
    "resort": 6,
    "clubhouse": 6,
    "factory": 7,
    "warehouse": 7,
    "land": 8,
    "tanah": 8,
}

SORTS = {
    "recent": "Recent Auction",
    "bmv": "Most Dropped %",
    "price-asc": "Lowest Price",
    "price-desc": "Highest Price",
    "bu": "Built Up Area",
    "la": "Land Area",
}

LISTING_STATUS = {"all": "", "upcoming": "upcoming", "past": "past"}
KINDS = {"active": "upcoming", "upcoming": "upcoming", "past": "past"}
CASES = {"title": "T", "laca": "L"}
LISTING_TYPES = {1: "Auction", 2: "Private Treaty by Bank", 3: "Tender", 4: "Private Treaty by Owner"}


class LelongTipsClient:
    def __init__(self, http: HttpClient | None = None, cookie: str | None = None) -> None:
        self.http = http or HttpClient(cookie=cookie if cookie is not None else os.environ.get("LELONGTIPS_COOKIE"))

    def search(self, kind: str = "active", page: int = 1, **filters) -> dict:
        params: dict = {"page": page}
        keyword = filters.get("keyword")
        if keyword:
            params["keyword"] = keyword
        state = filters.get("state")
        if state:
            params["state"] = resolve_state(state)
        types = filters.get("property_type")
        if types:
            if isinstance(types, str):
                types = [types]
            params["property_type[]"] = [resolve_type(t) for t in types]
        for key in ("min_price", "max_price", "min_size", "max_size", "bank", "auction_date"):
            value = filters.get(key)
            if value not in (None, ""):
                params[key] = value
        if filters.get("sort"):
            params["sort"] = filters["sort"]
        if filters.get("case"):
            params["case"] = CASES.get(filters["case"].lower(), filters["case"])
        if filters.get("listing_type"):
            params["listing_type"] = filters["listing_type"]
        status = filters.get("status") or KINDS.get(kind, "upcoming")
        if status:
            params["listing_status"] = LISTING_STATUS.get(status, status)

        html = self.http.get(f"{BASE}/search/", params)
        result = parse.parse_search(html, page=page)
        result["kind"] = kind
        return result

    def history(self, target: str, pages: int = 3) -> dict:
        """Rebuild a property's auction timeline from public search results.

        The premium "Previous Record(s)" table is empty for free accounts, but the
        same property shows up in past searches under its own listing ids, so the
        timeline can be assembled from those cards instead.
        """
        if target.startswith("http") or "/property/" in target or not target.isdigit():
            detail = self.detail(target) if (target.startswith("http") or "/property/" in target) else None
        else:
            detail = None
        keyword = target
        address = None
        if detail:
            address = detail.get("address")
            keyword = search_keyword(address) or target

        rows: list[dict] = []
        for kind in ("active", "past"):
            for page in range(1, max(1, pages) + 1):
                result = self.search(kind=kind, page=page, keyword=keyword)
                for item in result.get("items") or []:
                    item = dict(item, status="past" if kind == "past" else "upcoming")
                    if address and not similar_address(address, item.get("title") or ""):
                        continue
                    rows.append(item)
                if page >= (result.get("last_page") or 1):
                    break

        deduped = {row["id"]: row for row in rows if row.get("id")}
        timeline = sorted(deduped.values(), key=lambda r: (r.get("auction_date") or "9999", r.get("id") or ""))
        return {
            "address": address,
            "keyword": keyword,
            "timeline": timeline,
            "count": len(timeline),
            "source": detail,
        }

    def detail(self, target: str) -> dict:
        url = detail_url(target)
        html = self.http.get(url)
        detail = parse.parse_detail(html)
        detail["url"] = detail.get("url") or url
        if not detail.get("token"):
            detail["token"] = target if "/property/" in url else None
        return detail


STOPWORDS = {
    "unit",
    "no",
    "lot",
    "block",
    "blok",
    "floor",
    "level",
    "tingkat",
    "jalan",
    "jln",
    "taman",
    "lorong",
    "persiaran",
    "seksyen",
    "section",
    "the",
    "and",
    "off",
    "bandar",
    "kuala",
    "lumpur",
    "selangor",
    "malaysia",
}


def address_tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    return {word for word in words if len(word) >= 4 and not word.isdigit() and word not in STOPWORDS}


def similar_address(left: str, right: str, threshold: float = 0.5) -> bool:
    left_tokens = address_tokens(left)
    if not left_tokens:
        return True
    right_tokens = address_tokens(right)
    if not right_tokens:
        return False
    shared = left_tokens & right_tokens
    return len(shared) / len(left_tokens) >= threshold


def search_keyword(address: str | None, limit: int = 3) -> str:
    tokens = sorted(address_tokens(address or ""), key=len, reverse=True)
    return " ".join(tokens[:limit])


def detail_url(target: str) -> str:
    target = (target or "").strip()
    if target.startswith("http"):
        return target
    if "/property/" in target:
        return f"{BASE}/{target.lstrip('/')}"
    if target.isdigit():
        raise ValueError(
            "listing ids alone cannot open a detail page; pass the /property/<token>/<slug> URL "
            "from `lelongtips search`"
        )
    return f"{BASE}/property/{target}"


def resolve_state(value: str) -> str:
    text = value.strip()
    if text.lower() in STATE_ALIASES:
        return STATE_ALIASES[text.lower()]
    for state in STATES:
        if state.lower() == text.lower():
            return state
    raise ValueError(f"unknown state {value!r}; try one of: {', '.join(STATES)}")


def resolve_type(value) -> int:
    text = str(value).strip()
    if text.isdigit() and int(text) in TYPES:
        return int(text)
    if text.lower() in TYPE_ALIASES:
        return TYPE_ALIASES[text.lower()]
    for type_id, name in TYPES.items():
        if name.lower() == text.lower():
            return type_id
    for type_id, name in TYPES.items():
        if text.lower() in name.lower():
            return type_id
    raise ValueError(f"unknown property type {value!r}; try one of: {', '.join(TYPES.values())}")
