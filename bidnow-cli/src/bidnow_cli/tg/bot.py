"""Telegram bot: long polling, commands and inline keyboard flows."""

from __future__ import annotations

import logging
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

from ..client import BidNowClient, NotFound, pos_filename
from ..http import HttpClient, HttpError
from . import ui
from .api import DEFAULT_BASE, TelegramApi, TelegramError
from .store import SearchStore
from .watch import Watch, WatchStore, describe, diff_snapshot, parse_watch_args

log = logging.getLogger("bidnow.tg")


class BidNowBot:
    def __init__(
        self,
        api: TelegramApi,
        client: BidNowClient,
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
        self._filters: dict[Any, dict] = {}
        self._kinds: dict[Any, str] = {}
        self._details: dict[str, tuple[dict, float]] = {}
        self._states: list[str] | None = None
        self._types: list[str] | None = None

    # -- lookups ----------------------------------------------------------
    def states(self) -> list[str]:
        if self._states is None:
            self._states = sorted(self.client.states().values())
        return self._states

    def types(self) -> list[str]:
        if self._types is None:
            self._types = sorted(self.client.property_types().values())
        return self._types

    def filters_for(self, chat_id: Any) -> dict:
        return self._filters.setdefault(chat_id, {})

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

    def detail_for(self, ap_id: Any) -> dict:
        key = str(ap_id)
        cached = self._details.get(key)
        if cached and time.time() - cached[1] < 300:
            return cached[0]
        detail = self.client.detail(key)
        self._details[key] = (detail, time.time())
        if len(self._details) > 200:
            oldest = min(self._details, key=lambda k: self._details[k][1])
            self._details.pop(oldest, None)
        return detail

    # -- flows ------------------------------------------------------------
    def start_search(self, chat_id: Any, kind: str, message_id: int | None = None) -> None:
        filters = dict(self.filters_for(chat_id))
        search = self.store.create(kind, filters, self.client)
        self.show_list(chat_id, search, 0, message_id)

    def show_list(self, chat_id: Any, search: Any, offset: int, message_id: int | None = None) -> None:
        try:
            text, markup = ui.list_view(search, offset)
        except (HttpError, NotFound) as exc:
            text = f"⚠️ 抓取失败: {ui.esc(exc)}\n稍后再试，或换个关键词。"
            markup = {"inline_keyboard": [[ui.button("🏠 菜单", "m")]]}
        self.render(chat_id, message_id, text, markup)

    def show_detail(
        self, chat_id: Any, key: str, ap_id: Any, offset: int, message_id: int | None = None
    ) -> None:
        try:
            detail = self.detail_for(ap_id)
        except (HttpError, NotFound) as exc:
            self.render(chat_id, message_id, f"⚠️ 获取详情失败: {ui.esc(exc)}", None)
            return
        text, markup = ui.detail_view(detail, key, offset)
        self.render(chat_id, message_id, text, markup)

    def show_history(
        self, chat_id: Any, key: str, ap_id: Any, offset: int, message_id: int | None = None
    ) -> None:
        try:
            detail = self.detail_for(ap_id)
        except (HttpError, NotFound) as exc:
            self.render(chat_id, message_id, f"⚠️ 获取历史失败: {ui.esc(exc)}", None)
            return
        text, markup = ui.history_view(detail, key, offset)
        self.render(chat_id, message_id, text, markup)

    def send_pos(self, chat_id: Any, ap_id: Any, callback_id: str | None = None) -> None:
        try:
            detail = self.detail_for(ap_id)
        except (HttpError, NotFound) as exc:
            self._notify(chat_id, callback_id, f"获取详情失败: {exc}")
            return
        entries = self.client.pos_files(detail, include_history=True)
        if not entries:
            self._notify(chat_id, callback_id, "这场拍卖没有 POS 文档")
            return
        entry = entries[0]
        try:
            content = self.client.http.get_bytes(entry["url"])
        except HttpError as exc:
            self._notify(chat_id, callback_id, f"下载失败: {exc}")
            return
        caption = (
            f"📄 POS · {ui.esc(entry.get('reference') or '')}\n"
            f"🗓 {entry.get('auction_date') or '—'} · Auction #{entry.get('ap_id')}\n"
            f"保留价 {ui.money(detail.get('reserved_price'))}"
        )
        self.api.send_document(chat_id, pos_filename(entry), content, caption=caption)

    def _notify(self, chat_id: Any, callback_id: str | None, text: str) -> None:
        if callback_id:
            try:
                self.api.answer_callback(callback_id, text, alert=True)
            except TelegramError:
                pass
        else:
            self.api.send_message(chat_id, ui.esc(text))

    def show_filter(self, chat_id: Any, message_id: int | None = None) -> None:
        kind = self._kinds.get(chat_id, "active")
        text, markup = ui.filter_view(kind, self.filters_for(chat_id), self.states(), self.types())
        self.render(chat_id, message_id, text, markup)

    def show_options(self, chat_id: Any, group: str, message_id: int | None = None) -> None:
        filters = self.filters_for(chat_id)
        if group == "s":
            options = [(name, f"f:s:{i}", name) for i, name in enumerate(self.states())]
            text, markup = ui.option_view("📍 选择州属", options, filters.get("state"))
        elif group == "t":
            options = [(name, f"f:t:{i}", name) for i, name in enumerate(self.types())]
            text, markup = ui.option_view("🏢 选择房产类型", options, filters.get("property_type"))
        elif group == "p":
            options = [(label, f"f:p:{i}", label) for i, (_l, _h, label) in enumerate(ui.PRICE_PRESETS)]
            current = None
            for low, high, label in ui.PRICE_PRESETS:
                if filters.get("price_min") == low and filters.get("price_max") == high:
                    current = label
            text, markup = ui.option_view("💰 选择价格区间", options, current)
        else:
            options = [(label, f"f:o:{i}", value) for i, (value, label) in enumerate(ui.SORT_PRESETS)]
            text, markup = ui.option_view(
                "↕️ 选择排序", options, filters.get("sort") or "new"
            )
        self.render(chat_id, message_id, text, markup)

    # -- updates ----------------------------------------------------------
    def handle_update(self, update: dict) -> None:
        if "message" in update:
            self.handle_message(update["message"])
        elif "callback_query" in update:
            self.handle_callback(update["callback_query"])

    def allowed(self, chat_id: Any) -> bool:
        return not self.allowed_chats or str(chat_id) in self.allowed_chats

    def handle_message(self, message: dict) -> None:
        chat_id = (message.get("chat") or {}).get("id")
        if chat_id is None or not self.allowed(chat_id):
            if chat_id is not None:
                self.api.send_message(chat_id, "未授权的会话。")
            return
        text = (message.get("text") or "").strip()
        if not text:
            return

        if text.startswith("/"):
            command, _, rest = text.partition(" ")
            command = command.split("@")[0].lower()
            rest = rest.strip()
            if command in ("/start", "/help", "/menu"):
                body, markup = ui.main_menu()
                self.api.send_message(chat_id, body, markup)
            elif command in ("/active", "/past"):
                kind = "active" if command == "/active" else "past"
                self._kinds[chat_id] = kind
                if rest:
                    self.filters_for(chat_id)["property_title"] = rest
                self.start_search(chat_id, kind)
            elif command == "/filter":
                self.show_filter(chat_id)
            elif command == "/watch":
                self.add_watch(chat_id, rest)
            elif command in ("/watches", "/watchlist"):
                self.show_watches(chat_id)
            elif command == "/unwatch":
                self.remove_watch(chat_id, rest)
            elif command == "/show":
                if not rest:
                    self.api.send_message(chat_id, "用法：<code>/show 295974</code> 或 <code>/show &lt;详情页链接&gt;</code>")
                else:
                    self.show_detail(chat_id, "-", rest, 0)
            elif command == "/history":
                if not rest:
                    self.api.send_message(
                        chat_id, "用法：<code>/history 295974</code> 或 <code>/history &lt;详情页链接&gt;</code>"
                    )
                else:
                    self.show_history(chat_id, "-", rest, 0)
            elif command == "/pos":
                if not rest:
                    self.api.send_message(chat_id, "用法：<code>/pos 295974</code>")
                else:
                    self.send_pos(chat_id, rest.split()[0])
            else:
                body, markup = ui.main_menu()
                self.api.send_message(chat_id, body, markup)
            return

        self._kinds[chat_id] = "active"
        self.filters_for(chat_id)["property_title"] = text
        self.start_search(chat_id, "active")

    def handle_callback(self, cq: dict) -> None:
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
        elif head == "n" and len(parts) == 2:
            kind = parts[1] if parts[1] in ("active", "past") else "active"
            self._kinds[chat_id] = kind
            self.start_search(chat_id, kind, message_id)
        elif head == "l" and len(parts) == 3:
            self.open_list(chat_id, parts[1], int(parts[2]), message_id)
        elif head == "d" and len(parts) == 4:
            self.show_detail(chat_id, parts[1], parts[2], int(parts[3]), message_id)
        elif head == "h" and len(parts) == 4:
            self.show_history(chat_id, parts[1], parts[2], int(parts[3]), message_id)
        elif head == "p" and len(parts) == 3:
            self.send_pos(chat_id, parts[2], cq_id)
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

    def handle_filter(self, chat_id: Any, parts: list[str], message_id: int | None) -> None:
        filters = self.filters_for(chat_id)
        if len(parts) == 1:
            self.show_filter(chat_id, message_id)
            return

        action = parts[1]
        if action == "k" and len(parts) == 3:
            self._kinds[chat_id] = parts[2] if parts[2] in ("active", "past") else "active"
            self.show_filter(chat_id, message_id)
        elif action in ("s", "t", "p", "o"):
            if len(parts) == 2:
                self.show_options(chat_id, action, message_id)
                return
            index = int(parts[2])
            if action == "s":
                filters["state"] = self.states()[index]
            elif action == "t":
                filters["property_type"] = self.types()[index]
            elif action == "p":
                low, high, _label = ui.PRICE_PRESETS[index]
                filters.pop("price_min", None)
                filters.pop("price_max", None)
                if low is not None:
                    filters["price_min"] = low
                if high is not None:
                    filters["price_max"] = high
            else:
                filters["sort"] = ui.SORT_PRESETS[index][0]
            self.show_filter(chat_id, message_id)
        elif action == "c":
            filters.clear()
            self.show_filter(chat_id, message_id)
        elif action == "go":
            self.start_search(chat_id, self._kinds.get(chat_id, "active"), message_id)

    # -- watch ------------------------------------------------------------
    def add_watch(self, chat_id: Any, args: str) -> None:
        filters, kind_override, error = parse_watch_args(args)
        if error:
            self.api.send_message(chat_id, f"⚠️ {ui.esc(error)}")
            return
        kind = kind_override or self._kinds.get(chat_id, "active")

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
        filters.setdefault("sort", "new")

        for existing in self.watches.for_chat(chat_id):
            if existing.kind == kind and existing.filters == filters:
                self.api.send_message(
                    chat_id, f"已经在关注「{ui.esc(describe(existing))}」了。"
                )
                return

        watch = self.watches.add(chat_id, filters, kind=kind)
        try:
            self.check_watch(watch)
        except (HttpError, NotFound) as exc:
            log.warning("initial watch check failed: %s", exc)
            self.api.send_message(
                chat_id, f"✅ 已关注「{ui.esc(describe(watch))}」，首次检查稍后自动进行。"
            )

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
            states, types = self.states(), self.types()
        except (HttpError, NotFound) as exc:
            log.warning("lookups unavailable while adding watch: %s", exc)
            states, types = [], []

        for field, options, label in (("state", states, "州属"), ("property_type", types, "类型")):
            raw = filters.get(field)
            if not raw or not options:
                continue
            match = next((option for option in options if option.lower() == raw.lower()), None)
            if not match:
                sample = "、".join(options[:6])
                return {}, f"找不到{label}「{raw}」，可选例如：{sample}"
            filters[field] = match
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
            self.api.send_message(chat_id, "用法：<code>/unwatch &lt;id&gt;</code> 或 <code>/unwatch all</code>")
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
            result = self.client.search(watch.kind, page=page, **watch.filters)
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
        alerts, seen, properties = diff_snapshot(watch.seen, watch.properties, items)
        watch.seen, watch.properties = seen, properties
        watch.last_check = time.time()

        if not watch.baseline:
            watch.baseline = True
            self.watches.save()
            if notify:
                self.api.send_message(
                    watch.chat_id, ui.watch_added_view(describe(watch), total)
                )
            return []

        self.watches.save()
        if alerts and notify:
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
                try:
                    self.handle_update(update)
                except Exception:  # keep the bot alive on unexpected payloads
                    log.exception("update %s failed", update.get("update_id"))

    def poll_once(self) -> int:
        updates = self.api.get_updates(None, timeout=0)
        for update in updates:
            self.handle_update(update)
        return len(updates)


def default_state_path() -> Path:
    override = os.environ.get("BIDNOW_TG_STATE")
    if override:
        return Path(override)
    return Path(os.environ.get("BIDNOW_CACHE_DIR") or Path.home() / ".cache" / "bidnow-cli") / "watches.json"


def main() -> int:
    logging.basicConfig(level=os.environ.get("BIDNOW_TG_LOG", "INFO"), stream=sys.stderr)
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        print("error: set TELEGRAM_BOT_TOKEN (get one from @BotFather)", file=sys.stderr)
        return 2
    allowed = {
        item.strip()
        for item in os.environ.get("TELEGRAM_ALLOWED_CHATS", "").split(",")
        if item.strip()
    }
    base = os.environ.get("BIDNOW_TG_API", DEFAULT_BASE)
    api = TelegramApi(token, base)
    client = BidNowClient(http=HttpClient(delay=float(os.environ.get("BIDNOW_TG_DELAY", "0.3"))))
    if "--check" in sys.argv[1:]:
        me = api.get_me()
        print(f"ok: @{me.get('username')} (id {me.get('id')})")
        return 0

    bot = BidNowBot(api, client, allowed_chats=allowed)
    interval = float(os.environ.get("BIDNOW_WATCH_INTERVAL", "1800"))
    if interval > 0:
        threading.Thread(target=bot.watch_loop, args=(interval,), daemon=True).start()
    try:
        bot.run()
    except KeyboardInterrupt:
        print("bye", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
