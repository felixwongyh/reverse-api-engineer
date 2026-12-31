"""Message and keyboard builders."""

from __future__ import annotations

from html import escape

from ..client import LAND_USE, PRICE_RANGES, TENURE

PAGE_SIZE = 5


def money(value) -> str:
    if value in (None, ""):
        return "-"
    try:
        return f"RM{float(value):,.0f}"
    except (TypeError, ValueError):
        return str(value)


def when(value: str | None) -> str:
    if not value:
        return "-"
    text = str(value)
    date, _, clock = text.partition("T")
    months = ["Jan", "Feb", "Mac", "Apr", "Mei", "Jun", "Jul", "Ogos", "Sep", "Okt", "Nov", "Dis"]
    try:
        year, month, day = date.split("-")
        return f"{int(day)} {months[int(month) - 1]} {year} {clock[:5]}"
    except (ValueError, IndexError):
        return text


def card(auction: dict) -> str:
    bits = [
        f"<b>#{auction.get('id')} · {escape(str(auction.get('case_number') or '-'))}</b>",
        f"{money(auction.get('reserved_price'))} · {when(auction.get('auction_at'))} · "
        f"{escape(str(auction.get('state') or '-'))}",
        f"{escape(str(auction.get('property_type') or '-'))} · "
        f"{escape(str(auction.get('tenure') or '-'))} · "
        f"{auction.get('built_up') or '-'} sqft",
        escape(str(auction.get("address") or "-")),
    ]
    return "\n".join(bits)


def results(search, page: int = 1) -> tuple[str, dict]:
    items = search.ensure(page * PAGE_SIZE)
    total = search.total or len(items)
    window = items[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]
    if not window:
        return "Tiada lelongan sepadan / no auctions matched.", {"inline_keyboard": []}

    blocks = [f"<b>{total} lelongan</b> · halaman {page}"]
    for offset, auction in enumerate(window):
        number = (page - 1) * PAGE_SIZE + offset + 1
        blocks.append(f"{number}. {card(auction)}")
    text = "\n\n".join(blocks)

    buttons = [
        {"text": f"{i + 1}", "callback_data": f"d:{search.key}:{a['id']}"}
        for i, a in enumerate(window)
    ]
    keyboard = [buttons]
    nav = []
    if page > 1:
        nav.append({"text": "◀ prev", "callback_data": f"s:{search.key}:{page - 1}"})
    if len(items) > page * PAGE_SIZE or not search.done:
        nav.append({"text": "next ▶", "callback_data": f"s:{search.key}:{page + 1}"})
    if nav:
        keyboard.append(nav)
    return text, {"inline_keyboard": keyboard}


def detail(detail: dict) -> tuple[str, dict]:
    prop = detail.get("property") or {}
    lines = [
        f"<b>#{detail.get('id')} · {escape(str(detail.get('case_number') or '-'))}</b>",
        f"Mahkamah / court: {escape(str(detail.get('court') or '-'))}",
        f"Lelongan / auction: {when(detail.get('auction_at'))}",
        f"Harga simpanan / reserved: <b>{money(detail.get('reserved_price'))}</b>",
        f"Deposit: {money(detail.get('deposit'))}",
        "",
        f"<b>{escape(str(prop.get('address') or '-'))}</b>",
        f"{escape(str(prop.get('property_type') or '-'))} · {escape(str(prop.get('land_title') or '-'))} · "
        f"{escape(str(prop.get('tenure') or '-'))}",
        f"Built-up: {prop.get('built_up') or '-'} sqft · Tanah: {prop.get('land_area') or '-'} sqft "
        f"({prop.get('land_area_m2') or '-'} m2)",
        f"Hakmilik / title: {escape(str(prop.get('title_number') or '-'))} · Lot {escape(str(prop.get('lot_number') or '-'))}",
        f"Mukim: {escape(str(prop.get('mukim') or '-'))} · {escape(str(prop.get('district') or '-'))}",
        f"Sekatan / restriction: {escape(str(prop.get('restriction') or '-'))}",
    ]
    if detail.get("pos_document_id"):
        lines.append("\nPOS: ada / available")
    else:
        lines.append("\nPOS: tiada / not attached")

    keyboard = []
    row = []
    if detail.get("pos_document_id"):
        row.append({"text": "📄 POS", "callback_data": f"p:{detail['id']}"})
    if detail.get("url"):
        row.append({"text": "Buka / open", "url": detail["url"]})
    if row:
        keyboard.append(row)
    return "\n".join(lines), {"inline_keyboard": keyboard}


def filters_menu(filters: dict) -> tuple[str, dict]:
    def label(field: str, value) -> str:
        return f"✓ {field}: {value}" if value else field

    rows = [
        [{"text": label("Negeri", filters.get("state")), "callback_data": "f:state"}],
        [{"text": label("Tanah", filters.get("land_use")), "callback_data": "f:land_use"}],
        [{"text": label("Pegangan", filters.get("tenure")), "callback_data": "f:tenure"}],
        [{"text": label("Harga", filters.get("price_range")), "callback_data": "f:price_range"}],
        [
            {"text": "🔎 Cari", "callback_data": "f:run"},
            {"text": "✖ Reset", "callback_data": "f:reset"},
        ],
    ]
    text = "Tapis carian / filters\nTekan satu untuk menukar, kemudian Cari."
    return text, {"inline_keyboard": rows}


def filter_values(field: str) -> list[tuple[str, str]]:
    if field == "state":
        return [("0", "Semua"), ("2", "WP KL"), ("4", "Putrajaya"), ("5", "Johor"), ("6", "Kedah"),
                ("7", "Kelantan"), ("8", "Melaka"), ("9", "N. Sembilan"), ("10", "Pahang"),
                ("11", "P. Pinang"), ("12", "Perak"), ("13", "Perlis"), ("16", "Selangor"),
                ("17", "Terengganu")]
    if field == "land_use":
        return [("0", "Semua")] + [(str(v), k.title()) for k, v in LAND_USE.items()]
    if field == "tenure":
        return [("0", "Semua"), ("1", "Freehold"), ("2", "Leasehold")]
    if field == "price_range":
        return [("0", "Semua"), ("<=500k", "≤500k"), ("500k-1m", "500k-1m"),
                ("1m-10m", "1m-10m"), (">10m", ">10m")]
    return []


def value_menu(field: str, filters: dict) -> tuple[str, dict]:
    rows = []
    for value, text in filter_values(field):
        mark = "✓ " if str(filters.get(field) or "") == value else ""
        rows.append([{"text": f"{mark}{text}", "callback_data": f"v:{field}:{value}"}])
    rows.append([{"text": "← kembali", "callback_data": "f:menu"}])
    return f"Pilih {field}:", {"inline_keyboard": rows}
