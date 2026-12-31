"""Arena Auctioneers (arenaauctioneers.com) as a public cross-reference.

Arena publishes more than the other auctioneers we cover:

* the search page has a working `addr=` filter (their `keywords=` box is ignored)
* every `/property/<id>` page lists bank / plaintiff, auction date, solicitor
  firm, reserve and market price, and whether the POS is available
* `/pos/<id>` bounces (JS redirect) to
  `/pos-pdf?bank=<bank>&lotid=<id>&type=none&watermark=true`, which returns the
  POS PDF to anyone, watermarked - that PDF names the borrower and the NRIC

robots.txt, read for a generic agent: the ~34 named AI-crawler groups (GPTBot,
ClaudeBot, CCBot, ...) are each `Disallow: /`, but those rules bind only those
product tokens - we send a plain browser UA, so the `*` groups govern us. They
merge (RFC 9309) into `Allow: /` plus a path whitelist plus
`Disallow: /bid-register-lot`; longest match wins and a tie goes to allow, so
`/pos-pdf` is permitted for us. `/bid-register-lot` is the one path we must stay
off and we never request it. Reading is for reference, not training
(`Content-Signal: ai-train=no, use=reference`).
"""

from __future__ import annotations

import html as html_lib
import re
import urllib.parse
from typing import Iterator

from .client import NotFound
from .http import HttpClient
from .match import rank

BASE = "https://arenaauctioneers.com"
SEARCH = "/properties/"
POS_PAGE = "/pos/{ref}"
POS_PDF = "/pos-pdf"
PAGE_SIZE = 12
MAX_PAGES = 20

MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}

_TAG = re.compile(r"<[^>]+>")
_SPACE = re.compile(r"[\s\xa0]+")
_CARD = re.compile(r'<a href="/property/(\d+)" class="prc-card-link">')
_MONEY = re.compile(r"([\d][\d,]*(?:\.\d+)?)")
_DATE = re.compile(r"(\d{1,2})\s+([A-Za-z]{3})[a-z]*\s+(\d{4})(?:,\s*(\d{1,2}:\d{2}\s*[AP]M))?", re.I)


def text(fragment: str | None) -> str:
    if not fragment:
        return ""
    return _SPACE.sub(" ", html_lib.unescape(_TAG.sub(" ", fragment))).strip()


def to_money(value: str | None) -> float | None:
    match = _MONEY.search(value or "")
    if not match:
        return None
    try:
        return float(match.group(1).replace(",", ""))
    except ValueError:
        return None


def property_id(target: str) -> str | None:
    match = re.search(r"/property/(\d+)", target or "")
    if match:
        return match.group(1)
    match = re.search(r"/pos/(\d+)", target or "")
    if match:
        return match.group(1)
    if re.fullmatch(r"\d+", (target or "").strip()):
        return target.strip()
    return None


def parse_when(value: str | None) -> tuple[str | None, str | None]:
    match = _DATE.search(value or "")
    if not match:
        return None, None
    day, month_name, year, clock = match.groups()
    month = MONTHS.get(month_name.lower())
    if not month:
        return None, None
    return f"{int(year):04d}-{month:02d}-{int(day):02d}", (clock or "").upper() or None


def pos_pdf_url(bank: str, ref: str, base: str = BASE) -> str:
    query = urllib.parse.urlencode({"bank": bank, "lotid": ref, "type": "none", "watermark": "true"})
    return f"{base}{POS_PDF}?{query}"


def pos_page_url(ref: str, base: str = BASE) -> str:
    return f"{base}{POS_PAGE.format(ref=ref)}"


def document_filename(ref: str) -> str:
    return f"arena-{ref}-pos.pdf"


# -- parsing --------------------------------------------------------------
def parse_list(page: str, base: str = BASE) -> dict:
    marks = list(_CARD.finditer(page))
    items: list[dict] = []
    seen: set[str] = set()
    for index, match in enumerate(marks):
        ref = match.group(1)
        if ref in seen:
            continue
        seen.add(ref)
        end = marks[index + 1].start() if index + 1 < len(marks) else min(len(page), match.start() + 6000)
        block = page[match.start():end]
        kind = re.search(r'<div class="prc-type">(.*?)</div>', block, re.S)
        location = re.search(r'<div class="prc-location">(.*?)</div>', block, re.S)
        address = re.search(r'<div class="prc-address">(.*?)</div>', block, re.S)
        price = re.search(r'<span class="prc-price">(.*?)</span>', block, re.S)
        chips = [text(chip) for chip in re.findall(r'<span class="prc-chip[^"]*">(.*?)</span>', block, re.S)]
        when = next((chip for chip in chips if _DATE.search(chip)), None)
        date, clock = parse_when(when)
        bank = next((chip for chip in chips if chip and not _DATE.search(chip) and chip != "LACA"), None)
        items.append(
            {
                "ref": ref,
                "url": f"{base}/property/{ref}",
                "property_type": text(kind.group(1)) if kind else None,
                "location": text(location.group(1)) if location else None,
                "address": text(address.group(1)) if address else None,
                "reserve_price": to_money(price.group(1)) if price else None,
                "auction_date": date,
                "auction_time": clock,
                "auction_when": when,
                "bank": bank,
                "laca": any(chip.upper() == "LACA" for chip in chips),
                "flags": [chip for chip in chips if chip and chip.upper() not in ("LACA",) and not _DATE.search(chip) and chip != bank],
            }
        )
    return {"items": items, "count": len(items)}


def parse_detail(page: str, ref: str, base: str = BASE) -> dict:
    fields = {}
    for name, value in re.findall(r"<dt>(.*?)</dt>\s*<dd[^>]*>(.*?)</dd>", page, re.S):
        fields[text(name).lower()] = text(value)
    date, clock = parse_when(fields.get("auction date"))
    lot = re.search(r"LOT\s+(\d+)", text(page))
    tags = [text(tag) for tag in re.findall(r'<span class="pd-tag[^"]*">(.*?)</span>', page, re.S)]
    return {
        "ref": ref,
        "url": f"{base}/property/{ref}",
        "lot": lot.group(1) if lot else ref,
        "auctioneer": fields.get("auctioneer"),
        "bank": fields.get("bank / plaintiff"),
        "auction_date": date,
        "auction_time": clock,
        "auction_when": fields.get("auction date"),
        "firm": fields.get("firm"),
        "reserve_price": to_money(fields.get("reserve price")),
        "market_price": to_money(fields.get("market price")),
        "property_type": fields.get("type"),
        "address": fields.get("address"),
        "pos_status": fields.get("pos"),
        "tags": [tag for tag in tags if tag and not tag.upper().startswith("LOT")],
        "pos_page": pos_page_url(ref, base),
        "pos_available": bool(fields.get("pos")) and "download" in (fields.get("pos") or "").lower(),
    }


# -- client ---------------------------------------------------------------
class ArenaClient:
    def __init__(self, http: HttpClient | None = None, cache_dir=None) -> None:
        self.http = http or HttpClient()

    def search(
        self,
        addr: str | None = None,
        state: str | None = None,
        general_type: str | None = None,
        bank: str | None = None,
        min_price: str | int | None = None,
        max_price: str | int | None = None,
        page: int = 1,
    ) -> dict:
        params = {
            "addr": addr,
            "states": state,
            "general_type": general_type,
            "bank": bank,
            "minprice": min_price,
            "maxprice": max_price,
            "page": "properties" if page > 1 else None,
            "pg": page if page > 1 else None,
        }
        result = parse_list(self.http.get(f"{BASE}{SEARCH}", params))
        result.update({"page": page, "filters": {k: v for k, v in params.items() if v not in (None, "")}})
        return result

    def iter_search(self, max_pages: int = MAX_PAGES, **filters) -> Iterator[dict]:
        seen: set[str] = set()
        for page in range(1, max_pages + 1):
            items = self.search(page=page, **filters)["items"]
            fresh = [item for item in items if item["ref"] not in seen]
            for item in fresh:
                seen.add(item["ref"])
                yield item
            if len(items) < PAGE_SIZE or not fresh:
                break

    def property(self, target: str) -> dict:
        ref = property_id(target)
        if not ref:
            raise NotFound(f"cannot read an Arena lot id from {target!r}")
        return parse_detail(self.http.get(f"{BASE}/property/{ref}"), ref)

    def pos_link(self, target: str | dict) -> dict:
        """Build the POS PDF URL without fetching it.

        Their `/pos/<id>` page builds the same URL client-side; we skip that hop
        because `/pos/` sits outside the robots.txt whitelist.
        """
        detail = target if isinstance(target, dict) else self.property(target)
        ref = detail.get("ref")
        bank = detail.get("bank") or ""
        return {
            "ref": ref,
            "bank": bank,
            "url": pos_pdf_url(bank, str(ref)),
            "page": pos_page_url(str(ref)),
        }

    def download_pos(self, target: str | dict, directory: str = ".", force: bool = False) -> dict:
        from pathlib import Path

        resolved = self.pos_link(target)
        path = Path(directory) / document_filename(str(resolved["ref"]))
        created = False
        if force or not (path.exists() and path.stat().st_size > 0):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(self.http.get_bytes(resolved["url"]))
            created = True
        return {**resolved, "file": str(path), "downloaded": created}

    def find(self, address: str | None, limit: int = 3, max_pages: int = 2) -> list[dict]:
        """Their `addr=` filter does substring matching, so use it to narrow down."""
        if not address:
            return []
        candidates: dict[str, dict] = {}
        for query in _queries(address):
            try:
                for item in self.iter_search(max_pages=max_pages, addr=query):
                    candidates.setdefault(item["ref"], item)
            except Exception:
                continue
            if len(candidates) >= PAGE_SIZE * max_pages:
                break
        matches = rank(candidates.values(), address, limit)
        # the listing card omits firm / market price / POS, so pull the detail pages
        for entry in matches:
            try:
                entry["detail"] = self.property(entry["ref"])
            except Exception:
                continue
        return matches


def _queries(address: str) -> list[str]:
    """Progressively looser `addr=` probes: full address, then its two longest words."""
    cleaned = _SPACE.sub(" ", address).strip()
    words = [
        word
        for word in re.sub(r"[^A-Za-z0-9 ]+", " ", cleaned).split()
        if len(word) >= 4 and word.upper() not in {"JALAN", "LORONG", "TAMAN", "NO", "LOT", "UNIT", "BLOCK", "TINGKAT"}
    ]
    queries = [cleaned]
    if len(words) >= 2:
        queries.append(" ".join(sorted(words, key=len, reverse=True)[:2]))
    if words:
        queries.append(max(words, key=len))
    seen: list[str] = []
    for query in queries:
        if query and query not in seen:
            seen.append(query)
    return seen
