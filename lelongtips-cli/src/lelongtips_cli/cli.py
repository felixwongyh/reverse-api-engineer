"""Command line interface: lelongtips search / show / lookups."""

from __future__ import annotations

import argparse
import csv
import json
import sys

from . import client as api
from .http import HttpError


def money(value: float | None) -> str:
    if value is None:
        return "-"
    return f"RM{value:,.0f}"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="lelongtips", description="LelongTips auction properties from the terminal.")
    parser.add_argument("--cookie", help="session cookie copied from your browser (or set LELONGTIPS_COOKIE)")
    sub = parser.add_subparsers(dest="command", required=True)

    search = sub.add_parser("search", help="search auction listings")
    search.add_argument("-k", "--keyword")
    search.add_argument("-s", "--state", help="state name, e.g. Selangor (or 'KL+Sel')")
    search.add_argument("-t", "--type", action="append", dest="property_type", help="property type name or id, repeatable")
    search.add_argument("--min-price", type=int)
    search.add_argument("--max-price", type=int)
    search.add_argument("--min-size", type=int, help="built-up sq.ft")
    search.add_argument("--max-size", type=int)
    search.add_argument("--bank", help="bank code, e.g. MBB, CIMB, PBB")
    search.add_argument("--case", choices=["title", "laca"], help="auction type: title or laca")
    search.add_argument("--listing-type", type=int, choices=[1, 2, 3, 4], help="1 auction, 2 private treaty (bank), 3 tender, 4 private treaty (owner)")
    search.add_argument("--status", choices=["upcoming", "past", "all"], default="upcoming")
    search.add_argument("--sort", choices=list(api.SORTS), default="recent")
    search.add_argument("--page", type=int, default=1)
    search.add_argument("-n", "--limit", type=int, default=20)
    search.add_argument("--json", action="store_true")
    search.add_argument("--csv", action="store_true")

    show = sub.add_parser("show", help="show one property (url or token)")
    show.add_argument("target")
    show.add_argument("--json", action="store_true")

    history = sub.add_parser("history", help="rebuild a property's auction timeline (past + upcoming)")
    history.add_argument("target", help="property URL, or an address keyword")
    history.add_argument("--pages", type=int, default=3, help="pages per status to scan (12 listings each)")
    history.add_argument("--json", action="store_true")

    sub.add_parser("lookups", help="print the states, property types and sort keys")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    client = api.LelongTipsClient(cookie=args.cookie)

    try:
        if args.command == "lookups":
            print("states:  " + ", ".join(api.STATES))
            print("types:   " + ", ".join(f"{i}={name}" for i, name in api.TYPES.items()))
            print("sorts:   " + ", ".join(api.SORTS))
            return 0
        if args.command == "history":
            result = client.history(args.target, pages=args.pages)
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            else:
                print(render_history(result))
            return 0
        if args.command == "show":
            detail = client.detail(args.target)
            if args.json:
                print(json.dumps(detail, ensure_ascii=False, indent=2))
            else:
                print(render_detail(detail))
            return 0
        return run_search(client, args)
    except (HttpError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def run_search(client: api.LelongTipsClient, args) -> int:
    filters = {
        "keyword": args.keyword,
        "state": args.state,
        "property_type": args.property_type,
        "min_price": args.min_price,
        "max_price": args.max_price,
        "min_size": args.min_size,
        "max_size": args.max_size,
        "bank": args.bank,
        "case": args.case,
        "listing_type": args.listing_type,
        "sort": args.sort,
        "status": args.status,
    }
    result = client.search(page=args.page, **filters)
    items = result["items"][: args.limit]

    if args.json:
        print(json.dumps({**result, "items": items}, ensure_ascii=False, indent=2))
        return 0
    if args.csv:
        writer = csv.DictWriter(sys.stdout, fieldnames=list(items[0].keys()) if items else ["id"])
        writer.writeheader()
        writer.writerows(items)
        return 0

    print(f"page {result['page']}/{result['last_page']} · about {result['total']:,} listings")
    if result.get("masked"):
        print("note: prices are masked because no session cookie was supplied (set LELONGTIPS_COOKIE)")
    print(render_table(items))
    return 0


def render_table(items: list[dict]) -> str:
    if not items:
        return "no results"
    rows = []
    for item in items:
        rows.append(
            [
                item.get("id") or "-",
                money(item.get("price")),
                item.get("auction_date") or "-",
                (item.get("property_type") or "-")[:22],
                (item.get("built_up") or item.get("land_area") or "-").replace(" sq.ft", ""),
                (item.get("title") or "")[:52],
            ]
        )
    header = ["ID", "PRICE", "DATE", "TYPE", "SQFT", "ADDRESS"]
    widths = [max(len(str(row[i])) for row in [header] + rows) for i in range(len(header))]
    lines = ["  ".join(str(cell).ljust(widths[i]) for i, cell in enumerate(header)).rstrip()]
    lines.append("  ".join("-" * width for width in widths))
    for row in rows:
        lines.append("  ".join(str(cell).ljust(widths[i]) for i, cell in enumerate(row)).rstrip())
    return "\n".join(lines)


def render_history(result: dict) -> str:
    timeline = result.get("timeline") or []
    header = result.get("address") or result.get("keyword") or ""
    lines = [f"历史轮次 · {header}", f"找到 {len(timeline)} 轮（关键词：{result.get('keyword') or '-'}）", ""]
    if not timeline:
        return "\n".join(lines + ["没有匹配的轮次，换个地址关键词再试。"])
    lines.append("DATE        PRICE        CHANGE     STATUS    ID")
    previous = None
    for row in timeline:
        price = row.get("price")
        change = "-"
        if previous and price and previous:
            delta = (price - previous) / previous * 100
            change = f"{delta:+.0f}%"
        lines.append(
            f"{(row.get('auction_date') or '-'):<11} {money(price):<12} {change:<10} "
            f"{(row.get('status') or '-'):<9} {row.get('id') or '-'}"
        )
        if price:
            previous = price
    return "\n".join(lines)


def render_detail(detail: dict) -> str:
    lines = [
        f"#{detail.get('id')} · {detail.get('property_type') or '-'}",
        detail.get("address") or "",
        "",
        f"auction   {detail.get('auction_date') or '-'} {detail.get('auction_time') or ''}".rstrip(),
        f"price     {money(detail.get('price'))}" + ("  (masked)" if detail.get("price_masked") else ""),
    ]
    if detail.get("past_price"):
        lines.append(f"past      {money(detail['past_price'])} ({detail.get('past_price_date') or '-'})")
    if detail.get("reduced_percent"):
        lines.append(f"reduced   {detail['reduced_percent']} ({money(detail.get('reduced_amount'))})")
    for label, key in (("built-up", "built_up"), ("land", "land_area"), ("tenure", "tenure"), ("deposit", "deposit")):
        if detail.get(key):
            lines.append(f"{label:<9} {detail[key]}")
    if detail.get("badges"):
        lines.append("badges    " + " · ".join(detail["badges"]))
    if detail.get("locked_fields"):
        lines.append("locked    " + ", ".join(detail["locked_fields"]) + " (needs a premium account)")
    if detail.get("pos_request_only"):
        lines.append("pos       only via the 'Request E-POS' form on the site")
    lines.append("url       " + (detail.get("url") or ""))
    return "\n".join(lines)
