"""Command line interface for bidnow-cli."""

from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import sys
from typing import Any, Iterable

from .client import SORT_KEYS, BidNowClient, NotFound, pos_filename
from .http import HttpClient, HttpError

ITEM_COLUMNS = [
    ("id", "ID", 8),
    ("auction_date", "DATE", 10),
    ("auction_time", "TIME", 9),
    ("reserved_price", "RESERVE (RM)", 13),
    ("bmv_percent", "BMV %", 6),
    ("property_type", "PROPERTY TYPE", 26),
    ("state", "STATE", 14),
    ("address", "ADDRESS", 40),
]

PAST_COLUMNS = ITEM_COLUMNS[:4] + [("sold_price", "SOLD (RM)", 13)] + ITEM_COLUMNS[4:]


def money(value: Any) -> str:
    if value is None:
        return "-"
    return f"{value:,.0f}"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bidnow",
        description="BidNow.my auction properties and past auction transactions.",
    )
    sub = parser.add_subparsers(dest="command")

    def add_common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--keyword", help="search by location or property name")
        p.add_argument("--state", help="state name, e.g. Selangor")
        p.add_argument("--type", dest="property_type", help="property type, e.g. 'Flat House'")
        p.add_argument("--min-price", help="minimum reserve price (RM)")
        p.add_argument("--max-price", help="maximum reserve price (RM)")
        p.add_argument("--auction-date", help="auction date filter, YYYY-MM-DD")
        p.add_argument("--auction-type", help="LACA / Non-LACA / JomBid / TENDER CASE")
        p.add_argument("--listing-type", help="e.g. 'Bank Auction'")
        p.add_argument("--sort", choices=sorted(SORT_KEYS), help="result order")
        p.add_argument("--limit", type=int, help="stop after N results")
        p.add_argument("--pages", type=int, help="stop after N result pages")
        p.add_argument("--json", action="store_true", help="print JSON instead of a table")
        p.add_argument("--csv", action="store_true", help="print CSV instead of a table")
        p.add_argument("--delay", type=float, default=0.4, help="seconds between requests (default 0.4)")
        p.add_argument("--timeout", type=float, default=30.0, help="request timeout in seconds")
        p.add_argument("--cookie", default=os.environ.get("BIDNOW_COOKIE"), help="optional Cookie header")
        p.add_argument("--refresh-lookups", action="store_true", help="ignore cached state/type lookups")
        p.add_argument("--download-pos", metavar="DIR", help="download each result's POS PDF into DIR")

    for name, help_text in (("active", "list live auction properties"),
                            ("past", "list past / expired auction properties")):
        p = sub.add_parser(name, help=help_text)
        add_common(p)

    show = sub.add_parser("show", help="show one auction with its past auction transactions")
    show.add_argument("target", help="auction URL, auction id, or slug/id")
    show.add_argument("--json", action="store_true", help="print JSON")
    show.add_argument("--delay", type=float, default=0.4)
    show.add_argument("--timeout", type=float, default=30.0)
    show.add_argument("--cookie", default=os.environ.get("BIDNOW_COOKIE"))

    history = sub.add_parser("history", help="show only the past auction transactions")
    history.add_argument("target", help="auction URL, auction id, or slug/id")
    history.add_argument("--json", action="store_true")
    history.add_argument("--delay", type=float, default=0.4)
    history.add_argument("--timeout", type=float, default=30.0)
    history.add_argument("--cookie", default=os.environ.get("BIDNOW_COOKIE"))

    pos = sub.add_parser("pos", help="download the POS (Proclamation of Sale) PDF")
    pos.add_argument("target", help="auction URL, auction id, or slug/id")
    pos.add_argument("-o", "--out", default=".", help="directory for the PDF (default: current directory)")
    pos.add_argument("--all", action="store_true", help="also download POS files of past auction rounds")
    pos.add_argument("--force", action="store_true", help="overwrite an existing file")
    pos.add_argument("--json", action="store_true")
    pos.add_argument("--delay", type=float, default=0.4)
    pos.add_argument("--timeout", type=float, default=30.0)
    pos.add_argument("--cookie", default=os.environ.get("BIDNOW_COOKIE"))

    lookups = sub.add_parser("lookups", help="print valid state and property type values")
    lookups.add_argument("--json", action="store_true")
    lookups.add_argument("--refresh", action="store_true")
    lookups.add_argument("--timeout", type=float, default=30.0)
    lookups.add_argument("--cookie", default=os.environ.get("BIDNOW_COOKIE"))

    return parser


def make_client(args: argparse.Namespace, cache_dir: str | None = None) -> BidNowClient:
    http = HttpClient(cookie=args.cookie, timeout=args.timeout, delay=getattr(args, "delay", 0.4))
    return BidNowClient(http=http, cache_dir=cache_dir)


def filters_from(args: argparse.Namespace) -> dict:
    return {
        "property_title": args.keyword,
        "state": args.state,
        "property_type": args.property_type,
        "price_min": args.min_price,
        "price_max": args.max_price,
        "auction_date": args.auction_date,
        "auction_type": args.auction_type,
        "listing_type": args.listing_type,
        "sort": args.sort,
    }


def render_table(columns: list[tuple], rows: list[dict], width: int | None = None) -> str:
    width = width or shutil.get_terminal_size((140, 24)).columns
    headers = [header for _, header, _ in columns]
    cells: list[list[str]] = []
    for row in rows:
        line = []
        for key, _, _ in columns:
            value = row.get(key)
            if key.endswith("price") or key in ("reserved_price", "sold_price"):
                line.append(money(value))
            elif value is None:
                line.append("-")
            else:
                line.append(str(value))
        cells.append(line)

    widths = [len(h) for h in headers]
    for line in cells:
        for i, value in enumerate(line):
            widths[i] = max(widths[i], min(len(value), columns[i][2]))

    # Give leftover terminal width to the last column (usually the address).
    used = sum(widths) + 2 * (len(widths) - 1)
    widths[-1] = max(12, widths[-1] + (width - used))

    def clip(value: str, limit: int) -> str:
        return value if len(value) <= limit else value[: max(0, limit - 1)] + "…"

    out = ["  ".join(h.ljust(widths[i]) for i, h in enumerate(headers)).rstrip()]
    out.append("  ".join("-" * w for w in widths))
    for line in cells:
        out.append("  ".join(clip(v, widths[i]).ljust(widths[i]) for i, v in enumerate(line)).rstrip())
    return "\n".join(out)


def emit(items: list[dict], args: argparse.Namespace, columns: list[tuple], total: int | None = None) -> None:
    if args.json:
        print(json.dumps(items, indent=2, ensure_ascii=False))
        return
    if args.csv:
        flat = [flatten(item) for item in items]
        writer = csv.DictWriter(sys.stdout, fieldnames=list(flat[0].keys()) if flat else [])
        writer.writeheader()
        writer.writerows(flat)
        return
    if not items:
        print("No results.")
        return
    print(render_table(columns, items))
    suffix = f" of {total:,} matching" if total and total > len(items) else ""
    print(f"\n{len(items)} result(s){suffix}")


def flatten(item: dict) -> dict:
    flat = {}
    for key, value in item.items():
        if isinstance(value, (dict, list)):
            continue
        flat[key] = value
    return flat


def cmd_list(args: argparse.Namespace, kind: str) -> int:
    client = make_client(args)
    columns = PAST_COLUMNS if kind == "past" else ITEM_COLUMNS
    pages = args.pages
    if kind == "past" and not args.limit and not pages:
        pages = 1
        print("note: past listings are large, showing page 1; use --limit or --pages for more", file=sys.stderr)
    items = list(
        client.iter_items(
            kind,
            limit=args.limit,
            pages=pages,
            **filters_from(args),
        )
    )
    if getattr(args, "download_pos", None):
        download_pos_for(items, client, args.download_pos)
    emit(items, args, columns, total=client.last_total)
    return 0


def download_pos_for(items: list[dict], client: BidNowClient, directory: str) -> None:
    saved = 0
    for item in items:
        try:
            detail = client.detail(str(item["id"]))
        except (HttpError, NotFound) as exc:
            print(f"  skip {item['id']}: {exc}", file=sys.stderr)
            continue
        entries = client.pos_files(detail)
        if not entries:
            continue
        entry = entries[0]
        path, created = client.download(entry["url"], directory, pos_filename(entry))
        item["pos_file"] = str(path)
        saved += 1
        print(f"  {'saved ' if created else 'exists'} {path}", file=sys.stderr)
    print(f"POS files: {saved} of {len(items)} result(s)", file=sys.stderr)


def cmd_show(args: argparse.Namespace) -> int:
    detail = make_client(args).detail(args.target)
    if args.json:
        print(json.dumps(detail, indent=2, ensure_ascii=False))
        return 0
    print_detail(detail)
    return 0


def cmd_history(args: argparse.Namespace) -> int:
    detail = make_client(args).detail(args.target)
    rows = detail["past_transactions"]
    if args.json:
        print(json.dumps(rows, indent=2, ensure_ascii=False))
        return 0
    print_history(rows)
    return 0


def cmd_pos(args: argparse.Namespace) -> int:
    client = make_client(args)
    detail = client.detail(args.target)
    entries = client.pos_files(detail, include_history=args.all)
    if not entries:
        message = "no POS document available" + (" for this auction or its past rounds" if args.all else "")
        print(f"error: {message}", file=sys.stderr)
        return 1

    for entry in entries:
        path, created = client.download(
            entry["url"], args.out, pos_filename(entry), force=args.force
        )
        entry["file"] = str(path)
        entry["downloaded"] = created
        print(f"{'saved ' if created else 'exists'} {path}", file=sys.stderr)

    if args.json:
        print(json.dumps(entries, indent=2, ensure_ascii=False))
    else:
        for entry in entries:
            print(f"{entry['auction_date'] or '-'}  {entry['reference'] or '-'}  ->  {entry['file']}")
    return 0


def cmd_lookups(args: argparse.Namespace) -> int:
    client = make_client(args)
    states = client.states(refresh=args.refresh)
    types = client.property_types(refresh=args.refresh)
    payload = {
        "states": sorted(states.values()),
        "property_types": sorted(types.values()),
        "auction_types": ["LACA", "Non-LACA", "JomBid", "TENDER CASE"],
        "sort": sorted(SORT_KEYS),
    }
    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0
    for title, values in payload.items():
        print(f"{title}:")
        for value in values:
            print(f"  {value}")
        print()
    return 0


def print_detail(detail: dict) -> None:
    prop = detail["property"]
    lines = [
        f"Auction #{detail['id']}   reference {detail['reference_number'] or '-'}",
        "",
        "Property",
        f"  Title        {prop['title'] or '-'}",
        f"  Address      {prop['address'] or '-'}",
        f"  Type         {prop['type'] or '-'} | State: {prop['state'] or '-'} | Tenure: {prop['tenure'] or '-'}",
        f"  Size         {fmt_size(prop['built_up'], prop['built_up_unit'], 'built-up')}"
        f" | {fmt_size(prop['land_area'], prop['land_area_unit'], 'land')}",
        f"  Market value RM {money(detail['market_value'])} | Restriction: {prop['restriction'] or '-'}",
        "",
        "Auction",
        f"  Date         {detail['auction_date'] or '-'} {detail['auction_time'] or ''}".rstrip(),
        f"  Venue        {detail['auction_venue'] or '-'}",
        f"  Auctioneer   {detail['auctioneer'] or '-'}",
        f"  Bank         {detail['plaintiff_assignee'] or '-'}",
        f"  Lawyer       {detail['lawyer'] or '-'}",
        f"  Defendant    {detail['defendant_assignor'] or '-'}",
        f"  Reserve      RM {money(detail['reserved_price'])}  (BMV {detail['bmv_percent']}%)",
        f"  Deposit      {detail['deposit'] if detail['deposit'] is not None else '-'}",
        f"  Type         {detail['listing_type'] or '-'} / {detail['auction_type'] or '-'}",
        f"  Registration {'open' if detail['open_for_registration'] else 'closed'}",
        f"  POS          {detail['pos_url'] or '-'}",
        f"  e-Notice     {detail['enotice_url'] or '-'}",
        f"  Link         {detail['url']}",
        "",
    ]
    print("\n".join(lines))
    print_history(detail["past_transactions"])


def print_history(rows: list[dict]) -> None:
    if not rows:
        print("Past auction transactions: none recorded.")
        return
    print(f"Past auction transactions ({len(rows)})")
    columns = [
        ("marker", "", 2),
        ("auction_date", "DATE", 10),
        ("auction_time", "TIME", 9),
        ("reference_number", "REFERENCE", 13),
        ("reserved_price", "RESERVE (RM)", 13),
        ("sold_price", "SOLD (RM)", 13),
        ("bmv_percent", "BMV %", 6),
        ("pos", "POS", 3),
        ("venue", "VENUE", 30),
    ]
    prepared = [
        dict(row, marker="→" if row.get("is_current") else "", pos="PDF" if row.get("pos_url") else "-")
        for row in rows
    ]
    print(render_table(columns, prepared))


def fmt_size(value: Any, unit: Any, label: str) -> str:
    if value is None:
        return f"{label} -"
    return f"{value:,.0f} {unit or ''} {label}".replace("  ", " ")


def main(argv: Iterable[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if not args.command:
        parser.print_help()
        return 2
    try:
        if args.command == "active":
            return cmd_list(args, "active")
        if args.command == "past":
            return cmd_list(args, "past")
        if args.command == "show":
            return cmd_show(args)
        if args.command == "history":
            return cmd_history(args)
        if args.command == "pos":
            return cmd_pos(args)
        if args.command == "lookups":
            return cmd_lookups(args)
    except (HttpError, NotFound) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
