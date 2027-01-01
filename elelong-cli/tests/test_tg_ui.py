import json
import pathlib
import unittest

from elelong_cli.client import normalise
from elelong_cli.tg import ui
from elelong_cli.tg.store import Search

FIXTURES = pathlib.Path(__file__).parent / "fixtures"


def auctions():
    payload = json.loads((FIXTURES / "search.json").read_text(encoding="utf-8"))
    return [normalise(item) for item in payload["auctions"]]


class FakeSearch(Search):
    def __init__(self, items):
        super().__init__(key="abc123", filters={}, client=None)
        self.items = items
        self.total = len(items)
        self.done = True


class CardTest(unittest.TestCase):
    def test_card_has_price_and_date(self):
        text = ui.card(auctions()[0])
        self.assertIn("RM660,000", text)
        self.assertIn("2027-01-05 09:00", text)
        self.assertIn("#99316", text)

    def test_when_handles_bad_input(self):
        self.assertEqual(ui.when(None), "-")
        self.assertEqual(ui.when("bukan-tarikh"), "bukan-tarikh")


class ResultsTest(unittest.TestCase):
    def test_buttons_point_at_listings(self):
        text, markup = ui.results(FakeSearch(auctions()), 1)
        self.assertIn("第 1 页", text)
        first_row = markup["inline_keyboard"][0]
        self.assertEqual(first_row[0]["callback_data"], "d:abc123:99316")
        self.assertTrue(first_row[0]["text"])

    def test_empty_result(self):
        text, markup = ui.results(FakeSearch([]), 1)
        self.assertIn("没有符合条件的拍卖", text)
        self.assertEqual(markup["inline_keyboard"], [])


class DetailTest(unittest.TestCase):
    def setUp(self):
        page = (FIXTURES / "detail.html").read_text(encoding="utf-8")
        from elelong_cli import parse

        self.detail = parse.parse_detail(page)
        self.detail["id"] = "99586"
        self.detail["url"] = "https://example.test/detail/99586"

    def test_detail_has_pos_button(self):
        text, markup = ui.detail(self.detail)
        self.assertIn("拍卖公告（POS）：有", text)
        self.assertIn("RM480,000", text)
        labels = [button["text"] for row in markup["inline_keyboard"] for button in row]
        self.assertIn("📄 拍卖公告 POS", labels)
        self.assertIn("🌐 打开网站页面", labels)

    def test_detail_without_pos(self):
        self.detail["pos_document_id"] = None
        text, markup = ui.detail(self.detail)
        self.assertIn("拍卖公告（POS）：无", text)
        labels = [button["text"] for row in markup["inline_keyboard"] for button in row]
        self.assertNotIn("📄 拍卖公告 POS", labels)


class FilterTest(unittest.TestCase):
    def test_every_field_has_values(self):
        for field in ("state", "land_use", "tenure", "price_range"):
            self.assertTrue(ui.filter_values(field), field)

    def test_menu_marks_active_filter(self):
        text, markup = ui.filters_menu({"state": "16"})
        labels = [button["text"] for row in markup["inline_keyboard"] for button in row]
        self.assertTrue(any(label.startswith("✓") and "Selangor" in label for label in labels))

    def test_value_menu_marks_current(self):
        text, markup = ui.value_menu("tenure", {"tenure": "1"})
        labels = [button["text"] for row in markup["inline_keyboard"] for button in row]
        self.assertTrue(any(label == "✓ 永久 Freehold" for label in labels))


if __name__ == "__main__":
    unittest.main()
