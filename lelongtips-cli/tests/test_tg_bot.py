import tempfile
import unittest
from pathlib import Path

from lelongtips_cli.tg.bot import LelongTipsBot

ITEM = {
    "id": "921696",
    "price": 230900.0,
    "auction_date": "2027-01-05",
    "property_type": "Condominium",
    "built_up": "1,377 sq.ft",
    "title": "The Chancellor Condo, Ampang",
    "url": "https://www.lelongtips.com.my/property/ABC/Lelong-Auction-Condominium",
}

DETAIL = {
    "id": "921696",
    "property_type": "Condominium",
    "address": "The Chancellor Condo, Ampang",
    "price": 230900.0,
    "auction_date": "2027-01-05",
    "url": ITEM["url"],
}


class FakeApi:
    def __init__(self):
        self.sent = []
        self.edits = []
        self.answers = []

    def send_message(self, chat_id, text, markup=None, preview=False):
        self.sent.append((chat_id, text, markup))
        return {"message_id": 1}

    def edit_message_text(self, chat_id, message_id, text, markup=None):
        self.edits.append((chat_id, text, markup))
        return True

    def answer_callback(self, callback_id, text=None, alert=False):
        self.answers.append(callback_id)
        return True


class FakeClient:
    def __init__(self, items=None, total=7, last_page=530):
        self.items = items or [ITEM]
        self.total = total
        self.last_page = last_page
        self.searches = []
        self.details = []

    def search(self, kind="active", page=1, **filters):
        self.searches.append((kind, page, filters))
        return {"items": list(self.items), "total": self.total, "last_page": self.last_page, "page": page}

    def detail(self, target):
        self.details.append(target)
        return dict(DETAIL)


def make_bot(items=None):
    api = FakeApi()
    client = FakeClient(items)
    bot = LelongTipsBot(api, client, watch_path=Path(tempfile.mkdtemp()) / "w.json")
    return bot, api, client


class MessageTest(unittest.TestCase):
    def test_start(self):
        bot, api, _ = make_bot()
        bot.handle_message({"chat": {"id": 7}, "text": "/start"})
        self.assertIn("LelongTips", api.sent[-1][1])

    def test_keyword_search(self):
        bot, api, client = make_bot()
        bot.handle_message({"chat": {"id": 7}, "text": "Ampang"})
        self.assertEqual(client.searches[-1][2]["keyword"], "Ampang")
        self.assertIn("RM230,900", api.sent[-1][1])

    def test_filter_command(self):
        bot, api, _ = make_bot()
        bot.handle_message({"chat": {"id": 7}, "text": "/filter"})
        self.assertIn("筛选条件", api.sent[-1][1])

    def test_show_command(self):
        bot, api, client = make_bot()
        bot.handle_message({"chat": {"id": 7}, "text": "/show https://x/property/ABC/slug"})
        self.assertEqual(client.details[-1], "https://x/property/ABC/slug")
        self.assertIn("RM230,900", api.sent[-1][1])


class CallbackTest(unittest.TestCase):
    def click(self, bot, data, message_id=5):
        bot.handle_callback({"id": "cb", "data": data, "message": {"chat": {"id": 7}, "message_id": message_id}})

    def test_state_pick(self):
        bot, api, _ = make_bot()
        self.click(bot, "f:s:Selangor")
        self.assertEqual(bot.draft(7)["filters"]["state"], "Selangor")
        self.assertIn("Selangor", api.edits[-1][1])

    def test_type_toggle(self):
        bot, api, _ = make_bot()
        self.click(bot, "f:t:2")
        self.click(bot, "f:t:3")
        self.click(bot, "f:t:2")
        self.assertEqual(bot.draft(7)["filters"]["property_type"], [3])

    def test_price_preset(self):
        bot, api, _ = make_bot()
        self.click(bot, "f:p:0")
        self.assertEqual(bot.draft(7)["filters"]["max_price"], 200000)
        self.click(bot, "f:p:x")
        self.assertNotIn("max_price", bot.draft(7)["filters"])

    def test_go_runs_search(self):
        bot, api, client = make_bot()
        self.click(bot, "f:s:Selangor")
        self.click(bot, "f:go")
        self.assertEqual(client.searches[-1][2]["state"], "Selangor")
        self.assertIn("第 1/", api.edits[-1][1])

    def test_detail_callback(self):
        bot, api, client = make_bot()
        self.click(bot, "f:go")
        key = next(iter(bot.searches._searches))
        self.click(bot, f"d:{key}:0")
        self.assertEqual(client.details[-1], ITEM["url"])
        self.assertIn("Condominium", api.edits[-1][1])

    def test_paging_callback(self):
        bot, api, client = make_bot(items=[dict(ITEM, id=str(9000 + i)) for i in range(7)])
        self.click(bot, "f:go")
        key = next(iter(bot.searches._searches))
        self.click(bot, f"r:{key}:2")
        self.assertIn("第 2/", api.edits[-1][1])

    def test_watch_delete(self):
        bot, api, _ = make_bot()
        bot.handle_message({"chat": {"id": 7}, "text": "/watch state=Selangor"})
        watch_id = bot.watches.all()[0].id
        self.click(bot, f"w:del:{watch_id}")
        self.assertEqual(bot.watches.all(), [])


class WatchCommandTest(unittest.TestCase):
    def test_add_watch(self):
        bot, api, client = make_bot()
        bot.handle_message({"chat": {"id": 7}, "text": "/watch state=Selangor max=300000"})
        watches = bot.watches.all()
        self.assertEqual(len(watches), 1)
        self.assertEqual(watches[0].filters["max_price"], 300000.0)
        self.assertTrue(watches[0].baseline)
        self.assertIn("已关注", api.sent[-1][1])

    def test_bad_watch(self):
        bot, api, _ = make_bot()
        bot.handle_message({"chat": {"id": 7}, "text": "/watch max=cheap"})
        self.assertEqual(bot.watches.all(), [])
        self.assertIn("要写数字", api.sent[-1][1])

    def test_list_and_unwatch(self):
        bot, api, _ = make_bot()
        bot.handle_message({"chat": {"id": 7}, "text": "/watch state=Perak"})
        watch_id = bot.watches.all()[0].id
        bot.handle_message({"chat": {"id": 7}, "text": "/watches"})
        self.assertIn(watch_id, api.sent[-1][1])
        bot.handle_message({"chat": {"id": 7}, "text": f"/unwatch {watch_id}"})
        self.assertEqual(bot.watches.all(), [])


class CheckWatchesTest(unittest.TestCase):
    def test_alerts_on_change(self):
        bot, api, client = make_bot()
        bot.handle_message({"chat": {"id": 7}, "text": "/watch state=Selangor"})
        client.items = [dict(ITEM, price=199000.0)]
        sent = bot.check_watches()
        self.assertEqual(sent, 1)
        self.assertIn("降价", api.sent[-1][1])

    def test_no_alert_when_unchanged(self):
        bot, api, _ = make_bot()
        bot.handle_message({"chat": {"id": 7}, "text": "/watch state=Selangor"})
        self.assertEqual(bot.check_watches(), 0)


if __name__ == "__main__":
    unittest.main()
