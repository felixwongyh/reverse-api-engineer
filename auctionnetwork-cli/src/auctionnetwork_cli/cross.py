"""One AuctionNetwork lot checked against every auctioneer we support, in one pass.

Each auctioneer has its own `find` signature and its own result keys, so the
adapters below only translate: the ranking itself is the shared `match.rank`
that each source already uses. A source that is blocked or errors is reported
as a row of its own — one bad site must not hide the other nine.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, Mapping

from .match import streets, tokens
from .ncm import SiteBlocked

Search = Callable[[object, str | None, dict, int], list[dict]]

# Tokens that appear in half the country's addresses; sharing only these says
# nothing about whether it is the same lot.
PLACES = {
    "CHERAS", "SELANGOR", "KUALA", "LUMPUR", "JOHOR", "PENANG", "PERAK", "KEDAH",
    "KELANTAN", "TERENGGANU", "PAHANG", "NEGERI", "SEMBILAN", "MELAKA", "SABAH",
    "SARAWAK", "PUTRAJAYA", "LABUAN", "MALAYSIA", "DARUL", "EHSAN", "BAHAGIAN",
}
GENERIC = {
    "RESIDENCE", "RESIDENCY", "RESIDENSI", "CONDOMINIUM", "CONDO", "APARTMENT",
    "PANGSAPURI", "RUMAH", "TAMAN", "BANDAR", "UNIT", "BLOCK", "LEVEL", "LOT",
    "SERVICE", "MEDIUM", "COST", "LOW", "BUNGALOW", "TERRACE", "TOWNHOUSE",
    "STUDIO", "OFFICE", "SHOP", "FLAT", "NO", "JALAN", "LORONG", "PERSIARAN",
}


@dataclass(frozen=True)
class Adapter:
    name: str
    label: str
    search: Search
    mode: str = "address"
    note: str = ""


def _address(client: object, address: str | None, lot: dict, limit: int) -> list[dict]:
    return client.find(address, limit=limit)


def _praise_event(client: object, address: str | None, lot: dict, limit: int) -> list[dict]:
    return client.match(lot.get("auction_date"), lot.get("auction_time"), limit=limit)


ADAPTERS: tuple[Adapter, ...] = (
    Adapter("arena", "Arena Auctioneers", _address),
    Adapter("heritage", "Heritage Auctioneers", _address),
    Adapter("pah", "Property Auction House", _address, note="eBid 场次"),
    Adapter("palma", "Palma Auction (BidNow)", _address),
    Adapter("vision", "Vision Skybidz", _address),
    Adapter("rajan", "Rajan Auctioneers", _address),
    Adapter("leong", "Leong Auctioneer", _address, note="POS 要向对方申请"),
    Adapter("ehsan", "Ehsan Auctioneers", _address),
    Adapter("ncm", "Ng Chan Mau & Co", _address, note="自家储备价 / 是否降过价"),
    Adapter("praise", "Praise Million", _praise_event, mode="event", note="按场次日期匹配，不是地址"),
)

NAMES = tuple(adapter.name for adapter in ADAPTERS)


def _first(entry: dict, *keys):
    for key in keys:
        value = entry.get(key)
        if value not in (None, "", 0, 0.0):
            return value
    return None


def strength(query: str | None, candidate: str | None) -> str:
    """`strong` when a street or project name is shared, `weak` when only the area is."""
    if not query or not candidate:
        return "weak"
    if streets(query) & streets(candidate):
        return "strong"
    distinctive = {
        token
        for token in tokens(query)
        if not token.startswith("PC") and not token.isdigit()
    } - PLACES - GENERIC
    shared = distinctive & (tokens(candidate) - PLACES - GENERIC)
    return "strong" if shared else "weak"


def hit(source: str, entry: dict, query: str | None = None) -> dict:
    when = _first(entry, "auction_when", "auction_date")
    if not when and (entry.get("auction_date") or entry.get("auction_time")):
        when = " ".join(
            part for part in (entry.get("auction_date"), entry.get("auction_time")) if part
        )
    return {
        "source": source,
        "score": round(float(entry.get("score") or 0.0), 3),
        "ref": _first(entry, "ref", "reference", "id", "slug", "property_id"),
        "title": _first(entry, "title", "name", "event"),
        "address": _first(entry, "address", "match_text"),
        "price": _first(entry, "reserve_price", "reserved_price", "price", "reserve"),
        "when": when,
        "bank": _first(entry, "bank", "plaintiff", "assignee"),
        "url": _first(entry, "url", "link", "portal_url"),
        "strength": strength(query, _first(entry, "address", "match_text")),
    }


def _status(exc: Exception) -> tuple[str, str]:
    if isinstance(exc, SiteBlocked):
        return "blocked", str(exc)
    return "error", f"{type(exc).__name__}: {exc}"


def run(
    clients: Mapping[str, object],
    lot: dict,
    limit: int = 2,
    only: tuple[str, ...] | None = None,
    strict: bool = False,
) -> list[dict]:
    address = lot.get("address")
    rows = []
    for adapter in ADAPTERS:
        if only and adapter.name not in only:
            continue
        client = clients.get(adapter.name)
        if client is None:
            continue
        started = time.monotonic()
        try:
            entries = adapter.search(client, address, lot, limit) or []
        except Exception as exc:  # one blocked site must not stop the sweep
            status, message = _status(exc)
            rows.append(
                {
                    "source": adapter.name,
                    "label": adapter.label,
                    "mode": adapter.mode,
                    "note": adapter.note,
                    "status": status,
                    "error": message,
                    "seconds": round(time.monotonic() - started, 2),
                    "hits": [],
                }
            )
            continue
        hits = [hit(adapter.name, entry, address) for entry in entries]
        if adapter.mode == "event":
            # matched on the auction date, so there is no address to compare
            for item in hits:
                item["strength"] = "strong"
        if strict:
            hits = [item for item in hits if item["strength"] == "strong"]
        hits.sort(key=lambda item: (item["strength"] != "strong", -item["score"]))
        rows.append(
            {
                "source": adapter.name,
                "label": adapter.label,
                "mode": adapter.mode,
                "note": adapter.note,
                "status": "ok" if hits else "empty",
                "error": None,
                "seconds": round(time.monotonic() - started, 2),
                "hits": hits,
            }
        )
    return rows


MARKS = {"ok": "✅", "empty": "·", "blocked": "⛔", "error": "⚠️"}


def render(rows: list[dict], lot: dict, esc: Callable[[object], str] = str) -> list[str]:
    """Plain lines shared by the CLI and the bot (`esc` escapes for HTML there)."""
    lines = [
        f"{esc(lot.get('address') or lot.get('title') or '-')}",
        f"AN 储备价 {('RM ' + format(round(lot['reserved_price']), ',')) if lot.get('reserved_price') else '-'}"
        f" · 拍卖 {(' '.join(part for part in (lot.get('auction_date'), lot.get('auction_time')) if part)) or '-'}",
        "",
    ]
    for row in rows:
        head = f"{MARKS[row['status']]} {row['source']}  {row['label']}"
        if row["status"] == "empty":
            lines.append(f"{head} — 无匹配")
            continue
        if row["status"] in ("blocked", "error"):
            lines.append(f"{head} — {esc(row['error'])}")
            continue
        for entry in row["hits"]:
            weak = "?" if entry["strength"] == "weak" else ""
            price = f"RM {format(round(entry['price']), ',')}" if entry.get("price") else "-"
            lines.append(head)
            lines.append(f"   [{entry['score']:.2f}{weak}] {esc(entry.get('ref') or '-')}  {price}")
            if entry.get("address"):
                lines.append(f"   {esc(entry['address'])}")
            detail = " · ".join(part for part in (entry.get("when"), entry.get("bank")) if part)
            if detail:
                lines.append(f"   {esc(detail)}")
            if entry.get("url"):
                lines.append(f"   {esc(entry['url'])}")
        if row["note"]:
            lines.append(f"   ({esc(row['note'])})")
    stats = summary(rows)
    lines += [
        "",
        f"{stats['checked']} 个来源：{stats['matched']} 有命中 / {stats['empty']} 无匹配 / "
        f"{stats['blocked']} 被挡 / {stats['errors']} 出错，共 {stats['hits']} 条"
        f"（强 {stats['strong']} / 弱 {stats['weak']}）",
    ]
    return lines


def summary(rows: list[dict]) -> dict:
    return {
        "checked": len(rows),
        "matched": sum(1 for row in rows if row["status"] == "ok"),
        "empty": sum(1 for row in rows if row["status"] == "empty"),
        "blocked": sum(1 for row in rows if row["status"] == "blocked"),
        "errors": sum(1 for row in rows if row["status"] == "error"),
        "hits": sum(len(row["hits"]) for row in rows),
        "strong": sum(1 for row in rows for item in row["hits"] if item["strength"] == "strong"),
        "weak": sum(1 for row in rows for item in row["hits"] if item["strength"] == "weak"),
    }
