"""Message text and inline keyboard builders for the Telegram bot."""

from __future__ import annotations

import html
import time
from typing import Any

PAGE_SIZE = 5

KIND_LABEL = {"active": "在售拍卖", "past": "已结束拍卖"}

PRICE_PRESETS: list[tuple[int | None, int | None, str]] = [
    (None, None, "不限"),
    (None, 200_000, "≤ RM200k"),
    (200_000, 500_000, "RM200k–500k"),
    (500_000, 1_000_000, "RM500k–1M"),
    (1_000_000, None, "≥ RM1M"),
]

SORT_PRESETS: list[tuple[str, str]] = [
    ("new", "最新上架"),
    ("date-asc", "拍卖日期↑"),
    ("date-desc", "拍卖日期↓"),
    ("price-asc", "价格↑"),
    ("price-desc", "价格↓"),
    ("bmv-desc", "BMV↓"),
]


def esc(text: Any) -> str:
    return html.escape(str(text), quote=False)


def money(value: Any) -> str:
    if value is None:
        return "—"
    return f"RM {value:,.0f}"


def short_money(value: Any) -> str:
    if value is None:
        return "—"
    if value >= 1_000_000:
        return f"RM{value / 1_000_000:.2f}M".replace(".00M", "M")
    if value >= 1_000:
        return f"RM{value / 1_000:.0f}k"
    return f"RM{value:.0f}"


def truncate(text: str | None, limit: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


def filters_summary(filters: dict) -> str:
    parts = []
    if filters.get("property_title"):
        parts.append(f"🔎 {filters['property_title']}")
    if filters.get("state"):
        parts.append(f"📍 {filters['state']}")
    if filters.get("property_type"):
        parts.append(f"🏢 {truncate(filters['property_type'], 24)}")
    if filters.get("price_min") or filters.get("price_max"):
        low = short_money(filters["price_min"]) if filters.get("price_min") else "0"
        high = short_money(filters["price_max"]) if filters.get("price_max") else "∞"
        parts.append(f"💰 {low}–{high}")
    if filters.get("sort") and filters.get("sort") != "new":
        label = dict(SORT_PRESETS).get(filters["sort"], filters["sort"])
        parts.append(f"↕️ {label}")
    return " · ".join(parts)


def button(text: str, data: str) -> dict:
    return {"text": text, "callback_data": data[:64]}


def url_button(text: str, url: str) -> dict:
    return {"text": text, "url": url}


def main_menu() -> tuple[str, dict]:
    text = (
        "<b>BidNow 拍卖助手</b>\n\n"
        "直接发送地名或楼盘名即可搜索，例如 <code>Mont Kiara</code>、<code>Penang</code>。\n"
        "也可以用命令：\n"
        "/active [关键词] — 在售拍卖\n"
        "/past [关键词] — 已结束拍卖（含成交价）\n"
        "/filter — 州属 / 类型 / 价格 / 排序\n"
        "/watch [关键词] [state= type= max=] — 关注新房源 / 降价 / 改期\n"
        "/show 295974 — 拍卖详情\n"
        "/history 295974 — 历次轮次 + 流拍/降价统计\n"
        "/pos 295974 — 下载 POS PDF"
    )
    markup = {
        "inline_keyboard": [
            [button("🏠 在售拍卖", "n:active"), button("📉 已结束", "n:past")],
            [button("⚙️ 筛选", "f"), button("🔄 用当前筛选搜索", "f:go")],
            [button("🔔 我的关注", "w:list")],
        ]
    }
    return text, markup


def list_view(search: Any, offset: int) -> tuple[str, dict]:
    items = search.ensure(offset + PAGE_SIZE)
    window = items[offset : offset + PAGE_SIZE]
    total = search.total or len(items)
    kind = KIND_LABEL.get(search.kind, search.kind)

    header = [f"<b>{'🏠' if search.kind == 'active' else '📉'} {kind}</b>"]
    summary = filters_summary(search.filters)
    if summary:
        header.append(summary)
    if not window:
        header.append("\n没有匹配的结果。换个关键词或放宽筛选试试。")
        return "\n".join(header), {"inline_keyboard": [[button("🏠 菜单", "m"), button("⚙️ 筛选", "f")]]}

    header.append(f"共 <b>{total:,}</b> 条 · 第 {offset + 1}–{offset + len(window)} 条\n")
    lines = list(header)
    for index, item in enumerate(window, start=offset + 1):
        lines.append(
            f"{index}. <b>{money(item['reserved_price'])}</b> · {item['auction_date'] or '—'}"
            f"{(' ' + item['auction_time']) if item.get('auction_time') else ''}"
        )
        if item.get("sold_price"):
            lines[-1] += f" · 成交 <b>{money(item['sold_price'])}</b>"
        lines.append(
            f"   {esc(truncate(item.get('property_type'), 40))} · {esc(item.get('state') or '—')}"
        )
        lines.append(f"   {esc(truncate(item.get('address'), 110))}\n")

    rows = []
    for index, item in enumerate(window, start=offset + 1):
        label = f"{index}. {short_money(item['reserved_price'])} · {(item['auction_date'] or '')[5:]}"
        rows.append([button(label, f"d:{search.key}:{item['id']}:{offset}")])

    nav = []
    if offset > 0:
        nav.append(button("« 上一页", f"l:{search.key}:{max(0, offset - PAGE_SIZE)}"))
    if offset + len(window) < total or not search.done:
        nav.append(button("下一页 »", f"l:{search.key}:{offset + PAGE_SIZE}"))
    if nav:
        rows.append(nav)
    rows.append([button("🏠 菜单", "m"), button("⚙️ 筛选", "f")])

    return "\n".join(lines).strip(), {"inline_keyboard": rows}


def detail_view(detail: dict, key: str, offset: int) -> tuple[str, dict]:
    prop = detail.get("property") or {}
    history = detail.get("past_transactions") or []
    previous = [row for row in history if not row.get("is_current")]

    lines = [f"<b>🏠 Auction #{detail['id']}</b>  <code>{esc(detail.get('reference_number') or '')}</code>", ""]
    lines.append(f"📍 {esc(detail.get('property', {}).get('address') or prop.get('title') or '—')}")

    facts = [esc(prop.get("type") or "—"), esc(prop.get("state") or "—")]
    if prop.get("tenure"):
        facts.append(esc(prop["tenure"]))
    lines.append("🏢 " + " · ".join(facts))

    size = []
    if prop.get("built_up"):
        size.append(f"建筑 {prop['built_up']:,.0f} {prop.get('built_up_unit') or ''}".strip())
    if prop.get("land_area"):
        size.append(f"土地 {prop['land_area']:,.2f} {prop.get('land_area_unit') or ''}".strip())
    if prop.get("bedrooms"):
        size.append(f"{prop['bedrooms']} 房")
    if size:
        lines.append("📐 " + " · ".join(size))

    price = f"💰 保留价 <b>{money(detail.get('reserved_price'))}</b> (BMV {detail.get('bmv_percent') or 0}%)"
    if detail.get("market_value"):
        price += f" · 市值 {money(detail.get('market_value'))}"
    lines.append(price)
    if detail.get("deposit"):
        lines.append(f"🧾 定金 {detail['deposit']}")

    lines.append(
        f"🗓 {detail.get('auction_date') or '—'} {detail.get('auction_time') or ''} @ "
        f"{esc(detail.get('auction_venue') or '—')}".strip()
    )
    if detail.get("auctioneer"):
        lines.append(f"🔨 {esc(truncate(detail['auctioneer'], 70))}")
    if detail.get("plaintiff_assignee"):
        lines.append(f"🏦 {esc(detail['plaintiff_assignee'])}")
    if detail.get("lawyer"):
        lines.append(f"⚖️ {esc(truncate(detail['lawyer'], 70))}")
    if detail.get("defendant_assignor"):
        lines.append(f"👤 {esc(truncate(detail['defendant_assignor'], 60))}")

    lines.append(f"📄 POS: {'有' if detail.get('pos_url') else '无'}")
    if previous:
        latest = previous[0]
        sold = f"，成交 {money(latest['sold_price'])}" if latest.get("sold_price") else ""
        lines.append(
            f"🕘 历史记录 共 {len(history)} 条 · 上轮 {latest.get('auction_date') or '—'} "
            f"保留价 {money(latest.get('reserved_price'))}{sold}"
        )
    else:
        lines.append("🕘 历史记录: 无")

    rows = []
    file_row = [button("📄 POS PDF", f"p:{key}:{detail['id']}"), button("🕘 历史", f"h:{key}:{detail['id']}:{offset}")]
    rows.append(file_row)
    rows.append([url_button("🔗 打开网页", detail["url"])])
    tail = [button("🏠 菜单", "m")]
    if key not in ("", "-"):
        tail.insert(0, button("« 返回列表", f"l:{key}:{offset}"))
    rows.append(tail)
    return "\n".join(lines), {"inline_keyboard": rows}


def history_stats(detail: dict) -> dict:
    rows = detail.get("past_transactions") or []
    priced = [row for row in rows if row.get("reserved_price")]
    current = next((row for row in rows if row.get("is_current")), None)
    lowest = min(priced, key=lambda row: row["reserved_price"]) if priced else None
    highest = max(priced, key=lambda row: row["reserved_price"]) if priced else None
    return {
        "rounds": len(rows),
        "sold": sum(1 for row in rows if row.get("sold_price")),
        "current": current.get("reserved_price") if current else None,
        "lowest": lowest.get("reserved_price") if lowest else None,
        "lowest_date": lowest.get("auction_date") if lowest else None,
        "lowest_id": lowest.get("id") if lowest else None,
        "highest": highest.get("reserved_price") if highest else None,
        "first_date": rows[-1].get("auction_date") if rows else None,
        "last_date": rows[0].get("auction_date") if rows else None,
    }


def history_view(detail: dict, key: str, offset: int) -> tuple[str, dict]:
    rows = detail.get("past_transactions") or []
    stats = history_stats(detail)
    lines = [f"<b>🕘 历史轮次 · #{detail['id']}</b>"]

    if not rows:
        lines += ["", "没有历史拍卖记录。"]
    else:
        lines.append("")
        lines.append(
            f"共 <b>{stats['rounds']} 轮</b> · {stats['first_date'] or '—'} → {stats['last_date'] or '—'}"
        )
        lines.append(
            f"有成交记录 {stats['sold']} 轮 · 无成交记录 {stats['rounds'] - stats['sold']} 轮"
        )
        prices = f"保留价 {money(stats['lowest'])} – {money(stats['highest'])}"
        if stats["current"]:
            prices += f" · 当前 {money(stats['current'])}"
        lines.append(prices)
        if stats["lowest"] and stats["lowest"] != stats["highest"]:
            note = f"最低 {money(stats['lowest'])}（{stats['lowest_date'] or '—'}）"
            if stats["current"] and stats["current"] > stats["lowest"]:
                cheaper = (stats["current"] - stats["lowest"]) / stats["lowest"] * 100
                note += f" · 比当前低 {cheaper:.0f}%"
            lines.append(note)
        lines.append("")

    for row in rows:
        marker = "→" if row.get("is_current") else "  "
        sold = money(row["sold_price"]) if row.get("sold_price") else "—"
        lines.append(
            f"{marker} <code>{row.get('auction_date') or '—'}</code> "
            f"{row.get('auction_time') or ''}\n"
            f"     保留价 {money(row.get('reserved_price'))} · 成交 {sold} · BMV {row.get('bmv_percent') or 0}%"
            f"{' · 📄' if row.get('pos_url') else ''}"
        )

    rows_buttons = []
    if stats["lowest_id"] and str(stats["lowest_id"]) != str(detail["id"]):
        rows_buttons.append(
            [button(f"📉 看最低那轮 {money(stats['lowest'])}", f"d:{key}:{stats['lowest_id']}:{offset}")]
        )
    rows_buttons.append(
        [button("« 返回详情", f"d:{key}:{detail['id']}:{offset}"), button("🏠 菜单", "m")]
    )
    return "\n".join(lines), {"inline_keyboard": rows_buttons}


def filter_view(
    kind: str,
    filters: dict,
    states: list[str],
    types: list[str],
) -> tuple[str, dict]:
    price = PRICE_PRESETS[0][2]
    for low, high, label in PRICE_PRESETS:
        if filters.get("price_min") == low and filters.get("price_max") == high:
            price = label
            break
    sort = dict(SORT_PRESETS).get(filters.get("sort") or "new", "最新上架")

    text = (
        f"<b>⚙️ 搜索筛选</b> · {KIND_LABEL.get(kind, kind)}\n\n"
        f"🔎 关键词: {esc(filters.get('property_title') or '不限')}\n"
        f"📍 州属: {esc(filters.get('state') or '不限')}\n"
        f"🏢 类型: {esc(filters.get('property_type') or '不限')}\n"
        f"💰 价格: {price}\n"
        f"↕️ 排序: {sort}\n\n"
        "直接发送文字可修改关键词，点按钮修改其他条件。"
    )
    markup = {
        "inline_keyboard": [
            [
                button(("✅ " if kind == "active" else "") + "在售", "f:k:active"),
                button(("✅ " if kind == "past" else "") + "已结束", "f:k:past"),
            ],
            [button("📍 州属", "f:s"), button("🏢 类型", "f:t")],
            [button("💰 价格", "f:p"), button("↕️ 排序", "f:o")],
            [button("✅ 查看结果", "f:go"), button("♻️ 清除筛选", "f:c")],
        ]
    }
    return text, markup


def option_view(
    title: str,
    options: list[tuple[str, str, str]],
    current: str | None,
) -> tuple[str, dict]:
    """options are (label, callback_data, value)."""
    rows: list[list[dict]] = []
    pair: list[dict] = []
    for label, data, value in options:
        pair.append(button(("✅ " if value == current else "") + label, data))
        if len(pair) == 2:
            rows.append(pair)
            pair = []
    if pair:
        rows.append(pair)
    rows.append([button("« 返回筛选", "f")])
    return f"<b>{title}</b>", {"inline_keyboard": rows}


WATCH_USAGE = (
    "用法：\n"
    "<code>/watch Mont Kiara</code>\n"
    "<code>/watch state=Selangor type=Terrace House max=300000</code>\n"
    "<code>/watch kind=past state=Penang</code>\n"
    "不带参数：关注当前 /filter 条件。"
)

ALERT_LIMIT = 6
ALERT_ICON = {"new": "🆕", "price_drop": "🔻", "rescheduled": "📅"}
ALERT_ORDER = {"price_drop": 0, "new": 1, "rescheduled": 2}


def alert_view(label: str, alerts: list[dict]) -> tuple[str, dict]:
    counts: dict[str, int] = {}
    for alert in alerts:
        counts[alert["type"]] = counts.get(alert["type"], 0) + 1
    badge = " ".join(
        f"{ALERT_ICON.get(kind, '•')}{count}" for kind, count in sorted(counts.items(), key=lambda kv: ALERT_ORDER.get(kv[0], 9))
    )
    lines = [f"<b>🔔 关注「{esc(truncate(label, 40))}」</b> · {badge}", ""]

    ordered = sorted(alerts, key=lambda a: ALERT_ORDER.get(a["type"], 9))
    for alert in ordered[:ALERT_LIMIT]:
        item = alert["item"]
        price = item.get("reserved_price")
        if alert["type"] == "price_drop":
            old = alert.get("old_price") or 0
            pct = (price - old) / old * 100 if old else 0
            head = f"🔻 <b>{money(old)} → {money(price)}</b> ({pct:+.0f}%)"
            if alert.get("relisted"):
                head += " · 重新挂出"
        elif alert["type"] == "rescheduled":
            new_date = item.get("auction_date") or "—"
            head = f"📅 改期 {alert.get('old_date') or '—'} → <b>{new_date}</b>"
        else:
            head = f"🆕 新上架 <b>{money(price)}</b>"

        rounds = (item.get("previous_rounds") or 0) + 1
        lines.append(head)
        lines.append(
            f"   {item.get('auction_date') or '—'} {item.get('auction_time') or ''} · "
            f"{esc(truncate(item.get('state'), 16))} · 第 {rounds} 次拍卖"
        )
        lines.append(f"   {esc(truncate(item.get('address'), 100))}\n")

    hidden = len(ordered) - ALERT_LIMIT
    if hidden > 0:
        lines.append(f"…还有 {hidden} 条，用「我的关注」再查一次或直接在列表里看。")

    rows = [
        [button(f"{short_money(a['item'].get('reserved_price'))} · {(a['item'].get('auction_date') or '')[5:]}",
                f"d:-:{a['item']['id']}:0")]
        for a in ordered[:ALERT_LIMIT]
    ]
    rows.append([button("🔔 我的关注", "w:list"), button("🏠 菜单", "m")])
    return "\n".join(lines).strip(), {"inline_keyboard": rows}


def watch_list_view(entries: list[tuple[Any, str]]) -> tuple[str, dict]:
    if not entries:
        text = (
            "<b>🔔 我的关注</b>\n\n"
            "还没有关注。\n"
            "发送 <code>/watch Mont Kiara</code> 或先在 /filter 设好条件再发 <code>/watch</code>。"
        )
        return text, {"inline_keyboard": [[button("🏠 菜单", "m")]]}

    lines = [f"<b>🔔 我的关注（{len(entries)}）</b>", ""]
    rows = []
    for index, (watch, label) in enumerate(entries, start=1):
        when = "未检查" if not watch.last_check else time.strftime("%m-%d %H:%M", time.localtime(watch.last_check))
        kind = "在售" if watch.kind == "active" else "已结束"
        lines.append(f"{index}. {esc(truncate(label, 50))} · {kind} · 检查于 {when}")
        rows.append([button(f"🗑 删除 {index}. {truncate(label, 28)}", f"w:del:{watch.id}")])
    rows.append([button("🏠 菜单", "m")])
    return "\n".join(lines), {"inline_keyboard": rows}


def watch_added_view(label: str, total: int) -> str:
    return (
        f"✅ 已关注「{esc(truncate(label, 50))}」\n"
        f"当前匹配 {total:,} 条，已记为基线。\n"
        "之后有新上架、降价（含重新挂出）或改期，我会主动推给你。"
    )
