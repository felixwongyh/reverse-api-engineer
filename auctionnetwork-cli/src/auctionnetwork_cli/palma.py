"""Palma Auctioneers (palma.bidnow.my) as a public cross-reference.

Palma runs its auctions on the BidNow platform, so the tenant subdomain serves
the same Laravel + Vue pages as bidnow.my with the whole lot embedded as inline
JSON: `var aps = {...}` on `/properties/auction` (12 per page) and
`var ap = {...}` + `var property = {...}` on `/auction-property/<slug>/<id>`.

What that gives us, all public: plaintiff bank, solicitor firm, auction venue
and time, defendant/assignor, deposit, the full address, the reserve price of
this round *and of every earlier round of the same property* (`property.aps`),
plus `pos_file_path` / `eflyer_file_path` / `enotice_file_path`. Those files are
plain downloads (`/files/upload/ap/...pdf`, HTTP 200, no login), unlike the
member-gated documents on AuctionNetwork itself.

Two quirks worth remembering:

* the slug in `/auction-property/<slug>/<id>` is ignored - `/x/<id>` redirects
  to the canonical URL, so an id is enough to look a lot up;
* unknown filter values are silently dropped server-side (a bogus `state` comes
  back as "all 118 lots"), so state / type / auction-type are validated against
  BidNow's own select2 vocabulary before the request goes out.

robots.txt for the tenant is `User-agent: *` + `Disallow: /beta/`, which is
BidNow's: nothing we read or download is off limits.
"""

from __future__ import annotations

import html as html_lib
import json
import os
import re
import time
import urllib.parse
from pathlib import Path
from typing import Any, Iterator

from .client import NotFound
from .http import HttpClient
from .match import THRESHOLD, score

BASE = "https://palma.bidnow.my"
LIST_PATH = "/properties/auction"
DETAIL_PATH = "/auction-property/{slug}/{ref}"
LOOKUP_URL = "https://www.bidnow.my/select2/auction_property/{kind}"
PAGE_SIZE = 12
LOOKUP_TTL = 7 * 24 * 3600
MAX_LOOKUP_PAGES = 5

SORTS = {
    "new": "new",
    "date": "asc_auction_date",
    "date-desc": "desc_auction_date",
    "price": "asc_auction_price",
    "price-desc": "desc_auction_price",
    "bmv": "asc_bmv_percent",
    "bmv-desc": "desc_bmv_percent",
}

_SPACE = re.compile(r"[\s\xa0]+")
_URL_ID = re.compile(r"/auction-property/[^/]*/(\d+)")


def embedded(page: str, name: str) -> dict | None:
    """Read `var <name> = {...}` out of the page; the JSON is one inline object."""
    match = re.search(rf"\bvar\s+{re.escape(name)}\s*=\s*", page)
    if not match:
        return None
    try:
        data, _ = json.JSONDecoder().raw_decode(page[match.end():])
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def lot_id(target: str | None) -> str | None:
    value = (target or "").strip()
    match = _URL_ID.search(value)
    if match:
        return match.group(1)
    if re.fullmatch(r"\d+", value):
        return value
    return None


def slug_from(target: str | None) -> str | None:
    match = re.search(r"/auction-property/([^/]+)/\d+", target or "")
    return match.group(1) if match else None


def detail_url(ref: str, slug: str | None = None, base: str = BASE) -> str:
    return f"{base}{DETAIL_PATH.format(slug=slug or '-', ref=ref)}"


def document_url(path: str | None, base: str = BASE) -> str | None:
    if not path:
        return None
    return f"{base}/{urllib.parse.quote(html_lib.unescape(path).lstrip('/'), safe='/')}"


def document_filename(ref: str, suffix: str = "pos") -> str:
    return f"palma-{ref}-{suffix}.pdf"


def to_money(value: Any) -> float | None:
    if value in (None, ""):
        return None
    match = re.search(r"([\d]+(?:\.\d+)?)", str(value).replace(",", ""))
    if not match:
        return None
    try:
        return float(match.group(1))
    except ValueError:
        return None


def _lookup(table: dict | None, key: Any) -> str | None:
    if not table or key in (None, ""):
        return None
    return table.get(str(key))


def _name(value: Any) -> str | None:
    if isinstance(value, dict):
        return value.get("name") or value.get("text")
    return str(value) if value not in (None, "") else None


def _clean(value: Any) -> str | None:
    if value in (None, ""):
        return None
    return _SPACE.sub(" ", str(value)).strip() or None


# -- parsing --------------------------------------------------------------
def parse_list(page: str, lookups: dict | None = None) -> dict:
    payload = embedded(page, "aps") or {}
    names = lookups or {}
    states = names.get("state") or {}
    types = names.get("property_type") or {}
    tenures = names.get("tenure") or {}
    items: list[dict] = []
    for raw in payload.get("data") or []:
        prop = raw.get("property") or {}
        ref = str(raw.get("id"))
        slug = prop.get("slug_title")
        items.append(
            {
                "ref": ref,
                "url": detail_url(ref, slug),
                "property_id": prop.get("id"),
                "title": _clean(prop.get("title")),
                "address": _clean(prop.get("full_address")) or _clean(prop.get("title")),
                "property_type": _lookup(types, prop.get("ap_property_type_id"))
                or _clean(prop.get("description")),
                "description": _clean(prop.get("description")),
                "state": _lookup(states, prop.get("ap_state_id")),
                "tenure": _lookup(tenures, prop.get("ap_tenure_id")),
                "built_up": to_money(prop.get("built_up_size")),
                "land_area": to_money(prop.get("land_area_size")),
                "reserve_price": to_money(raw.get("reserved_price")),
                "buy_it_price": to_money(raw.get("buy_it_price")),
                "auction_date": _clean(raw.get("auction_date")),
                "auction_time": _clean(raw.get("auction_time")),
                "reference": _clean(raw.get("reference_number")),
                "auction_type": _name(raw.get("auction_type")),
                "listing_type": _name(raw.get("listing_type")),
                "bmv_percent": raw.get("bmv_percent"),
                "result_price": to_money(raw.get("auction_result_price")),
                "photo": prop.get("primary_photo"),
                "match_text": _clean(prop.get("full_address")) or _clean(prop.get("title")),
            }
        )
    return {
        "items": items,
        "count": len(items),
        "page": payload.get("current_page") or 1,
        "last_page": payload.get("last_page") or 1,
        "total": payload.get("total") or len(items),
        "per_page": payload.get("per_page") or len(items),
    }


def parse_detail(page: str, ref: str) -> dict:
    ap = embedded(page, "ap") or {}
    prop = embedded(page, "property") or {}
    if not ap and not prop:
        raise NotFound(f"Palma has no lot under id {ref!r}")
    rounds = []
    for entry in prop.get("aps") or []:
        rounds.append(
            {
                "ref": str(entry.get("id")),
                "auction_date": _clean(entry.get("auction_date")),
                "auction_time": _clean(entry.get("auction_time")),
                "reserve_price": to_money(entry.get("reserved_price")),
                "result_price": to_money(entry.get("auction_result_price")),
                "bmv_percent": entry.get("bmv_percent"),
                "reference": _clean(entry.get("reference_number")),
                "pos_url": document_url(entry.get("pos_file_path")),
            }
        )
    current = str(ap.get("id") or ref)
    return {
        "ref": current,
        "property_id": prop.get("id"),
        "url": detail_url(current, prop.get("slug_title")),
        "title": _clean(prop.get("title")),
        "address": _clean(prop.get("full_address")) or _clean(prop.get("title")),
        "description": _clean(prop.get("description")),
        "property_type": _name(prop.get("property_type")),
        "state": _name(prop.get("state")),
        "tenure": _name(prop.get("tenure")),
        "restriction": _name(prop.get("ap_restriction")),
        "built_up": to_money(prop.get("built_up_size")),
        "land_area": to_money(prop.get("land_area_size")),
        "market_value": to_money(prop.get("market_value")),
        "reserve_price": to_money(ap.get("reserved_price")),
        "buy_it_price": to_money(ap.get("buy_it_price")),
        "auction_date": _clean(ap.get("auction_date")),
        "auction_time": _clean(ap.get("auction_time")),
        "auction_type": _name(ap.get("auction_type")),
        "listing_type": _name(ap.get("listing_type")),
        "auctioneer": _name(ap.get("ap_auctioneer")),
        "bank": _name(ap.get("plaintiff_assignee")),
        "solicitor": _name(ap.get("ap_lawyer")),
        "defendant": _clean(ap.get("defendant_assignor")),
        "borrower": _clean(ap.get("defendant_assignor")),
        "venue": _name(ap.get("ap_auction_venue")),
        "deposit": _clean(ap.get("deposit_amount")),
        "deposit_percent": ap.get("deposit_percent"),
        "reference": _clean(ap.get("reference_number")),
        "bmv_percent": ap.get("bmv_percent"),
        "result_price": to_money(ap.get("auction_result_price")),
        "photos": prop.get("images") or [],
        "rounds": rounds,
        "pos_url": document_url(ap.get("pos_file_path")),
        "flyer_url": document_url(ap.get("eflyer_file_path")),
        "notice_url": document_url(ap.get("enotice_file_path")),
        "pos_available": bool(ap.get("pos_file_path")),
    }


# -- client ---------------------------------------------------------------
class PalmaClient:
    def __init__(self, http: HttpClient | None = None, cache_dir: str | os.PathLike | None = None) -> None:
        self.http = http or HttpClient()
        root = (
            cache_dir
            or os.environ.get("AUCTIONNETWORK_CACHE_DIR")
            or (Path.home() / ".cache" / "auctionnetwork-cli")
        )
        self._cache_file = Path(root) / "palma-lookups.json"
        self._lookups: dict[str, Any] | None = None

    # -- vocabulary -------------------------------------------------------
    def lookups(self, refresh: bool = False) -> dict:
        """BidNow's own select2 lists, keyed by id -> name (cached for a week)."""
        if self._lookups is not None and not refresh:
            return self._lookups
        data: dict[str, Any] = {}
        if not refresh and self._cache_file.exists():
            try:
                cached = json.loads(self._cache_file.read_text())
                if time.time() - cached.get("fetched_at", 0) < LOOKUP_TTL:
                    data = cached
            except (OSError, ValueError):
                data = {}
        if not data:
            data = {"fetched_at": time.time(), "names": self._fetch_lookups()}
            try:
                self._cache_file.parent.mkdir(parents=True, exist_ok=True)
                self._cache_file.write_text(json.dumps(data))
            except OSError:
                pass
        self._lookups = data
        return data

    def _fetch_lookups(self) -> dict:
        names: dict[str, dict] = {}
        for kind in ("state", "property_type", "tenure", "auction_type"):
            table: dict[str, str] = {}
            list_key = f"{kind}_id"
            for page in range(1, MAX_LOOKUP_PAGES + 1):
                params = {"page": page} if page > 1 else None
                payload = json.loads(self.http.get(LOOKUP_URL.format(kind=kind), params))
                for entry in payload.get("results") or []:
                    label = entry.get("text") or entry.get("id")
                    for key in (list_key, "id"):
                        if entry.get(key) not in (None, ""):
                            table[str(entry[key])] = label
                            break
                if not (payload.get("pagination") or {}).get("more"):
                    break
            names[kind] = table
        return names

    def canonical(self, kind: str, value: str | None, refresh: bool = False) -> str | None:
        """Map a user's state/type to the exact string BidNow filters on."""
        if not value:
            return None
        table = self.lookups(refresh=refresh)["names"].get(kind) or {}
        wanted = _SPACE.sub(" ", value).strip().lower()
        for label in table.values():
            if label.lower() == wanted:
                return label
        for label in table.values():
            if wanted in label.lower():
                return label
        options = ", ".join(sorted(set(table.values())))
        raise ValueError(f"unknown {kind.replace('_', ' ')} {value!r}; pick one of: {options}")

    # -- listings ---------------------------------------------------------
    def search(
        self,
        state: str | None = None,
        property_type: str | None = None,
        min_price: str | int | None = None,
        max_price: str | int | None = None,
        auction_date: str | None = None,
        keyword: str | None = None,
        auction_type: str | None = None,
        sort: str | None = None,
        page: int = 1,
    ) -> dict:
        params = {
            "state": self.canonical("state", state),
            "property_type": self.canonical("property_type", property_type),
            "auction_type": self.canonical("auction_type", auction_type),
            "price_min": min_price,
            "price_max": max_price,
            "auction_date": auction_date,
            "property_title": keyword,
            "sort": SORTS.get((sort or "").lower(), sort),
            "page": page,
        }
        names = self.lookups()["names"]
        result = parse_list(self.http.get(f"{BASE}{LIST_PATH}", params), names)
        # the tenant has no past-result index: older rounds live on the lot page
        # (`property.aps`), which is what `history()` returns
        result.update({"page": page, "filters": {k: v for k, v in params.items() if v not in (None, "")}})
        return result

    def iter_search(self, max_pages: int = 10, **filters) -> Iterator[dict]:
        seen: set[str] = set()
        for page in range(1, max_pages + 1):
            result = self.search(page=page, **filters)
            fresh = [item for item in result["items"] if item["ref"] not in seen]
            for item in fresh:
                seen.add(item["ref"])
                yield item
            if not fresh or page >= result["last_page"]:
                break

    def detail(self, target: str) -> dict:
        ref = lot_id(target)
        if not ref:
            raise NotFound(f"cannot read a Palma lot id from {target!r}")
        if slug_from(target) or target.startswith("http"):
            page = self.http.get(detail_url(ref, slug_from(target)))
        else:
            page = self.http.get(detail_url(ref, "-"))
        return parse_detail(page, ref)

    def history(self, target: str) -> dict:
        detail = target if isinstance(target, dict) else self.detail(target)
        return {
            "ref": detail.get("ref"),
            "address": detail.get("address"),
            "rounds": detail.get("rounds") or [],
        }

    def pos_link(self, target: str | dict) -> dict:
        detail = target if isinstance(target, dict) else self.detail(target)
        ref = str(detail.get("ref") or "")
        return {
            "ref": ref,
            "url": detail.get("pos_url"),
            "available": bool(detail.get("pos_url")),
            "filename": document_filename(ref),
        }

    def download_pos(self, target: str | dict, directory: str = ".", force: bool = False) -> dict:
        resolved = self.pos_link(target)
        if not resolved["url"]:
            raise NotFound(f"Palma lot {resolved['ref']} has no POS file")
        path = Path(directory) / resolved["filename"]
        created = False
        if force or not (path.exists() and path.stat().st_size > 0):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(self.http.get_bytes(resolved["url"]))
            created = True
        return {**resolved, "file": str(path), "downloaded": created}

    def find(self, address: str | None, limit: int = 3, max_pages: int = 3) -> list[dict]:
        """The listing JSON carries the full address, so score it directly."""
        if not address:
            return []
        candidates: dict[str, dict] = {}
        for probe in _queries(address):
            try:
                for item in self.iter_search(max_pages=max_pages, keyword=probe):
                    candidates.setdefault(item["ref"], item)
            except (NotFound, OSError, ValueError):
                continue
            if len(candidates) >= PAGE_SIZE * max_pages:
                break
        scored: list[dict] = []
        for entry in candidates.values():
            value = score(address, entry.get("match_text") or entry.get("address"))
            if value >= THRESHOLD:
                scored.append({**entry, "score": value})
        scored.sort(
            key=lambda item: (
                -item["score"],
                0 if item.get("auction_date") else 1,
                item.get("reserve_price") or 0,
            )
        )
        matches = scored[:limit]
        for entry in matches:
            try:
                entry["detail"] = self.detail(entry["ref"])
            except (NotFound, OSError, ValueError):
                continue
        return matches


def _queries(address: str) -> list[str]:
    """Their `property_title` box is a substring match, so probe distinctive words."""
    cleaned = _SPACE.sub(" ", address or "").strip()
    skip = {"JALAN", "LORONG", "TAMAN", "BANDAR", "PERSIARAN", "MALAYSIA", "NO", "LOT", "UNIT", "BLOCK", "TINGKAT"}
    words = [
        word
        for word in re.sub(r"[^A-Za-z0-9 ]+", " ", cleaned).split()
        if len(word) >= 4 and not re.fullmatch(r"\d+", word) and word.upper() not in skip
    ]
    probes = [cleaned]
    if len(words) >= 2:
        probes.append(" ".join(sorted(words, key=len, reverse=True)[:2]))
    if words:
        probes.append(max(words, key=len))
    unique: list[str] = []
    for probe in probes:
        if probe and probe not in unique:
            unique.append(probe)
    return unique
