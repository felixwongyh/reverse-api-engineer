"""Command line entry point."""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys

from .client import STATES, ElelongClient
from .http import HttpError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="elelong", description="e-Lelong (BidderWeb) auctions")
    parser.add_argument("--cookie", default=os.environ.get("ELELONG_COOKIE"), help="browser Cookie header")
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="reach the portal and report what the page contains")
    check.add_argument("--path", default="", help="path under BidderWeb, default the home page")

    dump = sub.add_parser("dump", help="save a page's HTML and print its structure")
    dump.add_argument("path", nargs="?", default="")
    dump.add_argument("-o", "--output", help="write the HTML here")

    sub.add_parser("lookups", help="print the state list")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.command == "lookups":
        print("states: " + ", ".join(STATES))
        return 0

    client = ElelongClient(cookie=args.cookie)

    try:
        if args.command == "check":
            info = client.page_info(args.path)
            print(json.dumps(info, ensure_ascii=False, indent=2))
            if info["hidden"]:
                print(f"\npostback fields: {', '.join(info['hidden'])}")
            else:
                print("\nno hidden fields found — the page may need JavaScript or a login")
            return 0

        if args.command == "dump":
            page = client.dump(args.path)
            target = pathlib.Path(args.output) if args.output else None
            if target:
                target.write_text(page, encoding="utf-8")
                print(f"saved {len(page):,} bytes to {target}")
            else:
                print(page)
            return 0
    except HttpError as exc:
        print(f"error: {exc}", file=sys.stderr)
        if "timed out" in str(exc).lower() or "failed after" in str(exc).lower():
            print(
                "hint: the portal only answers Malaysian IPs; run this from a local connection "
                "or hand over a HAR capture",
                file=sys.stderr,
            )
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
