import unittest

from auctionnetwork_cli.tg import ui
from auctionnetwork_cli.tg.store import Search


def make_item(index=0, **overrides):
    item = {
        "slug": f"demo-property-{index}",
        "url": f"https://www.auctionnetwork.com.my/properties/demo-property-{index}",
        "address": f"{index} Jalan Demo, 43000 Kajang, Selangor",
        "subtype": "Double Storey Terrace House",
        "reserved_price": 250000.0 + index * 10000,
        "auction_date": "2027-01-28",
        "auction_date_label": "28th January 2027 (Thurs)",
        "tenure": "Freehold",
        "land_area": 1400.0,
        "land_area_unit": "sq. ft.",
        "state": "Selangor",
        "status": "Active",
        "photo": None,
    }
    item.update(overrides)
    return item


class FakeSearchClient:
    def __init__(self, pages):
        self.pages = pages
        self.calls = []

    def search(self, page=1, **filters):
        self.calls.append((page, filters))
        return self.pages[min(page, len(self.pages)) - 1]


def make_search(items, total=None, done=True):
    result = {
        "items": items,
        "total": total if total is not None else len(items),
        "last_page": 1 if done else 2,
        "current_page": 1,
    }
    client = FakeSearchClient([result])
    return Search(key="abc123", filters={"state": "Selangor"}, client=client)


def callbacks(markup):
    return [
        button["callback_data"]
        for row in markup["inline_keyboard"]
        for button in row
        if "callback_data" in button
    ]


class MenuTest(unittest.TestCase):
    def test_menu_lists_commands(self):
        text, markup = ui.main_menu()
        for command in ("/search", "/filter", "/fairs", "/show", "/watch"):
            self.assertIn(command, text)
        self.assertTrue(callbacks(markup))


class ListViewTest(unittest.TestCase):
    def test_page_of_five(self):
        search = make_search([make_item(index) for index in range(5)], total=120)
        text, markup = ui.list_view(search, 0)
        self.assertIn("共 <b>120</b> 条", text)
        self.assertIn("Double Storey Terrace House", text)
        self.assertIn("RM 250,000", text)
        self.assertTrue(all(len(data.encode()) <= 64 for data in callbacks(markup)))

    def test_next_page_button(self):
        search = make_search([make_item(index) for index in range(5)], total=120)
        _text, markup = ui.list_view(search, 0)
        self.assertIn("l:abc123:5", callbacks(markup))

    def test_last_page_has_back_button(self):
        items = [make_item(index) for index in range(5)]
        search = make_search(items, total=5)
        _text, markup = ui.list_view(search, 0)
        self.assertNotIn("l:abc123:5", callbacks(markup))

    def test_escapes_html(self):
        search = make_search([make_item(address="<b>Jalan</b> & Co")])
        text, _ = ui.list_view(search, 0)
        self.assertIn("&lt;b&gt;Jalan&lt;/b&gt; &amp; Co", text)
        self.assertNotIn("<b>Jalan</b>", text)

    def test_empty(self):
        search = make_search([], total=0)
        text, markup = ui.list_view(search, 0)
        self.assertIn("没有匹配的结果", text)
        self.assertEqual(callbacks(markup), ["m", "f"])


class DetailViewTest(unittest.TestCase):
    def detail(self, **overrides):
        data = make_item(
            property_id=227984,
            property_type="Terrace / Link / Townhouse",
            auction_time="11:00",
            listing_type="Auction",
            photos=["https://example.test/a.jpg"],
            previous_auctions=[
                {"auction_date": "2026-08-18", "auction_date_label": "18th August 2026 (Tues)", "reserved_price": None}
            ],
            premium_gated=True,
            auction_info={"auctioneer": None},
            auction_info_gated=["Auctioneer", "Description"],
            documents_gated=True,
        )
        data.update(overrides)
        return data

    def test_fields_and_buttons(self):
        text, markup = ui.detail_view(self.detail(), "tok123")
        self.assertIn("Property #227984", text)
        self.assertIn("RM 250,000", text)
        self.assertIn("历史 1 轮", text)
        self.assertIn("会员专享", text)
        self.assertIn("ph:tok123", callbacks(markup))
        self.assertIn("h:tok123", callbacks(markup))
        self.assertTrue(all(len(data.encode()) <= 64 for data in callbacks(markup)))

    def test_back_button(self):
        _text, markup = ui.detail_view(self.detail(), "tok123", [ui.button("« 返回列表", "l:abc123:0")])
        self.assertIn("l:abc123:0", callbacks(markup))

    def test_auction_info_values_are_shown(self):
        text, markup = ui.detail_view(
            self.detail(
                auction_info={
                    "plaintiff_assignee": "CIMB Bank Berhad",
                    "auctioneer": "Rajan Auctioneers Sdn Bhd",
                    "auction_venue": "www.rajanauctioneers.com",
                    "borrower": "Tan Ah Kow",
                    "solicitor": "Tan & Partners",
                    "description": "2 storey terrace, vacant possession",
                },
                documents=[{"url": "https://x/POS.pdf", "name": "POS.pdf", "label": "POS"}],
            ),
            "tok123",
        )
        self.assertIn("🏦 银行 CIMB Bank Berhad", text)
        self.assertIn("🔨 拍卖官 Rajan Auctioneers Sdn Bhd", text)
        self.assertIn("📍 场地 www.rajanauctioneers.com", text)
        self.assertIn("👤 借款人 Tan Ah Kow", text)
        self.assertIn("⚖️ 律师 Tan &amp; Partners", text)
        self.assertIn("📝 2 storey terrace, vacant possession", text)
        self.assertIn("📄 文件 1 份", text)
        self.assertIn("dc:tok123", callbacks(markup))
        self.assertNotIn("会员专享", text)

    def test_no_document_button_means_no_documents(self):
        text, _markup = ui.detail_view(self.detail(documents_gated=False), "tok123")
        self.assertNotIn("文件", text)

    def test_gated_auction_info_and_documents(self):
        text, markup = ui.detail_view(
            self.detail(
                auction_info={"auctioneer": None},
                auction_info_gated=["Auctioneer", "Description"],
                document_labels=["Other Document"],
            ),
            "tok123",
        )
        self.assertIn("🔒 银行、拍卖官、场地、借款人、律师、描述为会员专享", text)
        self.assertIn("🔒 文件：Other Document（会员专享）", text)
        self.assertNotIn("dc:tok123", callbacks(markup))

    def test_no_history(self):
        text, markup = ui.detail_view(self.detail(previous_auctions=[], photos=[]), "tok")
        self.assertIn("历史: 无", text)
        self.assertNotIn("h:tok", callbacks(markup))
        self.assertNotIn("ph:tok", callbacks(markup))

    def test_history_view(self):
        text, markup = ui.history_view(self.detail(), "tok123")
        self.assertIn("历史拍卖", text)
        self.assertIn("2026-08-18", text)
        self.assertIn("会员可见", text)
        self.assertIn("u:tok123", callbacks(markup))


class FilterViewTest(unittest.TestCase):
    def test_summary(self):
        text, markup = ui.filter_view({"state": "Penang", "max_price": 300000.0, "sort": "price-asc"})
        self.assertIn("Penang", text)
        self.assertIn("价格↑", text)
        for data in ("f:s", "f:t", "f:p", "f:l", "f:o", "f:go", "f:c"):
            self.assertIn(data, callbacks(markup))

    def test_option_view_marks_current(self):
        text, markup = ui.option_view(
            "选择州属",
            [("Penang", "f:s:0", "Penang"), ("Perak", "f:s:1", "Perak")],
            "Perak",
        )
        self.assertIn("选择州属", text)
        labels = [button["text"] for row in markup["inline_keyboard"] for button in row]
        self.assertIn("✅ Perak", labels)
        self.assertIn("Penang", labels)


class FairsViewTest(unittest.TestCase):
    def fairs(self):
        return [
            {
                "slug": "270111-rajanmbb",
                "token": "fair1",
                "date": "2027-01-11",
                "time": "14:30",
                "venue": "Via Online Bidding at www.rajanauctioneers.com",
                "auctioneer": "Rajan Auctioneers Sdn. Bhd. 03-33749312/013-3040060",
                "bank": "Malayan Banking Berhad - MBB / Maybank Islamic Berhad - MBBI",
                "flyers": [],
                "properties": [],
            }
        ]

    def test_list(self):
        text, markup = ui.fairs_view("2027-01", self.fairs(), 0)
        self.assertIn("拍卖会", text)
        self.assertIn("Rajan", text)
        self.assertIn("fd:fair1", callbacks(markup))
        self.assertIn("fa:n:-1", callbacks(markup))
        self.assertTrue(all(len(data.encode()) <= 64 for data in callbacks(markup)))

    def test_default_view_is_labelled_upcoming(self):
        text, _markup = ui.fairs_view(None, self.fairs(), 0)
        self.assertIn("近期", text)

    def test_detail(self):
        fair = dict(
            self.fairs()[0],
            title="270111 - RAJANMBB",
            date_label="11th January 2027 (Mon), 2.30PM",
            url="https://www.auctionnetwork.com.my/auction-fairs/270111-rajanmbb",
            properties=[
                {
                    "slug": "a",
                    "address": "Arte Mont Kiara, Kuala Lumpur",
                    "property_type": "Apartment/ Condo/ SOHO",
                    "reserved_price": 580000.0,
                }
            ],
            flyers=[{"url": "https://example.test/f.jpg", "name": "f.jpg"}],
        )
        text, markup = ui.fair_detail_view(fair)
        self.assertIn("Arte Mont Kiara", text)
        self.assertIn("RM 580,000", text)
        self.assertIn("fp:fair1:0", callbacks(markup))
        self.assertIn("ff:fair1", callbacks(markup))


class AlertViewTest(unittest.TestCase):
    def test_alerts_render(self):
        alerts = [
            {"type": "price_drop", "item": make_item(1), "old_price": 300000.0, "token": "tok1"},
            {"type": "new", "item": make_item(2), "token": "tok2"},
            {"type": "rescheduled", "item": make_item(3, auction_date="2027-03-01"), "old_date": "2027-01-28", "token": "tok3"},
        ]
        text, markup = ui.alert_view("Selangor", alerts)
        self.assertIn("RM 300,000 → RM 260,000", text)
        self.assertIn("新上架", text)
        self.assertIn("改期", text)
        self.assertIn("u:tok1", callbacks(markup))
        self.assertTrue(all(len(data.encode()) <= 64 for data in callbacks(markup)))


class WatchListViewTest(unittest.TestCase):
    def test_empty(self):
        text, markup = ui.watch_list_view([])
        self.assertIn("还没有关注", text)
        self.assertEqual(callbacks(markup), ["m"])

    def test_entries(self):
        from auctionnetwork_cli.tg.watch import Watch

        watch = Watch(id="w1", chat_id=1, filters={"q": "Klang"}, last_check=1700000000)
        text, markup = ui.watch_list_view([(watch, "Klang")])
        self.assertIn("Klang", text)
        self.assertIn("w:del:w1", callbacks(markup))


if __name__ == "__main__":
    unittest.main()
