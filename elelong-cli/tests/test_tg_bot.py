import pathlib
import unittest

from elelong_cli.tg.bot import Bot
from elelong_cli.tg.store import SearchStore
from elelong_cli.tg.watch import Watcher

FIXTURES = pathlib.Path(__file__).parent / "fixtures"


def load(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


class FakeApi:
    def __init__(self):
        self.messages = []
        self.edits = []
        self.documents = []
        self.photo_calls = []
        self.answered = []

    def send_message(self, chat_id, text, markup=None):
        self.messages.append({"chat_id": chat_id, "text": text, "markup": markup})
        return {"message_id": len(self.messages)}

    def edit_message_text(self, chat_id, message_id, text, markup=None):
        self.edits.append({"chat_id": chat_id, "message_id": message_id, "text": text, "markup": markup})
        return {}

    def send_photos(self, chat_id, items, caption=None):
        self.photo_calls.append(items)
        return {}

    def answer_callback(self, callback_id, text=None, alert=False):
        self.answered.append(callback_id)
        return {}

    def send_document(self, chat_id, filename, content, caption=None, markup=None):
        self.documents.append({"chat_id": chat_id, "filename": filename, "content": content, "caption": caption})
        return {}


class FakeHttp:
    def __init__(self):
        self.posts = []

    def get(self, url, params=None, headers=None):
        if "Home/Index" in url:
            return load("index.html")
        return load("detail.html")

    def post_form(self, url, data, headers=None):
        self.posts.append(data)
        return load("search.json")

    def get_bytes(self, url, headers=None):
        if "aaaaaaaa-" in url:
            return b"JPEG" + url[-4:].encode(), "image/jpeg", {}
        return b"%PDF-1.4 pos", "application/pdf", {}


def build_bot():
    from elelong_cli.client import ElelongClient

    api = FakeApi()
    http = FakeHttp()
    client = ElelongClient(http=http)
    bot = Bot("token", client=client, api=api, store=SearchStore(),
              watcher=Watcher(client), watch_interval=0)
    return bot, api, http


def text_update(text, chat_id=42):
    return {"update_id": 1, "message": {"chat": {"id": chat_id}, "text": text}}


def callback_update(data, chat_id=42):
    return {
        "update_id": 2,
        "callback_query": {
            "id": "cb1",
            "data": data,
            "message": {"chat": {"id": chat_id}, "message_id": 99},
        },
    }


class CommandTest(unittest.TestCase):
    def test_plain_text_searches(self):
        bot, api, http = build_bot()
        bot.handle(text_update("cheras"))
        self.assertEqual(http.posts[-1]["propertyAddress"], "cheras")
        self.assertIn("99316", api.messages[-1]["text"])

    def test_help(self):
        bot, api, _ = build_bot()
        bot.handle(text_update("/help"))
        self.assertIn("e-Lelong 机器人", api.messages[-1]["text"])

    def test_pos_command(self):
        bot, api, _ = build_bot()
        bot.handle(text_update("/pos 99586"))
        self.assertEqual(api.documents[-1]["filename"], "POS-99586.pdf")
        self.assertEqual(api.documents[-1]["content"], b"%PDF-1.4 pos")

    def test_pos_without_id(self):
        bot, api, _ = build_bot()
        bot.handle(text_update("/pos"))
        self.assertIn("/pos", api.messages[-1]["text"])

    def test_watch_and_unwatch(self):
        bot, api, _ = build_bot()
        bot.handle(text_update("/watch cheras"))
        self.assertEqual(len(bot.watcher.watches), 1)
        key = list(bot.watcher.watches)[0]
        bot.handle(text_update("/watches"))
        self.assertIn(key, api.messages[-1]["text"])
        bot.handle(text_update(f"/unwatch {key}"))
        self.assertEqual(bot.watcher.watches, {})

    def test_unknown_command_shows_help(self):
        bot, api, _ = build_bot()
        bot.handle(text_update("/nonsense"))
        self.assertIn("e-Lelong 机器人", api.messages[-1]["text"])


class CallbackTest(unittest.TestCase):
    def test_detail_callback(self):
        bot, api, _ = build_bot()
        bot.handle(callback_update("d:abc123:99586"))
        self.assertEqual(api.answered, ["cb1"])
        self.assertIn("WA-38-2673-06/2026", api.edits[-1]["text"])
        labels = [b["text"] for row in api.edits[-1]["markup"]["inline_keyboard"] for b in row]
        self.assertIn("📄 拍卖公告 POS", labels)
        self.assertIn("📷 照片 5", labels)

    def test_pos_callback(self):
        bot, api, _ = build_bot()
        bot.handle(callback_update("p:99586"))
        self.assertEqual(api.documents[-1]["filename"], "POS-99586.pdf")

    def test_photo_callback_sends_album(self):
        bot, api, _ = build_bot()
        bot.handle(callback_update("g:99586"))
        self.assertTrue(api.photo_calls)
        items = api.photo_calls[-1]
        self.assertEqual(len(items), 5)
        self.assertTrue(all(content.startswith(b"JPEG") for _, content, _ in items))

    def test_photos_command(self):
        bot, api, _ = build_bot()
        bot.handle(text_update("/photos 99586"))
        self.assertEqual(len(api.photo_calls[-1]), 5)

    def test_filter_menu_and_value(self):
        bot, api, _ = build_bot()
        bot.handle(callback_update("f:state"))
        self.assertIn("选择州属", api.edits[-1]["text"])
        bot.handle(callback_update("v:state:16"))
        self.assertEqual(bot.filters[42]["state"], "16")
        bot.handle(callback_update("f:run"))
        self.assertIn("99316", api.edits[-1]["text"])

    def test_paging_callback(self):
        bot, api, http = build_bot()
        bot.handle(text_update("cheras"))
        key = next(iter(bot.store._searches))
        bot.handle(callback_update(f"s:{key}:1"))
        self.assertIn("第 1 页", api.edits[-1]["text"])

    def test_expired_session(self):
        bot, api, _ = build_bot()
        bot.handle(callback_update("s:missing:2"))
        self.assertIn("已过期", api.messages[-1]["text"])


if __name__ == "__main__":
    unittest.main()
