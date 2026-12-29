"""Telegram bot: search, filters, detail cards and watch alerts."""

from __future__ import annotations

import math
import os
import threading
import time

from ..client import LelongTipsClient, SORTS, STATES, TYPES
from ..http import HttpError
from . import ui
from .api import TelegramApi
from .store import SearchStore
from .watch import WatchStore, describe, diff_snapshot, parse_watch_args

DEFAULT_STATE = os.path.expanduser("~/.cache/lelongtips-cli/state.json")
DEFAULT_WATCHES = os.path.expanduser("~/.cache/lelongtips-cli/watches.json")


class LelongTipsBot:
    def __init__(
        self,
        api,
        client: LelongTipsClient,
        state_path: str | None = None,
        watch_path: str | None = None,
        poll_interval: float = 1800.0,
    ) -> None:
        self.api = api
        self.client = client
        self.searches = SearchStore()
        self.watches = WatchStore(watch_path)
        self.drafts: dict[int, dict] = {}
        self.poll_interval = poll_interval
        self.last_total: int | None = None
        self._stop = threading.Event()

    # ---------------------------------------------------------------- routing

    def handle_update(self, update: dict) -> None:
        if "message" in update:
            self.handle_message(update["message"])
        elif "callback_query" in update:
            self.handle_callback(update["callback_query"])

    def handle_message(self, message: dict) -> None:
        chat_id = message.get("chat", {}).get("id")
        text = (message.get("text") or "").strip()
        if not chat_id or not text:
            return

        command, _, rest = text.partition(" ")
        command = command.split("@")[0].lower()

        try:
            if command in ("/start", "/help"):
                self.api.send_message(chat_id, ui.help_text())
            elif command == "/filter":
                self.show_filters(chat_id)
            elif command == "/watch":
                self.add_watch(chat_id, rest)
            elif command in ("/watches", "/watchlist"):
                text_out, markup = ui.watch_list_view(self.watches.for_chat(chat_id))
                self.api.send_message(chat_id, text_out, markup)
            elif command == "/unwatch":
                self.remove_watch(chat_id, rest)
            elif command == "/history":
                self.show_history(chat_id, rest)
            elif command == "/show":
                self.show_target(chat_id, rest)
            elif command.startswith("/"):
                self.api.send_message(chat_id, "未知命令。发 /help 看用法。")
            else:
                self.search_keyword(chat_id, text)
        except HttpError as exc:
            self.api.send_message(chat_id, f"抓取失败：{exc}")
        except ValueError as exc:
            self.api.send_message(chat_id, f"参数不对：{exc}")

    def handle_callback(self, query: dict) -> None:
        query_id = query.get("id")
        data = query.get("data") or ""
        message = query.get("message") or {}
        chat_id = message.get("chat", {}).get("id")
        message_id = message.get("message_id")
        self.api.answer_callback(query_id)
        if not chat_id:
            return

        parts = data.split(":")
        head = parts[0]

        try:
            if head == "m":
                self.api.send_message(chat_id, ui.help_text())
            elif head == "f":
                self.handle_filter_callback(chat_id, message_id, parts)
            elif head == "r":
                self.render_page(chat_id, message_id, parts[1], int(parts[2]))
            elif head == "d":
                self.show_detail(chat_id, message_id, parts[1], int(parts[2]))
            elif head == "w" and len(parts) == 3 and parts[1] == "del":
                self.watches.remove(parts[2])
                text_out, markup = ui.watch_list_view(self.watches.for_chat(chat_id))
                self.api.edit_message_text(chat_id, message_id, text_out, markup)
        except HttpError as exc:
            self.api.send_message(chat_id, f"抓取失败：{exc}")
        except (ValueError, IndexError) as exc:
            self.api.send_message(chat_id, f"操作失败：{exc}")

    # ---------------------------------------------------------------- filters

    def draft(self, chat_id: int) -> dict:
        return self.drafts.setdefault(chat_id, {"filters": {}, "kind": "active"})

    def show_filters(self, chat_id: int) -> None:
        draft = self.draft(chat_id)
        text, markup = ui.filters_view(draft["filters"], draft["kind"])
        self.api.send_message(chat_id, text, markup)

    def handle_filter_callback(self, chat_id: int, message_id: int, parts: list[str]) -> None:
        draft = self.draft(chat_id)
        filters = draft["filters"]
        action = parts[1] if len(parts) > 1 else "v"

        if action == "v":
            text, markup = ui.filters_view(filters, draft["kind"])
        elif action == "s":
            if len(parts) == 2:
                text, markup = ui.state_menu(filters)
            else:
                value = ":".join(parts[2:])
                if value:
                    filters["state"] = value
                else:
                    filters.pop("state", None)
                text, markup = ui.filters_view(filters, draft["kind"])
        elif action == "t":
            if len(parts) == 2:
                text, markup = ui.type_menu(filters)
            else:
                chosen = {int(t) for t in filters.get("property_type") or []}
                type_id = int(parts[2])
                chosen.symmetric_difference_update({type_id})
                filters["property_type"] = sorted(chosen)
                text, markup = ui.type_menu(filters)
        elif action == "p":
            if len(parts) == 2:
                text, markup = ui.price_menu(filters)
            else:
                value = parts[2]
                if value == "x":
                    filters.pop("min_price", None)
                    filters.pop("max_price", None)
                else:
                    _, low, high = ui.PRICE_PRESETS[int(value)]
                    filters["min_price"] = low or None
                    filters["max_price"] = high
                text, markup = ui.filters_view(filters, draft["kind"])
        elif action == "o":
            if len(parts) == 2:
                text, markup = ui.sort_menu(filters)
            else:
                filters["sort"] = parts[2]
                text, markup = ui.filters_view(filters, draft["kind"])
        elif action == "k":
            draft["kind"] = "past" if draft["kind"] == "active" else "active"
            text, markup = ui.filters_view(filters, draft["kind"])
        elif action == "x":
            draft["filters"] = {}
            draft["kind"] = "active"
            text, markup = ui.filters_view(draft["filters"], draft["kind"])
        elif action == "go":
            self.start_search(chat_id, message_id, dict(filters), draft["kind"])
            return
        else:
            text, markup = ui.filters_view(filters, draft["kind"])

        self.api.edit_message_text(chat_id, message_id, text, markup)

    # ----------------------------------------------------------------- search

    def search_keyword(self, chat_id: int, text: str) -> None:
        self.start_search(chat_id, None, {"keyword": text}, "active")

    def start_search(self, chat_id: int, message_id: int | None, filters: dict, kind: str) -> None:
        search = self.searches.create(kind, filters, self.client)
        search.ensure(ui.PAGE_SIZE)
        self.last_total = search.total
        last_page = max(1, math.ceil((search.total or 0) / ui.PAGE_SIZE))
        text, markup = ui.results_view(search.items, search.key, 1, last_page, search.total or 0, filters, kind)
        if message_id:
            self.api.edit_message_text(chat_id, message_id, text, markup)
        else:
            self.api.send_message(chat_id, text, markup)

    def render_page(self, chat_id: int, message_id: int, key: str, page: int) -> None:
        search = self.searches.get(key)
        if not search:
            self.api.edit_message_text(chat_id, message_id, "这次搜索已过期，请重新筛选。", None)
            return
        page = max(1, page)
        search.ensure(page * ui.PAGE_SIZE)
        self.last_total = search.total
        last_page = max(1, math.ceil((search.total or 0) / ui.PAGE_SIZE))
        text, markup = ui.results_view(
            search.items, key, page, last_page, search.total or 0, search.filters, search.kind
        )
        self.api.edit_message_text(chat_id, message_id, text, markup)

    def show_detail(self, chat_id: int, message_id: int | None, key: str, index: int) -> None:
        search = self.searches.get(key)
        if not search or index >= len(search.items):
            return
        item = search.items[index]
        detail = self.client.detail(item["url"])
        detail.setdefault("id", item.get("id"))
        text, markup = ui.detail_view(detail, key=key, page=index // ui.PAGE_SIZE + 1)
        if message_id:
            self.api.edit_message_text(chat_id, message_id, text, markup)
        else:
            self.api.send_message(chat_id, text, markup)

    def show_history(self, chat_id: int, target: str) -> None:
        target = target.strip()
        if not target:
            self.api.send_message(chat_id, "用法：/history <详情页链接 或 地址关键词>")
            return
        result = self.client.history(target)
        self.api.send_message(chat_id, ui.history_view(result))

    def show_target(self, chat_id: int, target: str) -> None:
        target = target.strip()
        if not target:
            self.api.send_message(chat_id, "用法：/show <详情页链接>")
            return
        detail = self.client.detail(target)
        text, markup = ui.detail_view(detail)
        self.api.send_message(chat_id, text, markup)

    # ------------------------------------------------------------------ watch

    def add_watch(self, chat_id: int, rest: str) -> None:
        filters, kind, error = parse_watch_args(rest)
        if error:
            self.api.send_message(chat_id, error)
            return
        watch = self.watches.add(chat_id, filters, kind)
        items = self.collect(watch)
        alerts, seen = diff_snapshot({}, items)
        watch.seen = seen
        watch.baseline = True
        watch.last_check = time.time()
        self.watches.save()
        self.api.send_message(
            chat_id,
            f"👀 已关注 <code>{watch.id}</code> · {describe(watch)}\n当前匹配 {len(items)} 条，之后有新上架/降价会推送。",
        )

    def remove_watch(self, chat_id: int, rest: str) -> None:
        watch_id = rest.strip()
        if not watch_id:
            self.api.send_message(chat_id, "用法：/unwatch ab12")
            return
        removed = self.watches.remove(watch_id)
        self.api.send_message(chat_id, "已删除。" if removed else f"没有 {watch_id} 这个关注。")

    def collect(self, watch) -> list[dict]:
        items: list[dict] = []
        seen: set[str] = set()
        for page in range(1, max(1, watch.pages) + 1):
            result = self.client.search(watch.kind, page=page, **watch.filters)
            for item in result.get("items") or []:
                listing_id = str(item.get("id") or "")
                if listing_id and listing_id in seen:
                    continue
                seen.add(listing_id)
                items.append(item)
            if page >= (result.get("last_page") or 1):
                break
        return items

    def check_watches(self) -> int:
        sent = 0
        for watch in self.watches.all():
            try:
                items = self.collect(watch)
            except HttpError:
                continue
            alerts, seen = diff_snapshot(watch.seen, items)
            watch.seen = seen
            watch.last_check = time.time()
            if watch.baseline:
                for alert in alerts:
                    self.api.send_message(watch.chat_id, ui.alert_view(alert))
                    sent += 1
            else:
                watch.baseline = True
        self.watches.save()
        return sent

    def watch_loop(self) -> None:
        while not self._stop.wait(self.poll_interval):
            self.check_watches()

    def stop(self) -> None:
        self._stop.set()

    # ------------------------------------------------------------------- run

    def run_forever(self) -> None:
        threading.Thread(target=self.watch_loop, daemon=True).start()
        offset = None
        while True:
            updates = self.api.get_updates(offset=offset, timeout=25)
            for update in updates:
                offset = update["update_id"] + 1
                self.handle_update(update)


def main() -> int:
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        print("TELEGRAM_BOT_TOKEN is not set")
        return 1
    api = TelegramApi(token)
    client = LelongTipsClient(cookie=os.environ.get("LELONGTIPS_COOKIE"))
    bot = LelongTipsBot(
        api,
        client,
        watch_path=os.environ.get("LELONGTIPS_WATCHES", DEFAULT_WATCHES),
        poll_interval=float(os.environ.get("LELONGTIPS_POLL_SECONDS", "1800")),
    )
    me = api.get_me()
    print(f"bot @{me.get('username')} ready · {len(bot.watches.all())} watches")
    bot.run_forever()
    return 0
