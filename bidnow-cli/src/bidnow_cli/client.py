"""BidNow.my scraping client and record normalisation."""

from __future__ import annotations

import json
import os
import re
import time
import urllib.parse
from pathlib import Path
from typing import Any, Iterator

from .http import HttpClient, HttpError
from .parse import js_var, pagination

BASE = "https://www.bidnow.my"
SEARCH_PATHS = {"active": "/properties/auction", "past": "/properties/auction-result"}
SORT_KEYS = {
    "new": "new",
    "date-asc": "asc_auction_date",
    "date-desc": "desc_auction_date",
    "price-asc": "asc_auction_price",
    "price-desc": "desc_auction_price",
    "bmv-asc": "asc_bmv_percent",
    "bmv-desc": "desc_bmv_percent",
}
AUCTION_TYPES = {1: "Non-LACA", 2: "LACA"}
LISTING_TYPES = {1: "Bank Auction"}
LOOKUP_TTL = 7 * 24 * 3600


class NotFound(RuntimeError):
    pass


def absolute(path: str | None) -> str | None:
    """Turn a stored relative file path into a full, URL-encoded link."""
    if not path:
        return None
    return f"{BASE}/{urllib.parse.quote(path.lstrip('/'), safe='/')}"


def pos_filename(entry: dict) -> str:
    ap_id = entry.get("ap_id") or entry.get("id")
    label = entry.get("reference") or f"AP{ap_id}"
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", label).strip("_") or "unknown"
    return f"POS_{safe}_{ap_id}.pdf"


def to_float(value: Any) -> float | None:
    if value in (None, "", "-"):
        return None
    try:
        return float(str(value).replace(",", ""))
    except ValueError:
        return None


def _named(value: Any) -> str | None:
    return value.get("name") if isinstance(value, dict) else None


def normalise_item(record: dict, states: dict, types: dict, kind: str) -> dict:
    prop = record.get("property") or {}
    return {
        "id": record.get("id"),
        "url": f"{BASE}/auction-property/{prop.get('slug_title') or '_'}/{record.get('id')}",
        "listing": kind,
        "auction_date": record.get("auction_date"),
        "auction_time": record.get("auction_time"),
        "reserved_price": to_float(record.get("reserved_price")),
        "bmv_percent": record.get("bmv_percent") or 0,
        "reference_number": record.get("reference_number"),
        "listing_type": _named(record.get("listing_type"))
        or LISTING_TYPES.get(record.get("ap_listing_type_id")),
        "auction_type": _named(record.get("auction_type"))
        or AUCTION_TYPES.get(record.get("ap_auction_type_id")),
        "property_id": prop.get("id"),
        "previous_rounds": max(0, len(prop.get("aps") or []) - 1),
        "property_title": prop.get("title"),
        "address": prop.get("full_address") or prop.get("title"),
        "state": _named(prop.get("state")) or states.get(prop.get("ap_state_id")),
        "property_type": _named(prop.get("property_type")) or types.get(prop.get("ap_property_type_id")),
        "built_up": to_float(prop.get("built_up_size")),
        "built_up_unit": _named(prop.get("built_up_size_unit")),
        "land_area": to_float(prop.get("land_area_size")),
        "land_area_unit": _named(prop.get("land_area_size_unit")),
        "tenure": _named(prop.get("tenure")),
        "sold_price": to_float(record.get("auction_result_price")),
        "past_auction_dates": [a.get("auction_date") for a in prop.get("aps") or []],
    }


def normalise_detail(ap: dict, prop: dict, url: str) -> dict:
    history = []
    for entry in prop.get("aps") or []:
        history.append(
            {
                "id": entry.get("id"),
                "auction_date": entry.get("auction_date"),
                "auction_time": entry.get("auction_time"),
                "reference_number": entry.get("reference_number"),
                "reserved_price": to_float(entry.get("reserved_price")),
                "sold_price": to_float(entry.get("auction_result_price")),
                "bmv_percent": entry.get("bmv_percent") or 0,
                "venue": entry.get("auction_venue"),
                "deposit_percent": entry.get("deposit_percent"),
                "pos_url": absolute(entry.get("pos_file_path")),
                "is_current": entry.get("id") == ap.get("id"),
            }
        )
    history.sort(key=lambda row: row.get("auction_date") or "", reverse=True)

    deposit = None
    if ap.get("deposit_type_id") == 1 and ap.get("deposit_percent"):
        deposit = f"{ap['deposit_percent']}%"
    elif ap.get("deposit_amount"):
        deposit = to_float(ap.get("deposit_amount"))

    return {
        "id": ap.get("id"),
        "url": url,
        "reference_number": ap.get("reference_number"),
        "auction_date": ap.get("auction_date"),
        "auction_time": ap.get("auction_time"),
        "reserved_price": to_float(ap.get("reserved_price")),
        "market_value": to_float(prop.get("market_value")),
        "bmv_percent": ap.get("bmv_percent") or 0,
        "deposit": deposit,
        "listing_type": _named(ap.get("listing_type")),
        "auction_type": _named(ap.get("auction_type")),
        "auction_venue": _named(ap.get("ap_auction_venue")),
        "auctioneer": _named(ap.get("ap_auctioneer")),
        "plaintiff_assignee": _named(ap.get("plaintiff_assignee")),
        "lawyer": _named(ap.get("ap_lawyer")),
        "defendant_assignor": ap.get("defendant_assignor"),
        "open_for_registration": ap.get("open_for_bidder_registration"),
        "buy_it_price": to_float(ap.get("buy_it_price")),
        "pos_url": absolute(ap.get("pos_file_path")),
        "enotice_url": absolute(ap.get("enotice_file_path")),
        "eflyer_url": absolute(ap.get("eflyer_file_path")),
        "proxy_bid_price": to_float(ap.get("auction_result_price")),
        "property": {
            "title": prop.get("title"),
            "address": prop.get("full_address"),
            "type": _named(prop.get("property_type")),
            "state": _named(prop.get("state")),
            "tenure": _named(prop.get("tenure")),
            "built_up": to_float(prop.get("built_up_size")),
            "built_up_unit": _named(prop.get("built_up_size_unit")),
            "land_area": to_float(prop.get("land_area_size")),
            "land_area_unit": _named(prop.get("land_area_size_unit")),
            "bedrooms": prop.get("total_bedrooms"),
            "bathrooms": prop.get("total_bathrooms"),
            "parkings": prop.get("total_parkings"),
            "restriction": _named(prop.get("ap_restriction")),
            "photo": prop.get("primary_photo"),
        },
        "past_transactions": history,
        "subsale_transactions": prop.get("transacted_subsale_property_prices") or [],
    }


class BidNowClient:
    def __init__(self, http: HttpClient | None = None, cache_dir: str | os.PathLike | None = None):
        self.http = http or HttpClient()
        root = cache_dir or os.environ.get("BIDNOW_CACHE_DIR") or (Path.home() / ".cache" / "bidnow-cli")
        self._cache_file = Path(root) / "lookups.json"
        self._lookups: dict[str, Any] | None = None
        self.last_total: int | None = None

    # -- listings ---------------------------------------------------------
    def search(self, kind: str = "active", page: int = 1, **filters) -> dict:
        path = SEARCH_PATHS.get(kind)
        if not path:
            raise ValueError(f"unknown listing kind: {kind}")
        params = {k: v for k, v in filters.items() if v not in (None, "")}
        if kind == "past":
            # The auction-result page only applies its filters to the expired view.
            params.setdefault("listing", "expired")
            params.setdefault("sort", "desc_auction_date")
        if params.get("sort"):
            params["sort"] = SORT_KEYS.get(params["sort"], params["sort"])
        params["page"] = page
        html = self.http.get(BASE + path, params)
        blob = js_var(html, "aps")
        if blob is None:
            raise HttpError(f"no listing data found on {path} (page {page})")
        result = pagination(blob)
        self.last_total = result.get("total")
        states, types = self._maps()
        result["items"] = [normalise_item(row, states, types, kind) for row in result["items"]]
        return result

    def iter_items(
        self,
        kind: str = "active",
        limit: int | None = None,
        pages: int | None = None,
        **filters,
    ) -> Iterator[dict]:
        page = 1
        fetched = 0
        while True:
            result = self.search(kind, page=page, **filters)
            for item in result["items"]:
                yield item
                fetched += 1
                if limit and fetched >= limit:
                    return
            last_page = result.get("last_page") or page
            if page >= last_page or (pages and page >= pages):
                return
            page += 1

    # -- detail -----------------------------------------------------------
    def detail(self, target: str) -> dict:
        url = self._detail_url(target)
        html = self.http.get(url)
        ap = js_var(html, "ap")
        prop = js_var(html, "property")
        if not ap or not prop:
            raise NotFound(f"no auction detail found for {target}")
        canonical = f"{BASE}/auction-property/{prop.get('slug_title') or '_'}/{ap.get('id')}"
        return normalise_detail(ap, prop, canonical)

    @staticmethod
    def _detail_url(target: str) -> str:
        target = target.strip()
        if target.startswith("http://") or target.startswith("https://"):
            return target
        if target.isdigit():
            return f"{BASE}/auction-property/_/{target}"
        return f"{BASE}/auction-property/{target.lstrip('/')}"

    # -- files ------------------------------------------------------------
    @staticmethod
    def pos_files(detail: dict, include_history: bool = False) -> list[dict]:
        """POS entries for the current auction, optionally plus past rounds."""
        entries = []
        if detail.get("pos_url"):
            entries.append(
                {
                    "ap_id": detail.get("id"),
                    "reference": detail.get("reference_number"),
                    "auction_date": detail.get("auction_date"),
                    "url": detail["pos_url"],
                    "current": True,
                }
            )
        if include_history:
            for row in detail.get("past_transactions") or []:
                if row.get("pos_url") and not row.get("is_current"):
                    entries.append(
                        {
                            "ap_id": row.get("id"),
                            "reference": row.get("reference_number"),
                            "auction_date": row.get("auction_date"),
                            "url": row["pos_url"],
                            "current": False,
                        }
                    )
        return entries

    def download(self, url: str, directory: str | os.PathLike, filename: str, force: bool = False) -> tuple[Path, bool]:
        target = Path(directory) / filename
        if target.exists() and target.stat().st_size > 0 and not force:
            return target, False
        data = self.http.get_bytes(url)
        if b"%PDF" not in data[:1024]:
            raise HttpError(f"not a PDF: {url}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return target, True

    # -- lookups ----------------------------------------------------------
    def states(self, refresh: bool = False) -> dict:
        return self._lookup("states", "state", "state_id", refresh)

    def property_types(self, refresh: bool = False) -> dict:
        return self._lookup("property_types", "property_type", "property_type_id", refresh)

    def _maps(self) -> tuple[dict, dict]:
        return self.states(), self.property_types()

    def _lookup(self, key: str, endpoint: str, id_field: str, refresh: bool) -> dict:
        data = self._load_lookups(refresh)
        if key not in data:
            data[key] = self._fetch_lookup(endpoint, id_field)
            data["fetched_at"] = int(time.time())
            self._save_lookups(data)
        return {int(k): v for k, v in data[key].items()}

    def _fetch_lookup(self, endpoint: str, id_field: str) -> dict:
        found: dict[str, str] = {}
        for page in range(1, 11):
            payload = json.loads(
                self.http.get(f"{BASE}/select2/auction_property/{endpoint}", {"page": page})
            )
            for row in payload.get("results") or []:
                if row.get(id_field) is not None:
                    found[str(row[id_field])] = row.get("text")
            if not (payload.get("pagination") or {}).get("more"):
                break
        return found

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
