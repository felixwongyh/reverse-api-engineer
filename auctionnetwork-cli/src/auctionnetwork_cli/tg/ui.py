"""Message text and inline keyboard builders for the Telegram bot."""

from __future__ import annotations

import html
import time
from typing import Any

from .. import cross as cross_check
from .. import session as ncm_session

PAGE_SIZE = 5
FAIR_PAGE_SIZE = 8

PRICE_PRESETS: list[tuple[int | None, int | None, str]] = [
    (None, None, "不限"),
    (None, 300_000, "≤ RM300k"),
    (300_000, 500_000, "RM300k–500k"),
    (500_000, 1_000_000, "RM500k–1M"),
    (1_000_000, None, "≥ RM1M"),
]

SORT_PRESETS: list[tuple[str, str]] = [
    ("auction", "拍卖日期↓"),
    ("listing", "最新上架"),
    ("price-asc", "价格↑"),
    ("price-desc", "价格↓"),
]

LISTING_TYPES: list[tuple[str | None, str]] = [
    (None, "不限"),
    ("Auction", "Auction"),
    ("For Sale", "For Sale"),
    ("Private Treaty", "Private Treaty"),
]

ALERT_LIMIT = 6
ALERT_ICON = {"new": "🆕", "price_drop": "🔻", "rescheduled": "📅"}
ALERT_ORDER = {"price_drop": 0, "new": 1, "rescheduled": 2}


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


def size_line(item: dict) -> str | None:
    parts = []
    if item.get("land_area"):
        parts.append(f"土地 {item['land_area']:,.0f} {item.get('land_area_unit') or ''}".strip())
    if item.get("built_up"):
        parts.append(f"建筑 {item['built_up']:,.0f} {item.get('built_up_unit') or ''}".strip())
    return " · ".join(parts) or None


def button(text: str, data: str) -> dict:
    return {"text": text, "callback_data": data[:64]}


def url_button(text: str, url: str) -> dict:
    return {"text": text, "url": url}


def filters_summary(filters: dict) -> str:
    parts = []
    if filters.get("q"):
        parts.append(f"🔎 {filters['q']}")
    if filters.get("state"):
        parts.append(f"📍 {filters['state']}")
    if filters.get("category"):
        parts.append(f"🏢 {truncate(filters['category'], 24)}")
    if filters.get("min_price") or filters.get("max_price"):
        low = short_money(filters["min_price"]) if filters.get("min_price") else "0"
        high = short_money(filters["max_price"]) if filters.get("max_price") else "∞"
        parts.append(f"💰 {low}–{high}")
    if filters.get("listing_type"):
        parts.append(f"🏷 {filters['listing_type']}")
    if filters.get("auction_fair"):
        parts.append(f"🎪 {filters['auction_fair']}")
    if filters.get("sort") and filters.get("sort") != "auction":
        label = dict(SORT_PRESETS).get(filters["sort"], filters["sort"])
        parts.append(f"↕️ {label}")
    return " · ".join(parts)


HELPER_URL = "http://127.0.0.1:8765"


def cross_prompt() -> tuple[str, dict]:
    text = (
        "<b>🔎 一键核对 10 家拍卖行</b>\n\n"
        "把房产编号、地址或 AN 链接发给我，我拿这套房同时去问：\n"
        "Arena · Heritage · PAH · Palma · Vision · Rajan · Leong · Ehsan · NCM · Praise\n\n"
        "例：<code>227984</code> 或 <code>Arte Mont Kiara</code>\n"
        "通常 1–2 分钟。核对只到储备价 / 银行 / 场次 / POS —— 成交价是站方 Gold 专享，拿不到。"
    )
    markup = {"inline_keyboard": [[button("🏠 菜单", "m")]]}
    return text, markup


def login_chooser() -> tuple[str, dict]:
    text = (
        "<b>🔑 导入会员会话</b>\n\n"
        "选一个站点。Auction Network 的 Silver 就能看银行 / 借款人 / 场地 / E-POS；"
        "Ng Chan Mau 用来读他们的会员字段和参考号；"
        "Praise Million 用来读 /auctions/{id} 的 lot 明细（场次和 COS 链接不需要登录）。\n\n"
        "不导入也能用，只是那些字段显示 🔒。"
    )
    markup = {
        "inline_keyboard": [
            [button("Auction Network（Silver 够）", "li:an")],
            [button("Ng Chan Mau", "li:ncm")],
            [button("Praise Million", "li:praise")],
            [button("🏠 菜单", "m")],
        ]
    }
    return text, markup


def login_menu(site: object) -> dict:
    return {
        "inline_keyboard": [
            [url_button("🔗 打开本机登录页（Chrome/Edge/Safari 都行）", HELPER_URL)],
            [button("🔑 开始导入", f"li:{site.key}"), button("📋 粘贴 Cookie 步骤", f"lp:{site.key}")],
            [button("🔑 会话状态", f"ss:{site.key}"), button("🚪 退出登录", f"lo:{site.key}")],
            [button("🦊 仅 Firefox：直读", f"sy:{site.key}"), button("🏠 菜单", "m")],
        ]
    }


def saved_menu(site: object) -> dict:
    return {
        "inline_keyboard": [
            [button("🔑 会话状态", f"ss:{site.key}"), button("📼 已成交", "sd")],
            [button("🏠 菜单", "m")],
        ]
    }


def session_menu(site: object) -> dict:
    return {
        "inline_keyboard": [
            [button("🦊 重新读取", f"sy:{site.key}"), button("🔑 重新导入", f"li:{site.key}")],
            [button("🚪 退出登录", f"lo:{site.key}"), button("🏠 菜单", "m")],
        ]
    }


def main_menu(cookie_hint: bool = False, login_hint: bool = False) -> tuple[str, dict]:
    text = (
        "<b>Auction Network 拍卖助手</b>\n\n"
        "直接发送地名、楼盘名或房产编号即可搜索，例如 <code>Mont Kiara</code>、<code>227984</code>。\n\n"
        "/search [关键词] — 搜索在售拍卖\n"
        "/filter — 州属 / 类别 / 价格 / 类型 / 排序\n"
        "/fairs [YYYY-MM] — 拍卖会日历与拍卖官\n"
        "/fair 270111-rajanmbb — 某场拍卖会的房产与传单\n"
        "/show 227984 — 房产详情\n"
        "/history 227984 — 历次拍卖日期\n"
        "/cross 227984 — 一键核对 10 家拍卖行\n"
        "/sold [地址] — 这套房卖了没（本地历史档案）\n"
        "/sync — 从本机 Firefox 直接读 Cookie（不用复制）\n"
        "/login — 导入 AuctionNetwork 会话（会员字段 / POS，可选）\n"
        "/ncm login — 导入 Ng Chan Mau 会话（可选）\n"
        "/watch 关键词 max=300000 — 关注新房源 / 降价 / 改期\n"
        "/watches — 我的关注"
    )
    if login_hint:
        text += (
            "\n\n🔑 会员字段（银行 / 借款人）和 POS 还没解锁。有 Silver 或更高会员的话："
            "<code>/login</code> 导入一次会话就都能看了（不导入也能用，那些字段显示 🔒）。"
        )
    if cookie_hint:
        text += (
            "\n\n🔑 Ng Chan Mau 的会员字段（银行 / 借款人 / 参考号）还没打开。"
            "导入一次会话就能读到：<code>/ncm login</code>（不导入也能用，那些字段显示 🔒）。"
        )
    markup = {
        "inline_keyboard": [
            [button("🏠 搜索在售", "n:1"), button("⚙️ 筛选", "f")],
            [button("🎪 拍卖会", "fa"), button("🔔 我的关注", "w:list")],
            [button("📼 已成交", "sd"), button("🔎 一键核对", "cx")],
            [button("🔑 会员登录", "lg")],
        ]
    }
    return text, markup


def list_view(search: Any, offset: int) -> tuple[str, dict]:
    items = search.ensure(offset + PAGE_SIZE)
    window = items[offset : offset + PAGE_SIZE]
    total = search.total or len(items)

    header = ["<b>🏠 在售拍卖</b>"]
    summary = filters_summary(search.filters)
    if summary:
        header.append(summary)
    if not window:
        header.append("\n没有匹配的结果。换个关键词或放宽筛选试试。")
        return "\n".join(header), {"inline_keyboard": [[button("🏠 菜单", "m"), button("⚙️ 筛选", "f")]]}

    header.append(f"共 <b>{total:,}</b> 条 · 第 {offset + 1}–{offset + len(window)} 条\n")
    lines = list(header)
    rows = []
    for step, item in enumerate(window):
        index = offset + step
        lines.append(f"{index + 1}. <b>{money(item['reserved_price'])}</b> · {item.get('auction_date') or '日期待定'}")
        details = [esc(truncate(item.get("subtype"), 42))]
        if item.get("state"):
            details.append(esc(item["state"]))
        if item.get("tenure"):
            details.append(esc(item["tenure"]))
        lines.append("   " + " · ".join(details))
        lines.append(f"   {esc(truncate(item.get('address'), 110))}\n")
        label = f"{index + 1}. {short_money(item['reserved_price'])} · {(item.get('auction_date') or '')[5:]}"
        rows.append([button(label, f"d:{search.key}:{index}:{offset}")])

    nav = []
    if offset > 0:
        nav.append(button("« 上一页", f"l:{search.key}:{max(0, offset - PAGE_SIZE)}"))
    if offset + len(window) < total or not search.done:
        nav.append(button("下一页 »", f"l:{search.key}:{offset + PAGE_SIZE}"))
    if nav:
        rows.append(nav)
    rows.append([button("🏠 菜单", "m"), button("⚙️ 筛选", "f")])
    return "\n".join(lines).strip(), {"inline_keyboard": rows}


def detail_view(
    detail: dict,
    token: str,
    back: list[dict] | None = None,
    member_hint: str | None = None,
) -> tuple[str, dict]:
    lines = [f"<b>🏠 Property #{detail.get('property_id') or '—'}</b>", ""]
    lines.append(f"📍 {esc(detail.get('address') or '—')}")
    facts = [esc(detail.get("subtype") or "—")]
    if detail.get("property_type"):
        facts.append(esc(detail["property_type"]))
    lines.append("🏢 " + " · ".join(facts))
    if detail.get("state") or detail.get("tenure"):
        lines.append(
            f"🗺 {esc(detail.get('state') or '—')} · 地契 {esc(detail.get('tenure') or '—')}"
        )
    size = size_line(detail)
    if size:
        lines.append(f"📐 {esc(size)}")
    if detail.get("restriction"):
        lines.append(f"⚠️ 限制 {esc(detail['restriction'])}")

    lines.append(f"\n💰 保留价 <b>{money(detail.get('reserved_price'))}</b>")
    when = detail.get("auction_date_label") or detail.get("auction_date") or "—"
    lines.append(f"🗓 {esc(when)}")
    lines.append(
        f"🏷 {esc(detail.get('listing_type') or '—')} · {esc(detail.get('status') or '—')}"
    )
    if detail.get("photos"):
        lines.append(f"🖼 照片 {len(detail['photos'])} 张")

    previous = detail.get("previous_auctions") or []
    if previous:
        latest = previous[0]
        lines.append(
            f"🕘 历史 {len(previous)} 轮 · 最近 {esc(latest.get('auction_date_label') or latest.get('auction_date') or '—')}"
        )
    else:
        lines.append("🕘 历史: 无记录")

    info = detail.get("auction_info") or {}
    facts = [
        ("🏦 银行", info.get("plaintiff_assignee")),
        ("🔨 拍卖官", info.get("auctioneer")),
        ("📍 场地", info.get("auction_venue")),
        ("👤 借款人", info.get("borrower")),
        ("⚖️ 律师", info.get("solicitor")),
    ]
    for label, value in facts:
        if value:
            lines.append(f"{label} {esc(truncate(value, 90))}")
    if info.get("description"):
        lines.append(f"📝 {esc(truncate(info['description'], 220))}")
    elif detail.get("auction_info_gated") and not any(value for _label, value in facts):
        lines.append("🔒 银行、拍卖官、场地、借款人、律师、描述为会员专享")

    documents = detail.get("documents") or []
    if documents:
        lines.append(f"📄 文件 {len(documents)} 份")
    elif detail.get("document_labels"):
        labels = "、".join(detail["document_labels"])
        lines.append(f"🔒 文件：{esc(labels)}（会员专享）")
    elif detail.get("documents_gated"):
        lines.append("🔒 文件为会员专享")

    if member_hint:
        lines += ["", member_hint]

    return "\n".join(lines), detail_markup(detail, token, back)


def detail_markup(detail: dict, token: str, back: list[dict] | None = None) -> dict:
    rows = []
    if detail.get("photos"):
        rows.append([button("🖼 照片", f"ph:{token}")])
    if detail.get("previous_auctions"):
        rows.append([button("🕘 历史拍卖", f"h:{token}")])
    if detail.get("documents"):
        rows.append([button("📄 文件", f"dc:{token}")])
    rows.append([button("🔎 一键核对全部拍卖行", f"x:{token}")])
    rows.append(
        [
            button("🏛 Ehsan 核对", f"e:{token}"),
            button("🔨 Rajan 核对", f"r:{token}"),
            button("⚡ Vision 核对", f"v:{token}"),
        ]
    )
    rows.append([button("📋 Leong 核对", f"l:{token}")])
    rows.append([button("🏟 Arena 核对", f"a:{token}")])
    rows.append([button("📜 Heritage 核对", f"g:{token}")])
    rows.append([button("🏷 Palma 核对", f"t:{token}"), button("🏠 PAH 核对", f"k:{token}")])
    rows.append([button("🔔 Praise 核对", f"p:{token}"), button("🏦 NCM 核对", f"c:{token}")])
    rows.append([url_button("🔗 打开网页", detail["url"])])
    tail = [button("🏠 菜单", "m")]
    if back:
        tail.insert(0, *back)
    rows.append(tail)
    return {"inline_keyboard": rows}


LOGIN_COMMANDS = {"ncm": ("/ncm login", "/ncm logout"), "an": ("/login", "/logout")}

LOGIN_STEPS = {
    "ncm": (
        "工具不替你登录：不存密码、不提交登录表单、不解 Cloudflare 人机校验。"
        "你在浏览器里登录一次，把会话交给我就行。",
        "https://www.ngchanmau.com/login",
        "ngchanmau.com",
        "现在 <code>/ncm 227984</code> 会自动带上它。如果详情里仍然是 🔒，说明这份 Cookie 已失效，重新导一次。",
    ),
    "an": (
        "工具不替你登录：不存密码、不提交登录表单、不碰 Cloudflare 人机校验。"
        "你在浏览器里登录一次（Silver 就够：Full Auction Particular 和 E-POS 都包含），把会话交给我就行。",
        "https://www.auctionnetwork.com.my/login",
        "auctionnetwork.com.my",
        "现在详情页会自动带上它：会员字段（银行 / 拍卖官 / 场地 / 借款人 / 律师）和 <code>📄 文件</code> 就会出现。"
        "如果仍然是 🔒，说明这份 Cookie 已失效，重新导一次。",
    ),
}


def login_help(site: object, minutes: int = 15) -> str:
    intro, url, host, after = LOGIN_STEPS[site.key]
    command, logout = LOGIN_COMMANDS[site.key]
    return (
        f"<b>🔑 导入 {esc(site.label)} 会话</b>\n\n"
        f"{intro}\n\n"
        "<b>最省事：本机小工具（任何浏览器）</b>\n"
        f"在跑 bot 的电脑上执行 <code>python3 tools/member_login.py --site {site.key}</code>，"
        "它会自己打开 <code>http://127.0.0.1:8765</code>，你在那个页面登录，"
        "登录那一刻 Cookie 就存好了（不用复制、不经过聊天记录），然后发 <code>/sync</code>。\n\n"
        "<b>Chrome / Edge / Safari：一次「Copy as cURL」就够了</b>\n"
        f"1. 浏览器打开 <a href=\"{url}\">{esc(host)}</a> 登录\n"
        "2. F12 → Network → 刷新页面 → 右键第一个请求 → <b>Copy</b> → <b>Copy as cURL</b>\n"
        "3. 整段粘给我（里面有 <code>-H 'Cookie: …'</code>，我认得），"
        "或只粘 <code>Cookie:</code> 那一行，或发 <code>cookies.txt</code> 文件\n\n"
        "<b>只有 Firefox 才有的捷径</b>\n"
        f"Firefox 的 Cookie 没加密，我可以直接读：发 <code>/sync</code> 就行。"
        "Chrome / Edge 用系统密钥加密（DPAPI / keyring），标准库解不开，所以那两个浏览器请走上面两条路。\n\n"
        f"⏳ {minutes} 分钟内有效，过期要重新 <code>{command}</code>。\n"
        "⚠️ 那条消息里是你的登录凭证：我存好后立刻删掉它（删不掉会告诉你手动删）。"
        f"文件存在 <code>~/.config/auctionnetwork/{site.filename}</code>（0600），只发给 {esc(site.domain)}。\n"
        f"不想要了：<code>{logout}</code>，顺手在网站上退出一次让旧 Cookie 失效。"
    )


def login_done(
    site: object, cookie: str, path: object, signed_in: bool, source: str = "chat"
) -> str:
    lines = [
        f"<b>✅ 已保存 {esc(site.label)} 会话</b>",
        "",
        f"<code>{esc(ncm_session.mask(cookie))}</code>",
    ]
    if source == "firefox":
        lines.insert(1, "直接从 Firefox 读到的，没经过聊天记录。")
    if not signed_in:
        lines.append("⚠️ 里面没看到 laravel_session 这类会话名，可能不是登录后的 Cookie。")
    _intro, _url, _host, after = LOGIN_STEPS[site.key]
    lines += [f"文件：<code>{esc(path)}</code>（0600）", "", after]
    return "\n".join(lines)


def firefox_missing(site: object) -> str:
    return (
        f"🦊 没找到 {esc(site.label)} 的 Firefox Cookie。\n\n"
        "用 Chrome / Edge / Safari 的话这是正常的：它们的 Cookie 用系统密钥加密"
        "（DPAPI / keyring），只用标准库解不开，所以没有「直接读」这条路。\n\n"
        "改用：<b>🔗 打开本机登录页</b>（任何浏览器，登录即保存），"
        "或者 F12 → 右键请求 → <b>Copy as cURL</b> 整段粘给我。"
    )


def session_view(site: object, cookie: str | None, path: object) -> str:
    command, logout = LOGIN_COMMANDS[site.key]
    if not cookie:
        return f"还没有存 {esc(site.label)} 的 Cookie。\n\n用 <code>{command}</code> 导入一次，之后自动带上。"
    lines = [
        f"<b>🔑 已保存的 {esc(site.label)} 会话</b>",
        "",
        f"<code>{esc(ncm_session.mask(cookie))}</code>",
        f"文件：<code>{esc(path)}</code>",
        f"会话名：{'有' if site.signed_in(ncm_session.names(cookie)) else '没看到 laravel_session 之类'}",
        "",
        f"删掉：<code>{logout}</code>",
    ]
    return "\n".join(lines)


def ncm_login_help(minutes: int = 15) -> str:
    return login_help(ncm_session.NCM, minutes)


def ncm_login_done(cookie: str, path: object, signed_in: bool) -> str:
    return login_done(ncm_session.NCM, cookie, path, signed_in)


def ncm_session_view(cookie: str | None, path: object) -> str:
    return session_view(ncm_session.NCM, cookie, path)


# Sources whose POS the tool may hand over: a direct file, or a link when the
# auctioneer only publishes one (Heritage /assets is robots-Disallowed, Leong
# emails it after a request form).
POS_SOURCES = {"rajan", "vision", "arena", "palma", "pah", "heritage", "leong"}
POS_LINK_ONLY = {"heritage", "leong"}
POS_LABELS = {
    "rajan": "Rajan", "vision": "Vision", "arena": "Arena", "palma": "Palma",
    "pah": "PAH", "heritage": "Heritage", "leong": "Leong",
}


def cross_view(
    lot: dict, rows: list[dict], back: list[dict] | None = None, max_pos: int = 4
) -> tuple[str, dict]:
    lines = ["<b>🔎 一键核对</b>"] + [esc(line) for line in cross_check.render(rows, lot)]
    body = "\n".join(line for line in lines if line is not None)
    body = body.replace("\n\n\n", "\n\n")
    keyboard: list[list[dict]] = []
    for row in rows:
        for entry in row["hits"]:
            if len(keyboard) >= max_pos:
                break
            source, ref = row["source"], entry.get("ref")
            if source not in POS_SOURCES or not ref or entry.get("strength") != "strong":
                continue
            name = POS_LABELS.get(source, source)
            label = f"📄 {name} POS 申请" if source in POS_LINK_ONLY else f"📄 {name} POS"
            keyboard.append([button(f"{label} {truncate(ref, 22)}", f"cp:{source}:{ref}")])
    keyboard.append(_tail_rows(back))
    if any(row["hits"] for row in rows):
        lines.append("")
        lines.append("📄 = 那家拍卖行的 POS（拍卖通告）；同一条路/同一个区的没给按钮，先核对地址再说。")
    return body, {"inline_keyboard": keyboard}


def ehsan_view(detail: dict, matches: list[dict], back: list[dict] | None = None) -> tuple[str, dict]:
    lines = [
        "<b>🏛 Ehsan 公开数据</b>",
        esc(truncate(detail.get("address") or "—", 120)),
        "",
    ]
    if not matches:
        lines.append("Ehsan 的在售清单里没有匹配到这套房产。")
        lines.append("（只覆盖 Ehsan 当前挂出的房源，且每套按地址模糊匹配）")
        markup = {"inline_keyboard": [_tail_rows(back)]}
        return "\n".join(lines), markup

    rows: list[list[dict]] = []
    for entry in matches:
        when = " ".join(part for part in (entry.get("auction_date"), entry.get("auction_time")) if part)
        ref = esc(entry.get("ref") or "—")
        price = entry.get("reserve_price")
        lines.append(f"<b>{ref}</b> · RM {price:,.0f}" if price else f"<b>{ref}</b>")
        if when:
            lines.append(f"🗓 {esc(when)}")
        for label, key in (("🏦", "bank"), ("👤", "borrower"), ("📍", "auction_venue")):
            value = entry.get(key)
            if value:
                lines.append(f"{label} {esc(truncate(value, 70))}")
        lines.append(f"匹配度 {entry.get('score', 0):.2f} · {esc(entry.get('address') or '')}")
        lines.append("")
        rows.append([url_button(f"🔗 {entry.get('ref')}", entry["url"])])
    lines.append("POS（拍卖通告）Ehsan 不公开，需在其页面填表索取。")
    rows.append(_tail_rows(back))
    return "\n".join(lines), {"inline_keyboard": rows}


def crossref_view(
    heading: str,
    detail: dict,
    matches: list[dict],
    back: list[dict] | None,
    pos_prefix: str,
    empty_hint: str,
    source: str,
    footer: str | None = None,
    pos_url_of=None,
    entry_buttons_of=None,
    header_lines: list[str] | None = None,
) -> tuple[str, dict]:
    lines = [f"<b>{heading}</b>", esc(truncate(detail.get("address") or "—", 120))]
    lines.extend(header_lines or [])
    lines.append("")
    if not matches:
        lines.append(f"{source} 的清单里没有匹配到这套房产。")
        lines.append(empty_hint)
        return "\n".join(lines), {"inline_keyboard": [_tail_rows(back)]}

    rows: list[list[dict]] = []
    for position, entry in enumerate(matches):
        extra = entry.get("detail") or {}
        ref = entry.get("ref") or "—"
        price = entry.get("reserve_price") or extra.get("reserve_price")
        kind = entry.get("title") or entry.get("property_type") or extra.get("property_type") or "—"
        lines.append(f"<b>{esc(ref)}</b> · {esc(truncate(kind, 40))}" + (f" · RM {price:,.0f}" if price else ""))
        when = " ".join(
            part
            for part in (
                entry.get("auction_date") or extra.get("auction_date"),
                entry.get("auction_time") or extra.get("auction_time"),
            )
            if part
        )
        if when:
            lines.append(f"🗓 {esc(when)}")
        for label, value in (
            ("🏦", _first(extra, entry, "bank")),
            ("👤", _first(extra, entry, "borrower")),
            ("📍", _first(extra, entry, "auction_venue")),
            ("🧾", _first(extra, entry, "solicitor", "firm")),
            ("💹", _money_line(_first(extra, entry, "market_price"))),
        ):
            if value:
                lines.append(f"{label} {esc(truncate(value, 70))}")
        matched = entry.get("address") or _first(extra, entry, "address") or ""
        lines.append(f"匹配度 {entry.get('score', 0):.2f} · {esc(truncate(matched, 90))}".rstrip(" ·"))
        lines.append("")
        if position == 0:
            buttons = [url_button("🔗 网页", entry["url"])]
            pos_link = pos_url_of(entry) if pos_url_of else None
            if pos_link:
                buttons.insert(0, url_button("📄 POS", pos_link))
            elif _has_pos(extra) or _has_pos(entry):
                buttons.insert(0, button(f"📄 POS {ref}", f"{pos_prefix}:{ref}"))
            elif entry.get("pos_request"):
                buttons.insert(0, url_button("📄 POS 申请", entry["pos_request"]))
            if entry_buttons_of:
                buttons.extend(entry_buttons_of(entry) or [])
            rows.append(buttons[:4])
        else:
            rows.append([url_button(f"🔗 {ref}", entry["url"])])
    lines.append(footer or f"POS 由 {source} 直接公开，点按钮即可下载 PDF。")
    rows.append(_tail_rows(back))
    return "\n".join(lines), {"inline_keyboard": rows}


def _first(primary: dict, secondary: dict, *keys: str):
    for source in (primary, secondary):
        for key in keys:
            if source.get(key):
                return source[key]
    return None


def _money_line(value) -> str | None:
    return f"市场价 RM {value:,.0f}" if value else None


def _has_pos(detail: dict) -> bool:
    return bool(detail.get("pos_url") or detail.get("documents") or detail.get("pos_available"))


def rajan_view(detail: dict, matches: list[dict], back: list[dict] | None = None) -> tuple[str, dict]:
    return crossref_view(
        "🔨 Rajan 公开数据",
        detail,
        matches,
        back,
        "rp",
        "（他们的站内搜索忽略关键词，只能索引首页/在售/已结束三个页面）",
        "Rajan",
    )


def arena_view(detail: dict, matches: list[dict], back: list[dict] | None = None) -> tuple[str, dict]:
    return crossref_view(
        "🏟 Arena 公开数据",
        detail,
        matches,
        back,
        "ap",
        "（Arena 的 addr 搜索只做子串匹配，这里用整段地址再逐步放宽）",
        "Arena",
        footer="Arena 的 POS 是公开的（带水印），点「📄 POS」直接把 PDF 发到聊天里。",
    )


def heritage_view(detail: dict, matches: list[dict], back: list[dict] | None = None) -> tuple[str, dict]:
    return crossref_view(
        "📜 Heritage 公开数据",
        detail,
        matches,
        back,
        "gp",
        "（Heritage 只在站内搜索里给关键词匹配，这里用整段地址再逐个查详情页比对）",
        "Heritage",
        footer="Heritage 的 POS 放在 /assets/ 下，他们的 robots.txt 明确 Disallow，所以这里只给链接按钮。",
        pos_url_of=_heritage_pos,
    )


def _heritage_pos(entry: dict):
    return (entry.get("detail") or {}).get("pos_url")


def palma_view(detail: dict, matches: list[dict], back: list[dict] | None = None) -> tuple[str, dict]:
    return crossref_view(
        "🏷 Palma 公开数据",
        detail,
        matches,
        back,
        "pp",
        "（Palma 在 BidNow 上开庭，清单卡片就带完整地址，这里按地址打分）",
        "Palma",
        footer="Palma 的 POS 挂在 BidNow 的 /files/ 下，是公开下载，点「📄 POS」直接把 PDF 发到聊天里。",
    )


def pah_view(detail: dict, matches: list[dict], back: list[dict] | None = None) -> tuple[str, dict]:
    return crossref_view(
        "🏠 PAH 公开数据",
        detail,
        matches,
        back,
        "hp",
        "（eBid 只列还在筹备中的拍卖会，已结束的 lot 会从清单里消失）",
        "Property Auction House",
        footer="PAH 的 POS 挂在 eBid 的公开接口上（下载后的文件名就是 lot reference），点「📄 POS」直接把 PDF 发到聊天里。",
    )


def ncm_view(
    detail: dict,
    matches: list[dict],
    back: list[dict] | None = None,
    cookie_hint: str | None = None,
) -> tuple[str, dict]:
    lines = ["<b>🏦 Ng Chan Mau 公开数据</b>", esc(truncate(detail.get("address") or "—", 120)), ""]
    if cookie_hint:
        lines += [cookie_hint, ""]
    if not matches:
        lines.append("Ng Chan Mau 的清单里没有匹配到这套房产。")
        lines.append("（他们按地址关键词过滤；换个写法再试，或用 <code>auction ncm list --html 页面.html</code> 离线核对）")
        return "\n".join(lines), {"inline_keyboard": [_tail_rows(back)]}

    rows: list[list[dict]] = []
    for position, entry in enumerate(matches):
        extra = entry.get("detail") or {}
        reserve = entry.get("reserve_price")
        was = extra.get("previous_price")
        price = f"RM {reserve:,.0f}" if reserve else "—"
        if was and reserve and was > reserve:
            price += f"（原 RM {was:,.0f}，降 {100 - reserve / was * 100:.0f}%）"
        lines.append(f"<b>{esc(entry.get('ref') or '—')}</b> · {esc(truncate(extra.get('property_type') or '—', 40))} · {price}")
        when = " ".join(part for part in (entry.get("auction_date"), entry.get("auction_time")) if part)
        rooms = "/".join(
            part
            for part in (
                extra.get("bedrooms") and f"{extra['bedrooms']} 房",
                extra.get("bathrooms") and f"{extra['bathrooms']} 卫",
            )
            if part
        )
        facts = [
            when or entry.get("auction_label"),
            rooms,
            extra.get("area"),
            extra.get("psf_price"),
            extra.get("tenure"),
        ]
        fact_line = " · ".join(esc(fact) for fact in facts if fact)
        if fact_line:
            lines.append(f"🗓 {fact_line}")
        for label, value in (
            ("📍", extra.get("venue")),
            ("💰", extra.get("deposit") and f"定金 {extra['deposit']}"),
        ):
            if value:
                lines.append(f"{label} {esc(truncate(value, 70))}")
        if extra.get("has_document"):
            lines.append("📄 有 POS（Auc Doc）· 原件走他们的申请表单")
        if extra.get("gated"):
            lines.append(f"🔒 {esc(', '.join(extra['gated']))} 需登录他们网站，本工具不代取")
        elif extra.get("member_view"):
            lines.append("ℹ️ 读到的是登录视图，会员字段不解析")
        matched = entry.get("address") or ""
        lines.append(f"匹配度 {entry.get('score', 0):.2f} · {esc(truncate(matched, 90))}")
        lines.append("")
        if position == 0:
            rows.append([url_button("🔗 网页", entry["url"])])
        else:
            rows.append([url_button(f"🔗 {entry.get('ref') or '网页'}", entry["url"])])
    lines.append("卡片级数据：储备价 / 降价 / POS 标记 / 面积；POS 原件在他们自己的详情页上。")
    rows.append(_tail_rows(back))
    return "\n".join(lines), {"inline_keyboard": rows}


def praise_view(
    detail: dict,
    matches: list[dict],
    back: list[dict] | None = None,
    cos_row: dict | None = None,
    signed_in: bool = False,
) -> tuple[str, dict]:
    """Praise Million: the event they publish, plus what only a member sees.

    `/events` is public, so the event a lot belongs to is always shown. The lot
    page (`/auctions/{id}`) needs your own session; the button is offered
    either way, and says so when no cookie is stored. PDFs stay links.
    """

    def entry_buttons(entry: dict) -> list[dict]:
        buttons = []
        event = entry.get("event") or {}
        if cos_row and cos_row.get("url"):
            buttons.append(url_button(f"📄 COS {truncate(cos_row.get('bank') or 'PDF', 16)}", cos_row["url"]))
        if event.get("event_id"):
            buttons.append(button("📄 Lot 明细" if signed_in else "🔑 Lot 明细", f"xa:{event['event_id']}"))
        return buttons

    footer = (
        "场次来自他们公开的 <code>/events</code>。lot 明细在 <code>/auctions/{id}</code>："
        "robots.txt 允许，但游客会被 302 到 /login，所以只有存了你的 Praise Cookie 才读得到。"
        "PDF 一律只给链接，不下载（robots.txt 禁 <code>/*.pdf</code>）。"
    )
    if cos_row:
        footer += "\n📄 COS = 银行卖家 Conditions of Sale（/legal-owners/cos 公开链接）。"
    text, markup = crossref_view(
        "🔔 Praise Million",
        detail,
        matches,
        back,
        "xp",
        "（他们的场次表只列接下来几场；这一天没有在售场次。lot 明细在会员页 /auctions/{id}，需要你自己的 Cookie）",
        "Praise Million",
        footer=footer,
        entry_buttons_of=entry_buttons,
        header_lines=_an_lot_lines(detail),
    )
    if not matches:
        markup["inline_keyboard"].insert(
            0, [url_button("🔔 他们的场次表", "https://praisemillion.com.my/events")]
        )
    return text, markup


def _an_lot_lines(detail: dict) -> list[str]:
    """The Auction Network public facts, next to Praise Million's event."""
    lines = []
    reserve = detail.get("reserved_price")
    when = " ".join(part for part in (detail.get("auction_date"), detail.get("auction_time")) if part)
    facts = []
    if reserve:
        facts.append(f"💰 储备价 RM {reserve:,.0f}")
    if when:
        facts.append(f"🗓 {when}")
    if detail.get("state"):
        facts.append(esc(detail["state"]))
    if facts:
        lines.append(" · ".join(facts))
    if detail.get("property_type") or detail.get("subtype"):
        lines.append(f"🏠 {esc(truncate(detail.get('property_type') or detail.get('subtype'), 60))}")
    return lines


def praise_auction_view(event: dict, data: dict, back: list[dict] | None = None) -> tuple[str, dict]:
    """A member lot page, shown as fields + links. Nothing is downloaded."""
    ref = (event or {}).get("ref") or (data or {}).get("ref") or "—"
    when = " ".join(
        part for part in ((event or {}).get("date"), (event or {}).get("time")) if part
    )
    lines = [f"<b>📄 Praise Million · {esc(ref)}</b>"]
    if when:
        lines.append(esc(when) + (f" · {(event or {}).get('lots')} 套" if (event or {}).get("lots") else ""))
    lines.append("")

    fields = (data or {}).get("fields") or {}
    for label, value in list(fields.items())[:14]:
        lines.append(f"· <b>{esc(truncate(label, 30))}</b> {esc(truncate(value, 90))}")
    documents = (data or {}).get("documents") or []
    if documents:
        lines.append("")
        lines.append("<b>文件</b>（点开自己下载）")
        for document in documents[:6]:
            lines.append(f"· {esc(truncate(document.get('label') or 'PDF', 40))}")
    lots = (data or {}).get("lots") or []
    if lots:
        lines.append("")
        lines.append(f"<b>本场 {len(lots)} 个 lot</b>")
        for lot in lots[:6]:
            lines.append(f"· {esc(truncate(lot.get('label') or lot.get('url'), 60))}")
    if not (fields or documents or lots):
        lines.append(
            "这一页没有认出字段——可能这个 event 页没有 lot 明细，或者页面结构变了。"
            f"\n原文摘录：{esc(truncate((data or {}).get('excerpt') or '—', 200))}"
        )
    lines.append("")
    lines.append("PDF 只给链接，不下载（robots.txt 禁 <code>/*.pdf</code>）；页面的 Cookie 是你自己的。")

    rows: list[list[dict]] = []
    for document in documents[:6]:
        rows.append([url_button(f"📄 {truncate(document.get('label') or 'PDF', 28)}", document["url"])])
    for lot in lots[:3]:
        rows.append([url_button(f"🏠 {truncate(lot.get('label') or 'lot', 28)}", lot["url"])])
    if (data or {}).get("url"):
        rows.append([url_button("🔗 原页面", data["url"])])
    rows.append(_tail_rows(back))
    return "\n".join(lines).strip(), {"inline_keyboard": rows}


def praise_login_view(event: dict | None, back: list[dict] | None = None) -> tuple[str, dict]:
    ref = (event or {}).get("ref") or "—"
    lines = [
        f"<b>🔑 Praise Million · {esc(ref)}</b>",
        "",
        "lot 明细在 <code>/auctions/{id}</code>。robots.txt 允许这个路径，但站方对游客直接 302 到 /login，"
        "所以机器人必须用你自己的会话——它不会替你登录，也不会绕任何限制。",
        "",
        "点下面按钮，把浏览器里登录后的 Cookie 交给机器人（只存在你机器上，0600）。"
        "没有会员也能看场次和 COS 链接，只是看不到 lot 级资料。",
    ]
    rows = [[button("🔑 提交 Praise Cookie", "li:praise")]]
    rows.append(_tail_rows(back))
    return "\n".join(lines), {"inline_keyboard": rows}


def leong_view(detail: dict, matches: list[dict], back: list[dict] | None = None) -> tuple[str, dict]:
    return crossref_view(
        "📋 Leong 公开数据",
        detail,
        matches,
        back,
        "lp",
        "（Leong 的地址搜索要表单 token，这里改为扫全部在售清单再按地址比对）",
        "Leong",
        footer="Leong 不公开 POS：点「POS 申请」填表留联系方式，他们邮件把 PDF 发给你。",
    )


def vision_view(detail: dict, matches: list[dict], back: list[dict] | None = None) -> tuple[str, dict]:
    return crossref_view(
        "⚡ Vision Skybidz 公开数据",
        detail,
        matches,
        back,
        "vp",
        "（试试 /show 后用地址关键词，或到 vsauction.com.my 按州/类型/价格筛选）",
        "Vision Skybidz",
    )


def _tail_rows(back: list[dict] | None) -> list[dict]:
    tail = [button("🏠 菜单", "m")]
    if back:
        tail.insert(0, *back)
    return tail


def history_view(detail: dict, token: str, back: list[dict] | None = None) -> tuple[str, dict]:
    rows = detail.get("previous_auctions") or []
    lines = [f"<b>🕘 历史拍卖 · #{detail.get('property_id') or '—'}</b>", ""]
    if not rows:
        lines.append("没有历史拍卖记录。")
    else:
        dates = [row.get("auction_date") for row in rows if row.get("auction_date")]
        lines.append(f"共 <b>{len(rows)} 轮</b> · {min(dates) if dates else '—'} → {max(dates) if dates else '—'}")
        if detail.get("auction_date"):
            lines.append(f"当前一轮：{detail.get('auction_date')} {detail.get('auction_time') or ''}".rstrip())
        lines.append("")
        for row in rows:
            price = money(row["reserved_price"]) if row.get("reserved_price") else "会员可见"
            lines.append(f"• <code>{row.get('auction_date') or '—'}</code> · 保留价 {price}")
        lines.append("\n历次保留价需要网站会员才能查看。")

    markup = {
        "inline_keyboard": [
            [button("« 返回详情", f"u:{token}")],
            [url_button("🔗 打开网页", detail["url"])],
        ]
    }
    tail = [button("🏠 菜单", "m")]
    if back:
        tail.insert(0, *back)
    markup["inline_keyboard"].append(tail)
    return "\n".join(lines), markup


def filter_view(filters: dict) -> tuple[str, dict]:
    price = PRICE_PRESETS[0][2]
    for low, high, label in PRICE_PRESETS:
        if filters.get("min_price") == low and filters.get("max_price") == high:
            price = label
            break
    sort = dict(SORT_PRESETS).get(filters.get("sort") or "auction", SORT_PRESETS[0][1])

    text = (
        "<b>⚙️ 搜索筛选</b>\n\n"
        f"🔎 关键词：{esc(filters.get('q') or '不限')}\n"
        f"📍 州属：{esc(filters.get('state') or '不限')}\n"
        f"🏢 类别：{esc(filters.get('category') or '不限')}\n"
        f"💰 价格：{price}\n"
        f"🏷 类型：{esc(filters.get('listing_type') or '不限')}\n"
        f"↕️ 排序：{sort}\n\n"
        "直接发送文字可修改关键词，点按钮修改其他条件。"
    )
    markup = {
        "inline_keyboard": [
            [button("📍 州属", "f:s"), button("🏢 类别", "f:t")],
            [button("💰 价格", "f:p"), button("🏷 类型", "f:l")],
            [button("↕️ 排序", "f:o")],
            [button("✅ 查看结果", "f:go"), button("♻️ 清除筛选", "f:c")],
        ]
    }
    return text, markup


def option_view(title: str, options: list[tuple[str, str, str]], current: str | None) -> tuple[str, dict]:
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


def fairs_view(month: str | None, fairs: list[dict], offset: int) -> tuple[str, dict]:
    window = fairs[offset : offset + FAIR_PAGE_SIZE]
    title = "<b>🎪 拍卖会</b> · " + (month or "近期")
    header = [title]
    if not window:
        header.append("\n这个时间段没有拍卖会。")
        return "\n".join(header), {"inline_keyboard": [[button("🏠 菜单", "m")]]}
    header.append(f"共 <b>{len(fairs)}</b> 场 · 第 {offset + 1}–{offset + len(window)} 场\n")

    lines = list(header)
    rows = []
    for step, fair in enumerate(window):
        index = offset + step
        when = fair.get("date") or "日期待定"
        if fair.get("time"):
            when += f" {fair['time']}"
        lines.append(f"{index + 1}. <b>{esc(when)}</b>")
        lines.append(f"   🔨 {esc(truncate(fair.get('auctioneer'), 60))}")
        lines.append(f"   🏦 {esc(truncate(fair.get('bank'), 60))}")
        lines.append(f"   📍 {esc(truncate(fair.get('venue'), 80))}\n")
        rows.append(
            [
                button(
                    f"{index + 1}. {((fair.get('date') or '') or 'TBA')[5:]} · {truncate(fair.get('bank') or '—', 22)}",
                    f"fd:{fair['token']}",
                )
            ]
        )

    nav = []
    if offset > 0:
        nav.append(button("« 上一页", f"fa:{max(0, offset - FAIR_PAGE_SIZE)}"))
    if offset + len(window) < len(fairs):
        nav.append(button("下一页 »", f"fa:{offset + FAIR_PAGE_SIZE}"))
    if nav:
        rows.append(nav)
    rows.append([button("« 上月", "fa:n:-1"), button("本月", "fa"), button("下月 »", "fa:n:1")])
    rows.append([button("🏠 菜单", "m")])
    return "\n".join(lines).strip(), {"inline_keyboard": rows}


def fair_detail_view(fair: dict) -> tuple[str, dict]:
    lines = [f"<b>🎪 {esc(fair.get('title') or fair.get('slug') or '—')}</b>", ""]
    lines.append(f"🗓 {esc(fair.get('date_label') or fair.get('date') or '—')}")
    lines.append(f"📍 {esc(truncate(fair.get('venue'), 160))}")
    lines.append(f"🔨 {esc(truncate(fair.get('auctioneer'), 90))}")
    lines.append(f"🏦 {esc(truncate(fair.get('bank'), 90))}")
    if fair.get("flyers"):
        lines.append(f"📄 传单 {len(fair['flyers'])} 份")

    properties = fair.get("properties") or []
    lines.append(f"\n🏠 本场房产 <b>{len(properties)}</b> 套")
    for index, item in enumerate(properties[:10], start=1):
        lines.append(
            f"{index}. {money(item.get('reserved_price'))} · {esc(truncate(item.get('property_type'), 28))}"
        )
        lines.append(f"   {esc(truncate(item.get('address'), 100))}")
    if len(properties) > 10:
        lines.append(f"…另有 {len(properties) - 10} 套，见网页。")

    rows = []
    if fair.get("properties"):
        prop_buttons = [
            button(f"🏠 {index}. {short_money(item.get('reserved_price'))}", f"fp:{fair['token']}:{index - 1}")
            for index, item in enumerate(properties[:6], start=1)
        ]
        for start in range(0, len(prop_buttons), 2):
            rows.append(prop_buttons[start : start + 2])
    if fair.get("flyers"):
        rows.append([button("📄 下载传单", f"ff:{fair['token']}")])
    rows.append([url_button("🔗 打开网页", fair["url"]), button("« 拍卖会", "fa")])
    rows.append([button("🏠 菜单", "m")])
    return "\n".join(lines), {"inline_keyboard": rows}


WATCH_USAGE = (
    "用法：\n"
    "<code>/watch Mont Kiara</code>\n"
    "<code>/watch state=Selangor type=Terrace max=300000</code>\n"
    "<code>/watch fair=270111-rajanmbb</code>\n"
    "不带参数：关注当前 /filter 条件。"
)


def alert_view(label: str, alerts: list[dict]) -> tuple[str, dict]:
    counts: dict[str, int] = {}
    for alert in alerts:
        counts[alert["type"]] = counts.get(alert["type"], 0) + 1
    badge = " ".join(
        f"{ALERT_ICON.get(kind, '•')}{count}"
        for kind, count in sorted(counts.items(), key=lambda kv: ALERT_ORDER.get(kv[0], 9))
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
        elif alert["type"] == "rescheduled":
            head = f"📅 改期 {alert.get('old_date') or '—'} → <b>{item.get('auction_date') or '—'}</b>"
        else:
            head = f"🆕 新上架 <b>{money(price)}</b>"
        lines.append(head)
        lines.append(
            f"   {item.get('auction_date') or '—'} · {esc(truncate(item.get('state'), 16))}"
            f" · {esc(truncate(item.get('subtype'), 30))}"
        )
        lines.append(f"   {esc(truncate(item.get('address'), 100))}\n")

    hidden = len(ordered) - ALERT_LIMIT
    if hidden > 0:
        lines.append(f"…还有 {hidden} 条，可在列表里继续查看。")

    rows = [
        [
            button(
                f"{short_money(a['item'].get('reserved_price'))} · {(a['item'].get('auction_date') or '')[5:]}",
                f"u:{a['token']}",
            )
        ]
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
        lines.append(f"{index}. {esc(truncate(label, 50))} · 检查于 {when}")
        rows.append([button(f"🗑 删除 {index}. {truncate(label, 28)}", f"w:del:{watch.id}")])
    rows.append([button("🏠 菜单", "m")])
    return "\n".join(lines), {"inline_keyboard": rows}


def watch_added_view(label: str, total: int) -> str:
    return (
        f"✅ 已关注「{esc(truncate(label, 50))}」\n"
        f"当前匹配 {total:,} 条，已记为基线。\n"
        "之后有新上架、降价或改期，我会主动推给你。"
    )
