"""Long-polling Telegram bot: search, filter, detail, POS download, watch."""

from __future__ import annotations

import os
import pathlib
import threading
import time

from .. import hours
from ..client import ElelongClient
from ..http import HttpError
from . import ui
from .api import TelegramApi, TelegramError
from .store import SearchStore
from .watch import Watcher

HELP = """<b>e-Lelong 机器人</b>

直接发文字 → 按地址搜索
/filter → 筛选：州属、土地用途、地契、价格
/pos &lt;编号&gt; → 下载拍卖公告（POS）PDF
/photos &lt;编号&gt; → 查看房产照片
/watch &lt;关键词&gt; → 监控新上架和降价
/watches → 查看监控列表
/unwatch &lt;编号&gt; → 删除监控
/help → 本说明

提示：网站每晚 8 点至次日早上 6 点关闭，那段时间查不到数据。"""


class Bot:
    def __init__(
        self,
        token: str,
        client: ElelongClient | None = None,
        api: TelegramApi | None = None,
        store: SearchStore | None = None,
        watcher: Watcher | None = None,
        poll_timeout: int = 30,
        watch_interval: float = 900.0,
        state_path: str | pathlib.Path | None = None,
    ) -> None:
        self.api = api or TelegramApi(token)
        self.client = client or ElelongClient(cookie=os.environ.get("ELELONG_COOKIE"))
        self.store = store or SearchStore()
        self.watcher = watcher or Watcher(self.client, path=state_path or ".elelong-watches.json")
        self.poll_timeout = poll_timeout
        self.watch_interval = watch_interval
        self.filters: dict[int, dict] = {}
        self.offset = 0
        self.failures = 0

    # -- loop ------------------------------------------------------------
    def run_forever(self) -> None:
        if self.watch_interval > 0:
            threading.Thread(target=self._watch_loop, daemon=True).start()
        while True:
            if hours.is_closed():
                wait = hours.seconds_until_open()
                print(f"portal closed until {hours.next_open():%H:%M} MYT "
                      f"({wait / 3600:.1f}h), pausing")
                time.sleep(min(wait, 600))
                continue
            try:
                updates = self.api.get_updates(self.offset, timeout=self.poll_timeout)
            except TelegramError as exc:
                self.failures += 1
                pause = min(300, 5 * 2 ** min(self.failures, 6))
                print(f"telegram error: {exc} (retry in {pause}s)")
                time.sleep(pause)
                continue
            self.failures = 0
            for update in updates:
                self.offset = max(self.offset, int(update.get("update_id", 0)) + 1)
                try:
                    self.handle(update)
                except Exception as exc:  # keep polling whatever one update does
                    print(f"update failed: {exc}")

    def _watch_loop(self) -> None:
        while True:
            time.sleep(self.watch_interval)
            if hours.is_closed():
                continue
            for watch, events in self.watcher.check_all():
                for event in events:
                    auction = event["auction"]
                    if event["kind"] == "drop":
                        header = f"🔻 降价：{ui.money(event['old'])} → {ui.money(auction.get('reserved_price'))}"
                    else:
                        header = "🆕 新上架拍卖"
                    text = f"{header}\n\n{ui.card(auction)}"
                    try:
                        self.api.send_message(watch.chat_id, text,
                                              {"inline_keyboard": [[{"text": "查看详情", "callback_data": f"d:{watch.key}:{auction['id']}"}]]})
                    except TelegramError:
                        pass

    # -- updates ---------------------------------------------------------
    def handle(self, update: dict) -> None:
        if "callback_query" in update:
            return self.on_callback(update["callback_query"])
        message = update.get("message") or update.get("edited_message")
        if not message:
            return
        chat_id = message["chat"]["id"]
        text = (message.get("text") or "").strip()
        if not text:
            return
        if text.startswith("/"):
            command, _, argument = text.partition(" ")
            return self.on_command(chat_id, command.split("@")[0].lower(), argument.strip())
        return self.search(chat_id, {"address": text})

    def on_command(self, chat_id: int, command: str, argument: str) -> None:
        if command in ("/start", "/help"):
            return self.api.send_message(chat_id, HELP)
        if command == "/filter":
            return self.show_filters(chat_id)
        if command == "/pos":
            return self.send_pos(chat_id, argument)
        if command == "/photos":
            return self.send_photos(chat_id, argument)
        if command == "/watch":
            if not argument:
                return self.api.send_message(chat_id, "用法：/watch cheras")
            watch = self.watcher.add(chat_id, {"address": argument})
            return self.api.send_message(
                chat_id, f"监控已开启：<code>{watch.key}</code> · 关键词「{argument}」"
            )
        if command == "/watches":
            watches = self.watcher.for_chat(chat_id)
            if not watches:
                return self.api.send_message(chat_id, "还没有监控。用 /watch 关键词 添加。")
            lines = [f"<code>{w.key}</code> · {w.filters}" for w in watches]
            return self.api.send_message(chat_id, "\n".join(lines))
        if command == "/unwatch":
            ok = self.watcher.remove(chat_id, argument)
            return self.api.send_message(chat_id, "已删除。" if ok else "没有这个监控编号。")
        return self.api.send_message(chat_id, HELP)

    def on_callback(self, callback: dict) -> None:
        chat_id = callback["message"]["chat"]["id"]
        message_id = callback["message"]["message_id"]
        data = callback.get("data") or ""
        self.api.answer_callback(callback["id"])

        parts = data.split(":")
        action = parts[0]
        if action == "d" and len(parts) == 3:
            return self.show_detail(chat_id, message_id, parts[2])
        if action == "p" and len(parts) == 2:
            return self.send_pos(chat_id, parts[1])
        if action == "g" and len(parts) == 2:
            return self.send_photos(chat_id, parts[1])
        if action == "s" and len(parts) == 3:
            search = self.store.get(parts[1])
            if not search:
                return self.api.send_message(chat_id, "这次搜索结果已过期，请重新搜索。")
            text, markup = ui.results(search, int(parts[2]))
            return self.api.edit_message_text(chat_id, message_id, text, markup)
        if action == "f":
            return self.on_filter_action(chat_id, message_id, parts[1:])
        if action == "v" and len(parts) == 3:
            filters = self.filters.setdefault(chat_id, {})
            field, value = parts[1], parts[2]
            filters[field] = None if value == "0" else value
            text, markup = ui.filters_menu(filters)
            return self.api.edit_message_text(chat_id, message_id, text, markup)
        return None

    def on_filter_action(self, chat_id: int, message_id: int, parts: list[str]) -> None:
        filters = self.filters.setdefault(chat_id, {})
        action = parts[0] if parts else "menu"
        if action == "run":
            return self.search(chat_id, dict(filters), message_id)
        if action == "reset":
            self.filters[chat_id] = {}
            text, markup = ui.filters_menu({})
            return self.api.edit_message_text(chat_id, message_id, text, markup)
        if action == "menu":
            text, markup = ui.filters_menu(filters)
            return self.api.edit_message_text(chat_id, message_id, text, markup)
        text, markup = ui.value_menu(action, filters)
        return self.api.edit_message_text(chat_id, message_id, text, markup)

    # -- actions ---------------------------------------------------------
    def search(self, chat_id: int, filters: dict, message_id: int | None = None) -> None:
        search = self.store.create(filters, self.client)
        try:
            text, markup = ui.results(search, 1)
        except HttpError as exc:
            return self.api.send_message(chat_id, f"搜索失败：{exc}")
        if message_id:
            return self.api.edit_message_text(chat_id, message_id, text, markup)
        return self.api.send_message(chat_id, text, markup)

    def show_filters(self, chat_id: int) -> None:
        text, markup = ui.filters_menu(self.filters.get(chat_id) or {})
        return self.api.send_message(chat_id, text, markup)

    def show_detail(self, chat_id: int, message_id: int | None, row_id: str) -> None:
        try:
            detail = self.client.detail(row_id)
        except HttpError as exc:
            return self.api.send_message(chat_id, f"打不开 #{row_id}：{exc}")
        text, markup = ui.detail(detail)
        if message_id:
            return self.api.edit_message_text(chat_id, message_id, text, markup)
        return self.api.send_message(chat_id, text, markup)

    def send_pos(self, chat_id: int, row_id: str) -> None:
        if not row_id:
            return self.api.send_message(chat_id, "用法：/pos 编号，例如 /pos 99586")
        try:
            result = self.client.pos(row_id)
        except HttpError as exc:
            return self.api.send_message(chat_id, f"#{row_id} 的拍卖公告下载失败：{exc}")
        return self.api.send_document(
            chat_id,
            result["filename"],
            result["content"],
            caption=f"拍卖公告 Proclamation of Sale · #{result['id']}",
        )


    def send_photos(self, chat_id: int, row_id: str) -> None:
        if not row_id:
            return self.api.send_message(chat_id, "用法：/photos 编号，例如 /photos 99586")
        try:
            photos = self.client.photos(row_id)
        except HttpError as exc:
            return self.api.send_message(chat_id, f"#{row_id} 的照片下载失败：{exc}")
        if not photos:
            return self.api.send_message(chat_id, f"#{row_id} 没有房产照片。")
        items = [(photo["filename"], photo["content"], photo["content_type"] or "image/jpeg")
                 for photo in photos]
        return self.api.send_photos(chat_id, items, caption=f"房产照片 · #{row_id}（共 {len(items)} 张）")


def build_bot(env: dict | None = None) -> Bot:
    """Configure the bot from the environment; start-bot.bat loads bot.env into it."""
    env = os.environ if env is None else env
    token = (env.get("TELEGRAM_BOT_TOKEN") or "").strip()
    if not token:
        raise SystemExit(
            "TELEGRAM_BOT_TOKEN is not set. Put it in bot.env (next to start-bot.bat) "
            "and run start-bot.bat again."
        )
    try:
        interval = float(env.get("ELELONG_WATCH_INTERVAL") or 15) * 60
    except ValueError:
        interval = 900.0
    try:
        poll_timeout = int(env.get("ELELONG_POLL_TIMEOUT") or 30)
    except ValueError:
        poll_timeout = 30
    return Bot(
        token,
        client=ElelongClient(cookie=env.get("ELELONG_COOKIE") or None),
        poll_timeout=poll_timeout,
        watch_interval=interval,
        state_path=env.get("ELELONG_STATE") or ".elelong-watches.json",
    )


def main() -> int:
    build_bot().run_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
