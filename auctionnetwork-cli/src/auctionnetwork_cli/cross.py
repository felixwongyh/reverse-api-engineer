"""One AuctionNetwork lot checked against every auctioneer we support, in one pass.

Each auctioneer has its own `find` signature and its own result keys, so the
adapters below only translate: the ranking itself is the shared `match.rank`
that each source already uses. A source that is blocked or errors is reported
as a row of its own — one bad site must not hide the other nine.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Callable, Mapping

from .match import street_parts, streets, tokens
from .ncm import SiteBlocked

Search = Callable[[object, str | None, dict, int], list[dict]]

# Tokens that appear in half the country's addresses; sharing only these says
# nothing about whether it is the same lot.
PLACES = {
    "CHERAS", "SELANGOR", "KUALA", "LUMPUR", "JOHOR", "PENANG", "PERAK", "KEDAH",
    "KELANTAN", "TERENGGANU", "PAHANG", "NEGERI", "SEMBILAN", "MELAKA", "SABAH",
    "SARAWAK", "PUTRAJAYA", "LABUAN", "MALAYSIA", "DARUL", "EHSAN", "BAHAGIAN",
    # city and district names: sharing "Kota Kinabalu" says nothing about the lot
    "KOTA", "KINABALU", "BAHRU", "BHARU", "IPOH", "PINANG", "PULAU", "SHAH",
    "ALAM", "PETALING", "JAYA", "KLANG", "SEREMBAN", "KUANTAN", "SANDAKAN",
    "TAWAU", "LAHAD", "DATU", "PENAMPANG", "PAPAR", "SEPANG", "CYBERJAYA",
    "SELAYANG", "AMPANG", "PUCHONG", "SUBANG", "DAMANSARA", "GOMBAK", "SETAPAK",
    "SENTUL", "BANGSAR", "SEGAMBUT", "WANGSA", "MAJU", "KEPONG", "RAWANG",
    "KAJANG", "SEMENYIH", "BANGI", "NILAI", "SERDANG", "SALAK", "TINGGI",
    "DENGKIL", "BANTING", "KAPAR", "MERU", "KELANG", "JINJANG", "SUNGAI",
    "PETANI", "ALOR", "SETAR", "KANGAR", "TEMERLOH", "BENTONG", "RAUB", "LIPIS",
    "JERANTUT", "DUNGUN", "KEMAMAN", "PASIR", "GUDANG", "PAHAT", "MUAR",
    "KLUANG", "SEGAMAT", "KULAI", "SKUDAI", "PATAH", "SENAI", "DESARU",
    "MERSING", "PONTIAN", "TANGKAK", "LEDANG", "TAMPIN", "JELEBU", "JEMPOL",
    "REMBAU", "DICKSON", "PEKAN", "ROMPIN", "MARAN", "INANAM", "SEPANG",
    "BUKIT", "MUTIARA", "DAMAI", "JALIL", "BUKIT", "JALAN", "CHERAS",
}
GENERIC = {
    "RESIDENCE", "RESIDENCY", "RESIDENSI", "CONDOMINIUM", "CONDO", "APARTMENT",
    "PANGSAPURI", "RUMAH", "TAMAN", "BANDAR", "UNIT", "BLOCK", "LEVEL", "LOT",
    "SERVICE", "MEDIUM", "COST", "LOW", "BUNGALOW", "TERRACE", "TOWNHOUSE",
    "STUDIO", "OFFICE", "SHOP", "FLAT", "NO", "JALAN", "LORONG", "PERSIARAN",
    "PHASE", "FASA", "TERES", "TINGKAT", "TENGAH", "BLOK", "ARAS", "GERAN",
    "PENTADBIR", "KEDAI", "PEJABAT", "RUANG", "BINAAN", "TANAH",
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


# Unit numbers: A-20-22, MK3-30-06, B-13A-03A. Dates and prices never look like this.
UNIT_PATTERN = re.compile(r"\b(?:[A-Z]{1,4}\d{0,3}|\d{1,3})(?:-\d{1,4}[A-Z]?){2,3}\b")


def units(value: str | None) -> set[str]:
    return set(UNIT_PATTERN.findall((value or "").upper()))


def _project(value: str | None) -> set[str]:
    """The words that name *this* property: no roads, no towns, no "condominium"."""
    road_names = {name for name, _ in street_parts(value)}
    return {
        token
        for token in tokens(value)
        if not token.startswith("PC") and not token.isdigit()
    } - PLACES - GENERIC - road_names


def strength(query: str | None, candidate: str | None) -> str:
    """`strong` = same project, `road` = only the same street, `weak` = only the area.

    Sharing a road is not enough: two taman off Jalan Tuaran are different lots,
    and treating them as the same is how a cross-check starts lying.
    """
    if not query or not candidate:
        return "weak"
    if _project(query) & _project(candidate):
        return "strong"
    if streets(query) & streets(candidate):
        return "road"
    return "weak"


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
        "units": sorted(units(_first(entry, "address", "match_text"))),
        "pos_url": entry.get("pos_url"),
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
        wanted = units(address)
        for item in hits:
            found = set(item["units"])
            if wanted and found:
                item["unit"] = "same" if wanted & found else "different"
            else:
                item["unit"] = None
        if strict:
            hits = [item for item in hits if item["strength"] == "strong"]
        hits.sort(
            key=lambda item: (
                ORDER[item["strength"]],
                item["unit"] != "same",
                -item["score"],
            )
        )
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
ORDER = {"strong": 0, "road": 1, "weak": 2}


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
            weak = entry["strength"] != "strong"
            mark = "❓" if weak else MARKS[row["status"]]
            price = f"RM {format(round(entry['price']), ',')}" if entry.get("price") else "-"
            lines.append(f"{mark} {row['source']}  {row['label']}")
            flag = "?" if weak else ""
            lines.append(f"   [{entry['score']:.2f}{flag}] {esc(entry.get('ref') or '-')}  {price}")
            if entry.get("address"):
                lines.append(f"   {esc(entry['address'])}")
            if entry.get("unit") == "different":
                lines.append("   ⚠ 同一楼盘但单位号不同：不是这套")
            detail = " · ".join(part for part in (entry.get("when"), entry.get("bank")) if part)
            if detail:
                lines.append(f"   {esc(detail)}")
            if entry.get("pos_url"):
                lines.append(f"   📄 POS {esc(entry['pos_url'])}")
            if entry.get("url"):
                lines.append(f"   {esc(entry['url'])}")
        if row["note"]:
            lines.append(f"   ({esc(row['note'])})")
    stats = summary(rows)
    lines += [
        "",
        f"{stats['checked']} 个来源：{stats['matched']} 有命中 / {stats['empty']} 无匹配 / "
        f"{stats['blocked']} 被挡 / {stats['errors']} 出错，共 {stats['hits']} 条"
        f"（强 {stats['strong']} / 同路 {stats['road']} / 同区 {stats['weak']}）",
    ]
    if stats["road"] or stats["weak"]:
        lines.append("❓ = 只是同一条路或同一个区，可能是别的单位：点开链接自己核一下门牌。")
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
        "road": sum(1 for row in rows for item in row["hits"] if item["strength"] == "road"),
        "weak": sum(1 for row in rows for item in row["hits"] if item["strength"] == "weak"),
    }
