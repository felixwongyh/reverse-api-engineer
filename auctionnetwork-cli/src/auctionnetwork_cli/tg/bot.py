"""Telegram bot: long polling, commands and inline keyboard flows."""

from __future__ import annotations

import hashlib
import logging
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

from ..client import LISTING_TYPES as LISTING_TYPE_VALUES
from ..client import (
    AuctionNetworkClient,
    NotFound,
    document_filename,
    flyer_filename,
    photo_filename,
)
from .. import cross as cross_check
from .. import archive as past_listings
from .. import session as cookies
from ..session import Store
from ..ehsan import EhsanClient
from ..http import HttpClient, HttpError
from ..rajan import RajanClient, pos_filename as rajan_pos_filename
from ..arena import ArenaClient, document_filename as arena_filename
from ..heritage import HeritageClient
from ..pah import PahClient, document_filename as pah_filename
from ..palma import PalmaClient
from ..ncm import NcmClient, SiteBlocked
from ..praise import PraiseClient
from ..leong import LeongClient
from ..vision import VisionClient, document_filename as vision_document_filename
from . import ui
from .api import DEFAULT_BASE, TelegramApi, TelegramError
from .store import SearchStore
from .watch import Watch, WatchStore, describe, diff_snapshot, parse_watch_args

log = logging.getLogger("auctionnetwork.tg")

COOKIE_WAIT_SECONDS = 900
MAX_COOKIE_FILE = 64 * 1024


class AuctionNetworkBot:
    def __init__(
        self,
        api: TelegramApi,
        client: AuctionNetworkClient,
        allowed_chats: set[str] | None = None,
        poll_timeout: int = 25,
        state_path: str | os.PathLike | None = None,
        watch_delay: float = 0.4,
    ) -> None:
        self.api = api
        self.client = client
        self.allowed_chats = allowed_chats or set()
        self.poll_timeout = poll_timeout
        self.store = SearchStore()
        self.watches = WatchStore(state_path or default_state_path())
        self.watch_delay = watch_delay
        self.ehsan = EhsanClient(cache_dir=getattr(client, "_cache_dir", None))
        self.rajan = RajanClient(cache_dir=getattr(client, "_cache_dir", None))
        self.vision = VisionClient(cache_dir=getattr(client, "_cache_dir", None))
        self.leong = LeongClient()
        self.arena = ArenaClient()
        self.heritage = HeritageClient()
        self.palma = PalmaClient(cache_dir=getattr(client, "_cache_dir", None))
        self.pah = PahClient()
        self.praise = PraiseClient(cookie=cookies.PRAISE_STORE.load())
        self.ncm = self._make_ncm()
        self._filters: dict[Any, dict] = {}
        self._cookie_wait: dict[tuple[Any, str], float] = {}
        self._cross_wait: dict[Any, float] = {}
        self._details: dict[str, tuple[dict, float]] = {}
        self._links: dict[str, tuple[str, str]] = {}
        self._fairs: dict[str, dict] = {}
        self._fair_month: dict[Any, str | None] = {}
        self._states: list[str] | None = None
        self._categories: list[str] | None = None

    # -- lookups ----------------------------------------------------------
    def states(self) -> list[str]:
        if self._states is None:
            self._states = sorted(self.client.states())
        return self._states

    def categories(self) -> list[str]:
        if self._categories is None:
            self._categories = sorted(self.client.categories())
        return self._categories

    def filters_for(self, chat_id: Any) -> dict:
        return self._filters.setdefault(chat_id, {})

    # -- short callback tokens -------------------------------------------
    def token(self, kind: str, slug: str) -> str:
        value = hashlib.sha1(f"{kind}:{slug}".encode()).hexdigest()[:10]
        self._links[value] = (kind, slug)
        return value

    def resolve(self, token: str) -> tuple[str, str] | None:
        return self._links.get(token)

    # -- rendering --------------------------------------------------------
    def render(self, chat_id: Any, message_id: int | None, text: str, markup: dict | None) -> None:
        if message_id:
            try:
                self.api.edit_message_text(chat_id, message_id, text, markup)
                return
            except TelegramError as exc:
                if "not modified" in str(exc).lower():
                    return
                log.debug("edit failed, sending new message: %s", exc)
        self.api.send_message(chat_id, text, markup)

    def detail_for(self, slug: str) -> dict:
        cached = self._details.get(slug)
        if cached and time.time() - cached[1] < 300:
            return cached[0]
        detail = self.client.detail(slug)
        self._details[slug] = (detail, time.time())
        if len(self._details) > 200:
            oldest = min(self._details, key=lambda key: self._details[key][1])
            self._details.pop(oldest, None)
        return detail

    # -- flows ------------------------------------------------------------
    def start_search(self, chat_id: Any, message_id: int | None = None) -> None:
        search = self.store.create(self.filters_for(chat_id), self.client)
        self.show_list(chat_id, search, 0, message_id)

    def show_list(self, chat_id: Any, search: Any, offset: int, message_id: int | None = None) -> None:
        try:
            text, markup = ui.list_view(search, offset)
        except (HttpError, NotFound) as exc:
            text = f"⚠️ 抓取失败: {ui.esc(exc)}\n稍后再试，或换个关键词。"
            markup = {"inline_keyboard": [[ui.button("🏠 菜单", "m")]]}
        self.render(chat_id, message_id, text, markup)

    def show_detail(self, chat_id: Any, slug: str, message_id: int | None = None, back: list[dict] | None = None) -> None:
        try:
            detail = self.detail_for(slug)
        except (HttpError, NotFound) as exc:
            self.render(chat_id, message_id, f"⚠️ 获取详情失败: {ui.esc(exc)}", None)
            return
        token = self.token("property", detail["slug"] or slug)
        hint = None
        if detail.get("premium_gated"):
            if cookies.AN_STORE.load():
                hint = "ℹ️ 会员字段还是锁着 —— 本地存的 Cookie 可能已过期，<code>/login</code> 重导一次。"
            else:
                hint = "🔑 有 Premium / Silver 账号？<code>/login</code> 导入一次会话，这里就显示银行、借款人和 POS。"
        text, markup = ui.detail_view(detail, token, back, member_hint=hint)
        self.render(chat_id, message_id, text, markup)

    def show_history(self, chat_id: Any, slug: str, message_id: int | None = None, back: list[dict] | None = None) -> None:
        try:
            detail = self.detail_for(slug)
        except (HttpError, NotFound) as exc:
            self.render(chat_id, message_id, f"⚠️ 获取历史失败: {ui.esc(exc)}", None)
            return
        token = self.token("property", detail["slug"] or slug)
        text, markup = ui.history_view(detail, token, back)
        self.render(chat_id, message_id, text, markup)

    def send_photos(self, chat_id: Any, slug: str, callback_id: str | None = None) -> None:
        try:
            detail = self.detail_for(slug)
        except (HttpError, NotFound) as exc:
            self._notify(chat_id, callback_id, f"获取详情失败: {exc}")
            return
        photos = detail.get("photos") or []
        if not photos:
            self._notify(chat_id, callback_id, "这套房产没有照片")
            return
        caption = f"🖼 {ui.esc(ui.truncate(detail.get('address'), 180))}"
        for index, url in enumerate(photos[:10], start=1):
            label = caption if index == 1 else None
            try:
                suffix = Path(url).suffix.lower()
                if suffix in (".jpg", ".jpeg", ".png"):
                    self.api.send_photo(chat_id, url, caption=label)
                else:
                    name = photo_filename(url, detail.get("slug") or "property", index)
                    self.api.send_document(
                        chat_id,
                        name,
                        self.client.http.get_bytes(url),
                        caption=label,
                        content_type=_content_type(name),
                    )
            except (TelegramError, HttpError) as exc:
                self._notify(chat_id, callback_id, f"发送照片失败: {exc}")
                return

    def send_documents(self, chat_id: Any, slug: str, callback_id: str | None = None) -> None:
        try:
            detail = self.detail_for(slug)
        except (HttpError, NotFound) as exc:
            self._notify(chat_id, callback_id, f"获取详情失败: {exc}")
            return
        documents = detail.get("documents") or []
        if not documents:
            labels = "、".join(detail.get("document_labels") or [])
            hint = f"（{labels} 会员专享）" if labels else ""
            self._notify(chat_id, callback_id, f"没有可下载的文件{hint}")
            return
        caption = f"📄 {ui.esc(ui.truncate(detail.get('address'), 180))}"
        for index, document in enumerate(documents[:5], start=1):
            name = document_filename(document, detail.get("slug") or "property")
            try:
                self.api.send_document(
                    chat_id,
                    name,
                    self.client.http.get_bytes(document["url"]),
                    caption=caption if index == 1 else None,
                    content_type=_content_type(name),
                )
            except (TelegramError, HttpError) as exc:
                self._notify(chat_id, callback_id, f"发送文件失败: {exc}")
                return

    def _notify(self, chat_id: Any, callback_id: str | None, text: str) -> None:
        if callback_id:
            try:
                self.api.answer_callback(callback_id, text, alert=True)
            except TelegramError:
                pass
        else:
            self.api.send_message(chat_id, ui.esc(text))

    def show_filter(self, chat_id: Any, message_id: int | None = None) -> None:
        text, markup = ui.filter_view(self.filters_for(chat_id))
        self.render(chat_id, message_id, text, markup)

    def show_options(self, chat_id: Any, group: str, message_id: int | None = None) -> None:
        filters = self.filters_for(chat_id)
        if group == "s":
            options = [(name, f"f:s:{i}", name) for i, name in enumerate(self.states())]
            text, markup = ui.option_view("📍 选择州属", options, filters.get("state"))
        elif group == "t":
            options = [(name, f"f:t:{i}", name) for i, name in enumerate(self.categories())]
            text, markup = ui.option_view("🏢 选择房产类别", options, filters.get("category"))
        elif group == "p":
            options = [(label, f"f:p:{i}", label) for i, (_l, _h, label) in enumerate(ui.PRICE_PRESETS)]
            current = None
            for low, high, label in ui.PRICE_PRESETS:
                if filters.get("min_price") == low and filters.get("max_price") == high:
                    current = label
            text, markup = ui.option_view("💰 选择价格区间", options, current)
        elif group == "l":
            options = [(label, f"f:l:{i}", value or "") for i, (value, label) in enumerate(ui.LISTING_TYPES)]
            text, markup = ui.option_view("🏷 选择拍卖类型", options, filters.get("listing_type") or "")
        else:
            options = [(label, f"f:o:{i}", value) for i, (value, label) in enumerate(ui.SORT_PRESETS)]
            text, markup = ui.option_view("↕️ 选择排序", options, filters.get("sort") or "auction")
        self.render(chat_id, message_id, text, markup)

    # -- auction fairs ----------------------------------------------------
    def show_fairs(self, chat_id: Any, month: str | None, offset: int, message_id: int | None = None) -> None:
        try:
            result = self.client.fairs(month=month)
        except (HttpError, NotFound) as exc:
            self.render(chat_id, message_id, f"⚠️ 抓取拍卖会失败: {ui.esc(exc)}", None)
            return
        fairs = result.get("fairs") or []
        for fair in fairs:
            if fair.get("slug"):
                fair["token"] = self.token("fair", fair["slug"])
                self._fairs[fair["token"]] = fair
        self._fair_month[chat_id] = month
        text, markup = ui.fairs_view(month, fairs, offset)
        self.render(chat_id, message_id, text, markup)

    def show_fair(self, chat_id: Any, target: str, message_id: int | None = None) -> None:
        fair = self._fairs.get(target)
        slug = fair.get("slug") if fair else None
        if not slug:
            slug = target
        try:
            detail = self.client.fair(slug)
        except (HttpError, NotFound) as exc:
            self.render(chat_id, message_id, f"⚠️ 获取拍卖会失败: {ui.esc(exc)}", None)
            return
        token = self.token("fair", detail["slug"] or slug)
        detail["token"] = token
        self._fairs[token] = {**(fair or {}), **detail}
        text, markup = ui.fair_detail_view(self._fairs[token])
        self.render(chat_id, message_id, text, markup)

    def send_flyer(self, chat_id: Any, token: str, callback_id: str | None = None) -> None:
        fair = self._fairs.get(token)
        if not fair or not fair.get("slug"):
            self._notify(chat_id, callback_id, "拍卖会信息已过期")
            return
        try:
            detail = fair if fair.get("flyers") else self.client.fair(fair["slug"])
        except (HttpError, NotFound) as exc:
            self._notify(chat_id, callback_id, f"获取拍卖会失败: {exc}")
            return
        entries = detail.get("flyers") or []
        if not entries:
            self._notify(chat_id, callback_id, "这场拍卖会没有传单")
            return
        for entry in entries[:5]:
            try:
                content = self.client.http.get_bytes(entry["url"])
            except HttpError as exc:
                self._notify(chat_id, callback_id, f"下载失败: {exc}")
                return
            name = entry.get("name") or Path(entry["url"]).name
            caption = (
                f"📄 {ui.esc(detail.get('title') or fair['slug'])}\n"
                f"🗓 {ui.esc(detail.get('date_label') or detail.get('date') or '—')}\n"
                f"🔨 {ui.esc(ui.truncate(detail.get('auctioneer'), 90))}"
            )
            self.api.send_document(
                chat_id,
                flyer_filename(entry, detail.get("slug") or fair["slug"]),
                content,
                caption=caption,
                content_type=_content_type(name),
            )

    # -- updates ----------------------------------------------------------
    def handle_update(self, update: dict) -> None:
        if "message" in update:
            self.handle_message(update["message"])
        elif "callback_query" in update:
            self.handle_callback(update["callback_query"])

    def allowed(self, chat_id: Any) -> bool:
        return not self.allowed_chats or str(chat_id) in self.allowed_chats

    def awaiting_cookie(self, chat_id: Any, site: str = "ncm") -> bool:
        deadline = self._cookie_wait.get((chat_id, site))
        if deadline is None:
            return False
        if time.monotonic() > deadline:
            self._cookie_wait.pop((chat_id, site), None)
            return False
        return True

    def awaiting_cross(self, chat_id: Any) -> bool:
        deadline = self._cross_wait.get(chat_id)
        if deadline is None:
            return False
        if time.monotonic() > deadline:
            self._cross_wait.pop(chat_id, None)
            return False
        return True

    def start_cross(self, chat_id: Any, message_id: int | None = None) -> None:
        body, markup = ui.cross_prompt()
        self.render(chat_id, message_id, body, markup)
        self._cross_wait[chat_id] = time.monotonic() + COOKIE_WAIT_SECONDS

    def waiting_store(self, chat_id: Any) -> Store | None:
        """The site whose login prompt is still open, newest deadline first."""
        open_waits = [
            (deadline, key)
            for key, deadline in self._cookie_wait.items()
            if key[0] == chat_id and time.monotonic() <= deadline
        ]
        if not open_waits:
            return None
        _deadline, (_chat, site) = max(open_waits)
        return self.store_for(site) or cookies.NCM_STORE

    def store_for(self, key: str) -> Store | None:
        return {
            "an": cookies.AN_STORE,
            "ncm": cookies.NCM_STORE,
            "praise": cookies.PRAISE_STORE,
        }.get(key)

    def start_cookie_login(self, chat_id: Any, store: Store, force_paste: bool = False) -> None:
        if not self.allowed_chats:
            self.api.send_message(
                chat_id,
                "🔒 先设置 <code>TELEGRAM_ALLOWED_CHATS</code>（只允许你自己的 chat id）再用 "
                f"{store.site.label} 的登录导入。没有白名单时任何人都能往这个 bot 里塞 Cookie。",
            )
            return
        if not force_paste and self.import_from_firefox(chat_id, store, quiet=True):
            return
        self._cookie_wait[(chat_id, store.site.key)] = time.monotonic() + COOKIE_WAIT_SECONDS
        self.api.send_message(
            chat_id,
            ui.login_help(store.site, COOKIE_WAIT_SECONDS // 60),
            ui.login_menu(store.site),
        )

    def import_from_firefox(self, chat_id: Any, store: Store, quiet: bool = False) -> bool:
        """Pick the cookie straight out of a Firefox profile on this machine.

        Only works when the bot and the browser share a filesystem, which is the
        normal case when the bot runs on the user's own computer.
        """
        cookie = store.from_firefox()
        if not cookie:
            if not quiet:
                self.api.send_message(chat_id, ui.firefox_missing(store.site))
            return False
        return self.save_cookie(chat_id, cookie, None, store=store, source="firefox")

    def save_cookie(
        self,
        chat_id: Any,
        text: str,
        message_id: int | None = None,
        store: Store | None = None,
        source: str = "chat",
    ) -> bool:
        store = store or cookies.NCM_STORE
        cookie = store.parse(text)
        if not cookie:
            self.api.send_message(
                chat_id,
                "⚠️ 没认出 Cookie 格式。整行 <code>Cookie: a=b; c=d</code> 或导出的 <code>cookies.txt</code> 都行，再试一次。",
            )
            return False
        path = store.save(cookie)
        self.reload_client(store)
        self._cookie_wait.pop((chat_id, store.site.key), None)
        note = ""
        if message_id is not None:
            try:
                self.api.delete_message(chat_id, message_id)
            except TelegramError:
                note = "\n\n⚠️ 我删不掉你刚发的那条消息（机器人没有删除权限或已超时），请手动删掉它。"
        body = ui.login_done(store.site, cookie, path, store.looks_signed_in(cookie), source) + note
        self.api.send_message(chat_id, body, ui.saved_menu(store.site))
        return True

    def handle_document(self, chat_id: Any, message: dict) -> None:
        document = message.get("document") or {}
        name = str(document.get("file_name") or "").lower()
        store = self.waiting_store(chat_id)
        if store is None and "cookie" in name:
            store = cookies.AN_STORE if "ngchanmau" not in name and "ncm" not in name else cookies.NCM_STORE
        if store is None:
            return
        if int(document.get("file_size") or 0) > MAX_COOKIE_FILE:
            self.api.send_message(chat_id, "⚠️ 文件太大了，Cookie 文件一般只有几 KB。")
            return
        try:
            info = self.api.get_file(document["file_id"])
            raw = self.api.download_file(info["file_path"])
        except (TelegramError, KeyError, HttpError) as exc:
            self.api.send_message(chat_id, f"⚠️ 取文件失败：{ui.esc(exc)}")
            return
        self.save_cookie(
            chat_id, raw.decode("utf-8", "replace"), message.get("message_id"), store=store
        )

    def show_sold(self, chat_id: Any, query: str = "") -> None:
        """Answer "did this one sell?" from the local archive, never from a wall."""
        with past_listings.Archive() as store:
            by_query = store.rows(q=query, limit=12) if query else []
            rows = [row for row in by_query if row["status"] == "Sold"] if query else store.rows(
                status="Sold", limit=10
            )
            known = store.stats()["total"]
        if not known:
            self.api.send_message(
                chat_id,
                "📼 本地还没有历史档案。在跑 bot 的机器上执行一次 "
                "<code>auction archive scan</code>（约 2000 个公开页面，15 分钟左右），"
                "之后 <code>/sold 地址</code> 就能回答「这套房卖了没、叫停、还是下架」。",
            )
            return
        if not rows:
            if query and by_query:
                lines = [f"<b>📼 {ui.esc(query)}</b>", "", "档案里没有 Sold 记录："]
                lines += [f"· {row['status']} · {ui.esc(row['auction_date'] or '—')} · "
                          f"{ui.money(row['reserved_price'])} · {ui.esc((row['label'] or '')[:70])}"
                          for row in by_query]
                self.api.send_message(chat_id, "\n".join(lines))
                return
            self.api.send_message(
                chat_id,
                f"档案里没有匹配 <code>{ui.esc(query)}</code> 的记录。"
                "档案只覆盖 <code>auction archive scan</code> 扫过的页面，新挂出的房源要再扫一次。",
            )
            return
        lines = ["<b>📼 已成交（Sold）</b>" if not query else f"<b>📼 {ui.esc(query)}</b>", ""]
        for row in rows:
            lines.append(
                f"· {ui.esc(row['auction_date'] or '—')} · {ui.money(row['reserved_price'])} · "
                f"{ui.esc((row['label'] or row['slug'])[:70])}"
            )
        lines += ["", "档案来自公开页面：<b>Sold = 已卖出</b>，只记储备价，成交价是站方 Gold 会员专享，不在这里。"]
        self.api.send_message(chat_id, "\n".join(lines))

    def show_session(self, chat_id: Any, store: Store) -> None:
        self.api.send_message(
            chat_id,
            ui.session_view(store.site, store.load(), store.path()),
            ui.session_menu(store.site),
        )

    def logout(self, chat_id: Any, store: Store) -> None:
        removed = store.clear()
        self.reload_client(store)
        self._cookie_wait.pop((chat_id, store.site.key), None)
        self.api.send_message(
            chat_id,
            f"🗑 已删除本地保存的 {store.site.label} Cookie。"
            if removed
            else f"本地本来就没有存 {store.site.label} 的 Cookie。",
            ui.login_menu(store.site),
        )

    def handle_message(self, message: dict) -> None:
        self.sync_cookies()
        chat_id = (message.get("chat") or {}).get("id")
        if chat_id is None or not self.allowed(chat_id):
            if chat_id is not None:
                self.api.send_message(
                    chat_id,
                    f"未授权的会话。你的 chat id 是 <code>{chat_id}</code>，"
                    "把它加进 TELEGRAM_ALLOWED_CHATS（逗号分隔）再重启就行。",
                )
            return
        if message.get("document"):
            self.handle_document(chat_id, message)
            return

        text = (message.get("text") or "").strip()
        if not text:
            return

        for store in (cookies.AN_STORE, cookies.NCM_STORE):
            if self.awaiting_cookie(chat_id, store.site.key) and store.looks_like_cookie(text):
                self.save_cookie(chat_id, text, message.get("message_id"), store=store)
                return

        if self.awaiting_cross(chat_id) and not text.startswith("/"):
            self._cross_wait.pop(chat_id, None)
            slug = self._slug_for(chat_id, text)
            if slug:
                self.show_cross(chat_id, slug)
            return

        if text.startswith("/"):
            command, _, rest = text.partition(" ")
            command = command.split("@")[0].lower()
            rest = rest.strip()
            if command in ("/start", "/help", "/menu"):
                body, markup = ui.main_menu(
                    cookie_hint=not cookies.NCM_STORE.load(),
                    login_hint=not cookies.AN_STORE.load(),
                )
                self.api.send_message(chat_id, body, markup)
            elif command in ("/sync", "/firefox"):
                self.import_from_firefox(chat_id, cookies.NCM_STORE)
            elif command in ("/sold", "/archive"):
                self.show_sold(chat_id, rest)
            elif command == "/login":
                self.start_cookie_login(chat_id, cookies.AN_STORE)
            elif command == "/session":
                self.show_session(chat_id, cookies.AN_STORE)
            elif command == "/logout":
                self.logout(chat_id, cookies.AN_STORE)
            elif command == "/search":
                if rest:
                    self.filters_for(chat_id)["q"] = rest
                self.start_search(chat_id)
            elif command == "/filter":
                self.show_filter(chat_id)
            elif command == "/fairs":
                self.show_fairs(chat_id, rest or None, 0)
            elif command == "/fair":
                if not rest:
                    self.api.send_message(chat_id, "用法：<code>/fair 270111-rajanmbb</code>")
                else:
                    self.show_fair(chat_id, rest.split()[0], None)
            elif command == "/calendar":
                self.show_calendar(chat_id, rest or None)
            elif command == "/watch":
                self.add_watch(chat_id, rest)
            elif command in ("/watches", "/watchlist"):
                self.show_watches(chat_id)
            elif command == "/unwatch":
                self.remove_watch(chat_id, rest)
            elif command == "/show":
                if not rest:
                    self.api.send_message(chat_id, "用法：<code>/show 227984</code> 或 <code>/show &lt;详情页链接&gt;</code>")
                else:
                    self.show_target(chat_id, rest)
            elif command == "/ehsan":
                if not rest:
                    self.api.send_message(
                        chat_id,
                        "用法：<code>/ehsan 227984</code> — 用 Ehsan 拍卖行的公开页面核对银行、借款人、场地",
                    )
                else:
                    slug = self._slug_for(chat_id, rest)
                    if slug:
                        self.show_ehsan(chat_id, slug)
            elif command == "/rajan":
                if not rest:
                    self.api.send_message(
                        chat_id,
                        "用法：<code>/rajan 227984</code> — 用 Rajan 拍卖行的公开页面核对银行、借款人、场地，并可下载 POS",
                    )
                else:
                    slug = self._slug_for(chat_id, rest)
                    if slug:
                        self.show_rajan(chat_id, slug)
            elif command == "/vision":
                if not rest:
                    self.api.send_message(
                        chat_id,
                        "用法：<code>/vision 227984</code> — 用 Vision Skybidz 的公开页面核对银行、借款人、律师，并可下载 POS",
                    )
                else:
                    slug = self._slug_for(chat_id, rest)
                    if slug:
                        self.show_vision(chat_id, slug)
            elif command == "/arena":
                if not rest:
                    self.api.send_message(
                        chat_id,
                        "用法：<code>/arena 227984</code> — 用 Arena Auctioneers 的公开页面核对银行 / 律师行 / 储备价 / 市场价，并能直接下载 POS PDF",
                    )
                else:
                    slug = self._slug_for(chat_id, rest)
                    if slug:
                        self.show_arena(chat_id, slug)
            elif command == "/heritage":
                if not rest:
                    self.api.send_message(
                        chat_id,
                        "用法：<code>/heritage 227984</code> — 用 Heritage Auctioneers 的公开页面核对银行 / 借款人 / 律师 / 拍卖日期地点 / 储备价，并给出 POS 链接",
                    )
                else:
                    slug = self._slug_for(chat_id, rest)
                    if slug:
                        self.show_heritage(chat_id, slug)
            elif command == "/palma":
                if not rest:
                    self.api.send_message(
                        chat_id,
                        "用法：<code>/palma 227984</code> — 用 Palma Auctioneers 在 BidNow 上的公开页面核对银行 / 律师行 / 场地 / 储备价，并直接把 POS PDF 发过来",
                    )
                else:
                    slug = self._slug_for(chat_id, rest)
                    if slug:
                        self.show_palma(chat_id, slug)
            elif command == "/pah":
                if not rest:
                    self.api.send_message(
                        chat_id,
                        "用法：<code>/pah 227984</code> — 用 Property Auction House 在 eBid 上的公开页面核对银行 / 律师行 / 储备价 / 拍卖会场次，并直接把 POS PDF 发过来",
                    )
                else:
                    slug = self._slug_for(chat_id, rest)
                    if slug:
                        self.show_pah(chat_id, slug)
            elif command == "/ncm":
                word = (rest.split() or [""])[0].lower()
                if word == "login":
                    self.start_cookie_login(chat_id, cookies.NCM_STORE)
                elif word == "session":
                    self.show_session(chat_id, cookies.NCM_STORE)
                elif word == "logout":
                    self.logout(chat_id, cookies.NCM_STORE)
                elif not rest:
                    self.api.send_message(
                        chat_id,
                        "用法：<code>/ncm 227984</code> — 用 Ng Chan Mau 自家清单核对这套房（他们的储备价、有没有降过价、有没有 POS）",
                    )
                else:
                    slug = self._slug_for(chat_id, rest)
                    if slug:
                        self.show_ncm(chat_id, slug)
            elif command == "/cross":
                if not rest:
                    self.start_cross(chat_id)
                else:
                    slug = self._slug_for(chat_id, rest)
                    if slug:
                        self.show_cross(chat_id, slug)
            elif command == "/praise":
                if not rest:
                    self.api.send_message(
                        chat_id,
                        "用法：<code>/praise 227984</code> — 用 Praise Million 公开的场次表核对这套房落在哪一场"
                        "（参考号里就带银行 + 日期 + 时间，还有本场几套），再给该银行的 COS 链接；"
                        "lot 明细在会员页 /auctions/{id}，存了你自己的 Praise Cookie 才读得到，PDF 只给链接。",
                    )
                else:
                    slug = self._slug_for(chat_id, rest)
                    if slug:
                        self.show_praise(chat_id, slug)
            elif command == "/leong":
                if not rest:
                    self.api.send_message(
                        chat_id,
                        "用法：<code>/leong 227984</code> — 用 Leong Auctioneer 的公开清单核对储备价、面积、银行编号与批次（POS 要向对方申请）",
                    )
                else:
                    slug = self._slug_for(chat_id, rest)
                    if slug:
                        self.show_leong(chat_id, slug)
            elif command == "/history":
                if not rest:
                    self.api.send_message(
                        chat_id, "用法：<code>/history 227984</code> 或 <code>/history &lt;详情页链接&gt;</code>"
                    )
                else:
                    slug = self._slug_for(chat_id, rest)
                    if slug:
                        self.show_history(chat_id, slug)
            else:
                body, markup = ui.main_menu()
                self.api.send_message(chat_id, body, markup)
            return

        self.filters_for(chat_id)["q"] = text
        self.start_search(chat_id)

    def _slug_for(self, chat_id: Any, target: str) -> str | None:
        target = target.strip()
        if target.startswith("http") or target.startswith("/") or "/" in target:
            return target
        try:
            return self.client.resolve_url(target)
        except (HttpError, NotFound) as exc:
            self._notify(chat_id, None, f"找不到房产: {exc}")
            return None

    def show_ehsan(self, chat_id: Any, slug: str, message_id: int | None = None) -> None:
        try:
            detail = self.detail_for(slug)
        except (HttpError, NotFound) as exc:
            self.render(chat_id, message_id, f"⚠️ 获取详情失败: {ui.esc(exc)}", None)
            return
        try:
            matches = self.ehsan.find(detail.get("address"), limit=3)
        except (HttpError, OSError, ValueError) as exc:
            self.render(chat_id, message_id, f"⚠️ Ehsan 查询失败: {ui.esc(exc)}", None)
            return
        back = [ui.button("« 返回详情", f"u:{self.token('property', detail.get('slug') or slug)}")]
        body, markup = ui.ehsan_view(detail, matches, back)
        self.render(chat_id, message_id, body, markup)

    def show_rajan(self, chat_id: Any, slug: str, message_id: int | None = None) -> None:
        try:
            detail = self.detail_for(slug)
        except (HttpError, NotFound) as exc:
            self.render(chat_id, message_id, f"⚠️ 获取详情失败: {ui.esc(exc)}", None)
            return
        try:
            matches = self.rajan.find(detail.get("address"), limit=3)
        except (HttpError, OSError, ValueError) as exc:
            self.render(chat_id, message_id, f"⚠️ Rajan 查询失败: {ui.esc(exc)}", None)
            return
        for entry in matches[:1]:
            try:
                entry["detail"] = self.rajan.property(entry["ref"])
            except (HttpError, NotFound):
                pass
        back = [ui.button("« 返回详情", f"u:{self.token('property', detail.get('slug') or slug)}")]
        body, markup = ui.rajan_view(detail, matches, back)
        self.render(chat_id, message_id, body, markup)

    def show_vision(self, chat_id: Any, slug: str, message_id: int | None = None) -> None:
        try:
            detail = self.detail_for(slug)
        except (HttpError, NotFound) as exc:
            self.render(chat_id, message_id, f"⚠️ 获取详情失败: {ui.esc(exc)}", None)
            return
        try:
            matches = self.vision.find(detail.get("address"), limit=3)
        except (HttpError, OSError, ValueError) as exc:
            self.render(chat_id, message_id, f"⚠️ Vision Skybidz 查询失败: {ui.esc(exc)}", None)
            return
        back = [ui.button("« 返回详情", f"u:{self.token('property', detail.get('slug') or slug)}")]
        body, markup = ui.vision_view(detail, matches, back)
        self.render(chat_id, message_id, body, markup)

    def show_arena(self, chat_id: Any, slug: str, message_id: int | None = None) -> None:
        try:
            detail = self.detail_for(slug)
        except (HttpError, NotFound) as exc:
            self.render(chat_id, message_id, f"⚠️ 获取详情失败: {ui.esc(exc)}", None)
            return
        try:
            matches = self.arena.find(detail.get("address"), limit=3)
        except (HttpError, OSError, ValueError) as exc:
            self.render(chat_id, message_id, f"⚠️ Arena 查询失败: {ui.esc(exc)}", None)
            return
        back = [ui.button("« 返回详情", f"u:{self.token('property', detail.get('slug') or slug)}")]
        body, markup = ui.arena_view(detail, matches, back)
        self.render(chat_id, message_id, body, markup)

    def send_arena_pos(self, chat_id: Any, ref: str, callback_id: str | None = None) -> None:
        try:
            detail = self.arena.property(ref)
            link = self.arena.pos_link(detail)
            data = self.arena.http.get_bytes(link["url"])
        except (HttpError, NotFound, KeyError, TypeError) as exc:
            self._notify(chat_id, callback_id, f"获取 POS 失败: {exc}")
            return
        caption = f"📄 Arena {ref} · {ui.esc(ui.truncate(detail.get('address'), 160))}"
        try:
            self.api.send_document(chat_id, arena_filename(ref), data, caption=caption)
        except TelegramError as exc:
            self._notify(chat_id, callback_id, f"发送文件失败: {exc}")

    def show_palma(self, chat_id: Any, slug: str, message_id: int | None = None) -> None:
        try:
            detail = self.detail_for(slug)
        except (HttpError, NotFound) as exc:
            self.render(chat_id, message_id, f"⚠️ 获取详情失败: {ui.esc(exc)}", None)
            return
        try:
            matches = self.palma.find(detail.get("address"), limit=3)
        except (HttpError, OSError, ValueError) as exc:
            self.render(chat_id, message_id, f"⚠️ Palma 查询失败: {ui.esc(exc)}", None)
            return
        back = [ui.button("« 返回详情", f"u:{self.token('property', detail.get('slug') or slug)}")]
        body, markup = ui.palma_view(detail, matches, back)
        self.render(chat_id, message_id, body, markup)

    def send_palma_pos(self, chat_id: Any, ref: str, callback_id: str | None = None) -> None:
        try:
            detail = self.palma.detail(ref)
            link = self.palma.pos_link(detail)
            if not link["url"]:
                raise NotFound(f"Palma lot {ref} has no POS file")
            data = self.palma.http.get_bytes(link["url"])
        except (HttpError, NotFound, KeyError, TypeError) as exc:
            self._notify(chat_id, callback_id, f"获取 POS 失败: {exc}")
            return
        caption = f"📄 Palma {ref} · {ui.esc(ui.truncate(detail.get('address'), 160))}"
        try:
            self.api.send_document(chat_id, f"palma-{ref}-pos.pdf", data, caption=caption)
        except TelegramError as exc:
            self._notify(chat_id, callback_id, f"发送文件失败: {exc}")

    def show_ncm(self, chat_id: Any, slug: str, message_id: int | None = None) -> None:
        try:
            detail = self.detail_for(slug)
        except (HttpError, NotFound) as exc:
            self.render(chat_id, message_id, f"⚠️ 获取详情失败: {ui.esc(exc)}", None)
            return
        self.sync_ncm_cookie()
        try:
            matches = self.ncm.find(detail.get("address"), limit=3, with_detail=True)
        except SiteBlocked as exc:
            self.render(chat_id, message_id, f"🚧 {ui.esc(exc)}", None)
            return
        except (HttpError, OSError, ValueError) as exc:
            self.render(chat_id, message_id, f"⚠️ Ng Chan Mau 查询失败: {ui.esc(exc)}", None)
            return
        hint = None
        if matches and cookies.load():
            if not any((entry.get("detail") or {}).get("member_view") for entry in matches):
                hint = "ℹ️ 页面是未登录视图：本地存的 Cookie 可能已过期，<code>/ncm login</code> 重新导一次。"
        back = [ui.button("« 返回详情", f"u:{self.token('property', detail.get('slug') or slug)}")]
        body, markup = ui.ncm_view(detail, matches, back, cookie_hint=hint)
        self.render(chat_id, message_id, body, markup)

    def make_an_client(self) -> AuctionNetworkClient:
        return AuctionNetworkClient(http=HttpClient(cookie=cookies.AN_STORE.load(), delay=0.4))

    def reload_client(self, store: Store) -> None:
        if store.site.key == "an":
            self.client = self.make_an_client()
        elif store.site.key == "praise":
            self.praise = PraiseClient(cookie=store.load())
        else:
            self.ncm = self._make_ncm()

    def sync_cookies(self) -> None:
        """Pick up cookies saved by `auction login` while the bot is running."""
        stored = cookies.AN_STORE.load()
        if isinstance(self.client, AuctionNetworkClient):
            if (self.client.http._cookie or None) != stored:
                self.client = self.make_an_client()
        self.sync_ncm_cookie()
        self.sync_praise_cookie()

    def sync_praise_cookie(self) -> None:
        """Pick up a Praise cookie pasted while the bot is running."""
        if not isinstance(self.praise, PraiseClient):
            return
        stored = cookies.PRAISE_STORE.load()
        if (self.praise.http._cookie or None) != stored:
            self.praise = PraiseClient(cookie=stored)

    def _make_ncm(self) -> NcmClient:
        return NcmClient(http=HttpClient(cookie=cookies.load(), delay=1.0))

    def sync_ncm_cookie(self) -> None:
        """Pick up a cookie saved by `auction ncm login` while the bot is running."""
        if not isinstance(self.ncm, NcmClient):
            return
        if (self.ncm.http._cookie or None) != cookies.load():
            self.ncm = self._make_ncm()

    def cross_clients(self) -> dict[str, object]:
        self.sync_ncm_cookie()
        return {
            "arena": self.arena,
            "heritage": self.heritage,
            "pah": self.pah,
            "palma": self.palma,
            "vision": self.vision,
            "rajan": self.rajan,
            "leong": self.leong,
            "ehsan": self.ehsan,
            "ncm": self.ncm,
            "praise": self.praise,
        }

    def show_cross(self, chat_id: Any, slug: str, message_id: int | None = None) -> None:
        try:
            detail = self.detail_for(slug)
        except (HttpError, NotFound) as exc:
            self.render(chat_id, message_id, f"⚠️ 获取详情失败: {ui.esc(exc)}", None)
            return
        self.render(chat_id, message_id, "⏳ 正在挨个问 10 家拍卖行，通常 1–2 分钟…", None)
        rows = cross_check.run(self.cross_clients(), detail, limit=1)
        back = [ui.button("« 返回详情", f"u:{self.token('property', detail.get('slug') or slug)}")]
        body, markup = ui.cross_view(detail, rows, back)
        self.render(chat_id, message_id, body, markup)

    def show_praise(self, chat_id: Any, slug: str, message_id: int | None = None) -> None:
        try:
            detail = self.detail_for(slug)
        except (HttpError, NotFound) as exc:
            self.render(chat_id, message_id, f"⚠️ 获取详情失败: {ui.esc(exc)}", None)
            return
        try:
            matches = self.praise.match(detail.get("auction_date"), detail.get("auction_time"), limit=3)
        except (HttpError, OSError, ValueError) as exc:
            self.render(chat_id, message_id, f"⚠️ Praise Million 查询失败: {ui.esc(exc)}", None)
            return
        back = [ui.button("« 返回详情", f"u:{self.token('property', detail.get('slug') or slug)}")]
        body, markup = ui.praise_view(
            detail,
            matches,
            back,
            cos_row=self._praise_cos(matches),
            signed_in=self.praise.signed_in,
        )
        self.render(chat_id, message_id, body, markup)

    def _praise_cos(self, matches: list[dict]) -> dict | None:
        """The bank's Conditions of Sale, when the lot's bank is one they list."""
        extra = (matches[0].get("detail") or {}) if matches else {}
        if not (extra.get("bank") or extra.get("bank_code")):
            return None
        try:
            return self.praise.cos_for(extra.get("bank"), extra.get("bank_code"))
        except (HttpError, OSError, ValueError):
            return None

    def show_praise_auction(self, chat_id: Any, event_id: str, message_id: int | None = None) -> None:
        """The member lot page: fields and links only, never a PDF download."""
        event = None
        try:
            event = self.praise.event(event_id)
        except NotFound:
            event = None
        except (HttpError, OSError, ValueError) as exc:
            self.render(chat_id, message_id, f"⚠️ Praise Million 查询失败: {ui.esc(exc)}", None)
            return
        if not self.praise.signed_in:
            body, markup = ui.praise_login_view(event)
            self.render(chat_id, message_id, body, markup)
            return
        self.render(chat_id, message_id, "⏳ 正在用你的 Cookie 读 /auctions/…（他们的 Crawl-delay 是 10 秒）", None)
        try:
            data = self.praise.auction(event or event_id)
        except NotFound as exc:
            body, markup = ui.praise_login_view(event)
            self.render(chat_id, message_id, f"{body}\n\n（{ui.esc(exc)}）", markup)
            return
        except (HttpError, OSError, ValueError) as exc:
            self.render(chat_id, message_id, f"⚠️ 读取 lot 页面失败: {ui.esc(exc)}", None)
            return
        body, markup = ui.praise_auction_view(data.get("event") or event, data, None)
        self.render(chat_id, message_id, body, markup)

    def show_pah(self, chat_id: Any, slug: str, message_id: int | None = None) -> None:
        try:
            detail = self.detail_for(slug)
        except (HttpError, NotFound) as exc:
            self.render(chat_id, message_id, f"⚠️ 获取详情失败: {ui.esc(exc)}", None)
            return
        try:
            matches = self.pah.find(detail.get("address"), limit=3)
        except (HttpError, OSError, ValueError) as exc:
            self.render(chat_id, message_id, f"⚠️ PAH 查询失败: {ui.esc(exc)}", None)
            return
        back = [ui.button("« 返回详情", f"u:{self.token('property', detail.get('slug') or slug)}")]
        body, markup = ui.pah_view(detail, matches, back)
        self.render(chat_id, message_id, body, markup)

    def send_pos(self, chat_id: Any, source: str, ref: str, callback_id: str | None = None) -> None:
        """POS from the cross-check table: one callback, whatever the auctioneer."""
        sender = {
            "rajan": self.send_rajan_pos,
            "vision": self.send_vision_pos,
            "arena": self.send_arena_pos,
            "palma": self.send_palma_pos,
            "pah": self.send_pah_pos,
        }.get(source)
        if sender:
            sender(chat_id, ref, callback_id)
        elif source == "heritage":
            self.send_heritage_pos(chat_id, ref, callback_id)
        elif source == "leong":
            self.send_leong_pos(chat_id, ref, callback_id)
        else:
            self._notify(chat_id, callback_id, f"{source} 没有公开的 POS")

    def send_heritage_pos(self, chat_id: Any, ref: str, callback_id: str | None = None) -> None:
        try:
            link = self.heritage.pos_link(ref)
        except (HttpError, NotFound) as exc:
            self._notify(chat_id, callback_id, f"获取 POS 失败: {exc}")
            return
        if not link["url"]:
            self._notify(chat_id, callback_id, f"Heritage {ref} 没有公开 POS")
            return
        body = (
            f"📄 <b>Heritage POS</b> · {ui.esc(link.get('ref') or ref)}\n\n"
            "Heritage 的 POS 放在 <code>/assets/</code> 下，robots.txt 明确 Disallow，"
            "所以这里只给链接，点开由你自己的浏览器去取。"
        )
        markup = {
            "inline_keyboard": [
                [ui.url_button("📄 打开 POS", link["url"])],
                [ui.button("🏠 菜单", "m")],
            ]
        }
        self.api.send_message(chat_id, body, markup)

    def send_leong_pos(self, chat_id: Any, ref: str, callback_id: str | None = None) -> None:
        link = self.leong.pos_request(ref)
        body = (
            f"📄 <b>Leong POS</b> · {ui.esc(ref)}\n\n"
            "Leong 不公开 POS：填表后由办公室邮件把 PDF 发给你，这里只给申请表链接。"
        )
        markup = {
            "inline_keyboard": [
                [ui.url_button("📄 填写 POS 申请", link["request_url"])],
                [ui.button("🏠 菜单", "m")],
            ]
        }
        self.api.send_message(chat_id, body, markup)

    def send_pah_pos(self, chat_id: Any, ref: str, callback_id: str | None = None) -> None:
        try:
            detail = self.pah.detail(ref)
            link = self.pah.pos_link(detail)
            if not link["url"]:
                raise NotFound(f"PAH lot {ref} has no POS file")
            data = self.pah.http.get_bytes(link["url"])
        except (HttpError, NotFound, KeyError, TypeError) as exc:
            self._notify(chat_id, callback_id, f"获取 POS 失败: {exc}")
            return
        caption = f"📄 PAH {link['ref']} · {ui.esc(ui.truncate(detail.get('address'), 160))}"
        try:
            self.api.send_document(chat_id, pah_filename(link["ref"]), data, caption=caption)
        except TelegramError as exc:
            self._notify(chat_id, callback_id, f"发送文件失败: {exc}")

    def show_heritage(self, chat_id: Any, slug: str, message_id: int | None = None) -> None:
        try:
            detail = self.detail_for(slug)
        except (HttpError, NotFound) as exc:
            self.render(chat_id, message_id, f"⚠️ 获取详情失败: {ui.esc(exc)}", None)
            return
        try:
            matches = self.heritage.find(detail.get("address"), limit=3)
        except (HttpError, OSError, ValueError) as exc:
            self.render(chat_id, message_id, f"⚠️ Heritage 查询失败: {ui.esc(exc)}", None)
            return
        back = [ui.button("« 返回详情", f"u:{self.token('property', detail.get('slug') or slug)}")]
        body, markup = ui.heritage_view(detail, matches, back)
        self.render(chat_id, message_id, body, markup)

    def show_leong(self, chat_id: Any, slug: str, message_id: int | None = None) -> None:
        try:
            detail = self.detail_for(slug)
        except (HttpError, NotFound) as exc:
            self.render(chat_id, message_id, f"⚠️ 获取详情失败: {ui.esc(exc)}", None)
            return
        try:
            matches = self.leong.find(detail.get("address"), limit=3)
        except (HttpError, OSError, ValueError) as exc:
            self.render(chat_id, message_id, f"⚠️ Leong 查询失败: {ui.esc(exc)}", None)
            return
        back = [ui.button("« 返回详情", f"u:{self.token('property', detail.get('slug') or slug)}")]
        body, markup = ui.leong_view(detail, matches, back)
        self.render(chat_id, message_id, body, markup)

    def send_vision_pos(self, chat_id: Any, ref: str, callback_id: str | None = None) -> None:
        try:
            detail = self.vision.property(ref)
        except (HttpError, NotFound) as exc:
            self._notify(chat_id, callback_id, f"获取 POS 失败: {exc}")
            return
        caption = f"📄 Vision {ref} · {ui.esc(ui.truncate(detail.get('address'), 160))}"
        for index, document in enumerate((detail.get("documents") or [])[:3], start=1):
            try:
                data = self.vision.http.get_bytes(document["url"])
                self.api.send_document(
                    chat_id,
                    vision_document_filename(document, detail.get("ref")),
                    data,
                    caption=caption if index == 1 else None,
                )
            except (TelegramError, HttpError) as exc:
                self._notify(chat_id, callback_id, f"发送文件失败: {exc}")
                return

    def send_rajan_pos(self, chat_id: Any, ref: str, callback_id: str | None = None) -> None:
        try:
            detail = self.rajan.property(ref)
            data = self.rajan.http.get_bytes(detail["pos_url"])
        except (HttpError, NotFound, KeyError, TypeError) as exc:
            self._notify(chat_id, callback_id, f"获取 POS 失败: {exc}")
            return
        caption = f"📄 Rajan {ref} · {ui.esc(ui.truncate(detail.get('address'), 160))}"
        try:
            self.api.send_document(chat_id, rajan_pos_filename(detail), data, caption=caption)
        except TelegramError as exc:
            self._notify(chat_id, callback_id, f"发送文件失败: {exc}")

    def show_target(self, chat_id: Any, target: str) -> None:
        slug = self._slug_for(chat_id, target)
        if slug:
            self.show_detail(chat_id, slug)

    def show_calendar(self, chat_id: Any, month: str | None) -> None:
        try:
            days = self.client.calendar(month)
        except (HttpError, NotFound) as exc:
            self.api.send_message(chat_id, f"⚠️ 抓取日历失败: {ui.esc(exc)}")
            return
        if not days:
            self.api.send_message(chat_id, "这个月没有拍卖会。")
            return
        lines = [f"<b>🗓 拍卖会日历</b> · {month or '本月'}", ""]
        for day in sorted(days, key=lambda row: row.get("date") or ""):
            lines.append(f"<code>{day['date']}</code> · {day['count']} 场")
        total = sum(day["count"] for day in days)
        lines.append(f"\n共 {total} 场，分布在 {len(days)} 天。")
        markup = {"inline_keyboard": [[ui.button("🎪 看全部拍卖会", "fa"), ui.button("🏠 菜单", "m")]]}
        self.api.send_message(chat_id, "\n".join(lines), markup)

    def handle_callback(self, cq: dict) -> None:
        self.sync_cookies()
        cq_id = cq.get("id")
        message = cq.get("message") or {}
        chat_id = (message.get("chat") or {}).get("id")
        message_id = message.get("message_id")
        data = cq.get("data") or ""
        try:
            self.api.answer_callback(cq_id)
        except TelegramError:
            pass

        if chat_id is None or not self.allowed(chat_id):
            return

        parts = data.split(":")
        head = parts[0]

        if head == "m":
            body, markup = ui.main_menu()
            self.render(chat_id, message_id, body, markup)
        elif head == "n":
            self.start_search(chat_id, message_id)
        elif head == "cx":
            self.start_cross(chat_id, message_id)
        elif head == "lg":
            body, markup = ui.login_chooser()
            self.render(chat_id, message_id, body, markup)
        elif head == "sd":
            self.show_sold(chat_id)
        elif head in ("li", "lp", "sy", "ss", "lo") and len(parts) == 2:
            store = self.store_for(parts[1])
            if store is None:
                return
            if head == "li":
                self.start_cookie_login(chat_id, store)
            elif head == "lp":
                self.start_cookie_login(chat_id, store, force_paste=True)
            elif head == "sy":
                self.import_from_firefox(chat_id, store)
            elif head == "ss":
                self.show_session(chat_id, store)
            else:
                self.logout(chat_id, store)
        elif head == "l" and len(parts) == 3:
            self.open_list(chat_id, parts[1], int(parts[2]), message_id)
        elif head == "d" and len(parts) == 4:
            self.open_search_item(chat_id, parts[1], int(parts[2]), int(parts[3]), message_id)
        elif head in ("u", "h", "ph", "dc", "e", "r", "v", "l", "a", "g", "t", "k", "p", "c") and len(parts) == 2:
            self.open_token(chat_id, head, parts[1], message_id, cq_id)
        elif head == "fa":
            self.handle_fairs(chat_id, parts, message_id)
        elif head == "fd" and len(parts) == 2:
            self.show_fair(chat_id, parts[1], message_id)
        elif head == "x" and len(parts) == 2:
            resolved = self.resolve(parts[1])
            if resolved:
                self.show_cross(chat_id, resolved[1], message_id)
        elif head == "xa" and len(parts) == 2:
            self.show_praise_auction(chat_id, parts[1], message_id)
        elif head == "cp" and len(parts) >= 3:
            self.send_pos(chat_id, parts[1], ":".join(parts[2:]), cq_id)
        elif head == "rp" and len(parts) == 2:
            self.send_rajan_pos(chat_id, parts[1], cq_id)
        elif head == "vp" and len(parts) == 2:
            self.send_vision_pos(chat_id, parts[1], cq_id)
        elif head == "ap" and len(parts) == 2:
            self.send_arena_pos(chat_id, parts[1], cq_id)
        elif head == "pp" and len(parts) == 2:
            self.send_palma_pos(chat_id, parts[1], cq_id)
        elif head == "hp" and len(parts) == 2:
            self.send_pah_pos(chat_id, parts[1], cq_id)
        elif head == "ff" and len(parts) == 2:
            self.send_flyer(chat_id, parts[1], cq_id)
        elif head == "fp" and len(parts) == 3:
            self.open_fair_item(chat_id, parts[1], int(parts[2]), message_id)
        elif head == "f":
            self.handle_filter(chat_id, parts, message_id)
        elif head == "w":
            self.handle_watch_callback(chat_id, parts, message_id)

    def open_list(self, chat_id: Any, key: str, offset: int, message_id: int | None) -> None:
        search = self.store.get(key)
        if not search:
            self.render(
                chat_id,
                message_id,
                "⌛️ 这次搜索已过期，请重新搜索。",
                {"inline_keyboard": [[ui.button("🏠 菜单", "m")]]},
            )
            return
        self.show_list(chat_id, search, max(0, offset), message_id)

    def open_search_item(self, chat_id: Any, key: str, index: int, offset: int, message_id: int | None) -> None:
        search = self.store.get(key)
        items = search.ensure(index + 1) if search else []
        if not search or index >= len(items):
            self.render(chat_id, message_id, "⌛️ 这次搜索结果已过期，请重新搜索。", None)
            return
        slug = items[index]["slug"]
        back = [ui.button("« 返回列表", f"l:{key}:{offset}")]
        self.show_detail(chat_id, slug, message_id, back=back)

    def open_token(
        self,
        chat_id: Any,
        head: str,
        token: str,
        message_id: int | None,
        callback_id: str | None = None,
    ) -> None:
        target = self.resolve(token)
        if not target:
            self.render(chat_id, message_id, "⌛️ 这个按钮已过期，请重新搜索。", None)
            return
        _kind, slug = target
        if head == "h":
            self.show_history(chat_id, slug, message_id)
        elif head == "ph":
            self.send_photos(chat_id, slug, callback_id)
        elif head == "dc":
            self.send_documents(chat_id, slug, callback_id)
        elif head == "e":
            self.show_ehsan(chat_id, slug, message_id)
        elif head == "r":
            self.show_rajan(chat_id, slug, message_id)
        elif head == "v":
            self.show_vision(chat_id, slug, message_id)
        elif head == "l":
            self.show_leong(chat_id, slug, message_id)
        elif head == "a":
            self.show_arena(chat_id, slug, message_id)
        elif head == "g":
            self.show_heritage(chat_id, slug, message_id)
        elif head == "t":
            self.show_palma(chat_id, slug, message_id)
        elif head == "k":
            self.show_pah(chat_id, slug, message_id)
        elif head == "p":
            self.show_praise(chat_id, slug, message_id)
        elif head == "c":
            self.show_ncm(chat_id, slug, message_id)
        else:
            self.show_detail(chat_id, slug, message_id)

    def open_fair_item(self, chat_id: Any, token: str, index: int, message_id: int | None) -> None:
        fair = self._fairs.get(token)
        if not fair:
            self.render(chat_id, message_id, "⌛️ 这场拍卖会的信息已过期。", None)
            return
        properties = fair.get("properties") or []
        if index >= len(properties) or not properties[index].get("slug"):
            self.render(chat_id, message_id, "找不到这套房产。", None)
            return
        back = [ui.button("« 返回拍卖会", f"fd:{token}")]
        self.show_detail(chat_id, properties[index]["slug"], message_id, back=back)

    def handle_fairs(self, chat_id: Any, parts: list[str], message_id: int | None) -> None:
        if len(parts) == 1:
            self.show_fairs(chat_id, self._fair_month.get(chat_id), 0, message_id)
        elif parts[1] == "m" and len(parts) == 3:
            self.show_fairs(chat_id, parts[2], 0, message_id)
        elif parts[1] == "n" and len(parts) == 3:
            self.show_fairs(chat_id, _shift_month(self._fair_month.get(chat_id), int(parts[2])), 0, message_id)
        else:
            self.show_fairs(chat_id, self._fair_month.get(chat_id), int(parts[1]), message_id)

    def handle_filter(self, chat_id: Any, parts: list[str], message_id: int | None) -> None:
        filters = self.filters_for(chat_id)
        if len(parts) == 1:
            self.show_filter(chat_id, message_id)
            return

        action = parts[1]
        if action in ("s", "t", "p", "l", "o"):
            if len(parts) == 2:
                self.show_options(chat_id, action, message_id)
                return
            index = int(parts[2])
            if action == "s":
                filters["state"] = self.states()[index]
            elif action == "t":
                filters["category"] = self.categories()[index]
            elif action == "p":
                low, high, _label = ui.PRICE_PRESETS[index]
                filters.pop("min_price", None)
                filters.pop("max_price", None)
                if low is not None:
                    filters["min_price"] = low
                if high is not None:
                    filters["max_price"] = high
            elif action == "l":
                value = ui.LISTING_TYPES[index][0]
                if value:
                    filters["listing_type"] = value
                else:
                    filters.pop("listing_type", None)
            else:
                filters["sort"] = ui.SORT_PRESETS[index][0]
            self.show_filter(chat_id, message_id)
        elif action == "c":
            filters.clear()
            self.show_filter(chat_id, message_id)
        elif action == "go":
            self.start_search(chat_id, message_id)

    # -- watch ------------------------------------------------------------
    def add_watch(self, chat_id: Any, args: str) -> None:
        filters, error = parse_watch_args(args)
        if error:
            self.api.send_message(chat_id, f"⚠️ {ui.esc(error)}")
            return

        if filters:
            filters, error = self.clean_watch_filters(filters)
            if error:
                self.api.send_message(chat_id, f"⚠️ {ui.esc(error)}")
                return
        else:
            filters = {k: v for k, v in self.filters_for(chat_id).items() if v not in (None, "")}
            if not filters:
                self.api.send_message(chat_id, ui.WATCH_USAGE)
                return
        filters.setdefault("sort", "auction")

        for existing in self.watches.for_chat(chat_id):
            if existing.filters == filters:
                self.api.send_message(chat_id, f"已经在关注「{ui.esc(describe(existing))}」了。")
                return

        watch = self.watches.add(chat_id, filters)
        try:
            self.check_watch(watch)
        except (HttpError, NotFound) as exc:
            log.warning("initial watch check failed: %s", exc)
            self.api.send_message(chat_id, f"✅ 已关注「{ui.esc(describe(watch))}」，首次检查稍后自动进行。")

    def clean_watch_filters(self, filters: dict) -> tuple[dict, str | None]:
        if "sort" in filters:
            labels = {label: value for value, label in ui.SORT_PRESETS}
            raw = filters["sort"]
            if raw in dict(ui.SORT_PRESETS):
                pass
            elif raw in labels:
                filters["sort"] = labels[raw]
            else:
                return {}, f"排序可选：{' / '.join(label for _, label in ui.SORT_PRESETS)}"

        try:
            states, categories = self.states(), self.categories()
        except (HttpError, NotFound) as exc:
            log.warning("lookups unavailable while adding watch: %s", exc)
            states, categories = [], []

        for field, options, label in (("state", states, "州属"), ("category", categories, "类别")):
            raw = filters.get(field)
            if not raw or not options:
                continue
            match = next((option for option in options if option.lower() == raw.lower()), None)
            if not match:
                partial = [option for option in options if raw.lower() in option.lower()]
                match = partial[0] if partial else None
            if not match:
                sample = "、".join(options[:6])
                return {}, f"找不到{label}「{raw}」，可选例如：{sample}"
            filters[field] = match

        listing = filters.get("listing_type")
        if listing:
            match = next((value for value in LISTING_TYPE_VALUES if value.lower() == listing.lower()), None)
            if not match:
                return {}, f"类型可选：{' / '.join(LISTING_TYPE_VALUES)}"
            filters["listing_type"] = match
        return filters, None

    def show_watches(self, chat_id: Any, message_id: int | None = None) -> None:
        entries = [(watch, describe(watch)) for watch in self.watches.for_chat(chat_id)]
        text, markup = ui.watch_list_view(entries)
        self.render(chat_id, message_id, text, markup)

    def remove_watch(self, chat_id: Any, target: str) -> None:
        if target == "all":
            count = self.watches.clear(chat_id)
            self.api.send_message(chat_id, f"已删除 {count} 个关注。")
            return
        if not target:
            self.api.send_message(chat_id, "用法：<code>/unwatch &lt;编号&gt;</code> 或 <code>/unwatch all</code>")
            return
        watch = None
        if target.isdigit():
            entries = self.watches.for_chat(chat_id)
            index = int(target) - 1
            if 0 <= index < len(entries):
                watch = entries[index]
        else:
            watch = self.watches.get(target)
        if not watch or watch.chat_id != chat_id:
            self.api.send_message(chat_id, "没有找到这个关注。用 /watches 看看编号。")
            return
        self.watches.remove(watch.id)
        self.api.send_message(chat_id, f"已删除「{ui.esc(describe(watch))}」。")

    def handle_watch_callback(self, chat_id: Any, parts: list[str], message_id: int | None) -> None:
        if parts[1] == "list":
            self.show_watches(chat_id, message_id)
        elif parts[1] == "del" and len(parts) == 3:
            watch = self.watches.get(parts[2])
            if watch and watch.chat_id == chat_id:
                self.watches.remove(parts[2])
            self.show_watches(chat_id, message_id)

    def fetch_watch_items(self, watch: Watch) -> tuple[list[dict], int]:
        items: list[dict] = []
        total = 0
        page = 1
        while page <= watch.pages:
            result = self.client.search(page=page, **watch.filters)
            total = result.get("total") or total
            batch = result.get("items") or []
            if not batch:
                break
            items.extend(batch)
            if page >= (result.get("last_page") or 1):
                break
            page += 1
        return items, total or len(items)

    def check_watch(self, watch: Watch, notify: bool = True) -> list[dict]:
        items, total = self.fetch_watch_items(watch)
        alerts, seen = diff_snapshot(watch.seen, items)
        watch.seen = seen
        watch.last_check = time.time()

        if not watch.baseline:
            watch.baseline = True
            self.watches.save()
            if notify:
                self.api.send_message(watch.chat_id, ui.watch_added_view(describe(watch), total))
            return []

        self.watches.save()
        if alerts and notify:
            for alert in alerts:
                alert["token"] = self.token("property", alert["item"]["slug"])
            text, markup = ui.alert_view(describe(watch), alerts)
            self.api.send_message(watch.chat_id, text, markup)
        return alerts

    def check_all_watches(self, notify: bool = True) -> int:
        total = 0
        for watch in self.watches.all():
            try:
                total += len(self.check_watch(watch, notify=notify))
            except (HttpError, NotFound) as exc:
                log.warning("watch %s failed: %s", watch.id, exc)
            time.sleep(self.watch_delay)
        return total

    def watch_loop(self, interval: float) -> None:
        log.info("watch loop every %ss", interval)
        while True:
            time.sleep(interval)
            try:
                self.check_all_watches()
            except Exception:
                log.exception("watch cycle failed")

    # -- loop -------------------------------------------------------------
    def run(self) -> None:
        log.info("bot started, polling Telegram")
        offset: int | None = None
        while True:
            try:
                updates = self.api.get_updates(offset, timeout=self.poll_timeout)
            except TelegramError as exc:
                log.warning("getUpdates failed: %s", exc)
                time.sleep(3)
                continue
            for update in updates:
                offset = update["update_id"] + 1
                self.dispatch(update)

    def dispatch(self, update: dict) -> None:
        try:
            self.handle_update(update)
        except Exception as exc:  # keep the bot alive on unexpected payloads
            log.exception("update %s failed", update.get("update_id"))
            self._apologise(update, exc)

    def _apologise(self, update: dict, exc: Exception) -> None:
        """A failed update must not look like the bot ignoring you."""
        chat_id = (
            ((update.get("callback_query") or {}).get("message") or {}).get("chat", {}).get("id")
            or (update.get("message") or {}).get("chat", {}).get("id")
        )
        if not chat_id:
            return
        try:
            self.api.send_message(chat_id, ui.esc(f"⚠️ 这条没能处理完：{ui.truncate(str(exc), 300)}"))
        except TelegramError:
            log.warning("could not report the failure to chat %s", chat_id)

    def poll_once(self) -> int:
        updates = self.api.get_updates(None, timeout=0)
        for update in updates:
            self.dispatch(update)
        return len(updates)


CONTENT_TYPES = {
    ".pdf": "application/pdf",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xls": "application/vnd.ms-excel",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".png": "image/png",
    ".webp": "image/webp",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}


def _content_type(filename: str) -> str:
    return CONTENT_TYPES.get(Path(filename).suffix.lower(), "application/octet-stream")


def _shift_month(month: str | None, delta: int) -> str:
    if month:
        year, _, number = month.partition("-")
        year, number = int(year), int(number or 1)
    else:
        today = time.localtime()
        year, number = today.tm_year, today.tm_mon
    index = year * 12 + (number - 1) + delta
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def default_state_path() -> Path:
    override = os.environ.get("AUCTIONNETWORK_TG_STATE")
    if override:
        return Path(override)
    return Path(
        os.environ.get("AUCTIONNETWORK_CACHE_DIR") or Path.home() / ".cache" / "auctionnetwork-cli"
    ) / "watches.json"


def main() -> int:
    logging.basicConfig(level=os.environ.get("AUCTIONNETWORK_TG_LOG", "INFO"), stream=sys.stderr)
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        print("error: set TELEGRAM_BOT_TOKEN (get one from @BotFather)", file=sys.stderr)
        return 2
    allowed = {
        item.strip()
        for item in os.environ.get("TELEGRAM_ALLOWED_CHATS", "").split(",")
        if item.strip()
    }
    base = os.environ.get("AUCTIONNETWORK_TG_API", DEFAULT_BASE)
    api = TelegramApi(token, base)
    client = AuctionNetworkClient(
        http=HttpClient(
            cookie=os.environ.get("AUCTIONNETWORK_COOKIE") or cookies.AN_STORE.load(),
            delay=float(os.environ.get("AUCTIONNETWORK_TG_DELAY", "0.3")),
        )
    )
    if "--check" in sys.argv[1:]:
        me = api.get_me()
        print(f"ok: @{me.get('username')} (id {me.get('id')})")
        return 0

    bot = AuctionNetworkBot(api, client, allowed_chats=allowed)
    interval = float(os.environ.get("AUCTIONNETWORK_WATCH_INTERVAL", "1800"))
    if interval > 0:
        threading.Thread(target=bot.watch_loop, args=(interval,), daemon=True).start()
    try:
        bot.run()
    except KeyboardInterrupt:
        print("bye", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
