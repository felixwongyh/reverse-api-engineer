"""Message and keyboard builders (Chinese copy, data values stay as the site gives them)."""

from __future__ import annotations

from html import escape

from ..client import LAND_USE

PAGE_SIZE = 5

FIELDS = {
    "state": "州属",
    "land_use": "土地用途",
    "tenure": "地契",
    "price_range": "价格区间",
}

STATE_LABELS = {
    "0": "全部",
    "2": "吉隆坡 WP KL",
    "4": "布城 Putrajaya",
    "5": "柔佛 Johor",
    "6": "吉打 Kedah",
    "7": "吉兰丹 Kelantan",
    "8": "马六甲 Melaka",
    "9": "森美兰 N. Sembilan",
    "10": "彭亨 Pahang",
    "11": "槟城 P. Pinang",
    "12": "霹雳 Perak",
    "13": "玻璃市 Perlis",
    "16": "雪兰莪 Selangor",
    "17": "登嘉楼 Terengganu",
}

LAND_USE_LABELS = {
    "0": "全部",
    "1": "农业 Agriculture",
    "2": "建筑 Building",
    "3": "商业 Commercial",
    "4": "住宅 Residential",
    "5": "其他 Others",
}

TENURE_LABELS = {"0": "全部", "1": "永久 Freehold", "2": "租赁 Leasehold"}

PRICE_LABELS = {
    "0": "全部",
    "<=500k": "≤ 50万",
    "500k-1m": "50万 – 100万",
    "1m-10m": "100万 – 1000万",
    ">10m": "> 1000万",
}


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
    return text.replace("T", " ")[:16]


def field_label(field: str, value) -> str:
    if not value:
        return FIELDS.get(field, field)
    labels = {
        "state": STATE_LABELS,
        "land_use": LAND_USE_LABELS,
        "tenure": TENURE_LABELS,
        "price_range": PRICE_LABELS,
    }.get(field, {})
    return f"✓ {FIELDS.get(field, field)}：{labels.get(str(value), value)}"


def card(auction: dict) -> str:
    bits = [
        f"<b>#{auction.get('id')} · {escape(str(auction.get('case_number') or '-'))}</b>",
        f"{money(auction.get('reserved_price'))} · {when(auction.get('auction_at'))} · "
        f"{escape(str(auction.get('state') or '-'))}",
        f"{escape(str(auction.get('property_type') or '-'))} · "
        f"{escape(str(auction.get('tenure') or '-'))} · {auction.get('built_up') or '-'} sqft",
        escape(str(auction.get("address") or "-")),
    ]
    return "\n".join(bits)


def results(search, page: int = 1) -> tuple[str, dict]:
    items = search.ensure(page * PAGE_SIZE)
    total = search.total or len(items)
    window = items[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]
    if not window:
        return "没有符合条件的拍卖。", {"inline_keyboard": []}

    blocks = [f"<b>共 {total} 条</b> · 第 {page} 页"]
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
        nav.append({"text": "◀ 上一页", "callback_data": f"s:{search.key}:{page - 1}"})
    if len(items) > page * PAGE_SIZE or not search.done:
        nav.append({"text": "下一页 ▶", "callback_data": f"s:{search.key}:{page + 1}"})
    if nav:
        keyboard.append(nav)
    return text, {"inline_keyboard": keyboard}


def detail(detail: dict) -> tuple[str, dict]:
    prop = detail.get("property") or {}
    photo_count = detail.get("photo_count")
    if photo_count is None:
        photo_count = len(detail.get("photo_document_ids") or [])
    lines = [
        f"<b>#{detail.get('id')} · {escape(str(detail.get('case_number') or '-'))}</b>",
        f"拍卖时间：{when(detail.get('auction_at'))}",
        f"保留价：<b>{money(detail.get('reserved_price'))}</b>",
        f"定金：{money(detail.get('deposit'))}",
        "",
        f"<b>{escape(str(prop.get('address') or '-'))}</b>",
        f"类型：{escape(str(prop.get('property_type') or '-'))} · "
        f"{escape(str(prop.get('land_title') or '-'))} · {escape(str(prop.get('tenure') or '-'))}",
        f"建筑面积：{prop.get('built_up') or '-'} sqft",
        f"土地面积：{prop.get('land_area') or '-'} sqft（{prop.get('land_area_m2') or '-'} m²）",
        f"地契 / Lot：{escape(str(prop.get('title_number') or '-'))} / "
        f"{escape(str(prop.get('lot_number') or '-'))}",
        f"县区：{escape(str(prop.get('mukim') or '-'))} · {escape(str(prop.get('district') or '-'))}",
        f"限制条款：{escape(str(prop.get('restriction') or '-'))}",
        f"照片：{photo_count} 张",
        f"拍卖公告（POS）：{'有' if detail.get('pos_document_id') else '无'}",
    ]

    rows = []
    first = []
    if detail.get("pos_document_id"):
        first.append({"text": "📄 拍卖公告 POS", "callback_data": f"p:{detail['id']}"})
    if photo_count:
        first.append({"text": f"📷 照片 {photo_count}", "callback_data": f"g:{detail['id']}"})
    if first:
        rows.append(first)
    if detail.get("url"):
        rows.append([{"text": "🌐 打开网站页面", "url": detail["url"]}])
    return "\n".join(lines), {"inline_keyboard": rows}


def filters_menu(filters: dict) -> tuple[str, dict]:
    rows = [
        [{"text": field_label("state", filters.get("state")), "callback_data": "f:state"}],
        [{"text": field_label("land_use", filters.get("land_use")), "callback_data": "f:land_use"}],
        [{"text": field_label("tenure", filters.get("tenure")), "callback_data": "f:tenure"}],
        [{"text": field_label("price_range", filters.get("price_range")), "callback_data": "f:price_range"}],
        [
            {"text": "🔍 搜索", "callback_data": "f:run"},
            {"text": "✖ 重置", "callback_data": "f:reset"},
        ],
    ]
    text = "筛选条件\n点击下面任一项修改，改完按「🔍 搜索」。"
    return text, {"inline_keyboard": rows}


def filter_values(field: str) -> list[tuple[str, str]]:
    if field == "state":
        return list(STATE_LABELS.items())
    if field == "land_use":
        return list(LAND_USE_LABELS.items())
    if field == "tenure":
        return list(TENURE_LABELS.items())
    if field == "price_range":
        return list(PRICE_LABELS.items())
    return []


def value_menu(field: str, filters: dict) -> tuple[str, dict]:
    rows = []
    for value, text in filter_values(field):
        mark = "✓ " if str(filters.get(field) or "") == value else ""
        rows.append([{"text": f"{mark}{text}", "callback_data": f"v:{field}:{value}"}])
    rows.append([{"text": "← 返回", "callback_data": "f:menu"}])
    return f"选择{FIELDS.get(field, field)}：", {"inline_keyboard": rows}
