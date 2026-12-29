"""Telegram message and keyboard rendering."""

from __future__ import annotations

import html

from ..client import SORTS, STATES, TYPES

SORT_LABELS = {
    "recent": "最新上架",
    "bmv": "跌幅最大",
    "price-asc": "价格最低",
    "price-desc": "价格最高",
    "bu": "面积最大",
    "la": "地皮最大",
}

PRICE_PRESETS = [
    ("≤ RM200k", 0, 200000),
    ("RM200–350k", 200000, 350000),
    ("RM350–500k", 350000, 500000),
    ("RM500–800k", 500000, 800000),
    ("RM800k+", 800000, None),
]

TYPE_SHORT = {
    1: "公寓/Condo",
    2: "Flat",
    3: "排屋/Townhouse",
    4: "半独立/别墅",
    5: "商铺/办公室",
    6: "酒店/度假村",
    7: "工厂/仓库",
    8: "土地",
}

PAGE_SIZE = 5


def esc(value) -> str:
    return html.escape(str(value if value is not None else ""))


def money(value) -> str:
    if value is None:
        return "价格隐藏"
    return f"RM{value:,.0f}"


def short_date(value: str | None) -> str:
    if not value:
        return "-"
    return value[5:].replace("-", "/")


def filters_label(filters: dict, kind: str) -> str:
    parts = []
    if filters.get("keyword"):
        parts.append(str(filters["keyword"]))
    if filters.get("state"):
        parts.append(str(filters["state"]))
    types = filters.get("property_type") or []
    if isinstance(types, str):
        types = [types]
    if types:
        parts.append(", ".join(TYPE_SHORT.get(int(t), str(t)) for t in types))
    if filters.get("min_price") or filters.get("max_price"):
        low = f"{filters['min_price']:,.0f}" if filters.get("min_price") else "0"
        high = f"{filters['max_price']:,.0f}" if filters.get("max_price") else "∞"
        parts.append(f"RM{low}–{high}")
    if filters.get("sort") and filters["sort"] != "recent":
        parts.append(SORT_LABELS.get(filters["sort"], str(filters["sort"])))
    label = " · ".join(parts) or "全部"
    if kind == "past":
        label += " · 已结束"
    return label


def filters_view(filters: dict, kind: str) -> tuple[str, dict]:
    types = filters.get("property_type") or []
    if isinstance(types, str):
        types = [types]
    lines = [
        "🔎 <b>筛选条件</b>",
        "",
        f"州属：{esc(filters.get('state') or '不限')}",
        f"类型：{esc(', '.join(TYPE_SHORT.get(int(t), str(t)) for t in types) or '不限')}",
        f"价格：{esc(price_label(filters))}",
        f"排序：{esc(SORT_LABELS.get(filters.get('sort') or 'recent', '最新上架'))}",
        f"状态：{'已结束' if kind == 'past' else '在售'}",
        "",
        "点下面的按钮改条件，改完按「开始搜索」。",
    ]
    rows = [
        [
            {"text": f"州属 {filters.get('state') or '不限'}", "callback_data": "f:s"},
            {"text": "类型", "callback_data": "f:t"},
        ],
        [
            {"text": f"价格 {price_label(filters)}", "callback_data": "f:p"},
            {"text": f"排序 {SORT_LABELS.get(filters.get('sort') or 'recent')}", "callback_data": "f:o"},
        ],
        [
            {"text": "切到已结束" if kind != "past" else "切到在售", "callback_data": "f:k"},
        ],
        [
            {"text": "🔍 开始搜索", "callback_data": "f:go"},
            {"text": "♻️ 清空", "callback_data": "f:x"},
        ],
    ]
    return "\n".join(lines), {"inline_keyboard": rows}


def price_label(filters: dict) -> str:
    low = filters.get("min_price")
    high = filters.get("max_price")
    if not low and not high:
        return "不限"
    return f"{money(low) if low else '0'} – {money(high) if high else '∞'}"


def state_menu(filters: dict) -> tuple[str, dict]:
    rows, row = [], []
    for state in STATES:
        row.append({"text": state, "callback_data": f"f:s:{state}"[:64]})
        if len(row) == 3:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([{"text": "不限州属", "callback_data": "f:s:"}, {"text": "« 返回", "callback_data": "f:v"}])
    return "选择州属：", {"inline_keyboard": rows}


def type_menu(filters: dict) -> tuple[str, dict]:
    chosen = {int(t) for t in (filters.get("property_type") or [])}
    rows = []
    for type_id, label in TYPE_SHORT.items():
        mark = "✅ " if type_id in chosen else ""
        rows.append([{"text": f"{mark}{label}", "callback_data": f"f:t:{type_id}"}])
    rows.append([{"text": "« 返回", "callback_data": "f:v"}])
    return "选择类型（可多选）：", {"inline_keyboard": rows}


def price_menu(filters: dict) -> tuple[str, dict]:
    rows = []
    for index, (label, low, high) in enumerate(PRICE_PRESETS):
        rows.append([{"text": label, "callback_data": f"f:p:{index}"}])
    rows.append([{"text": "不限价格", "callback_data": "f:p:x"}, {"text": "« 返回", "callback_data": "f:v"}])
    return "选择价格区间：", {"inline_keyboard": rows}


def sort_menu(filters: dict) -> tuple[str, dict]:
    current = filters.get("sort") or "recent"
    rows = [
        [{"text": ("✅ " if key == current else "") + label, "callback_data": f"f:o:{key}"}]
        for key, label in SORT_LABELS.items()
    ]
    rows.append([{"text": "« 返回", "callback_data": "f:v"}])
    return "选择排序：", {"inline_keyboard": rows}


def results_view(items: list[dict], key: str, page: int, last_page: int, total: int, filters: dict, kind: str) -> tuple[str, dict]:
    lines = [
        f"🔍 <b>{esc(filters_label(filters, kind))}</b>",
        f"第 {page}/{last_page} 页 · 约 {total:,} 条",
        "",
    ]
    start = (page - 1) * PAGE_SIZE
    page_items = items[start : start + PAGE_SIZE]
    rows = []
    for offset, item in enumerate(page_items, start=1):
        lines.append(f"<b>{offset}. {money(item.get('price'))}</b> · {short_date(item.get('auction_date'))}")
        area = item.get("built_up") or item.get("land_area") or "-"
        lines.append(f"   {esc(item.get('property_type') or '-')} · {esc(area)}")
        lines.append(f"   {esc((item.get('title') or '')[:70])}")
        if item.get("discount"):
            lines.append(f"   📉 {esc(item['discount'])} 相比上次")
        lines.append("")
        label = f"{offset} · {money(item.get('price'))}"
        rows.append([{"text": label[:60], "callback_data": f"d:{key}:{start + offset - 1}"}])

    nav = []
    if page > 1:
        nav.append({"text": "« 上页", "callback_data": f"r:{key}:{page - 1}"})
    if page < last_page:
        nav.append({"text": "下页 »", "callback_data": f"r:{key}:{page + 1}"})
    if nav:
        rows.append(nav)
    rows.append([{"text": "🔎 改筛选", "callback_data": "f:v"}, {"text": "🏠 菜单", "callback_data": "m"}])
    if not page_items:
        lines.append("这一页没有结果，试试放宽条件。")
    return "\n".join(lines).strip(), {"inline_keyboard": rows}


def detail_view(detail: dict, key: str | None = None, page: int = 1) -> tuple[str, dict]:
    lines = [
        f"<b>🏠 #{esc(detail.get('id') or '-')}</b>  <code>{esc(detail.get('property_type') or '')}</code>",
        "",
        f"📍 {esc(detail.get('address') or '-')}",
    ]
    if detail.get("badges"):
        lines.append("🏷 " + esc(" · ".join(detail["badges"])))
    lines.append("")
    when = " ".join(part for part in (detail.get("auction_date"), detail.get("auction_time")) if part)
    lines.append(f"🗓 {esc(when or '-')}")
    price_line = f"💰 拍卖价 <b>{money(detail.get('price'))}</b>"
    if detail.get("price_masked"):
        price_line += "（未登录，价格被打码）"
    lines.append(price_line)
    if detail.get("past_price"):
        lines.append(f"🕘 上次成交 {money(detail['past_price'])}（{esc(detail.get('past_price_date') or '-')}）")
    if detail.get("reduced_percent"):
        lines.append(f"📉 降幅 {esc(detail['reduced_percent'])}（{money(detail.get('reduced_amount'))}）")
    facts = []
    if detail.get("built_up"):
        facts.append(f"建筑 {detail['built_up']}")
    if detail.get("land_area"):
        facts.append(f"地皮 {detail['land_area']}")
    if detail.get("tenure"):
        facts.append(str(detail["tenure"]))
    if detail.get("deposit"):
        facts.append(f"定金 {detail['deposit']}")
    if facts:
        lines.append("📐 " + esc(" · ".join(facts)))
    if detail.get("locked_fields"):
        lines.append("🔒 " + esc("、".join(detail["locked_fields"])) + " 需要付费账号")
    if detail.get("pos_request_only"):
        lines.append("📄 POS 只能在网页上「Request E-POS」申请")
    if detail.get("url"):
        lines.append("")
        lines.append(f"<a href=\"{esc(detail['url'])}\">在网页打开</a>")

    rows = []
    if detail.get("url"):
        rows.append([{"text": "🔗 打开网页", "url": detail["url"]}])
    back = []
    if key:
        back.append({"text": "« 返回列表", "callback_data": f"r:{key}:{page}"})
    back.append({"text": "🏠 菜单", "callback_data": "m"})
    rows.append(back)
    return "\n".join(lines).strip(), {"inline_keyboard": rows}


def history_view(result: dict) -> str:
    timeline = result.get("timeline") or []
    lines = [f"🕘 <b>历史轮次</b>", esc(result.get("address") or result.get("keyword") or ""), ""]
    if not timeline:
        lines.append("没找到同地址的其他轮次。")
    previous = None
    for row in timeline:
        price = row.get("price")
        change = ""
        if previous and price:
            delta = (price - previous) / previous * 100
            change = f"（{delta:+.0f}%）"
        status = "已结束" if row.get("status") == "past" else "在售"
        lines.append(f"{esc(row.get('auction_date') or '-')} · <b>{money(price)}</b>{change} · {status}")
        lines.append(f"   <code>#{esc(row.get('id') or '-')}</code> {esc((row.get('title') or '')[:60])}")
        if price:
            previous = price
    lines.append("")
    lines.append("说明：完整历史是付费功能，这里是用公开搜索结果按地址重建的。")
    return "\n".join(lines)


def watch_list_view(watches: list) -> tuple[str, dict]:
    from .watch import describe

    if not watches:
        return "还没有关注。发 `/watch state=Selangor max=300000` 建一个。", {"inline_keyboard": [[{"text": "🏠 菜单", "callback_data": "m"}]]}
    lines = ["👀 <b>我的关注</b>", ""]
    rows = []
    for watch in watches:
        lines.append(f"<code>{watch.id}</code> · {esc(describe(watch))}")
        rows.append([{"text": f"删除 {watch.id}", "callback_data": f"w:del:{watch.id}"}])
    rows.append([{"text": "🏠 菜单", "callback_data": "m"}])
    return "\n".join(lines), {"inline_keyboard": rows}


def alert_view(alert: dict) -> str:
    item = alert["item"]
    kind = alert["type"]
    if kind == "price_drop":
        head = f"📉 降价 {money(alert.get('old_price'))} → <b>{money(item.get('price'))}</b>"
    elif kind == "rescheduled":
        head = f"🗓 改期 {esc(alert.get('old_date'))} → <b>{esc(item.get('auction_date'))}</b>"
    else:
        head = f"🆕 新上架 <b>{money(item.get('price'))}</b>"
    lines = [
        head,
        f"{esc(item.get('property_type') or '-')} · {esc(item.get('built_up') or item.get('land_area') or '-')} · {short_date(item.get('auction_date'))}",
        esc((item.get("title") or "")[:90]),
    ]
    if item.get("url"):
        lines.append(f"<a href=\"{esc(item['url'])}\">打开</a>")
    return "\n".join(lines)


def help_text() -> str:
    return (
        "<b>LelongTips 拍卖助手</b>\n\n"
        "直接发关键词就能搜，例如：<code>Seri Kembangan</code>\n\n"
        "命令：\n"
        "/filter — 按州属 / 类型 / 价格 / 排序筛\n"
        "/watch state=Selangor max=300000 — 关注这组条件\n"
        "/watches — 查看关注\n"
        "/unwatch ab12 — 删除关注\n"
        "/show &lt;链接&gt; — 打开某个房源\n"
        "/help — 这段说明\n\n"
        "注意：价格、完整地址需要登录。把浏览器里的 session cookie 放进 "
        "<code>LELONGTIPS_COOKIE</code> 才能看到真实数字。"
    )
