"""Command line interface for auctionnetwork-cli."""

from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any, Iterable

from .client import LISTING_TYPES, SORT_KEYS, AuctionNetworkClient, NotFound
from .ehsan import SOURCES as EHSAN_SOURCES
from .ehsan import EhsanClient
from .arena import ArenaClient
from .heritage import HeritageClient
from .pah import PahClient, document_filename as pah_filename
from .palma import PalmaClient
from . import archive as past_listings
from . import cross as cross_check
from . import session
from . import session as ncm_session
from .ncm import NcmClient, SiteBlocked
from .praise import PraiseClient
from .leong import LeongClient
from .leong import property_id as leong_id
from .leong import property_type_id, state_id
from .rajan import SOURCES as RAJAN_SOURCES
from .rajan import RajanClient
from .vision import VisionClient
from .http import HttpClient, HttpError

ITEM_COLUMNS = [
    ("auction_date", "DATE", 10),
    ("auction_time", "TIME", 7),
    ("reserved_price", "RESERVE (RM)", 13),
    ("subtype", "TYPE", 28),
    ("tenure", "TENURE", 9),
    ("state", "STATE", 14),
    ("address", "ADDRESS", 44),
]

EHSAN_COLUMNS = [
    ("ref", "REF", 10),
    ("lot", "LOT", 8),
    ("reserve_price", "RESERVE (RM)", 13),
    ("address", "ADDRESS", 60),
]

RAJAN_COLUMNS = [
    ("ref", "REF", 8),
    ("auction_date", "DATE", 11),
    ("auction_time", "TIME", 6),
    ("reserve_price", "RESERVE (RM)", 13),
    ("property_type", "TYPE", 22),
    ("status", "STATUS", 10),
    ("address", "ADDRESS", 56),
]

ARENA_COLUMNS = [
    ("ref", "LOT", 8),
    ("auction_date", "DATE", 11),
    ("auction_time", "TIME", 8),
    ("reserve_price", "RESERVE (RM)", 13),
    ("bank", "BANK", 12),
    ("address", "ADDRESS", 52),
]

PALMA_COLUMNS = [
    ("ref", "LOT", 8),
    ("auction_date", "DATE", 11),
    ("auction_time", "TIME", 9),
    ("reserve_price", "RESERVE (RM)", 13),
    ("state", "STATE", 14),
    ("property_type", "TYPE", 30),
    ("address", "ADDRESS", 44),
]

PAH_COLUMNS = [
    ("ref", "REF", 20),
    ("auction_date", "DATE", 11),
    ("auction_time", "TIME", 9),
    ("reserve_price", "RESERVE (RM)", 13),
    ("bank", "BANK", 22),
    ("property_type", "TYPE", 16),
    ("address", "ADDRESS", 44),
]

NCM_COLUMNS = [
    ("id", "ID", 7),
    ("when", "AUCTION", 17),
    ("reserve_price", "RESERVE", 12),
    ("previous_price", "WAS", 12),
    ("title", "TYPE", 34),
    ("area_text", "AREA", 14),
    ("address", "ADDRESS", 60),
]

PRAISE_COLUMNS = [
    ("ref", "REF", 16),
    ("date", "DATE", 11),
    ("time", "TIME", 6),
    ("lots", "LOTS", 4),
    ("bank", "BANK", 22),
    ("event_type", "EVENT", 22),
    ("venue", "VENUE", 44),
]

HERITAGE_COLUMNS = [
    ("ref", "REF", 12),
    ("reserve_price", "RESERVE (RM)", 13),
    ("title", "TITLE", 40),
    ("location", "LOCATION", 22),
    ("tenure", "TENURE", 10),
]

LEONG_COLUMNS = [
    ("ref", "REF", 6),
    ("auction_date", "DATE", 11),
    ("reserve_price", "RESERVE (RM)", 13),
    ("property_type", "TYPE", 24),
    ("address", "ADDRESS", 56),
]

AUCTION_COLUMNS = [
    ("ref", "ID", 5),
    ("auction_date", "DATE", 11),
    ("bank", "BANK", 44),
]

VISION_COLUMNS = [
    ("ref", "REF", 6),
    ("auction_date", "DATE", 11),
    ("auction_time", "TIME", 6),
    ("reserve_price", "RESERVE (RM)", 13),
    ("title", "TITLE", 26),
    ("address", "ADDRESS", 52),
]

FAIR_COLUMNS = [
    ("date", "DATE", 10),
    ("time", "TIME", 7),
    ("auctioneer", "AUCTIONEER", 32),
    ("bank", "BANK", 30),
    ("venue", "VENUE", 40),
]


def money(value: Any) -> str:
    if value is None:
        return "-"
    return f"{value:,.0f}"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="auction",
        description="AuctionNetwork.com.my auction properties, fairs and flyers.",
    )
    sub = parser.add_subparsers(dest="command")

    def add_filters(p: argparse.ArgumentParser) -> None:
        p.add_argument("--keyword", "-q", help="property id, address or location")
        p.add_argument("--state", help="state name, e.g. Selangor")
        p.add_argument("--category", "--type", dest="category", help="property category")
        p.add_argument("--min-price", help="minimum reserve price (RM)")
        p.add_argument("--max-price", help="maximum reserve price (RM)")
        p.add_argument("--listing-type", choices=LISTING_TYPES, help="Auction / For Sale / Private Treaty")
        p.add_argument("--fair", dest="auction_fair", help="auction fair slug, e.g. 270111-rajanmbb")
        p.add_argument("--sort", choices=sorted(SORT_KEYS), help="result order")
        p.add_argument("--limit", type=int, help="stop after N results")
        p.add_argument("--pages", type=int, help="stop after N result pages")
        p.add_argument("--page", type=int, help="start at this result page")
        p.add_argument("--json", action="store_true", help="print JSON instead of a table")
        p.add_argument("--csv", action="store_true", help="print CSV instead of a table")
        p.add_argument("--delay", type=float, default=0.4, help="seconds between requests (default 0.4)")
        p.add_argument("--timeout", type=float, default=30.0, help="request timeout in seconds")
        p.add_argument("--cookie", default=os.environ.get("AUCTIONNETWORK_COOKIE"), help="optional Cookie header")
        p.add_argument("--download-photos", metavar="DIR", help="download each result's photos into DIR")

    login = sub.add_parser("login", help="import the AuctionNetwork session cookie from your own browser")
    login.add_argument("--file", help="read the cookie from this file instead of stdin")
    login.add_argument(
        "--firefox",
        nargs="?",
        const="",
        metavar="COOKIES_SQLITE",
        help="read auctionnetwork.com.my cookies straight out of your own Firefox profile",
    )
    login.add_argument("--print", dest="show", action="store_true", help="show the masked cookie after saving")

    sub.add_parser("logout", help="forget the stored AuctionNetwork session cookie")
    sub.add_parser("session", help="show whether an AuctionNetwork session cookie is stored")

    search = sub.add_parser("search", help="search active auction listings")
    add_filters(search)

    show = sub.add_parser("show", help="show one property with its previous auctions")
    show.add_argument("target", help="property URL, slug or numeric property id")
    show.add_argument("--json", action="store_true")
    show.add_argument("--delay", type=float, default=0.4)
    show.add_argument("--timeout", type=float, default=30.0)
    show.add_argument("--cookie", default=os.environ.get("AUCTIONNETWORK_COOKIE"))
    show.add_argument(
        "--html",
        help="parse a detail page you saved from your own logged-in browser instead of fetching",
    )

    history = sub.add_parser("history", help="show only the previous auctions of a property")
    history.add_argument("target", help="property URL, slug or numeric property id")
    history.add_argument("--json", action="store_true")
    history.add_argument("--delay", type=float, default=0.4)
    history.add_argument("--timeout", type=float, default=30.0)
    history.add_argument("--cookie", default=os.environ.get("AUCTIONNETWORK_COOKIE"))

    photos = sub.add_parser("photos", help="download a property's gallery images")
    photos.add_argument("target", help="property URL, slug or numeric property id")
    photos.add_argument("-o", "--out", default=".", help="directory for the images (default: current directory)")
    photos.add_argument("--force", action="store_true", help="overwrite existing files")
    photos.add_argument("--json", action="store_true")
    photos.add_argument("--delay", type=float, default=0.4)
    photos.add_argument("--timeout", type=float, default=30.0)
    photos.add_argument("--cookie", default=os.environ.get("AUCTIONNETWORK_COOKIE"))

    docs = sub.add_parser("docs", help="download a property's documents (POS etc.)")
    docs.add_argument("target", help="property URL, slug or numeric property id")
    docs.add_argument("-o", "--out", default=".", help="directory for the files (default: current directory)")
    docs.add_argument("--force", action="store_true", help="overwrite existing files")
    docs.add_argument("--json", action="store_true")
    docs.add_argument("--delay", type=float, default=0.4)
    docs.add_argument("--timeout", type=float, default=30.0)
    docs.add_argument("--cookie", default=os.environ.get("AUCTIONNETWORK_COOKIE"))

    fairs = sub.add_parser("fairs", help="list auction fairs")
    fairs.add_argument("--month", help="calendar month, YYYY-MM (default: upcoming fairs)")
    fairs.add_argument("--day", help="single day, YYYY-MM-DD")
    fairs.add_argument("--download-flyers", metavar="DIR", help="download every flyer into DIR")
    fairs.add_argument("--json", action="store_true")
    fairs.add_argument("--delay", type=float, default=0.4)
    fairs.add_argument("--timeout", type=float, default=30.0)
    fairs.add_argument("--cookie", default=os.environ.get("AUCTIONNETWORK_COOKIE"))

    fair = sub.add_parser("fair", help="show one auction fair with its properties and flyers")
    fair.add_argument("target", help="fair slug or URL")
    fair.add_argument("--download-flyers", metavar="DIR", help="download the flyers into DIR")
    fair.add_argument("--json", action="store_true")
    fair.add_argument("--delay", type=float, default=0.4)
    fair.add_argument("--timeout", type=float, default=30.0)
    fair.add_argument("--cookie", default=os.environ.get("AUCTIONNETWORK_COOKIE"))

    ehsan = sub.add_parser(
        "ehsan", help="cross-check Ehsan Auctioneers (public bank/borrower/venue data)"
    )
    ehsan_sub = ehsan.add_subparsers(dest="ehsan_command")

    ehsan_list = ehsan_sub.add_parser("list", help="browse Ehsan property listings")
    ehsan_list.add_argument("--source", choices=sorted(EHSAN_SOURCES), default="all")
    ehsan_list.add_argument("--page", type=int, default=1)
    ehsan_list.add_argument("--json", action="store_true")
    ehsan_list.add_argument("--delay", type=float, default=0.5)
    ehsan_list.add_argument("--timeout", type=float, default=40.0)

    ehsan_show = ehsan_sub.add_parser("show", help="Ehsan property detail by ref or URL")
    ehsan_show.add_argument("target", help="ref like MBBT3075 or a projectDetails URL")
    ehsan_show.add_argument("--json", action="store_true")
    ehsan_show.add_argument("--delay", type=float, default=0.5)
    ehsan_show.add_argument("--timeout", type=float, default=40.0)

    ehsan_match = ehsan_sub.add_parser(
        "match", help="find the Ehsan listing that matches an AuctionNetwork property"
    )
    ehsan_match.add_argument("target", help="property URL, slug or numeric property id")
    ehsan_match.add_argument("--limit", type=int, default=3)
    ehsan_match.add_argument("--refresh", action="store_true", help="rebuild the cached Ehsan index")
    ehsan_match.add_argument("--pages", type=int, help="scan at most N listing pages (skip the cache)")
    ehsan_match.add_argument("--json", action="store_true")
    ehsan_match.add_argument("--delay", type=float, default=0.5)
    ehsan_match.add_argument("--timeout", type=float, default=40.0)
    ehsan_match.add_argument("--cookie", default=os.environ.get("AUCTIONNETWORK_COOKIE"))

    rajan = sub.add_parser("rajan", help="cross-check Rajan Auctioneers (bank, borrower, POS PDF)")
    rajan_sub = rajan.add_subparsers(dest="rajan_command")

    rajan_list = rajan_sub.add_parser("list", help="browse the pages Rajan still renders")
    rajan_list.add_argument("--source", choices=sorted(RAJAN_SOURCES) + ["all"], default="all")
    rajan_list.add_argument("--state", help="filter the search page by state, e.g. Selangor")
    rajan_list.add_argument("--json", action="store_true")
    rajan_list.add_argument("--delay", type=float, default=0.5)
    rajan_list.add_argument("--timeout", type=float, default=40.0)

    rajan_show = rajan_sub.add_parser("show", help="Rajan lot detail by id or URL")
    rajan_show.add_argument("target", help="listing id like 3919 or a viewdetails.php URL")
    rajan_show.add_argument("--json", action="store_true")
    rajan_show.add_argument("--delay", type=float, default=0.5)
    rajan_show.add_argument("--timeout", type=float, default=40.0)

    rajan_pos = rajan_sub.add_parser("pos", help="download the Proclamation of Sale PDF")
    rajan_pos.add_argument("target", help="listing id like 3919 or a viewdetails.php URL")
    rajan_pos.add_argument("-o", "--out", default=".")
    rajan_pos.add_argument("--force", action="store_true")
    rajan_pos.add_argument("--json", action="store_true")
    rajan_pos.add_argument("--delay", type=float, default=0.5)
    rajan_pos.add_argument("--timeout", type=float, default=40.0)

    rajan_match = rajan_sub.add_parser(
        "match", help="find the Rajan lot behind an auctionnetwork property (bank/POS cross-check)"
    )
    rajan_match.add_argument("target", help="property URL, slug or numeric property id")
    rajan_match.add_argument("--limit", type=int, default=3)
    rajan_match.add_argument("--refresh", action="store_true", help="rebuild the cached Rajan index")
    rajan_match.add_argument("--json", action="store_true")
    rajan_match.add_argument("--delay", type=float, default=0.5)
    rajan_match.add_argument("--timeout", type=float, default=40.0)
    rajan_match.add_argument("--cookie", default=os.environ.get("AUCTIONNETWORK_COOKIE"))

    vision = sub.add_parser("vision", help="cross-check Vision Skybidz (bank, borrower, POS PDF)")
    vision_sub = vision.add_subparsers(dest="vision_command")

    vision_list = vision_sub.add_parser("list", help="browse Vision Skybidz e-bidding listings")
    vision_list.add_argument("--keyword", help="their search box: area / district / title")
    vision_list.add_argument("--state", help="e.g. Johor")
    vision_list.add_argument("--type", dest="property_type", help="e.g. TERRACE/TOWNHOUSE")
    vision_list.add_argument("--price-max", dest="price_to", type=int, help="upper bound in RM")
    vision_list.add_argument("--page", type=int, default=1)
    vision_list.add_argument("--json", action="store_true")
    vision_list.add_argument("--delay", type=float, default=0.5)
    vision_list.add_argument("--timeout", type=float, default=40.0)

    vision_show = vision_sub.add_parser("show", help="Vision Skybidz lot detail by id or URL")
    vision_show.add_argument("target", help="listing id like 3134 or a details.php URL")
    vision_show.add_argument("--json", action="store_true")
    vision_show.add_argument("--delay", type=float, default=0.5)
    vision_show.add_argument("--timeout", type=float, default=40.0)

    vision_pos = vision_sub.add_parser("pos", help="download the POS PDF")
    vision_pos.add_argument("target", help="listing id like 3134 or a details.php URL")
    vision_pos.add_argument("-o", "--out", default=".")
    vision_pos.add_argument("--force", action="store_true")
    vision_pos.add_argument("--json", action="store_true")
    vision_pos.add_argument("--delay", type=float, default=0.5)
    vision_pos.add_argument("--timeout", type=float, default=40.0)

    vision_match = vision_sub.add_parser(
        "match", help="find the Vision Skybidz lot behind an auctionnetwork property"
    )
    vision_match.add_argument("target", help="property URL, slug or numeric property id")
    vision_match.add_argument("--limit", type=int, default=3)
    vision_match.add_argument("--json", action="store_true")
    vision_match.add_argument("--delay", type=float, default=0.5)
    vision_match.add_argument("--timeout", type=float, default=40.0)
    vision_match.add_argument("--cookie", default=os.environ.get("AUCTIONNETWORK_COOKIE"))

    leong = sub.add_parser("leong", help="cross-check Leong Auctioneer (ref no, lot, auction date)")
    leong_sub = leong.add_subparsers(dest="leong_command")

    leong_list = leong_sub.add_parser("list", help="browse Leong Auctioneer listings")
    leong_list.add_argument("--state", help="state name, e.g. Selangor (mapped to their id)")
    leong_list.add_argument("--type", dest="property_type", help="property type name, e.g. Terrace")
    leong_list.add_argument("--expired", action="store_true", help="past auctions instead of active")
    leong_list.add_argument("--page", type=int, default=1)
    leong_list.add_argument("--json", action="store_true")
    leong_list.add_argument("--delay", type=float, default=0.5)
    leong_list.add_argument("--timeout", type=float, default=40.0)

    leong_auctions = leong_sub.add_parser("auctions", help="their auction schedule (bank + date)")
    leong_auctions.add_argument("--json", action="store_true")
    leong_auctions.add_argument("--delay", type=float, default=0.5)
    leong_auctions.add_argument("--timeout", type=float, default=40.0)

    leong_show = leong_sub.add_parser("show", help="one Leong listing by id or URL")
    leong_show.add_argument("target", help="listing id like 14691 or a Details URL")
    leong_show.add_argument("--expired", action="store_true")
    leong_show.add_argument("--json", action="store_true")
    leong_show.add_argument("--delay", type=float, default=0.5)
    leong_show.add_argument("--timeout", type=float, default=40.0)

    leong_pos = leong_sub.add_parser("pos", help="show where to request the POS (they email it)")
    leong_pos.add_argument("target", help="listing id like 14691 or a Details URL")
    leong_pos.add_argument("--json", action="store_true")
    leong_pos.add_argument("--delay", type=float, default=0.5)
    leong_pos.add_argument("--timeout", type=float, default=40.0)

    leong_match = leong_sub.add_parser(
        "match", help="find the Leong listing behind an auctionnetwork property"
    )
    leong_match.add_argument("target", help="property URL, slug or numeric property id")
    leong_match.add_argument("--limit", type=int, default=3)
    leong_match.add_argument("--expired", action="store_true", help="include past auctions")
    leong_match.add_argument("--json", action="store_true")
    leong_match.add_argument("--delay", type=float, default=0.5)
    leong_match.add_argument("--timeout", type=float, default=40.0)
    leong_match.add_argument("--cookie", default=os.environ.get("AUCTIONNETWORK_COOKIE"))

    arena = sub.add_parser("arena", help="cross-check Arena Auctioneers (bank, firm, reserve, POS PDF)")
    arena_sub = arena.add_subparsers(dest="arena_command")

    arena_list = arena_sub.add_parser("list", help="browse Arena listings (their addr filter works)")
    arena_list.add_argument("--addr", help="address substring, e.g. 'Residensi Encorp'")
    arena_list.add_argument("--state", help="state name, e.g. Johor")
    arena_list.add_argument("--type", dest="general_type", help="general type, e.g. Terrace/Link/Townhouse/Cluster/Detached")
    arena_list.add_argument("--bank", help="bank name substring, e.g. AMBANK")
    arena_list.add_argument("--min-price", help="minimum reserve price")
    arena_list.add_argument("--max-price", help="maximum reserve price")
    arena_list.add_argument("--page", type=int, default=1)
    arena_list.add_argument("--json", action="store_true")
    arena_list.add_argument("--delay", type=float, default=0.5)
    arena_list.add_argument("--timeout", type=float, default=40.0)

    arena_show = arena_sub.add_parser("show", help="one Arena lot by id or URL")
    arena_show.add_argument("target", help="lot id like 100807 or a property URL")
    arena_show.add_argument("--json", action="store_true")
    arena_show.add_argument("--delay", type=float, default=0.5)
    arena_show.add_argument("--timeout", type=float, default=40.0)

    arena_pos = arena_sub.add_parser("pos", help="download the public (watermarked) POS PDF")
    arena_pos.add_argument("target", help="lot id like 100807 or a property URL")
    arena_pos.add_argument(
        "--link",
        action="store_true",
        help="only print the PDF URL instead of downloading it",
    )
    arena_pos.add_argument("-o", "--out", default=".", help="directory to save into")
    arena_pos.add_argument("--force", action="store_true", help="overwrite an existing file")
    arena_pos.add_argument("--json", action="store_true")
    arena_pos.add_argument("--delay", type=float, default=0.5)
    arena_pos.add_argument("--timeout", type=float, default=60.0)

    heritage = sub.add_parser("heritage", help="cross-check Heritage Auctioneers (bank, borrower, venue, POS link)")
    heritage_sub = heritage.add_subparsers(dest="heritage_command")

    heritage_list = heritage_sub.add_parser("list", help="browse Heritage listings (their address box works)")
    heritage_list.add_argument("--address", help="address substring, e.g. AMANJAYA")
    heritage_list.add_argument("--state", help="state name, e.g. Kedah")
    heritage_list.add_argument("--type", dest="property_type", help="property type, e.g. 'Apartment/ Flat'")
    heritage_list.add_argument("--pages", type=int, default=1, help="how many pages to walk (5 lots per page)")
    heritage_list.add_argument("--page", type=int, default=1)
    heritage_list.add_argument("--json", action="store_true")
    heritage_list.add_argument("--delay", type=float, default=0.5)
    heritage_list.add_argument("--timeout", type=float, default=40.0)

    heritage_upcoming = heritage_sub.add_parser(
        "upcoming", help="lots in the current Heritage auction round (bank, date, venue, POS)"
    )
    heritage_upcoming.add_argument("--json", action="store_true")
    heritage_upcoming.add_argument("--delay", type=float, default=0.5)
    heritage_upcoming.add_argument("--timeout", type=float, default=40.0)

    heritage_show = heritage_sub.add_parser("show", help="one Heritage lot by id or URL")
    heritage_show.add_argument("target", help="lot id, e.g. IudPXzF1rZ4EPnlC/wF7vw== or a detail URL")
    heritage_show.add_argument("--json", action="store_true")
    heritage_show.add_argument("--delay", type=float, default=0.5)
    heritage_show.add_argument("--timeout", type=float, default=40.0)

    heritage_pos = heritage_sub.add_parser("pos", help="print the POS PDF link (robots.txt keeps us off /assets)")
    heritage_pos.add_argument("target", help="lot id or a detail URL")
    heritage_pos.add_argument("--json", action="store_true")
    heritage_pos.add_argument("--delay", type=float, default=0.5)
    heritage_pos.add_argument("--timeout", type=float, default=40.0)

    heritage_match = heritage_sub.add_parser("match", help="match an AuctionNetwork property against Heritage")
    heritage_match.add_argument("target", help="property URL, slug or numeric property id")
    heritage_match.add_argument("--limit", type=int, default=3)
    heritage_match.add_argument("--json", action="store_true")
    heritage_match.add_argument("--delay", type=float, default=0.5)
    heritage_match.add_argument("--timeout", type=float, default=40.0)
    heritage_match.add_argument("--cookie", default=os.environ.get("AUCTIONNETWORK_COOKIE"))

    palma = sub.add_parser(
        "palma", help="cross-check Palma Auctioneers (their BidNow tenant: bank, firm, venue, POS PDF)"
    )
    palma_sub = palma.add_subparsers(dest="palma_command")

    palma_list = palma_sub.add_parser("list", help="browse Palma listings (palma.bidnow.my)")
    palma_list.add_argument("--state", help="state name, e.g. Penang")
    palma_list.add_argument("--type", dest="property_type", help="property type, e.g. 'Link House / Townhouse / Terrace House'")
    palma_list.add_argument("--min-price", help="minimum reserve price")
    palma_list.add_argument("--max-price", help="maximum reserve price")
    palma_list.add_argument("--date", dest="auction_date", help="auction date, YYYY-MM-DD")
    palma_list.add_argument("--keyword", help="substring of the property title/address")
    palma_list.add_argument("--auction-type", help="LACA / Non-LACA / JomBid")
    palma_list.add_argument("--sort", help="new, date, date-desc, price, price-desc, bmv, bmv-desc")
    palma_list.add_argument("--pages", type=int, default=1, help="how many pages to walk (12 lots per page)")
    palma_list.add_argument("--page", type=int, default=1)
    palma_list.add_argument("--json", action="store_true")
    palma_list.add_argument("--delay", type=float, default=0.5)
    palma_list.add_argument("--timeout", type=float, default=40.0)

    palma_show = palma_sub.add_parser("show", help="one Palma lot by id or URL")
    palma_show.add_argument("target", help="lot id like 294224 or an auction-property URL")
    palma_show.add_argument("--json", action="store_true")
    palma_show.add_argument("--delay", type=float, default=0.5)
    palma_show.add_argument("--timeout", type=float, default=40.0)

    palma_history = palma_sub.add_parser("history", help="earlier rounds of the same property (reserve + POS per round)")
    palma_history.add_argument("target", help="lot id like 294224 or an auction-property URL")
    palma_history.add_argument("--json", action="store_true")
    palma_history.add_argument("--delay", type=float, default=0.5)
    palma_history.add_argument("--timeout", type=float, default=40.0)

    palma_pos = palma_sub.add_parser("pos", help="download the POS PDF (public on BidNow)")
    palma_pos.add_argument("target", help="lot id like 294224 or an auction-property URL")
    palma_pos.add_argument(
        "--link", action="store_true", help="only print the PDF URL, do not download"
    )
    palma_pos.add_argument("-o", "--out", default=".", help="directory to save into")
    palma_pos.add_argument("--force", action="store_true", help="overwrite an existing file")
    palma_pos.add_argument("--json", action="store_true")
    palma_pos.add_argument("--delay", type=float, default=0.5)
    palma_pos.add_argument("--timeout", type=float, default=60.0)

    palma_match = palma_sub.add_parser("match", help="match an AuctionNetwork property against Palma")
    palma_match.add_argument("target", help="property URL, slug or numeric property id")
    palma_match.add_argument("--limit", type=int, default=3)
    palma_match.add_argument("--json", action="store_true")
    palma_match.add_argument("--delay", type=float, default=0.5)
    palma_match.add_argument("--timeout", type=float, default=40.0)
    palma_match.add_argument("--cookie", default=os.environ.get("AUCTIONNETWORK_COOKIE"))

    palma_lookups = palma_sub.add_parser("lookups", help="Palma/BidNow filter vocabulary")
    palma_lookups.add_argument("--refresh", action="store_true")
    palma_lookups.add_argument("--json", action="store_true")
    palma_lookups.add_argument("--delay", type=float, default=0.3)
    palma_lookups.add_argument("--timeout", type=float, default=30.0)

    pah = sub.add_parser(
        "pah", help="cross-check Property Auction House (ebid.auctions.com.my: bank, firm, reserve, POS PDF)"
    )
    pah_sub = pah.add_subparsers(dest="pah_command")

    pah_list = pah_sub.add_parser("list", help="browse the lots in PAH's active eBid rooms")
    pah_list.add_argument("--keyword", help="substring of the address, e.g. 'Shah Alam'")
    pah_list.add_argument("--bank", help="bank name or short name, e.g. 'Public Bank'")
    pah_list.add_argument("--date", dest="auction_date", help="auction date, YYYY-MM-DD")
    pah_list.add_argument("--ref", help="lot reference, e.g. PAH42520")
    pah_list.add_argument("--pages", type=int, default=1, help="how many pages to walk (20 lots per page)")
    pah_list.add_argument("--page", type=int, default=1)
    pah_list.add_argument("--page-size", type=int, default=20)
    pah_list.add_argument("--json", action="store_true")
    pah_list.add_argument("--delay", type=float, default=0.5)
    pah_list.add_argument("--timeout", type=float, default=40.0)

    pah_show = pah_sub.add_parser("show", help="one PAH lot by reference, uuid or portal URL")
    pah_show.add_argument("target", help="reference like PAH42520, room-asset uuid, or eBid URL")
    pah_show.add_argument("--json", action="store_true")
    pah_show.add_argument("--delay", type=float, default=0.5)
    pah_show.add_argument("--timeout", type=float, default=40.0)

    pah_pos = pah_sub.add_parser("pos", help="download the POS PDF (public on eBid)")
    pah_pos.add_argument("target", help="reference like PAH42520, room-asset uuid, or eBid URL")
    pah_pos.add_argument("--link", action="store_true", help="print the URL instead of downloading")
    pah_pos.add_argument("-o", "--out", default=".", help="directory to save into")
    pah_pos.add_argument("--force", action="store_true", help="overwrite an existing file")
    pah_pos.add_argument("--json", action="store_true")
    pah_pos.add_argument("--delay", type=float, default=0.5)
    pah_pos.add_argument("--timeout", type=float, default=60.0)

    pah_rooms = pah_sub.add_parser("rooms", help="PAH's active eBid rooms (venue, date, bank, lot count)")
    pah_rooms.add_argument("--json", action="store_true")
    pah_rooms.add_argument("--delay", type=float, default=0.5)
    pah_rooms.add_argument("--timeout", type=float, default=40.0)

    pah_banks = pah_sub.add_parser("banks", help="banks PAH is auctioning for right now")
    pah_banks.add_argument("--json", action="store_true")
    pah_banks.add_argument("--delay", type=float, default=0.5)
    pah_banks.add_argument("--timeout", type=float, default=30.0)

    pah_match = pah_sub.add_parser("match", help="match an AuctionNetwork property against PAH")
    pah_match.add_argument("target", help="property URL, slug or numeric property id")
    pah_match.add_argument("--limit", type=int, default=3)
    pah_match.add_argument("--json", action="store_true")
    pah_match.add_argument("--delay", type=float, default=0.5)
    pah_match.add_argument("--timeout", type=float, default=40.0)
    pah_match.add_argument("--cookie", default=os.environ.get("AUCTIONNETWORK_COOKIE"))

    ncm = sub.add_parser(
        "ncm", help="cross-check Ng Chan Mau & Co (their own listing: reserve, price cut, POS flag)"
    )
    ncm_sub = ncm.add_subparsers(dest="ncm_command")

    ncm_list = ncm_sub.add_parser("list", help="their /property listing (12 cards per page)")
    ncm_list.add_argument("--keyword", help="their server-side keyword filter")
    ncm_list.add_argument("--page", type=int, default=1)
    ncm_list.add_argument("--state", help="state name as their dropdown spells it")
    ncm_list.add_argument("--prop-type", type=int, help="their numeric property-type code")
    ncm_list.add_argument("--max-price", type=float, help="drop cards above this reserve")
    ncm_list.add_argument("--html", help="parse a page saved from a browser instead of fetching")
    ncm_list.add_argument("--json", action="store_true")
    ncm_list.add_argument("--delay", type=float, default=1.0)
    ncm_list.add_argument("--timeout", type=float, default=40.0)
    ncm_list.add_argument(
        "--cookie",
        default=os.environ.get("AUCTIONNETWORK_COOKIE"),
        help="your own ngchanmau.com session cookie, for a signed-in read",
    )

    ncm_show = ncm_sub.add_parser("show", help="one lot from their detail page (reserve, deposit, venue, gated parties)")
    ncm_show.add_argument("target", help="property URL, or <id>/<slug>, or the numeric id")
    ncm_show.add_argument("--html", help="parse a detail page saved from a browser instead of fetching")
    ncm_show.add_argument("--json", action="store_true")
    ncm_show.add_argument(
        "--no-member",
        dest="member",
        action="store_false",
        help="skip the member-only fields (bank, borrower, reference no., unit no.) of a page you saved while signed in",
    )
    ncm_show.add_argument("--delay", type=float, default=1.0)
    ncm_show.add_argument("--timeout", type=float, default=40.0)
    ncm_show.add_argument(
        "--cookie",
        default=os.environ.get("AUCTIONNETWORK_COOKIE"),
        help="your own ngchanmau.com session cookie, for a signed-in read",
    )

    ncm_login = ncm_sub.add_parser(
        "login",
        help="import the session cookie you copied from your own logged-in browser",
    )
    ncm_login.add_argument("--file", help="read the cookie from this file instead of stdin")
    ncm_login.add_argument(
        "--firefox",
        nargs="?",
        const="",
        metavar="COOKIES_SQLITE",
        help="read this site's cookies straight out of your own Firefox profile (no copying needed)",
    )
    ncm_login.add_argument("--print", dest="show", action="store_true", help="show the masked cookie after saving")

    ncm_sub.add_parser("logout", help="forget the stored session cookie")
    ncm_sub.add_parser("session", help="show whether a session cookie is stored")

    ncm_find = ncm_sub.add_parser("find", help="their listing checked against one AuctionNetwork lot")
    ncm_find.add_argument("target", help="property URL, slug or numeric property id")
    ncm_find.add_argument("--limit", type=int, default=3)
    ncm_find.add_argument("--pages", type=int, default=2, help="keyword-result pages to read per probe")
    ncm_find.add_argument("--state", help="state name as their dropdown spells it")
    ncm_find.add_argument("--html", help="rank the cards in a saved page instead of fetching")
    ncm_find.add_argument("--detail", action="store_true", help="also open each match's detail page")
    ncm_find.add_argument("--json", action="store_true")
    ncm_find.add_argument("--delay", type=float, default=1.0)
    ncm_find.add_argument("--timeout", type=float, default=40.0)
    ncm_find.add_argument(
        "--cookie",
        default=os.environ.get("AUCTIONNETWORK_COOKIE"),
        help="your own ngchanmau.com session cookie, for a signed-in read",
    )

    praise = sub.add_parser(
        "praise", help="cross-check Praise Million (their own event list: ref, date/time, lot count)"
    )
    praise_sub = praise.add_subparsers(dest="praise_command")

    praise_events = praise_sub.add_parser(
        "events", help="their upcoming auction events (the public /events page)"
    )
    praise_events.add_argument("--type", dest="event_kind", choices=("property", "vehicle", "all"), default="property")
    praise_events.add_argument("--refresh", action="store_true", help="ignore the in-process cache")
    praise_events.add_argument("--json", action="store_true")
    praise_events.add_argument("--delay", type=float, default=10.0, help="their robots.txt asks for Crawl-delay: 10")
    praise_events.add_argument("--timeout", type=float, default=40.0)

    praise_show = praise_sub.add_parser("show", help="one event by reference (AMB-270106-1100) or page id")
    praise_show.add_argument("target", help="event reference like AMB-270106-1100, or the numeric event id")
    praise_show.add_argument("--json", action="store_true")
    praise_show.add_argument("--delay", type=float, default=10.0)
    praise_show.add_argument("--timeout", type=float, default=40.0)

    praise_cos = praise_sub.add_parser(
        "cos", help="per-bank sellers' Conditions of Sale links (public /legal-owners/cos page)"
    )
    praise_cos.add_argument("--bank", help="only the row for this bank (name or three-letter code)")
    praise_cos.add_argument("--refresh", action="store_true", help="ignore the in-process cache")
    praise_cos.add_argument("--json", action="store_true")
    praise_cos.add_argument("--delay", type=float, default=10.0)
    praise_cos.add_argument("--timeout", type=float, default=40.0)

    praise_auction = praise_sub.add_parser(
        "auction",
        help="the member lot page /auctions/<id> (needs your own Praise Million cookie)",
    )
    praise_auction.add_argument("target", help="event reference like AMB-270106-1100, or the numeric event id")
    praise_auction.add_argument("--refresh", action="store_true")
    praise_auction.add_argument("--json", action="store_true")
    praise_auction.add_argument("--delay", type=float, default=10.0)
    praise_auction.add_argument("--timeout", type=float, default=40.0)
    praise_auction.add_argument(
        "--cookie",
        default=os.environ.get("AUCTIONNETWORK_PRAISE_COOKIE"),
        help="your own praisemillion.com.my session cookie (defaults to the stored one)",
    )

    praise_login = praise_sub.add_parser(
        "login", help="import the Praise Million session cookie from your own browser"
    )
    praise_login.add_argument("--file", help="read the cookie from this file instead of stdin")
    praise_login.add_argument(
        "--firefox",
        nargs="?",
        const="",
        metavar="COOKIES_SQLITE",
        help="read this site's cookies straight out of your own Firefox profile",
    )
    praise_login.add_argument("--print", dest="show", action="store_true")
    praise_sub.add_parser("logout", help="forget the stored Praise Million cookie")
    praise_sub.add_parser("session", help="show whether a Praise Million cookie is stored")

    praise_find = praise_sub.add_parser(
        "find", help="which Praise Million event an AuctionNetwork lot belongs to (same date + time)"
    )
    praise_find.add_argument("target", help="property URL, slug or numeric property id")
    praise_find.add_argument("--limit", type=int, default=3)
    praise_find.add_argument("--json", action="store_true")
    praise_find.add_argument("--delay", type=float, default=10.0)
    praise_find.add_argument("--timeout", type=float, default=40.0)
    praise_find.add_argument("--cookie", default=os.environ.get("AUCTIONNETWORK_COOKIE"))

    arena_match = arena_sub.add_parser(
        "match", help="find the Arena lot behind an auctionnetwork property"
    )
    arena_match.add_argument("target", help="property URL, slug or numeric property id")
    arena_match.add_argument("--limit", type=int, default=3)
    arena_match.add_argument("--json", action="store_true")
    arena_match.add_argument("--delay", type=float, default=0.5)
    arena_match.add_argument("--timeout", type=float, default=40.0)
    arena_match.add_argument("--cookie", default=os.environ.get("AUCTIONNETWORK_COOKIE"))

    cross = sub.add_parser(
        "cross",
        help="one AuctionNetwork lot checked against every auctioneer at once",
    )
    cross.add_argument("target", help="property URL, slug or numeric property id")
    cross.add_argument(
        "--sources",
        help=f"comma separated subset of: {','.join(cross_check.NAMES)}",
    )
    cross.add_argument("--limit", type=int, default=2, help="hits to keep per source")
    cross.add_argument("--json", action="store_true")
    cross.add_argument(
        "--strict",
        action="store_true",
        help="keep only hits that share a street or project name (drop postcode-only ones)",
    )
    cross.add_argument("--delay", type=float, default=1.0)
    cross.add_argument("--timeout", type=float, default=40.0)
    cross.add_argument(
        "--cookie",
        default=os.environ.get("AUCTIONNETWORK_COOKIE"),
        help="session cookie for the sources that accept one (Ng Chan Mau)",
    )

    fair_for = sub.add_parser(
        "fair-for", help="find the auction fair (auctioneer, bank, venue) listing a property"
    )
    fair_for.add_argument("target", help="property URL, slug or numeric property id")
    fair_for.add_argument("--month", action="append", help="only scan this month (repeatable, YYYY-MM)")
    fair_for.add_argument("--refresh", action="store_true", help="rebuild the cached fair index")
    fair_for.add_argument("--json", action="store_true")
    fair_for.add_argument("--delay", type=float, default=0.4)
    fair_for.add_argument("--timeout", type=float, default=30.0)
    fair_for.add_argument("--cookie", default=os.environ.get("AUCTIONNETWORK_COOKIE"))

    calendar = sub.add_parser("calendar", help="auction fair counts per day")
    calendar.add_argument("--month", help="calendar month, YYYY-MM (default: current month)")
    calendar.add_argument("--json", action="store_true")
    calendar.add_argument("--delay", type=float, default=0.4)
    calendar.add_argument("--timeout", type=float, default=30.0)
    calendar.add_argument("--cookie", default=os.environ.get("AUCTIONNETWORK_COOKIE"))

    archive = sub.add_parser(
        "archive",
        help="keep a local record of listings the site has since hidden (sold / called off / gone)",
    )
    archive_sub = archive.add_subparsers(dest="archive_command")

    archive_scan = archive_sub.add_parser("scan", help="walk sitemap.xml and record every property's status")
    archive_scan.add_argument("--limit", type=int, help="stop after N property pages")
    archive_scan.add_argument("--delay", type=float, default=0.4, help="seconds between requests (default 0.4)")
    archive_scan.add_argument("--timeout", type=float, default=30.0)
    archive_scan.add_argument("--cookie", default=os.environ.get("AUCTIONNETWORK_COOKIE"))
    archive_scan.add_argument("--file", help="SQLite file (default ~/.config/auctionnetwork/archive.sqlite)")
    archive_scan.add_argument("--json", action="store_true")

    archive_ls = archive_sub.add_parser("ls", help="list what the archive knows")
    archive_ls.add_argument("--status", choices=past_listings.STATUSES, help="Sold / Called Off / Gone / Active")
    archive_ls.add_argument("--state", help="state name, e.g. Selangor")
    archive_ls.add_argument("-q", "--query", help="address, slug or property id")
    archive_ls.add_argument("--since", metavar="YYYY-MM-DD", help="auction date on or after this day")
    archive_ls.add_argument("--limit", type=int, default=40)
    archive_ls.add_argument("--file", help="SQLite file")
    archive_ls.add_argument("--json", action="store_true")
    archive_ls.add_argument("--csv", action="store_true")

    archive_stats = archive_sub.add_parser("stats", help="how much the archive covers")
    archive_stats.add_argument("--file", help="SQLite file")
    archive_stats.add_argument("--json", action="store_true")

    lookups = sub.add_parser("lookups", help="print valid state, category and sort values")
    lookups.add_argument("--json", action="store_true")
    lookups.add_argument("--refresh", action="store_true")
    lookups.add_argument("--delay", type=float, default=0.4)
    lookups.add_argument("--timeout", type=float, default=30.0)
    lookups.add_argument("--cookie", default=os.environ.get("AUCTIONNETWORK_COOKIE"))

    return parser


def make_client(args: argparse.Namespace) -> AuctionNetworkClient:
    cookie = getattr(args, "cookie", None) or session.AN_STORE.load()
    http = HttpClient(cookie=cookie, timeout=args.timeout, delay=getattr(args, "delay", 0.4))
    return AuctionNetworkClient(http=http)


def filters_from(args: argparse.Namespace) -> dict:
    return {
        "q": args.keyword,
        "state": args.state,
        "category": args.category,
        "min_price": args.min_price,
        "max_price": args.max_price,
        "listing_type": args.listing_type,
        "sort": args.sort,
        "auction_fair": args.auction_fair,
    }


def render_table(columns: list[tuple], rows: list[dict], width: int | None = None) -> str:
    width = width or shutil.get_terminal_size((150, 24)).columns
    headers = [header for _, header, _ in columns]
    cells: list[list[str]] = []
    for row in rows:
        line = []
        for key, _, _ in columns:
            value = row.get(key)
            if key in ("reserved_price", "sold_price", "reserve_price", "previous_price"):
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

    # Only the widest (free-text) column grows into leftover terminal width.
    specs = [spec for _, _, spec in columns]
    flexible = specs.index(max(specs))
    if specs[flexible] >= 20:
        used = sum(widths) + 2 * (len(widths) - 1)
        widths[flexible] = max(widths[flexible], widths[flexible] + (width - used))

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
    return {
        key: value
        for key, value in item.items()
        if not isinstance(value, (dict, list))
    }


def cmd_search(args: argparse.Namespace) -> int:
    client = make_client(args)
    if args.page and (args.limit or args.pages):
        print("error: --page cannot be combined with --limit or --pages", file=sys.stderr)
        return 2
    if args.page:
        result = client.search(page=args.page, **filters_from(args))
        items, total = result["items"], result["total"]
    else:
        items = list(client.iter_items(limit=args.limit, pages=args.pages, **filters_from(args)))
        total = client.last_total

    if args.download_photos:
        download_photos_for(items, client, args.download_photos)
    emit(items, args, ITEM_COLUMNS, total=total)
    return 0


def download_photos_for(items: list[dict], client: AuctionNetworkClient, directory: str) -> None:
    saved = 0
    for item in items:
        try:
            detail = client.detail(item["slug"])
        except (HttpError, NotFound) as exc:
            print(f"  skip {item['slug']}: {exc}", file=sys.stderr)
            continue
        if not detail.get("photos"):
            continue
        files = client.download_photos(detail, directory)
        item["photo_files"] = [entry["file"] for entry in files]
        saved += len(files)
        print(f"  saved {len(files)} photo(s) for {item['slug']}", file=sys.stderr)
    print(f"photos: {saved} file(s) from {len(items)} result(s)", file=sys.stderr)


def cmd_show(args: argparse.Namespace) -> int:
    html = None
    if args.html:
        try:
            html = Path(args.html).read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            print(f"error: cannot read {args.html}: {exc}", file=sys.stderr)
            return 1
    detail = make_client(args).detail(args.target, html=html)
    if detail.get("premium_gated") and session.AN_STORE.load():
        print(
            "note: 会员字段还是被挡着 —— 本地存的 Cookie 可能已过期，重新 auction login 一次。",
            file=sys.stderr,
        )
    if args.json:
        print(json.dumps(detail, indent=2, ensure_ascii=False))
        return 0
    print_detail(detail)
    return 0


def cmd_history(args: argparse.Namespace) -> int:
    rows = make_client(args).detail(args.target)["previous_auctions"]
    if args.json:
        print(json.dumps(rows, indent=2, ensure_ascii=False))
        return 0
    print_history(rows)
    return 0


def cmd_photos(args: argparse.Namespace) -> int:
    client = make_client(args)
    detail = client.detail(args.target)
    if not detail.get("photos"):
        print("No photos for this property.", file=sys.stderr)
        return 1
    files = client.download_photos(detail, args.out, force=args.force)
    if args.json:
        print(json.dumps(files, indent=2, ensure_ascii=False))
        return 0
    for entry in files:
        print(f"{'saved ' if entry['downloaded'] else 'exists'} {entry['file']}")
    return 0


def cmd_docs(args: argparse.Namespace) -> int:
    client = make_client(args)
    detail = client.detail(args.target)
    if not detail.get("documents"):
        if detail.get("document_labels"):
            labels = ", ".join(detail["document_labels"])
            print(f"error: documents are members-only on the site ({labels})", file=sys.stderr)
            if session.AN_STORE.load():
                print("note: 本地存的 Cookie 可能已过期，重新 auction login 一次。", file=sys.stderr)
        else:
            print("error: this property has no documents", file=sys.stderr)
        return 1
    files = client.download_documents(detail, args.out, force=args.force)
    if args.json:
        print(json.dumps(files, indent=2, ensure_ascii=False))
        return 0
    for entry in files:
        print(f"{'saved ' if entry['downloaded'] else 'exists'} {entry['file']}")
    return 0


def cmd_fairs(args: argparse.Namespace) -> int:
    client = make_client(args)
    result = client.fairs(month=args.month, day=args.day)
    fairs = result["fairs"]
    if args.download_flyers:
        saved = 0
        for fair in fairs:
            if not fair.get("slug") or not fair.get("flyers"):
                continue
            try:
                detail = client.fair(fair["slug"])
            except (HttpError, NotFound):
                continue
            files = client.download_flyers(detail, args.download_flyers)
            fair["flyer_files"] = [entry["file"] for entry in files]
            saved += len(files)
        print(f"flyers: {saved} file(s)", file=sys.stderr)
    if args.json:
        print(json.dumps(fairs, indent=2, ensure_ascii=False))
        return 0
    if not fairs:
        print("No auction fairs.")
        return 0
    print(render_table(FAIR_COLUMNS, fairs))
    flyers = sum(1 for fair in fairs if fair.get("flyers"))
    print(f"\n{len(fairs)} fair(s) · {flyers} with flyers")
    return 0


def cmd_fair(args: argparse.Namespace) -> int:
    client = make_client(args)
    fair = client.fair(args.target)
    if args.download_flyers:
        files = client.download_flyers(fair, args.download_flyers)
        fair["flyer_files"] = [entry["file"] for entry in files]
    if args.json:
        print(json.dumps(fair, indent=2, ensure_ascii=False))
        return 0
    print_fair(fair)
    return 0


def make_ehsan(args: argparse.Namespace) -> EhsanClient:
    return EhsanClient(http=HttpClient(delay=args.delay, timeout=args.timeout))


def print_ehsan(detail: dict) -> None:
    when = " ".join(part for part in (detail.get("auction_date"), detail.get("auction_time")) if part)
    state_tenure = " / ".join(
        part for part in (detail.get("state"), detail.get("tenure")) if part
    )
    lines = [
        f"{detail.get('ref')}  ·  {detail.get('property_type') or '-'}",
        "",
        f"  Address      {detail.get('address') or '-'}",
        f"  Reserve      {'RM ' + money(detail.get('reserve_price')) if detail.get('reserve_price') else '-'}",
        f"  Auction      {when or '-'}",
        f"  Venue        {detail.get('auction_venue') or '-'}",
        f"  Bank         {detail.get('bank') or '-'}",
        f"  Borrower     {detail.get('borrower') or '-'}",
        f"  Auctioneer   {detail.get('auctioneer') or '-'}",
        f"  Deposit      {detail.get('deposit') or '-'}",
        f"  State        {state_tenure or '-'}",
        f"  Size         {format(detail['size'], ',.0f') if detail.get('size') else '-'}",
        "  POS          on request (Ehsan emails it after you submit the form)",
        f"  Link         {detail.get('url')}",
    ]
    print("\n".join(lines))


def cmd_ehsan_match(args: argparse.Namespace) -> int:
    property_detail = make_client(args).detail(args.target)
    matches = make_ehsan(args).find(
        property_detail.get("address"),
        limit=args.limit,
        refresh=args.refresh,
        max_pages=args.pages,
    )
    if args.json:
        payload = {"property": property_detail, "matches": matches}
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0 if matches else 1
    print(property_detail.get("address") or "-")
    print(
        f"  reserve RM {money(property_detail.get('reserved_price'))}"
        f"  ·  auction {property_detail.get('auction_date') or '-'}"
        f" {property_detail.get('auction_time') or ''}".rstrip()
    )
    if not matches:
        print(
            "no Ehsan listing matched this address (index covers Ehsan's current listings only)",
            file=sys.stderr,
        )
        return 1
    print("\nEhsan candidates")
    for entry in matches:
        when = " ".join(part for part in (entry.get("auction_date"), entry.get("auction_time")) if part)
        print(f"  [{entry['score']:.2f}] {entry['ref']}  {entry.get('lot') or ''}")
        print(f"         {entry.get('address')}")
        print(f"         reserve RM {money(entry.get('reserve_price'))} · {when or '-'}")
        print(f"         {entry.get('url')}")
    print("\nNote: Ehsan shows bank/borrower/venue on the listing page; POS is sent on request.")
    return 0


def cmd_ehsan(args: argparse.Namespace) -> int:
    sub = getattr(args, "ehsan_command", None)
    if sub == "match":
        return cmd_ehsan_match(args)
    if sub not in ("list", "show"):
        print("usage: auction ehsan {list,show,match} ...", file=sys.stderr)
        return 2
    client = make_ehsan(args)
    if sub == "list":
        result = client.listing(page=args.page, source=args.source)
        if args.json:
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0
        items = result["items"]
        if not items:
            print("No listings.")
            return 0
        print(render_table(EHSAN_COLUMNS, items))
        print(
            f"{len(items)} of {result.get('total') or '?'} on page {args.page}"
            f" of {result.get('last_page') or '?'} (source: {args.source})"
        )
        return 0
    if sub == "show":
        try:
            detail = client.property(args.target)
        except (NotFound, HttpError, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(detail, indent=2, ensure_ascii=False))
        else:
            print_ehsan(detail)
        return 0
    print("usage: auction ehsan {list,show,match} ...", file=sys.stderr)
    return 2


def make_rajan(args: argparse.Namespace) -> RajanClient:
    return RajanClient(http=HttpClient(delay=args.delay, timeout=args.timeout))


def print_rajan(detail: dict) -> None:
    when = " ".join(part for part in (detail.get("auction_date"), detail.get("auction_time")) if part)
    lines = [
        f"{detail.get('ref')}  ·  {detail.get('property_type') or '-'}",
        "",
        f"  Address      {detail.get('address') or '-'}",
        f"  Lot          {detail.get('lot') or '-'}",
        f"  Reserve      {'RM ' + money(detail.get('reserve_price')) if detail.get('reserve_price') else '-'}",
        f"  Auction      {when or detail.get('auction_datetime_label') or '-'}",
        f"  Venue        {detail.get('auction_venue') or '-'}",
        f"  Bank         {detail.get('bank') or '-'}",
        f"  Borrower     {detail.get('borrower') or '-'}",
        f"  Deposit      {detail.get('deposit') or '-'}",
        f"  Tenure       {detail.get('tenure') or '-'}",
        f"  Size         {detail.get('land_area') or '-'}",
        f"  POS          {detail.get('pos_url') or 'not published'}",
        f"  Link         {detail.get('url')}",
    ]
    print("\n".join(lines))


def cmd_rajan_match(args: argparse.Namespace) -> int:
    property_detail = make_client(args).detail(args.target)
    matches = make_rajan(args).find(property_detail.get("address"), limit=args.limit, refresh=args.refresh)
    if args.json:
        print(json.dumps({"property": property_detail, "matches": matches}, indent=2, ensure_ascii=False))
        return 0 if matches else 1
    print(property_detail.get("address") or "-")
    print(
        f"  reserve RM {money(property_detail.get('reserved_price'))}"
        f"  ·  auction {property_detail.get('auction_date') or '-'}"
        f" {property_detail.get('auction_time') or ''}".rstrip()
    )
    if not matches:
        print(
            "no Rajan lot matched this address (their search ignores keywords, so only the"
            " featured / search / sold pages are indexed; open https://www.rajanauctioneers.com/ to browse)",
            file=sys.stderr,
        )
        return 1
    print("\nRajan candidates")
    for entry in matches:
        when = " ".join(part for part in (entry.get("auction_date"), entry.get("auction_time")) if part)
        print(f"  [{entry['score']:.2f}] {entry['ref']}  {entry.get('property_type') or ''}")
        print(f"         {entry.get('address')}")
        print(f"         reserve RM {money(entry.get('reserve_price'))} · {when or '-'}")
        print(f"         {entry.get('url')}")
    print("\nNext: `auction rajan show <id>` for bank/borrower, `auction rajan pos <id>` for the POS PDF.")
    return 0


def cmd_rajan(args: argparse.Namespace) -> int:
    sub = getattr(args, "rajan_command", None)
    if sub == "match":
        return cmd_rajan_match(args)
    if sub not in ("list", "show", "pos"):
        print("usage: auction rajan {list,show,pos,match} ...", file=sys.stderr)
        return 2
    client = make_rajan(args)
    if sub == "list":
        try:
            if args.source == "all":
                items = list(client.iter_listings())
                result = {"items": items, "source": "all", "count": len(items)}
            else:
                result = client.listing(source=args.source, state=args.state)
        except (HttpError, OSError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0
        items = result["items"]
        if not items:
            print("No listings.")
            return 0
        print(render_table(RAJAN_COLUMNS, items))
        print(f"{len(items)} listings (source: {result['source']})")
        return 0
    if sub == "show":
        try:
            detail = client.property(args.target)
        except (NotFound, HttpError, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(detail, indent=2, ensure_ascii=False))
        else:
            print_rajan(detail)
        return 0
    if sub == "pos":
        try:
            saved = client.download_pos(args.target, args.out, force=args.force)
        except NotFound as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(saved, indent=2, ensure_ascii=False))
        else:
            print(f"{'saved ' if saved['downloaded'] else 'exists'} {saved['file']}")
        return 0
    print("usage: auction rajan {list,show,pos,match} ...", file=sys.stderr)
    return 2


def make_arena(args: argparse.Namespace) -> ArenaClient:
    return ArenaClient(http=HttpClient(delay=args.delay, timeout=args.timeout))


def print_arena(detail: dict) -> None:
    when = " ".join(part for part in (detail.get("auction_date"), detail.get("auction_time")) if part)
    lines = [
        f"{detail.get('ref')}  ·  {detail.get('property_type') or '-'}",
        "",
        f"  Address      {detail.get('address') or '-'}",
        f"  Bank         {detail.get('bank') or '-'}",
        f"  Firm         {detail.get('firm') or '-'}",
        f"  Auction      {when or '-'}",
        f"  Reserve      {'RM ' + money(detail.get('reserve_price')) if detail.get('reserve_price') else '-'}",
        f"  Market       {'RM ' + money(detail.get('market_price')) if detail.get('market_price') else '-'}",
        f"  POS          {detail.get('pos_status') or '-'}",
        f"  Tags         {', '.join(detail.get('tags') or []) or '-'}",
        f"  Link         {detail.get('url')}",
    ]
    print("\n".join(lines))


def cmd_arena_match(args: argparse.Namespace) -> int:
    property_detail = make_client(args).detail(args.target)
    matches = make_arena(args).find(property_detail.get("address"), limit=args.limit)
    if args.json:
        print(json.dumps({"property": property_detail, "matches": matches}, indent=2, ensure_ascii=False))
        return 0 if matches else 1
    print(property_detail.get("address") or "-")
    if not matches:
        print("no Arena lot matched this address", file=sys.stderr)
        return 1
    print("\nArena Auctioneers candidates")
    for entry in matches:
        print(f"  [{entry['score']:.2f}] {entry['ref']}  {entry.get('bank') or ''}  RM {money(entry.get('reserve_price'))}")
        print(f"         {entry.get('address')}")
        print(f"         {entry.get('auction_when') or '-'} · LACA={entry.get('laca')}")
        print(f"         {entry.get('url')}")
    print("\nNext: `auction arena show <lot>` for the firm, `auction arena pos <lot> -o ./pos` for the POS PDF.")
    return 0


def make_heritage(args: argparse.Namespace) -> HeritageClient:
    return HeritageClient(http=HttpClient(delay=args.delay, timeout=args.timeout))


def print_heritage(detail: dict) -> None:
    when = " ".join(part for part in (detail.get("auction_date"), detail.get("auction_time")) if part)
    lines = [
        f"{detail.get('ref')}  ·  {detail.get('title') or '-'}",
        "",
        f"  Address      {detail.get('address') or '-'}",
        f"  Type         {detail.get('property_type') or '-'}",
        f"  Tenure       {detail.get('tenure') or '-'}",
        f"  Restriction  {detail.get('restriction') or '-'}",
        f"  Size         {detail.get('size') or '-'}",
        f"  Reserve      {'RM ' + money(detail.get('reserve_price')) if detail.get('reserve_price') else '-'}",
        f"  Auction      {when or '-'}",
        f"  Venue        {detail.get('venue') or '-'}",
        f"  Auction type {detail.get('auction_type') or '-'}",
        f"  Bank         {detail.get('bank') or '-'}",
        f"  Borrower     {detail.get('borrower') or '-'}",
        f"  Race         {detail.get('borrower_race') or '-'}",
        f"  Solicitor    {detail.get('solicitor') or '-'}",
        f"  Deposit      {detail.get('deposit') or '-'}",
        f"  Reference    {detail.get('reference') or '-'}",
        f"  POS          {detail.get('pos_url') or 'not published'}",
        f"  Link         {detail.get('url')}",
    ]
    print("\n".join(lines))


def cmd_heritage_match(args: argparse.Namespace) -> int:
    property_detail = make_client(args).detail(args.target)
    matches = make_heritage(args).find(property_detail.get("address"), limit=args.limit)
    if args.json:
        print(json.dumps({"property": property_detail, "matches": matches}, indent=2, ensure_ascii=False))
        return 0 if matches else 1
    print(property_detail.get("address") or "-")
    if not matches:
        print("no Heritage lot matched this address", file=sys.stderr)
        return 1
    print("\nHeritage Auctioneers candidates")
    for entry in matches:
        extra = entry.get("detail") or {}
        when = " ".join(part for part in (extra.get("auction_date"), extra.get("auction_time")) if part)
        print(f"  [{entry['score']:.2f}] {extra.get('address')}")
        print(f"         {extra.get('bank') or '-'} · {when or '-'} · ref {extra.get('reference') or '-'}")
        print(f"         borrower {extra.get('borrower') or '-'} · POS {extra.get('pos_url') or 'not published'}")
        print(f"         {entry.get('url')}")
    print("\nNext: `auction heritage show <ref>` for the full record.")
    return 0


def cmd_heritage(args: argparse.Namespace) -> int:
    sub = getattr(args, "heritage_command", None)
    if sub == "match":
        return cmd_heritage_match(args)
    if sub not in ("list", "show", "pos", "upcoming"):
        print("usage: auction heritage {list,upcoming,show,pos,match} ...", file=sys.stderr)
        return 2
    client = make_heritage(args)
    if sub == "upcoming":
        try:
            result = client.upcoming()
        except (HttpError, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0
        if not result["items"]:
            print("No upcoming lots.")
            return 0
        print(render_table(HERITAGE_COLUMNS, result["items"]))
        print(f"{len(result['items'])} lots in the current round (source: heritageauctioneers.my)")
        return 0
    if sub == "list":
        try:
            if args.pages > 1:
                items: list[dict] = []
                for page in range(args.page, args.page + args.pages):
                    batch = client.search(
                        address=args.address,
                        state=args.state,
                        property_type=args.property_type,
                        page=page,
                    )
                    items.extend(batch["items"])
                    if not batch["items"] or page >= batch["last_page"]:
                        break
                result = {"items": items, "count": len(items)}
            else:
                result = client.search(
                    address=args.address,
                    state=args.state,
                    property_type=args.property_type,
                    page=args.page,
                )
        except (HttpError, OSError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0
        if not result["items"]:
            print("No listings.")
            return 0
        print(render_table(HERITAGE_COLUMNS, result["items"]))
        print(f"{len(result['items'])} lots (source: heritageauctioneers.my, 5 per page)")
        return 0
    if sub == "show":
        try:
            detail = client.property(args.target)
        except (NotFound, HttpError, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(detail, indent=2, ensure_ascii=False))
        else:
            print_heritage(detail)
        return 0
    try:
        link = client.pos_link(args.target)
    except (NotFound, HttpError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(link, indent=2, ensure_ascii=False))
        return 0
    if not link.get("url"):
        print("this lot has no POS PDF on the site", file=sys.stderr)
        return 1
    print(f"POS PDF  {link['url']}")
    print(f"  {link['note']}")
    return 0


def make_palma(args: argparse.Namespace) -> PalmaClient:
    return PalmaClient(http=HttpClient(delay=args.delay, timeout=args.timeout))


def print_palma(detail: dict) -> None:
    when = " ".join(part for part in (detail.get("auction_date"), detail.get("auction_time")) if part)
    lines = [
        f"{detail.get('ref')}  ·  {detail.get('property_type') or '-'}",
        "",
        f"  Address      {detail.get('address') or '-'}",
        f"  Bank         {detail.get('bank') or '-'}",
        f"  Solicitor    {detail.get('solicitor') or '-'}",
        f"  Defendant    {detail.get('defendant') or '-'}",
        f"  Auction      {when or '-'}",
        f"  Type         {detail.get('auction_type') or '-'} · {detail.get('listing_type') or '-'}",
        f"  Venue        {detail.get('venue') or '-'}",
        f"  Reserve      {'RM ' + money(detail.get('reserve_price')) if detail.get('reserve_price') else '-'}",
        f"  Market       {'RM ' + money(detail.get('market_value')) if detail.get('market_value') else '-'}",
        f"  Deposit      {detail.get('deposit') or (str(detail.get('deposit_percent')) + '%' if detail.get('deposit_percent') else '-')}",
        f"  Reference    {detail.get('reference') or '-'}",
        f"  POS          {'yes' if detail.get('pos_available') else 'not published'}",
        f"  Link         {detail.get('url')}",
    ]
    print("\n".join(lines))
    rounds = detail.get("rounds") or []
    if rounds:
        print("\n  Rounds (this lot + earlier)")
        for entry in rounds:
            price = f"RM {money(entry.get('reserve_price'))}" if entry.get("reserve_price") else "-"
            print(f"    {entry.get('auction_date') or '-':<11} {entry.get('auction_time') or '':<9} {price:>14}  {entry.get('reference') or '-'}")


def cmd_palma_match(args: argparse.Namespace) -> int:
    property_detail = make_client(args).detail(args.target)
    matches = make_palma(args).find(property_detail.get("address"), limit=args.limit)
    if args.json:
        print(json.dumps({"property": property_detail, "matches": matches}, indent=2, ensure_ascii=False))
        return 0 if matches else 1
    print(property_detail.get("address") or "-")
    if not matches:
        print("no Palma lot matched this address", file=sys.stderr)
        return 1
    print("\nPalma Auctioneers candidates")
    for entry in matches:
        extra = entry.get("detail") or {}
        print(f"  [{entry['score']:.2f}] {entry['ref']} · {extra.get('bank') or '-'} · RM {money(entry.get('reserve_price'))}")
        print(f"         {entry.get('address')}")
        print(f"         {(entry.get('auction_date') or '-')} {entry.get('auction_time') or ''} · {extra.get('venue') or '-'} · ref {entry.get('reference') or '-'}")
        if extra.get("pos_url"):
            print(f"         POS {extra['pos_url']}")
        print(f"         {entry.get('url')}")
    print("\nNext: `auction palma show <lot>` for the full record, `auction palma pos <lot> -o ./pos` for the PDF.")
    return 0


def cmd_palma(args: argparse.Namespace) -> int:
    sub = getattr(args, "palma_command", None)
    if sub == "match":
        return cmd_palma_match(args)
    if sub == "lookups":
        client = make_palma(args)
        names = client.lookups(refresh=args.refresh)["names"]
        if args.json:
            print(json.dumps(names, indent=2, ensure_ascii=False))
            return 0
        for kind, table in names.items():
            print(f"{kind}:")
            for label in sorted(set(table.values())):
                print(f"  {label}")
        return 0
    if sub not in ("list", "show", "history", "pos"):
        print("usage: auction palma {list,show,history,pos,match,lookups} ...", file=sys.stderr)
        return 2
    client = make_palma(args)
    if sub == "list":
        try:
            if args.pages > 1:
                items: list[dict] = []
                total = 0
                for page in range(args.page, args.page + args.pages):
                    batch = client.search(
                        state=args.state,
                        property_type=args.property_type,
                        min_price=args.min_price,
                        max_price=args.max_price,
                        auction_date=args.auction_date,
                        keyword=args.keyword,
                        auction_type=args.auction_type,
                        sort=args.sort,
                        page=page,
                    )
                    items.extend(batch["items"])
                    total = batch["total"]
                    if page >= batch["last_page"]:
                        break
                result = {"items": items, "total": total, "page": args.page}
            else:
                result = client.search(
                    state=args.state,
                    property_type=args.property_type,
                    min_price=args.min_price,
                    max_price=args.max_price,
                    auction_date=args.auction_date,
                    keyword=args.keyword,
                    auction_type=args.auction_type,
                    sort=args.sort,
                    page=args.page,
                )
        except (HttpError, OSError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0
        if not result["items"]:
            print("No listings.")
            return 0
        print(render_table(PALMA_COLUMNS, result["items"]))
        print(f"{len(result['items'])} lots (source: palma.bidnow.my, total {result.get('total')})")
        return 0
    if sub == "show":
        detail = client.detail(args.target)
        if args.json:
            print(json.dumps(detail, indent=2, ensure_ascii=False))
        else:
            print_palma(detail)
        return 0
    if sub == "history":
        history = client.history(args.target)
        if args.json:
            print(json.dumps(history, indent=2, ensure_ascii=False))
            return 0
        print(history.get("address") or "-")
        if not history["rounds"]:
            print("no rounds recorded for this property")
            return 0
        print(f"\n{'DATE':<11} {'TIME':<9} {'RESERVE (RM)':>14}  {'RESULT (RM)':>12}  REFERENCE")
        for entry in history["rounds"]:
            reserve = money(entry.get("reserve_price")) if entry.get("reserve_price") else "-"
            result = money(entry.get("result_price")) if entry.get("result_price") else "-"
            print(f"{entry.get('auction_date') or '-':<11} {entry.get('auction_time') or '':<9} {reserve:>14}  {result:>12}  {entry.get('reference') or '-'}")
        return 0
    if args.link:
        link = client.pos_link(args.target)
        if args.json:
            print(json.dumps(link, indent=2, ensure_ascii=False))
        elif link["url"]:
            print(f"Palma {link['ref']} POS PDF")
            print(f"  {link['url']}")
        else:
            print(f"Palma {link['ref']} has no POS file", file=sys.stderr)
            return 1
        return 0
    saved = client.download_pos(args.target, directory=args.out, force=args.force)
    if args.json:
        print(json.dumps(saved, indent=2, ensure_ascii=False))
    else:
        print(f"{'saved ' if saved['downloaded'] else 'exists'} {saved['file']}")
        print(f"source  {saved['url']}")
    return 0


def make_pah(args: argparse.Namespace) -> PahClient:
    return PahClient(http=HttpClient(delay=args.delay, timeout=args.timeout))


def print_pah(detail: dict) -> None:
    when = " ".join(part for part in (detail.get("auction_date"), detail.get("auction_time")) if part)
    size = " ".join(part for part in (detail.get("size"), detail.get("size_unit")) if part)
    lines = [
        f"{detail.get('ref')}  ·  {detail.get('property_type') or '-'}  ·  {detail.get('status') or '-'}",
        "",
        f"  Address      {detail.get('address') or '-'}",
        f"  Bank         {detail.get('bank') or '-'}",
        f"  Solicitor    {detail.get('solicitor') or '-'}",
        f"  Auction      {when or '-'}",
        f"  Room         {detail.get('room') or '-'}",
        f"  Lot No.      {detail.get('lot') or '-'}",
        f"  Reserve      {'RM ' + money(detail.get('reserve_price')) if detail.get('reserve_price') else '-'}",
        f"  Size         {size or '-'}",
        f"  Tenure       {detail.get('tenure') or '-'}",
        f"  Description  {detail.get('description') or '-'}",
        f"  POS          {'yes' if detail.get('pos_available') else 'not published'}",
        f"  Photos       {len(detail.get('images') or [])}",
        f"  Link         {detail.get('url') or '-'}",
    ]
    print("\n".join(lines))


def cmd_pah_match(args: argparse.Namespace) -> int:
    property_detail = make_client(args).detail(args.target)
    matches = make_pah(args).find(property_detail.get("address"), limit=args.limit)
    if args.json:
        print(json.dumps({"property": property_detail, "matches": matches}, indent=2, ensure_ascii=False))
        return 0 if matches else 1
    print(property_detail.get("address") or "-")
    if not matches:
        print("no PAH lot matched this address", file=sys.stderr)
        return 1
    print("\nProperty Auction House candidates")
    for entry in matches:
        price = f"RM {money(entry['reserve_price'])}" if entry.get("reserve_price") else "-"
        print(f"  [{entry['score']:.2f}] {entry['ref']} · {entry.get('bank') or '-'} · {price}")
        print(f"         {entry.get('address')}")
        print(f"         {(entry.get('auction_date') or '-')} {entry.get('auction_time') or ''} · {entry.get('room') or '-'} · {entry.get('solicitor') or '-'}")
        if entry.get("pos_url"):
            print(f"         POS {entry['pos_url']}")
        print(f"         {entry.get('url') or '-'}")
    print("\nNext: `auction pah show <ref>` for the full record, `auction pah pos <ref> -o ./pos` for the PDF.")
    return 0


def cmd_pah(args: argparse.Namespace) -> int:
    sub = getattr(args, "pah_command", None)
    if sub == "match":
        return cmd_pah_match(args)
    if sub not in ("list", "show", "pos", "rooms", "banks"):
        print("usage: auction pah {list,show,pos,rooms,banks,match} ...", file=sys.stderr)
        return 2
    client = make_pah(args)
    if sub == "banks":
        banks = client.banks()
        if args.json:
            print(json.dumps(banks, indent=2, ensure_ascii=False))
            return 0
        for bank in banks:
            print(f"  {bank.get('short_name') or bank.get('name')}  ·  {bank.get('name')}")
        return 0
    if sub == "rooms":
        rooms = client.rooms()
        if args.json:
            print(json.dumps(rooms, indent=2, ensure_ascii=False))
            return 0
        if not rooms:
            print("No active rooms.")
            return 0
        print(f"{'DATE':<11} {'TIME':<9} {'LOTS':>4}  {'BANK':<26} ROOM")
        for room in rooms:
            print(
                f"{room.get('auction_date') or '-':<11} {room.get('auction_time') or '':<9} "
                f"{room.get('lots') or 0:>4}  {(room.get('bank') or '-')[:26]:<26} {room.get('room') or '-'}"
            )
        print(f"{len(rooms)} rooms (source: ebid.auctions.com.my)")
        return 0
    if sub == "list":
        try:
            if args.pages > 1:
                items: list[dict] = []
                for page in range(args.page, args.page + args.pages):
                    batch = client.search(
                        keyword=args.keyword,
                        bank=args.bank,
                        auction_date=args.auction_date,
                        ref=args.ref,
                        page=page,
                        page_size=args.page_size,
                    )
                    items.extend(batch["items"])
                    if page >= batch["pages"]:
                        break
                result = {"items": items, "total": len(items), "page": args.page}
            else:
                result = client.search(
                    keyword=args.keyword,
                    bank=args.bank,
                    auction_date=args.auction_date,
                    ref=args.ref,
                    page=args.page,
                    page_size=args.page_size,
                )
        except (HttpError, OSError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0
        if not result["items"]:
            print("No listings.")
            return 0
        print(render_table(PAH_COLUMNS, result["items"]))
        print(f"{len(result['items'])} lots (source: ebid.auctions.com.my, total {result.get('total')})")
        return 0
    if sub == "show":
        detail = client.detail(args.target)
        if args.json:
            print(json.dumps(detail, indent=2, ensure_ascii=False))
        else:
            print_pah(detail)
        return 0
    if args.link:
        link = client.pos_link(args.target)
        if args.json:
            print(json.dumps(link, indent=2, ensure_ascii=False))
        elif link["url"]:
            print(f"PAH {link['ref']} POS PDF  ({pah_filename(link['ref'])})")
            print(f"  {link['url']}")
        else:
            print(f"PAH lot {link['ref']} has no POS file", file=sys.stderr)
            return 1
        return 0
    saved = client.download_pos(args.target, directory=args.out, force=args.force)
    if args.json:
        print(json.dumps(saved, indent=2, ensure_ascii=False))
    else:
        print(f"{'saved ' if saved['downloaded'] else 'exists'} {saved['file']}")
        print(f"source  {saved['url']}")
    return 0


def _ncm_cookie(args: argparse.Namespace) -> str | None:
    return getattr(args, "cookie", None) or ncm_session.load()


def make_ncm(args: argparse.Namespace) -> NcmClient:
    return NcmClient(
        http=HttpClient(
            cookie=_ncm_cookie(args),
            delay=args.delay,
            timeout=args.timeout,
        )
    )


def _ncm_rows(items: list[dict]) -> list[dict]:
    rows = []
    for item in items:
        when = " ".join(part for part in (item.get("auction_date"), item.get("auction_time")) if part)
        area = f"{item['area']:,.0f} {item['area_unit']}" if item.get("area") else None
        rows.append({**item, "when": when or (item.get("auction_label") or "-"), "area_text": area})
    return rows


def cmd_ncm_show(args: argparse.Namespace) -> int:
    saved = Path(args.html).read_text(encoding="utf-8") if args.html else None
    detail = make_ncm(args).detail(args.target, html=saved, include_member=args.member)
    if args.json:
        print(json.dumps(detail, indent=2, ensure_ascii=False))
        return 0
    print(f"{detail.get('name') or detail.get('address') or '-'}  ({detail.get('title') or '-'})")
    print(detail.get("address") or "-")
    rooms = " / ".join(
        part for part in (detail.get("bedrooms") and f"{detail['bedrooms']} 房", detail.get("bathrooms") and f"{detail['bathrooms']} 卫") if part
    )
    area = f"{detail['area']:,.0f} {detail['area_unit'] or ''}".strip() if detail.get("area") else None
    facts = " · ".join(part for part in (rooms, area, detail.get("tenure"), detail.get("psf_price")) if part)
    if facts:
        print(facts)
    when = " ".join(part for part in (detail.get("auction_date"), detail.get("auction_time")) if part)
    print(f"拍卖 {when or detail.get('auction_date_label') or '-'}" + (f"（{detail['auction_label']}）" if detail.get("auction_label") else ""))
    if detail.get("reserve_price"):
        line = f"储备价 RM {money(detail['reserve_price'])}"
        if detail.get("psf_price"):
            line += f"（{detail['psf_price']}）"
        print(line)
    if detail.get("deposit"):
        print(f"定金 {detail['deposit']}")
    if detail.get("venue"):
        print(f"场地 {detail['venue']}")
    if detail.get("venue_address"):
        print(f"     {detail['venue_address']}")
    for label, key in (("银行/原告", "plaintiff"), ("借款人/被告", "defendant")):
        if detail.get(key):
            print(f"{label} {detail[key]}")
    if detail.get("gated"):
        print(f"🔒 {', '.join(detail['gated'])} 需登录他们网站才能看，本工具不代取")
    if not detail.get("member_view") and ncm_session.load():
        print("ℹ️ 页面是未登录视图：本地保存的 Cookie 可能已过期，auction ncm login 重新导入一次")
    if detail.get("member_view") and not detail.get("member_fields"):
        print("ℹ️ 会员字段已跳过（--no-member）：Reference No. / 银行 / 借款人 / 单位号不输出")
    if detail.get("unit_address"):
        print(f"门牌 {detail['unit_address']}")
    if detail.get("reference"):
        print(f"参考号 {detail['reference']}")
    if detail.get("pos_request"):
        print("📄 POS 走他们的申请表单（不公开下载），要原件请在他们页面上操作")
    if detail.get("register_url"):
        print(f"登记参拍 {detail['register_url']}")
    facts_block = detail.get("quick_facts") or {}
    if facts_block:
        print("\n项目资料")
        for key, value in facts_block.items():
            print(f"  {key}: {value}")
    print(f"\n{detail.get('url') or ''}")
    return 0


def cmd_ncm_find(args: argparse.Namespace) -> int:
    property_detail = make_client(args).detail(args.target)
    saved = Path(args.html).read_text(encoding="utf-8") if args.html else None
    matches = make_ncm(args).find(
        property_detail.get("address"),
        limit=args.limit,
        pages=args.pages,
        state=args.state,
        html=saved,
        with_detail=getattr(args, "detail", False),
    )
    if args.json:
        print(json.dumps({"property": property_detail, "matches": matches}, indent=2, ensure_ascii=False))
        return 0 if matches else 1
    when = " ".join(part for part in (property_detail.get("auction_date"), property_detail.get("auction_time")) if part)
    print(property_detail.get("address") or "-")
    print(f"AN 场次 {when or '-'} · 储备价 {'RM ' + money(property_detail.get('reserved_price')) if property_detail.get('reserved_price') else '-'}")
    if not matches:
        print("Ng Chan Mau 的清单里没匹配到这套房产", file=sys.stderr)
        return 1
    print("\nNg Chan Mau 自家清单")
    for entry in matches:
        extra = entry.get("detail") or {}
        reserve = entry.get("reserve_price")
        was = extra.get("previous_price")
        price = f"RM {reserve:,.0f}" if reserve else "-"
        if was and reserve and was > reserve:
            price += f" (原 RM {was:,.0f}，降 {100 - reserve / was * 100:.0f}%)"
        print(f"  [{entry['score']:.2f}] {entry['ref']} · {price}")
        print(f"         {entry.get('title') or '-'}")
        if extra.get("area"):
            print(f"         面积 {extra.get('area')} ({extra.get('area_kind')}) · {extra.get('psf_price') or '-'} · {extra.get('tenure') or '-'}")
        print(f"         拍卖 {entry.get('auction_label') or '-'}" + (" · 有 POS（Auc Doc）" if extra.get("has_document") else ""))
        if extra.get("venue"):
            print(f"         场地 {extra['venue']}")
        if extra.get("deposit"):
            print(f"         定金 {extra['deposit']}")
        if extra.get("gated"):
            print(f"         🔒 {', '.join(extra['gated'])} 需登录他们网站，本工具不代取")
        print(f"         {entry.get('url')}")
    print("\n卡片级数据（储备价 / 降价 / POS 标记 / 面积），详情与 POS 原件在他们自己的详情页上。")
    return 0


def cross_clients(args: argparse.Namespace) -> dict[str, object]:
    return {
        "arena": make_arena(args),
        "heritage": make_heritage(args),
        "pah": make_pah(args),
        "palma": make_palma(args),
        "vision": make_vision(args),
        "rajan": make_rajan(args),
        "leong": make_leong(args),
        "ehsan": make_ehsan(args),
        "ncm": make_ncm(args),
        "praise": make_praise(args),
    }


def _cross_sources(value: str | None) -> tuple[str, ...] | None:
    if not value:
        return None
    wanted = tuple(part.strip().lower() for part in value.split(",") if part.strip())
    unknown = [name for name in wanted if name not in cross_check.NAMES]
    if unknown:
        raise ValueError(f"unknown source(s): {', '.join(unknown)}; pick from {', '.join(cross_check.NAMES)}")
    return wanted


def cmd_cross(args: argparse.Namespace) -> int:
    lot = make_client(args).detail(args.target)
    rows = cross_check.run(
        cross_clients(args),
        lot,
        limit=args.limit,
        only=_cross_sources(args.sources),
        strict=args.strict,
    )
    stats = cross_check.summary(rows)
    if args.json:
        print(json.dumps({"property": lot, "results": rows, "summary": stats}, indent=2, ensure_ascii=False))
        return 0 if stats["matched"] else 1

    print("\n".join(cross_check.render(rows, lot)))
    return 0 if stats["matched"] else 1


LOGIN_COMMANDS = {
    "an": ("auction login", "auction show <房产>", "auction logout"),
    "ncm": ("auction ncm login", "auction ncm show 155336", "auction ncm logout"),
    "praise": ("auction praise login", "auction praise auction 1279", "auction praise logout"),
}


def cmd_login(args: argparse.Namespace, store=session.AN_STORE) -> int:
    if getattr(args, "firefox", None) is not None:
        text = store.from_firefox(args.firefox or None)
        if not text:
            print(
                f"error: 没在 Firefox 配置里找到 {store.site.domain} 的 Cookie。"
                "先用 Firefox 登录再试，或用 --firefox <cookies.sqlite 路径> 指定。"
                "（Chrome/Edge 的 Cookie 用系统密钥加密，本项目只用标准库，读不了，请用 --file 导出）",
                file=sys.stderr,
            )
            return 2
    elif getattr(args, "file", None):
        try:
            text = Path(args.file).read_text(encoding="utf-8")
        except OSError as exc:
            print(f"error: cannot read {args.file}: {exc}", file=sys.stderr)
            return 1
    elif sys.stdin.isatty() and (text := store.from_firefox()):
        print("从 Firefox 直接读到 Cookie（不用粘贴）；想改用别的方式请加 --file 或 --firefox <路径>。")
    elif sys.stdin.isatty():
        print(
            f"把浏览器里的 Cookie 粘进来（登录 {store.site.label} 后：F12 → Network → 任一请求 → "
            "右键 Copy as cURL 整段，或 Request Headers 的 Cookie 那行），回车结束："
        )
        text = sys.stdin.readline()
    else:
        text = sys.stdin.read()
    cookie = store.parse(text)
    if not cookie:
        print(
            "error: 没解析出 Cookie。需要形如 `laravel_session=...; XSRF-TOKEN=...` 的 k=v 串"
            "（也接受 `Cookie:` 头或 cookies.txt）",
            file=sys.stderr,
        )
        return 2
    path = store.save(cookie)
    print(f"已保存 {len(session.names(cookie))} 个 Cookie 到 {path}（0600，只在你自己机器上）")
    _login, show_cmd, _logout = LOGIN_COMMANDS[store.site.key]
    if store.looks_signed_in(cookie):
        print(f"看起来像登录会话；试一次 {show_cmd} 看会员字段有没有出来。")
    else:
        print("没看到常见的会话 Cookie 名（laravel_session / remember_web_…），先试一次 show 确认。")
    if getattr(args, "show", False):
        print(f"内容：{session.mask(cookie)}")
    return 0


def cmd_session(args: argparse.Namespace, store=session.AN_STORE) -> int:
    cookie = store.load()
    path = store.path()
    if not cookie:
        login_cmd, _show, _logout = LOGIN_COMMANDS[store.site.key]
        print(f"没有保存的 Cookie（{path}）。用 {login_cmd} 导入，或 --cookie / AUCTIONNETWORK_COOKIE 临时带。")
        return 0
    print(f"已保存：{path}")
    print(f"内容：{session.mask(cookie)}")
    return 0


def cmd_logout(args: argparse.Namespace, store=session.AN_STORE) -> int:
    path = store.path()
    print(f"已删除 {path}" if store.clear() else f"本来就没有保存的 Cookie（{path}）")
    return 0


def cmd_ncm_login(args: argparse.Namespace) -> int:
    if args.firefox is not None:
        text = ncm_session.from_firefox(args.firefox or None)
        if not text:
            print(
                "error: 没在 Firefox 配置里找到 ngchanmau.com 的 Cookie。"
                "先用 Firefox 登录 ngchanmau.com 再试，或用 --firefox <cookies.sqlite 路径> 指定。"
                "（Chrome/Edge 的 Cookie 用系统密钥加密，本项目只用标准库，读不了，请用 --file 导出）",
                file=sys.stderr,
            )
            return 2
    elif args.file:
        try:
            text = Path(args.file).read_text(encoding="utf-8")
        except OSError as exc:
            print(f"error: cannot read {args.file}: {exc}", file=sys.stderr)
            return 1
    elif sys.stdin.isatty():
        print("把浏览器里的 Cookie 粘进来（F12 → Network → 任一请求 → Request Headers 的 Cookie 那行），回车结束：")
        text = sys.stdin.readline()
    else:
        text = sys.stdin.read()
    cookie = ncm_session.parse(text)
    if not cookie:
        print("error: 没解析出 Cookie。需要形如 `laravel_session=...; XSRF-TOKEN=...` 的 k=v 串（也接受 `Cookie:` 头或 cookies.txt）", file=sys.stderr)
        return 2
    path = ncm_session.save(cookie)
    print(f"已保存 {len(ncm_session.names(cookie))} 个 Cookie 到 {path}（0600，只在你自己机器上）")
    if ncm_session.looks_signed_in(cookie):
        print("看起来像登录会话；试试 auction ncm show <id> 看有没有银行/借款人。")
    else:
        print("没看到常见的会话 Cookie 名（laravel_session 等），先试一次 auction ncm show <id> 确认。")
    if args.show:
        print(f"内容：{ncm_session.mask(cookie)}")
    return 0


def cmd_ncm_session(args: argparse.Namespace) -> int:
    cookie = ncm_session.load()
    path = ncm_session.store_path()
    if not cookie:
        print(f"没有保存的 Cookie（{path}）。用 auction ncm login 导入，或 --cookie / AUCTIONNETWORK_COOKIE 临时带。")
        return 0
    print(f"已保存：{path}")
    print(f"内容：{ncm_session.mask(cookie)}")
    return 0


def cmd_ncm_logout(args: argparse.Namespace) -> int:
    path = ncm_session.store_path()
    print(f"已删除 {path}" if ncm_session.clear() else f"本来就没有保存的 Cookie（{path}）")
    return 0


def cmd_ncm(args: argparse.Namespace) -> int:
    sub = getattr(args, "ncm_command", None)
    if sub == "login":
        return cmd_login(args, ncm_session.NCM_STORE)
    if sub == "logout":
        return cmd_logout(args, ncm_session.NCM_STORE)
    if sub == "session":
        return cmd_session(args, ncm_session.NCM_STORE)
    if sub == "find":
        return cmd_ncm_find(args)
    if sub == "show":
        return cmd_ncm_show(args)
    if sub != "list":
        print("usage: auction ncm {list,show,find,login,logout,session} ...", file=sys.stderr)
        return 2
    saved = Path(args.html).read_text(encoding="utf-8") if args.html else None
    data = make_ncm(args).listing(
        page=args.page,
        keyword=args.keyword,
        state=args.state,
        prop_type=args.prop_type,
        html=saved,
    )
    rows = _ncm_rows(data["items"])
    if args.max_price:
        rows = [row for row in rows if (row.get("reserve_price") or 0) <= args.max_price]
    if args.json:
        print(json.dumps({"page": data.get("page"), "total_pages": data.get("total_pages"), "items": rows}, indent=2, ensure_ascii=False))
        return 0
    if not rows:
        print("No cards.")
        return 0
    print(render_table(NCM_COLUMNS, rows))
    pages = data.get("total_pages")
    print(f"{len(rows)} lots · page {data.get('page') or 1}{f' of {pages}' if pages else ''} (source: ngchanmau.com/property)")
    return 0


def make_praise(args: argparse.Namespace) -> PraiseClient:
    cookie = getattr(args, "cookie", None) or session.PRAISE_STORE.load()
    return PraiseClient(http=HttpClient(cookie=cookie, delay=args.delay, timeout=args.timeout))


def _praise_when(event: dict) -> str:
    weekday = f"{event['weekday']}, " if event.get("weekday") else ""
    when = " ".join(part for part in (event.get("date"), event.get("time")) if part)
    return f"{weekday}{when}".strip() or "-"


def print_praise(event: dict) -> None:
    lines = [
        f"{event.get('ref')}  ·  {event.get('event_type') or '-'}",
        "",
        f"  Date / Time  {_praise_when(event)}",
        f"  Lots         {event.get('lots') if event.get('lots') is not None else '-'}",
        f"  Bank         {event.get('bank') or event.get('bank_code') or '-'}",
        f"  eBidding     {'yes' if event.get('ebidding') else 'no'}",
        f"  Venue        {event.get('venue') or '-'}",
        f"  Link         {event.get('url') or '-'}",
        "",
        "  Lot-level data (address / reserve / POS) is on /properties and /events/<id>,",
        "  which praisemillion.com.my disallows in robots.txt - this client never fetches them.",
    ]
    print("\n".join(lines))


def cmd_praise_find(args: argparse.Namespace) -> int:
    property_detail = make_client(args).detail(args.target)
    matches = make_praise(args).match(
        property_detail.get("auction_date"),
        property_detail.get("auction_time"),
        limit=args.limit,
    )
    if args.json:
        print(json.dumps({"property": property_detail, "matches": matches}, indent=2, ensure_ascii=False))
        return 0 if matches else 1
    when = " ".join(part for part in (property_detail.get("auction_date"), property_detail.get("auction_time")) if part)
    print(property_detail.get("address") or "-")
    print(f"AN 场次 {when or '-'} · 储备价 {'RM ' + money(property_detail.get('reserved_price')) if property_detail.get('reserved_price') else '-'}")
    if not matches:
        print("Praise Million 没有这一天的在售场次（/events 只列接下来几场）", file=sys.stderr)
        return 1
    print("\nPraise Million 场次（他们只公开到场次这一层）")
    for entry in matches:
        extra = entry.get("detail") or {}
        lots = extra.get("lots")
        print(f"  [{entry['score']:.2f}] {entry['ref']} · {lots if lots is not None else '-'} 套 · {extra.get('when') or '-'}")
        if extra.get("bank"):
            print(f"         银行 {extra['bank']}")
        venue = extra.get("auction_venue") or (entry.get("event") or {}).get("venue")
        print(f"         场地 {venue or '-'}")
        print(f"         {entry.get('url') or '-'}")
    print("\nLot 级明细（地址 / 储备价 / POS）在他们的 /properties 与 /events/<id> 下，robots.txt 禁止抓取，这里只给场次链接。")
    return 0


def cmd_praise_cos(args: argparse.Namespace) -> int:
    client = make_praise(args)
    if args.bank:
        row = client.cos_for(args.bank)
        rows = [row] if row else []
    else:
        rows = client.cos(refresh=args.refresh)
    if args.json:
        print(json.dumps({"conditions_of_sale": rows, "count": len(rows)}, indent=2, ensure_ascii=False))
        return 0 if rows else 1
    if not rows:
        print("没找到对应的 Conditions of Sale（他们只列了部分银行）", file=sys.stderr)
        return 1
    for row in rows:
        print(f"{row['bank']:<42} {row['url']}")
    print("\nPDF 只给链接，不下载：他们的 robots.txt 禁 /*.pdf。", file=sys.stderr)
    return 0


def cmd_praise_auction(args: argparse.Namespace) -> int:
    client = make_praise(args)
    detail = client.auction(args.target, refresh=args.refresh)
    if args.json:
        print(json.dumps(detail, indent=2, ensure_ascii=False))
        return 0
    event = detail.get("event") or {}
    print(f"Praise Million {event.get('ref') or detail.get('ref') or '-'} · /auctions/{detail.get('event_id')}")
    for label, value in (detail.get("fields") or {}).items():
        print(f"  {label}: {value}")
    for document in detail.get("documents") or []:
        print(f"  📄 {document['label']}: {document['url']}")
    for lot in detail.get("lots") or []:
        print(f"  🏠 {lot['label'] or lot['url']}: {lot['url']}")
    if not detail.get("has_fields"):
        print(f"（页面里没认出字段）摘录：{detail.get('excerpt') or '-'}")
    print("\nPDF 只给链接，不下载：他们的 robots.txt 禁 /*.pdf。")
    return 0


def cmd_praise(args: argparse.Namespace) -> int:
    sub = getattr(args, "praise_command", None)
    if sub == "find":
        return cmd_praise_find(args)
    if sub == "cos":
        return cmd_praise_cos(args)
    if sub == "auction":
        return cmd_praise_auction(args)
    if sub == "login":
        return cmd_login(args, session.PRAISE_STORE)
    if sub == "logout":
        return cmd_logout(args, session.PRAISE_STORE)
    if sub == "session":
        return cmd_session(args, session.PRAISE_STORE)
    if sub not in ("events", "show"):
        print("usage: auction praise {events,show,find,cos,auction,login,logout,session} ...", file=sys.stderr)
        return 2
    client = make_praise(args)
    if sub == "show":
        event = client.event(args.target)
        if args.json:
            print(json.dumps(event, indent=2, ensure_ascii=False))
        else:
            print_praise(event)
        return 0
    data = client.events(refresh=args.refresh)
    kind = getattr(args, "event_kind", "property")
    events = data["events"] if kind == "all" else [item for item in data["events"] if item["kind"] == kind]
    if args.json:
        print(json.dumps({"events": events, "count": len(events), "kind": kind}, indent=2, ensure_ascii=False))
        return 0
    if not events:
        print("No events.")
        return 0
    print(render_table(PRAISE_COLUMNS, events))
    print(f"{len(events)} events (source: praisemillion.com.my/events)")
    return 0


def cmd_arena(args: argparse.Namespace) -> int:
    sub = getattr(args, "arena_command", None)
    if sub == "match":
        return cmd_arena_match(args)
    if sub not in ("list", "show", "pos"):
        print("usage: auction arena {list,show,pos,match} ...", file=sys.stderr)
        return 2
    client = make_arena(args)
    if sub == "list":
        try:
            result = client.search(
                addr=args.addr,
                state=args.state,
                general_type=args.general_type,
                bank=args.bank,
                min_price=args.min_price,
                max_price=args.max_price,
                page=args.page,
            )
        except (HttpError, OSError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0
        if not result["items"]:
            print("No listings.")
            return 0
        print(render_table(ARENA_COLUMNS, result["items"]))
        print(f"{len(result['items'])} lots on page {args.page}")
        return 0
    if sub == "show":
        try:
            detail = client.property(args.target)
        except (NotFound, HttpError, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(detail, indent=2, ensure_ascii=False))
        else:
            print_arena(detail)
        return 0
    if args.link:
        try:
            link = client.pos_link(args.target)
        except (NotFound, HttpError, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(link, indent=2, ensure_ascii=False))
        else:
            print(f"Arena {link['ref']} · {link['bank'] or '-'}")
            print(f"  POS PDF   {link['url']}")
            print(f"  POS 页面  {link['page']}")
        return 0
    try:
        saved = client.download_pos(args.target, directory=args.out, force=args.force)
    except (NotFound, HttpError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(saved, indent=2, ensure_ascii=False))
    else:
        print(f"{'saved ' if saved['downloaded'] else 'exists'} {saved['file']}")
        print(f"source  {saved['url']}")
    return 0


def make_leong(args: argparse.Namespace) -> LeongClient:
    return LeongClient(http=HttpClient(delay=args.delay, timeout=args.timeout))


def print_leong(detail: dict) -> None:
    lines = [
        f"{detail.get('ref')}  ·  {detail.get('property_type') or '-'}",
        "",
        f"  Address      {detail.get('address') or '-'}",
        f"  Reserve      {'RM ' + money(detail.get('reserve_price')) if detail.get('reserve_price') else '-'}",
        f"  Auction      {detail.get('auction_date') or '-'}",
        f"  Built up     {detail.get('built_up') or '-'}",
        f"  Bank ref     {detail.get('bank_ref') or '-'}",
        f"  Lot          {detail.get('lot') or '-'}",
        f"  Status       {detail.get('status') or '-'}",
        f"  POS          request form: {detail.get('pos_request')}",
        f"  Link         {detail.get('url')}",
    ]
    print("\n".join(lines))


def cmd_leong_match(args: argparse.Namespace) -> int:
    property_detail = make_client(args).detail(args.target)
    matches = make_leong(args).find(
        property_detail.get("address"), limit=args.limit, include_expired=args.expired
    )
    if args.json:
        print(json.dumps({"property": property_detail, "matches": matches}, indent=2, ensure_ascii=False))
        return 0 if matches else 1
    print(property_detail.get("address") or "-")
    if not matches:
        print("no Leong listing matched this address", file=sys.stderr)
        return 1
    print("\nLeong Auctioneer candidates")
    for entry in matches:
        print(f"  [{entry['score']:.2f}] {entry['ref']}  {entry.get('property_type') or ''}  ({entry.get('status')})")
        print(f"         {entry.get('address')}")
        print(
            f"         reserve RM {money(entry.get('reserve_price'))}"
            f" · {entry.get('auction_date') or '-'} · lot {entry.get('lot') or '-'}"
            f" · ref {entry.get('bank_ref') or '-'}"
        )
        print(f"         {entry.get('url')}")
    print("\nPOS is not published: they email it after a request form, see `auction leong pos <id>`.")
    return 0


def cmd_leong(args: argparse.Namespace) -> int:
    sub = getattr(args, "leong_command", None)
    if sub == "match":
        return cmd_leong_match(args)
    if sub not in ("list", "auctions", "show", "pos"):
        print("usage: auction leong {list,auctions,show,pos,match} ...", file=sys.stderr)
        return 2
    client = make_leong(args)
    if sub == "auctions":
        try:
            auctions = client.auctions()
        except (HttpError, OSError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(auctions, indent=2, ensure_ascii=False))
        else:
            print(render_table(AUCTION_COLUMNS, auctions))
        return 0
    if sub == "list":
        try:
            result = client.listing(
                page=args.page,
                state=state_id(args.state),
                property_type=property_type_id(args.property_type),
                type="expired" if args.expired else "active",
            )
        except (HttpError, OSError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0
        if not result["items"]:
            print("No listings.")
            return 0
        print(render_table(LEONG_COLUMNS, result["items"]))
        print(f"{len(result['items'])} of {result.get('total') or '?'} listings on page {args.page}")
        return 0
    if sub == "show":
        ref = leong_id(args.target) or args.target
        try:
            detail = client.show(ref, include_expired=args.expired)
        except (NotFound, HttpError, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(detail, indent=2, ensure_ascii=False))
        else:
            print_leong(detail)
        return 0
    ref = leong_id(args.target) or args.target
    payload = client.pos_request(ref)
    if args.json:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print(f"Leong does not publish the POS for {ref}; their detail page hands you a request form.")
        print(f"  {payload['request_url']}")
        print("Leave your name and contact there and the office emails the PDF. This tool stops here.")
    return 0


def make_vision(args: argparse.Namespace) -> VisionClient:
    return VisionClient(http=HttpClient(delay=args.delay, timeout=args.timeout))


def print_vision(detail: dict) -> None:
    when = " ".join(part for part in (detail.get("auction_date"), detail.get("auction_time")) if part)
    documents = detail.get("documents") or []
    lines = [
        f"{detail.get('ref')}  ·  {detail.get('property_type') or '-'}",
        "",
        f"  Title        {detail.get('title') or '-'}",
        f"  Address      {detail.get('address') or '-'}",
        f"  Lot          {detail.get('lot') or '-'}",
        f"  Reserve      {'RM ' + money(detail.get('reserve_price')) if detail.get('reserve_price') else '-'}",
        f"  Auction      {when or '-'}",
        f"  Bank         {detail.get('bank') or '-'}",
        f"  Borrower     {detail.get('borrower') or '-'}",
        f"  Solicitor    {detail.get('solicitor') or '-'}",
        f"  Deposit      {detail.get('deposit') or '-'}",
        f"  Tenure       {detail.get('tenure') or '-'}",
        f"  Restriction  {detail.get('restriction') or '-'}",
        f"  Size         {detail.get('size') or '-'}",
        f"  POS          {documents[0]['url'] if documents else 'not published'}",
        f"  Link         {detail.get('url')}",
    ]
    print("\n".join(lines))


def cmd_vision_match(args: argparse.Namespace) -> int:
    property_detail = make_client(args).detail(args.target)
    matches = make_vision(args).find(property_detail.get("address"), limit=args.limit)
    if args.json:
        print(json.dumps({"property": property_detail, "matches": matches}, indent=2, ensure_ascii=False))
        return 0 if matches else 1
    print(property_detail.get("address") or "-")
    print(
        f"  reserve RM {money(property_detail.get('reserved_price'))}"
        f"  ·  auction {property_detail.get('auction_date') or '-'}"
        f" {property_detail.get('auction_time') or ''}".rstrip()
    )
    if not matches:
        print("no Vision Skybidz lot matched this address", file=sys.stderr)
        return 1
    print("\nVision Skybidz candidates")
    for entry in matches:
        detail = entry.get("detail") or {}
        when = " ".join(part for part in (entry.get("auction_date"), entry.get("auction_time")) if part)
        print(f"  [{entry['score']:.2f}] {entry['ref']}  {entry.get('property_type') or detail.get('property_type') or ''}")
        print(f"         {entry.get('address')}")
        print(
            f"         reserve RM {money(entry.get('reserve_price'))}"
            f" · {when or '-'} · bank {detail.get('bank') or '-'}"
        )
        print(f"         {entry.get('url')}")
    print("\nNext: `auction vision pos <id>` for the POS PDF.")
    return 0


def cmd_vision(args: argparse.Namespace) -> int:
    sub = getattr(args, "vision_command", None)
    if sub == "match":
        return cmd_vision_match(args)
    if sub not in ("list", "show", "pos"):
        print("usage: auction vision {list,show,pos,match} ...", file=sys.stderr)
        return 2
    client = make_vision(args)
    if sub == "list":
        try:
            result = client.listing(
                page=args.page,
                keyword=args.keyword,
                state=args.state,
                property_type=args.property_type,
                price_to=args.price_to,
            )
        except (HttpError, OSError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0
        items = result["items"]
        if not items:
            print("No listings.")
            return 0
        print(render_table(VISION_COLUMNS, items))
        print(f"{len(items)} listings on page {args.page}")
        return 0
    if sub == "show":
        try:
            detail = client.property(args.target)
        except (NotFound, HttpError, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(detail, indent=2, ensure_ascii=False))
        else:
            print_vision(detail)
        return 0
    try:
        saved = client.download_documents(args.target, args.out, force=args.force)
    except (NotFound, HttpError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(saved, indent=2, ensure_ascii=False))
    else:
        for entry in saved:
            print(f"{'saved ' if entry['downloaded'] else 'exists'} {entry['file']}")
    return 0


def cmd_fair_for(args: argparse.Namespace) -> int:
    client = make_client(args)
    detail = client.detail(args.target)
    index = client.fair_index(months=args.month, refresh=args.refresh)
    entry = index.get(detail.get("slug") or "")
    if args.json:
        print(json.dumps(entry, indent=2, ensure_ascii=False))
        return 0 if entry else 1
    if not entry:
        print("not listed in any indexed fair (try --month or --refresh)", file=sys.stderr)
        return 1
    when = " ".join(part for part in (entry.get("date"), entry.get("time")) if part)
    lines = [
        f"{entry.get('title')}  ({entry.get('fair')})",
        "",
        f"  When         {when or '-'}",
        f"  Auctioneer   {entry.get('auctioneer') or '-'}",
        f"  Bank         {entry.get('bank') or '-'}",
        f"  Venue        {entry.get('venue') or '-'}",
    ]
    print("\n".join(lines))
    return 0


def cmd_calendar(args: argparse.Namespace) -> int:
    days = make_client(args).calendar(args.month)
    if args.json:
        print(json.dumps(days, indent=2, ensure_ascii=False))
        return 0
    if not days:
        print("No fairs in that month.")
        return 0
    for day in sorted(days, key=lambda row: row["date"] or ""):
        print(f"{day['date']}  {day['count']:>2} fair(s)")
    print(f"\n{sum(day['count'] for day in days)} fair(s) on {len(days)} day(s)")
    return 0


ARCHIVE_COLUMNS = [
    ("status", "STATUS", 10),
    ("auction_date", "AUCTION", 10),
    ("reserved_price", "RESERVE (RM)", 13),
    ("state", "STATE", 14),
    ("label", "ADDRESS", 52),
]


def cmd_archive(args: argparse.Namespace) -> int:
    command = getattr(args, "archive_command", None)
    if command == "scan":
        return archive_scan(args)
    with past_listings.Archive(args.file) as store:
        if command == "stats":
            return archive_stats(store, args)
        if command == "ls":
            return archive_list(store, args)
    print("usage: auction archive {scan,ls,stats}", file=sys.stderr)
    return 2


def archive_scan(args: argparse.Namespace) -> int:
    client = make_client(args)
    urls = client.sitemap()
    if args.limit:
        urls = urls[: args.limit]
    counts: dict[str, int] = {}
    changed = 0
    with past_listings.Archive(args.file) as store:
        for index, url in enumerate(urls, 1):
            slug = url.rstrip("/").rsplit("/", 1)[-1]
            try:
                detail = client.detail(url)
            except NotFound:
                if store.mark_gone(slug):
                    changed += 1
                status = "Gone"
            else:
                status = detail.get("status") or "Active"
                if store.record(detail, status=status):
                    changed += 1
            counts[status] = counts.get(status, 0) + 1
            if index % 100 == 0:
                print(f"... {index}/{len(urls)}", file=sys.stderr)
    summary = {"scanned": len(urls), "changed": changed, "by_status": counts, "file": str(past_listings.default_path())}
    if args.json:
        print(json.dumps(summary, indent=2, ensure_ascii=False))
    else:
        parts = ", ".join(f"{name} {count}" for name, count in sorted(counts.items()))
        print(f"scanned {len(urls)} pages: {parts}")
        print(f"{changed} rows added or changed → {args.file or past_listings.default_path()}")
    return 0


def archive_list(store: "past_listings.Archive", args: argparse.Namespace) -> int:
    rows = store.rows(status=args.status, state=args.state, q=args.query, since=args.since, limit=args.limit)
    if args.json:
        print(json.dumps(rows, indent=2, ensure_ascii=False))
        return 0
    if args.csv:
        writer = csv.DictWriter(sys.stdout, fieldnames=[name for name, _label, _width in ARCHIVE_COLUMNS])
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key) for key, _label, _width in ARCHIVE_COLUMNS})
        return 0
    if not rows:
        print("archive is empty for that filter — run `auction archive scan` first", file=sys.stderr)
        return 0
    prepared = [{**row, "auction_date": row.get("auction_date") or "-"} for row in rows]
    print(render_table(ARCHIVE_COLUMNS, prepared))
    print()
    print(f"{len(rows)} row(s). Transacted prices are Gold-only on the site and are not recorded here.")
    return 0


def archive_stats(store: "past_listings.Archive", args: argparse.Namespace) -> int:
    stats = store.stats()
    if args.json:
        print(json.dumps(stats, indent=2, ensure_ascii=False))
        return 0
    print(f"file      {store.path}")
    print(f"listings  {stats['total']}")
    for status, count in stats["by_status"].items():
        print(f"  {status:11} {count}")
    first, last = stats["past_window"]
    if first:
        print(f"past auctions seen: {first} … {last}")
    return 0


def cmd_lookups(args: argparse.Namespace) -> int:
    client = make_client(args)
    payload = {
        "states": client.states(refresh=args.refresh),
        "categories": client.categories(refresh=args.refresh),
        "listing_types": LISTING_TYPES,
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


INFO_FIELDS = [
    ("plaintiff_assignee", "PLAINTIFF / ASSIGNEE", "Plaintiff"),
    ("auctioneer", "Auctioneer", "Auctioneer"),
    ("auction_venue", "Auction Venue", "Venue"),
    ("auction_time", "Auction Time", "Time"),
    ("borrower", "Borrower", "Borrower"),
    ("solicitor", "Solicitor", "Solicitor"),
    ("description", "Description", "Description"),
]


def print_auction_info(detail: dict) -> None:
    info = detail.get("auction_info") or {}
    gated = set(detail.get("auction_info_gated") or [])
    if not any(info.values()) and not gated:
        return False
    print("Full auction info")
    for key, site_label, title in INFO_FIELDS:
        value = info.get(key)
        if value:
            print(f"  {title:<12} {value}")
        else:
            note = "members only" if site_label in gated else "-"
            print(f"  {title:<12} ({note})" if note != "-" else f"  {title:<12} -")
    documents = detail.get("documents") or []
    if documents:
        names = ", ".join(document["name"] for document in documents)
        print(f"  Documents    {names}")
    elif detail.get("document_labels"):
        labels = ", ".join(detail["document_labels"])
        print(f"  Documents    {labels} (members only)")
    return True


def print_detail(detail: dict) -> None:
    lines = [
        f"Property #{detail['property_id'] or '-'}",
        "",
        f"  Address      {detail['address'] or '-'}",
        f"  Type         {detail['subtype'] or '-'} ({detail['property_type'] or '-'})",
        f"  State        {detail['state'] or '-'} | Tenure: {detail['tenure'] or '-'}",
        f"  Size         {fmt_size(detail['land_area'], detail['land_area_unit'], 'land')}"
        f" | {fmt_size(detail['built_up'], detail['built_up_unit'], 'built-up')}",
        f"  Restriction  {detail['restriction'] or '-'}",
        "",
        f"  Reserve      RM {money(detail['reserved_price'])}",
        f"  Auction      {detail['auction_date_label'] or '-'}"
        f" ({detail['auction_date'] or '-'} {detail['auction_time'] or ''})".rstrip(),
        f"  Listing      {detail['listing_type'] or '-'} / {detail['status'] or '-'}",
        f"  Photos       {len(detail['photos'])}",
        f"  Link         {detail['url']}",
    ]
    print("\n".join(lines))
    print()
    if print_auction_info(detail):
        print()
    print_history(detail["previous_auctions"])


def print_history(rows: list[dict]) -> None:
    if not rows:
        print("Previous auctions: none recorded.")
        return
    print(f"Previous auctions ({len(rows)})")
    columns = [("auction_date", "DATE", 10), ("reserved_price", "RESERVE (RM)", 13)]
    prepared = [
        {
            "auction_date": row.get("auction_date") or row.get("auction_date_label") or "-",
            "reserved_price": row.get("reserved_price"),
        }
        for row in rows
    ]
    print(render_table(columns, prepared))
    if any(row["reserved_price"] is None for row in prepared):
        print("(previous reserve prices are members-only on the site)")


def print_fair(fair: dict) -> None:
    lines = [
        f"{fair['title']}  ({fair['slug']})",
        "",
        f"  When         {fair['date_label'] or '-'}  ({fair['date'] or '-'} {fair['time'] or ''})".rstrip(),
        f"  Venue        {fair['venue'] or '-'}",
        f"  Auctioneer   {fair['auctioneer'] or '-'}",
        f"  Bank         {fair['bank'] or '-'}",
        f"  Flyers       {len(fair['flyers'])}",
        f"  Link         {fair['url']}",
        "",
    ]
    print("\n".join(lines))
    if not fair["properties"]:
        print("No properties listed for this fair.")
        return
    print(f"Properties in this fair ({len(fair['properties'])})")
    columns = [
        ("auction_date", "DATE", 10),
        ("reserved_price", "RESERVE (RM)", 13),
        ("property_type", "CATEGORY", 24),
        ("address", "ADDRESS", 50),
    ]
    print(render_table(columns, fair["properties"]))
    if fair.get("flyer_files"):
        print("\nDownloaded flyers:")
        for path in fair["flyer_files"]:
            print(f"  {path}")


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
        handler = {
            "search": cmd_search,
            "show": cmd_show,
            "history": cmd_history,
            "photos": cmd_photos,
            "docs": cmd_docs,
            "fairs": cmd_fairs,
            "fair": cmd_fair,
            "fair-for": cmd_fair_for,
            "cross": cmd_cross,
            "ehsan": cmd_ehsan,
            "rajan": cmd_rajan,
            "vision": cmd_vision,
            "leong": cmd_leong,
            "arena": cmd_arena,
            "heritage": cmd_heritage,
            "palma": cmd_palma,
            "pah": cmd_pah,
            "ncm": cmd_ncm,
            "praise": cmd_praise,
            "calendar": cmd_calendar,
            "lookups": cmd_lookups,
            "archive": cmd_archive,
            "login": cmd_login,
            "logout": cmd_logout,
            "session": cmd_session,
        }.get(args.command)
        if handler:
            return handler(args)
    except (HttpError, NotFound) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except SiteBlocked as exc:
        print(f"blocked: {exc}", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
