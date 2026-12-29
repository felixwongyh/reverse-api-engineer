import unittest

from lelongtips_cli.tg import ui

ITEM = {
    "id": "921696",
    "price": 230900.0,
    "auction_date": "2027-01-05",
    "property_type": "Condominium",
    "built_up": "1,377 sq.ft",
    "title": "Unit No. A2-07, Tingkat 2, The Chancellor Condo, Taman Kosas, 68000 Ampang, Selangor",
    "discount": "-47%",
    "url": "https://www.lelongtips.com.my/property/ABC/Lelong-Auction-Condominium",
}

DETAIL = {
    "id": "921696",
    "property_type": "Condominium",
    "address": "Unit No. A2-07, Tingkat 2, The Chancellor Condo, Taman Kosas, 68000 Ampang, Selangor",
    "price": 230900.0,
    "auction_date": "2027-01-05",
    "auction_time": "10:30",
    "past_price": 440000.0,
    "past_price_date": "Mar 2025",
    "reduced_percent": "-47%",
    "reduced_amount": 209100.0,
    "built_up": "1,377 sq.ft",
    "tenure": "Leasehold",
    "deposit": "10%",
    "locked_fields": ["Solicitor", "Auctioneer"],
    "pos_request_only": True,
    "url": "https://www.lelongtips.com.my/property/ABC/Lelong-Auction-Condominium",
}


class FiltersViewTest(unittest.TestCase):
    def test_empty_filters(self):
        text, markup = ui.filters_view({}, "active")
        self.assertIn("筛选条件", text)
        self.assertIn("不限", text)
        buttons = [b["callback_data"] for row in markup["inline_keyboard"] for b in row]
        self.assertIn("f:go", buttons)
        self.assertIn("f:s", buttons)

    def test_labels(self):
        text, _ = ui.filters_view({"state": "Selangor", "property_type": [2], "min_price": 0, "max_price": 200000}, "past")
        self.assertIn("Selangor", text)
        self.assertIn("Flat", text)
        self.assertIn("已结束", text)

    def test_state_menu_lists_states(self):
        text, markup = ui.state_menu({})
        labels = [b["text"] for row in markup["inline_keyboard"] for b in row]
        self.assertIn("Selangor", labels)
        self.assertIn("不限州属", labels)


class ResultsViewTest(unittest.TestCase):
    def test_paging(self):
        items = [dict(ITEM, id=str(9000 + i)) for i in range(7)]
        text, markup = ui.results_view(items, "abcd", 1, 2, 7, {"state": "Selangor"}, "active")
        detail_buttons = [b for row in markup["inline_keyboard"] for b in row if b["callback_data"].startswith("d:")]
        self.assertEqual(len(detail_buttons), 5)
        self.assertEqual(detail_buttons[0]["callback_data"], "d:abcd:0")
        self.assertIn("第 1/2 页", text)
        self.assertIn("RM230,900", text)

    def test_second_page_offset(self):
        items = [dict(ITEM, id=str(9000 + i)) for i in range(7)]
        _, markup = ui.results_view(items, "abcd", 2, 2, 7, {}, "active")
        detail_buttons = [b for row in markup["inline_keyboard"] for b in row if b["callback_data"].startswith("d:")]
        self.assertEqual(detail_buttons[0]["callback_data"], "d:abcd:5")

    def test_empty(self):
        text, _ = ui.results_view([], "abcd", 1, 1, 0, {}, "active")
        self.assertIn("没有结果", text)


class DetailViewTest(unittest.TestCase):
    def test_card(self):
        text, markup = ui.detail_view(DETAIL, key="abcd", page=2)
        self.assertIn("RM230,900", text)
        self.assertIn("RM440,000", text)
        self.assertIn("-47%", text)
        self.assertIn("Request E-POS", text)
        self.assertIn("需要付费账号", text)
        callbacks = [b.get("callback_data") for row in markup["inline_keyboard"] for b in row]
        self.assertIn("r:abcd:2", callbacks)
        self.assertTrue(any(b.get("url") for row in markup["inline_keyboard"] for b in row))

    def test_masked_price(self):
        text, _ = ui.detail_view({"price": None, "price_masked": True})
        self.assertIn("打码", text)


class AlertViewTest(unittest.TestCase):
    def test_new(self):
        self.assertIn("新上架", ui.alert_view({"type": "new", "item": ITEM}))

    def test_price_drop(self):
        text = ui.alert_view({"type": "price_drop", "item": ITEM, "old_price": 300000.0})
        self.assertIn("降价", text)
        self.assertIn("RM300,000", text)

    def test_rescheduled(self):
        text = ui.alert_view({"type": "rescheduled", "item": ITEM, "old_date": "2026-12-01"})
        self.assertIn("改期", text)


if __name__ == "__main__":
    unittest.main()
