"""Command line entry point."""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, timedelta, timezone
import json
import os
import pathlib
import sys

from . import forms, hours
from .http import HttpClient
from .client import (
    LAND_USE,
    PRICE_RANGES,
    RESTRICTION,
    STATES,
    TENURE,
    ElelongClient,
)
from .http import HttpError


def money(value) -> str:
    if value in (None, ""):
        return "-"
    try:
        return f"RM{float(value):,.0f}"
    except (TypeError, ValueError):
        return str(value)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="elelong", description="e-Lelong (BidderWeb) auctions")
    parser.add_argument("--cookie", default=os.environ.get("ELELONG_COOKIE"), help="browser Cookie header")
    sub = parser.add_subparsers(dest="command", required=True)

    search = sub.add_parser("search", help="search current auctions")
    search.add_argument("-s", "--state", help="state name or code, e.g. Selangor")
    search.add_argument("-k", "--address", help="address keyword")
    search.add_argument("--range", dest="price_range", help="price bucket: <=500k, 500k-1m, 1m-10m, >10m")
    search.add_argument("--land-use", help="agriculture, building, commercial, residential, others")
    search.add_argument("--tenure", help="freehold or leasehold")
    search.add_argument("--restriction", help="bumiputera, malay reserved, others")
    search.add_argument("--date", dest="auction_date", help="auction date, dd/mm/yyyy")
    search.add_argument("-p", "--page", type=int, default=1)
    search.add_argument("-n", "--page-size", type=int, default=20)
    search.add_argument("--all", action="store_true", help="walk every page")
    search.add_argument("--max-pages", type=int, default=10)
    search.add_argument("--json", action="store_true")
    search.add_argument("--csv", action="store_true")

    show = sub.add_parser("show", help="detail page for one listing")
    show.add_argument("target", help="listing id or /Home/Detail/<id> URL")
    show.add_argument("--json", action="store_true")

    pos = sub.add_parser("pos", help="download the Proclamation of Sale")
    pos.add_argument("target", nargs="+", help="listing id(s) or /Home/Detail/<id> URLs")
    pos.add_argument("-o", "--output", default=".", help="directory to save into")

    photos = sub.add_parser("photos", help="download the property photos")
    photos.add_argument("target", nargs="+", help="listing id(s) or /Home/Detail/<id> URLs")
    photos.add_argument("-o", "--output", default=".", help="directory to save into")
    photos.add_argument("-n", "--limit", type=int, default=10, help="at most this many photos per listing")
    photos.add_argument("-v", "--verbose", action="store_true", help="print each document URL")

    check = sub.add_parser("check", help="connectivity and session check")
    check.add_argument("-k", "--keyword", default="cheras", help="address used for the probe search")
    check.add_argument("--timeout", type=float, default=15.0, help="seconds per probe request")

    export = sub.add_parser("export", help="save a whole search: csv, json, POS and photos")
    export.add_argument("-s", "--state", help="state name or code, e.g. Selangor")
    export.add_argument("-k", "--address", help="address keyword")
    export.add_argument("--range", dest="price_range", help="price bucket: <=500k, 500k-1m, 1m-10m, >10m")
    export.add_argument("--land-use", dest="land_use")
    export.add_argument("--tenure")
    export.add_argument("--restriction")
    export.add_argument("--date", dest="auction_date", help="auction date, dd/mm/yyyy")
    export.add_argument("-n", "--page-size", dest="page_size", type=int, default=20)
    export.add_argument("--max-pages", type=int, default=50)
    export.add_argument("-o", "--output", default="export", help="folder to write into")
    export.add_argument("--no-pos", action="store_true", help="skip the Proclamation of Sale")
    export.add_argument("--photos", action="store_true", help="also download the property photos")
    export.add_argument("--dry-run", action="store_true", help="write the index only")

    sub.add_parser("lookups", help="print the filter values")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.command == "lookups":
        print("states:      " + ", ".join(sorted(STATES)))
        print("land use:    " + ", ".join(f"{v}={k}" for k, v in LAND_USE.items()))
        print("tenure:      " + ", ".join(f"{v}={k}" for k, v in TENURE.items()))
        print("restriction: " + ", ".join(f"{v}={k}" for k, v in RESTRICTION.items()))
        print("price range: " + ", ".join(sorted(PRICE_RANGES)))
        return 0

    if args.command == "check":
        client = ElelongClient(http=HttpClient(timeout=args.timeout, retries=1), cookie=args.cookie)
    else:
        client = ElelongClient(cookie=args.cookie)

    try:
        if args.command == "check":
            return run_check(client, args)
        if args.command == "export":
            return run_export(client, args)
        if args.command == "search":
            return run_search(client, args)
        if args.command == "show":
            detail = client.detail(args.target)
            if args.json:
                print(json.dumps(detail, ensure_ascii=False, indent=2))
            else:
                print(render_detail(detail))
            return 0
        if args.command == "photos":
            target_dir = pathlib.Path(args.output)
            target_dir.mkdir(parents=True, exist_ok=True)
            total = 0
            for target in args.target:
                try:
                    photos = client.photos(target, limit=args.limit)
                except HttpError as exc:
                    print(f"#{target}: {exc}", file=sys.stderr)
                    continue
                if not photos:
                    print(f"#{target}: no photos")
                for photo in photos:
                    (target_dir / photo["filename"]).write_bytes(photo["content"])
                    total += 1
                    origin = "search ImageFile" if photo.get("source") == "search" else "detail page"
                    print(f"  {photo['filename']}  ({origin})")
                    if args.verbose:
                        print(f"    {photo['url']}")
                print(f"#{target}: {len(photos)} photo(s)")
            print(f"total {total} file(s) in {target_dir}")
            return 0

        if args.command == "pos":
            target_dir = pathlib.Path(args.output)
            target_dir.mkdir(parents=True, exist_ok=True)
            failures = 0
            for target in args.target:
                try:
                    result = client.pos(target)
                except HttpError as exc:
                    print(f"#{target}: {exc}", file=sys.stderr)
                    failures += 1
                    continue
                path = target_dir / result["filename"]
                path.write_bytes(result["content"])
                print(f"#{result['id']}: saved {len(result['content']):,} bytes to {path}")
            return 1 if failures else 0
    except HttpError as exc:
        print(f"error: {exc}", file=sys.stderr)
        if "failed after" in str(exc):
            print("hint: the portal only answers Malaysian IPs; run from a local connection", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    return 0


def myt_now() -> datetime:
    return hours.now()


def run_check(client: ElelongClient, args) -> int:
    now = myt_now()
    print(f"Malaysia time: {now:%Y-%m-%d %H:%M}")
    if hours.is_closed(now):
        print(f"note: the portal is closed 20:00-06:00 MYT and reopens at "
              f"{hours.next_open(now):%H:%M} MYT, so timeouts right now are expected")

    try:
        page = client.home()
    except HttpError as exc:
        print(f"home page: FAILED ({exc})")
        return 1
    token = forms.hidden_fields(page).get("__RequestVerificationToken")
    print(f"home page: ok, {len(page):,} bytes, session token {'found' if token else 'MISSING'}")
    if not token:
        return 1

    try:
        result = client.search(address=args.keyword, page_size=1)
    except HttpError as exc:
        print(f"search: FAILED ({exc})")
        return 1
    print(f"search: ok, {result['total']} result(s) for {args.keyword!r}")
    for auction in result["auctions"][:1]:
        print(f"  first: #{auction['id']} · {money(auction['reserved_price'])} · {auction['address']}")
    return 0


LISTING_COLUMNS = ["id", "auction_at", "reserved_price", "deposit_percent", "state",
                   "property_type", "tenure", "land_area", "address", "case_number", "url"]


def collect(client: ElelongClient, filters: dict, page_size: int, max_pages: int) -> list[dict]:
    first = client.search(page=1, page_size=page_size, **filters)
    rows = list(first["auctions"])
    for page in range(2, min(first["last_page"], max_pages) + 1):
        more = client.search(page=page, page_size=page_size, **filters)
        if not more["auctions"]:
            break
        rows.extend(more["auctions"])
    return rows


def run_export(client: ElelongClient, args) -> int:
    filters = {
        "state": args.state,
        "address": args.address,
        "price_range": args.price_range,
        "land_use": args.land_use,
        "tenure": args.tenure,
        "restriction": args.restriction,
        "auction_date": args.auction_date,
    }
    rows = collect(client, filters, args.page_size, args.max_pages)
    output = pathlib.Path(args.output)
    output.mkdir(parents=True, exist_ok=True)

    with (output / "listings.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=LISTING_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    (output / "listings.json").write_text(
        json.dumps({"filters": filters, "total": len(rows), "auctions": rows},
                   ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    print(f"{len(rows)} listing(s) → {output / 'listings.csv'}")
    if args.dry_run or not rows:
        return 0

    pos_dir = output / "pos"
    photo_dir = output / "photos"
    if not args.no_pos:
        pos_dir.mkdir(exist_ok=True)
    if args.photos:
        photo_dir.mkdir(exist_ok=True)

    saved = skipped = failed = 0
    for index, row in enumerate(rows, 1):
        prefix = f"[{index}/{len(rows)}] #{row.get('id')}"
        if not args.no_pos:
            try:
                result = client.pos(row["id"])
            except HttpError as exc:
                failed += 1
                print(f"{prefix} pos failed: {exc}", file=sys.stderr)
            else:
                path = pos_dir / result["filename"]
                if path.exists():
                    skipped += 1
                else:
                    path.write_bytes(result["content"])
                    saved += 1
                print(f"{prefix} pos {path.name}")
        if args.photos:
            try:
                photos = client.photos(row["id"])
            except HttpError as exc:
                print(f"{prefix} photos failed: {exc}", file=sys.stderr)
            else:
                for photo in photos:
                    (photo_dir / photo["filename"]).write_bytes(photo["content"])
                print(f"{prefix} {len(photos)} photo(s)")

    print(f"POS: {saved} new, {skipped} already there, {failed} failed → {output}")
    return 1 if failed else 0


def run_search(client: ElelongClient, args) -> int:
    filters = {
        "state": args.state,
        "address": args.address,
        "price_range": args.price_range,
        "land_use": args.land_use,
        "tenure": args.tenure,
        "restriction": args.restriction,
        "auction_date": args.auction_date,
    }
    result = client.search(page=args.page, page_size=args.page_size, **filters)
    rows = list(result["auctions"])

    if args.all:
        page = 2
        while page <= result["last_page"] and page <= args.max_pages:
            more = client.search(page=page, page_size=args.page_size, **filters)
            if not more["auctions"]:
                break
            rows.extend(more["auctions"])
            page += 1
        result["auctions"] = rows

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    if args.csv:
        writer = csv.DictWriter(
            sys.stdout,
            fieldnames=["id", "auction_at", "reserved_price", "deposit_percent", "state",
                        "property_type", "tenure", "land_area", "address", "case_number", "url"],
            extrasaction="ignore",
        )
        writer.writeheader()
        writer.writerows(rows)
        return 0

    print(f"page {result['page']}/{result['last_page']} · {result['total']} auction(s)")
    print(render_table(rows))
    return 0


def render_table(rows: list[dict]) -> str:
    header = f"{'ID':<8} {'AUCTION':<16} {'PRICE':<12} {'DEP':<5} {'STATE':<16} {'TYPE':<14} ADDRESS"
    lines = [header, "-" * len(header)]
    for row in rows:
        deposit = f"{row['deposit_percent']:.0f}%" if row.get("deposit_percent") else "-"
        lines.append(
            f"{str(row.get('id') or '-'):<8} {(row.get('auction_at') or '-')[:16]:<16} "
            f"{money(row.get('reserved_price')):<12} {deposit:<5} "
            f"{str(row.get('state') or '-')[:16]:<16} {str(row.get('property_type') or '-')[:14]:<14} "
            f"{(row.get('address') or '')[:60]}"
        )
    if not rows:
        lines.append("no auctions matched")
    return "\n".join(lines)


def render_detail(detail: dict) -> str:
    prop = detail.get("property") or {}
    lines = [f"#{detail.get('id')} · {detail.get('case_number') or '-'}"]
    if detail.get("court"):
        lines.append(f"court      {detail['court']}")
    if detail.get("status"):
        lines.append(f"status     {detail['status']}")
    lines.append(f"auction    {detail.get('auction_at') or '-'}")
    lines.append(f"reserved   {money(detail.get('reserved_price'))}")
    deposit = []
    if detail.get("deposit_percent"):
        deposit.append(f"{float(detail['deposit_percent']):.0f}%")
    if detail.get("deposit"):
        deposit.append(money(detail["deposit"]))
    lines.append(f"deposit    {' · '.join(deposit) or '-'}")
    if detail.get("minimum_bid"):
        lines.append(f"min bid    {money(detail['minimum_bid'])}")
    if detail.get("bank"):
        lines.append(f"bank       {detail['bank']}")
    if detail.get("owner"):
        lines.append(f"owner      {detail['owner']}")
    lines += [
        f"address    {prop.get('address') or '-'}",
        f"type       {prop.get('property_type') or '-'} · {prop.get('land_title') or '-'} · {prop.get('tenure') or '-'}",
        f"built-up   {prop.get('built_up') or '-'} sq.ft",
        f"land       {prop.get('land_area') or '-'} sq.ft ({prop.get('land_area_m2') or '-'} m2)",
        f"title/lot  {prop.get('title_number') or '-'} / {prop.get('lot_number') or '-'}",
        f"mukim      {prop.get('mukim') or '-'} · {prop.get('district') or '-'}",
        f"restriction {prop.get('restriction') or '-'}",
    ]
    if detail.get("photo_count") is not None:
        lines.append(f"photos     {detail['photo_count']}")
    if detail.get("pos_document_id"):
        lines.append(f"pos        {detail.get('pos_url')}")
    else:
        lines.append("pos        no Proclamation of Sale attached")
    return "\n".join(lines)


if __name__ == "__main__":
    raise SystemExit(main())
