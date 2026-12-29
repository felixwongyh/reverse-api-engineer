import unittest

from bidnow_cli.tg import ui


def item(index: int, **overrides) -> dict:
    base = {
        "id": 1000 + index,
        "auction_date": "2027-01-04",
        "auction_time": "11:00 AM",
        "reserved_price": 240000.0,
        "sold_price": None,
        "property_type": "Condominium / SOHO House / Apartment",
        "state": "Melaka",
        "address": "No. A-01-17, Residensi Seri Serindit, 75400 Melaka",
        "bmv_percent": 0,
    }
    base.update(overrides)
    return base


class StubSearch:
    """Test double for tg.store.Search: only what the view layer touches."""

    def __init__(self, items, total=None, kind="active", done=True, key="abc123"):
        self.items = items
        self.total = total if total is not None else len(items)
        self.kind = kind
        self.done = done
        self.key = key
        self.filters = {"state": "Melaka"}

    def ensure(self, count):
        return self.items


class FormatTest(unittest.TestCase):
    def test_money(self):
        self.assertEqual(ui.money(None), "—")
        self.assertEqual(ui.money(240000.0), "RM 240,000")

    def test_short_money(self):
        self.assertEqual(ui.short_money(580000), "RM580k")
        self.assertEqual(ui.short_money(1_890_000), "RM1.89M")
        self.assertEqual(ui.short_money(1_000_000), "RM1M")

    def test_esc(self):
        self.assertEqual(ui.esc("<b>A & B</b>"), "&lt;b&gt;A &amp; B&lt;/b&gt;")

    def test_truncate(self):
        self.assertEqual(ui.truncate("abcdef", 4), "abc…")
        self.assertEqual(ui.truncate(None, 4), "")

    def test_filters_summary(self):
        summary = ui.filters_summary(
            {"property_title": "Mont Kiara", "price_max": 300000, "sort": "price-asc"}
        )
        self.assertIn("Mont Kiara", summary)
        self.assertIn("RM300k", summary)
        self.assertIn("价格↑", summary)


class ListViewTest(unittest.TestCase):
    def test_first_page(self):
        search = StubSearch([item(i) for i in range(7)], kind="active", done=False)
        text, markup = ui.list_view(search, 0)
        self.assertIn("第 1–5 条", text)
        self.assertIn("共 <b>7</b> 条", text)
        self.assertIn("📍 Melaka", text)
        rows = markup["inline_keyboard"]
        self.assertEqual(len([r for r in rows if r[0]["callback_data"].startswith("d:")]), 5)
        nav = [b["text"] for row in rows for b in row]
        self.assertIn("下一页 »", nav)
        self.assertNotIn("« 上一页", nav)

    def test_last_page(self):
        search = StubSearch([item(i) for i in range(7)], kind="past")
        text, markup = ui.list_view(search, 5)
        self.assertIn("第 6–7 条", text)
        nav = [b["text"] for row in markup["inline_keyboard"] for b in row]
        self.assertIn("« 上一页", nav)
        self.assertNotIn("下一页 »", nav)

    def test_empty(self):
        search = StubSearch([], total=0)
        text, markup = ui.list_view(search, 0)
        self.assertIn("没有匹配", text)
        self.assertEqual(markup["inline_keyboard"][0][0]["callback_data"], "m")

    def test_callback_data_within_telegram_limit(self):
        search = StubSearch([item(i) for i in range(5)])
        _, markup = ui.list_view(search, 0)
        for row in markup["inline_keyboard"]:
            for button in row:
                if "callback_data" in button:
                    self.assertLessEqual(len(button["callback_data"].encode()), 64)


class DetailViewTest(unittest.TestCase):
    def detail(self, **overrides):
        base = {
            "id": 295974,
            "reference_number": "KL26120582",
            "url": "https://www.bidnow.my/auction-property/x/295974",
            "auction_date": "2027-01-11",
            "auction_time": "12:00 PM",
            "auction_venue": "www.leongauctioneer.com",
            "auctioneer": "Leong Auctioneer Sdn Bhd",
            "plaintiff_assignee": "Maybank Islamic Berhad",
            "lawyer": "Tk Ooi & Nadira",
            "defendant_assignor": "Chee Mee Weng",
            "reserved_price": 518000.0,
            "market_value": 750000.0,
            "bmv_percent": 31,
            "deposit": "10%",
            "pos_url": "https://www.bidnow.my/files/a.pdf",
            "property": {
                "address": "No. C-3A-07, Residensi Xtreme Meridian, 55000 Kuala Lumpur",
                "type": "Condominium / SOHO House / Apartment",
                "state": "Kuala Lumpur",
                "tenure": "Leasehold",
                "built_up": 694.0,
                "built_up_unit": "Sq.ft",
            },
            "past_transactions": [
                {"id": 295974, "auction_date": "2027-01-11", "reserved_price": 518000.0,
                 "sold_price": None, "is_current": True, "pos_url": "u1"},
                {"id": 294397, "auction_date": "2026-12-23", "reserved_price": 575000.0,
                 "sold_price": 544600.0, "is_current": False, "pos_url": None},
            ],
        }
        base.update(overrides)
        return base

    def test_contains_key_facts(self):
        text, markup = ui.detail_view(self.detail(), "abc123", 0)
        self.assertIn("Auction #295974", text)
        self.assertIn("KL26120582", text)
        self.assertIn("RM 518,000", text)
        self.assertIn("Maybank Islamic Berhad", text)
        self.assertIn("POS: 有", text)
        self.assertIn("历史记录 共 2 条", text)
        labels = [b["text"] for row in markup["inline_keyboard"] for b in row]
        self.assertIn("📄 POS PDF", labels)
        self.assertIn("« 返回列表", labels)

    def test_escapes_html(self):
        text, _ = ui.detail_view(self.detail(lawyer="A & <B>"), "k", 0)
        self.assertIn("A &amp; &lt;B&gt;", text)

    def test_no_pos_and_no_history(self):
        text, markup = ui.detail_view(
            self.detail(pos_url=None, past_transactions=[{"id": 1, "is_current": True}]), "k", 0
        )
        self.assertIn("POS: 无", text)
        self.assertIn("历史记录: 无", text)
        self.assertEqual(markup["inline_keyboard"][0][0]["callback_data"], "p:k:295974")

    def test_direct_lookup_has_no_back_button(self):
        _, markup = ui.detail_view(self.detail(), "-", 0)
        labels = [b["text"] for row in markup["inline_keyboard"] for b in row]
        self.assertNotIn("« 返回列表", labels)


class HistoryViewTest(unittest.TestCase):
    def test_rows(self):
        detail = {
            "id": 1,
            "past_transactions": [
                {"auction_date": "2027-01-04", "reserved_price": 240000.0,
                 "sold_price": None, "bmv_percent": 0, "is_current": True, "pos_url": "u"},
                {"auction_date": "2026-08-13", "reserved_price": 216000.0,
                 "sold_price": 210000.0, "bmv_percent": 10, "is_current": False, "pos_url": None},
            ],
        }
        text, markup = ui.history_view(detail, "k", 0)
        self.assertIn("成交 RM 210,000", text)
        self.assertIn("→", text)
        self.assertEqual(markup["inline_keyboard"][0][0]["callback_data"], "d:k:1:0")


class HistoryStatsTest(unittest.TestCase):
    detail = {
        "id": 103,
        "past_transactions": [
            {"id": 103, "auction_date": "2027-01-04", "reserved_price": 240000.0, "sold_price": None, "is_current": True},
            {"id": 102, "auction_date": "2026-08-13", "reserved_price": 216000.0, "sold_price": 210000.0, "is_current": False},
            {"id": 101, "auction_date": "2026-01-29", "reserved_price": 240000.0, "sold_price": None, "is_current": False},
        ],
    }

    def test_counts_and_prices(self):
        stats = ui.history_stats(self.detail)
        self.assertEqual(stats["rounds"], 3)
        self.assertEqual(stats["sold"], 1)
        self.assertEqual(stats["current"], 240000.0)
        self.assertEqual(stats["lowest"], 216000.0)
        self.assertEqual(stats["lowest_date"], "2026-08-13")
        self.assertEqual(stats["highest"], 240000.0)
        self.assertEqual(stats["first_date"], "2026-01-29")
        self.assertEqual(stats["last_date"], "2027-01-04")

    def test_empty(self):
        stats = ui.history_stats({"id": 1, "past_transactions": []})
        self.assertEqual(stats["rounds"], 0)
        self.assertIsNone(stats["lowest"])

    def test_summary_lines(self):
        text, _ = ui.history_view(self.detail, "k", 0)
        self.assertIn("共 <b>3 轮</b>", text)
        self.assertIn("有成交记录 1 轮 · 无成交记录 2 轮", text)
        self.assertIn("最低 RM 216,000（2026-08-13）", text)
        self.assertIn("比当前低 11%", text)

    def test_lowest_round_button(self):
        _, markup = ui.history_view(self.detail, "k", 12)
        first = markup["inline_keyboard"][0][0]
        self.assertIn("最低", first["text"])
        self.assertEqual(first["callback_data"], "d:k:102:12")

    def test_no_lowest_button_when_viewing_that_round(self):
        detail = {**self.detail, "id": 102}
        _, markup = ui.history_view(detail, "k", 0)
        texts = [b["text"] for row in markup["inline_keyboard"] for b in row]
        self.assertFalse(any("最低" in text for text in texts))

    def test_no_history_message(self):
        text, _ = ui.history_view({"id": 1, "past_transactions": []}, "k", 0)
        self.assertIn("没有历史拍卖记录", text)


class FilterViewTest(unittest.TestCase):
    def test_marks_kind_and_prices(self):
        text, markup = ui.filter_view("past", {"price_min": 200000, "price_max": 500000}, [], [])
        self.assertIn("已结束拍卖", text)
        self.assertIn("RM200k–500k", text)
        labels = [b["text"] for row in markup["inline_keyboard"] for b in row]
        self.assertIn("✅ 已结束", labels)
        self.assertIn("✅ 查看结果", labels)

    def test_option_view_checks_current(self):
        options = [("Melaka", "f:s:0", "Melaka"), ("Penang", "f:s:1", "Penang")]
        text, markup = ui.option_view("📍 选择州属", options, "Penang")
        labels = [b["text"] for row in markup["inline_keyboard"] for b in row]
        self.assertIn("✅ Penang", labels)
        self.assertIn("Melaka", labels)
        self.assertEqual(markup["inline_keyboard"][-1][0]["callback_data"], "f")


if __name__ == "__main__":
    unittest.main()


class AlertViewTest(unittest.TestCase):
    def alert(self, kind, item, **extra):
        base = {"type": kind, "item": item}
        base.update(extra)
        return base

    def test_price_drop_line(self):
        item = {"id": 11, "reserved_price": 518000.0, "auction_date": "2027-01-11",
                "auction_time": "12:00 PM", "state": "Kuala Lumpur",
                "address": "Residensi Xtreme Meridian", "previous_rounds": 4}
        text, markup = ui.alert_view(
            "mont kiara", [self.alert("price_drop", item, old_price=575000.0, relisted=True)]
        )
        self.assertIn("RM 575,000 → RM 518,000", text)
        self.assertIn("-10%", text)
        self.assertIn("重新挂出", text)
        self.assertIn("第 5 次拍卖", text)
        self.assertEqual(markup["inline_keyboard"][0][0]["callback_data"], "d:-:11:0")

    def test_ordering_and_badge(self):
        cheap = {"id": 1, "reserved_price": 100000.0, "auction_date": "2027-01-01"}
        fresh = {"id": 2, "reserved_price": 200000.0, "auction_date": "2027-01-02"}
        text, _ = ui.alert_view(
            "x",
            [self.alert("new", fresh), self.alert("price_drop", cheap, old_price=150000.0)],
        )
        self.assertIn("🔻1 🆕1", text)
        self.assertLess(text.index("🔻"), text.index("🆕"))

    def test_truncates_long_batches(self):
        alerts = [
            self.alert("new", {"id": i, "reserved_price": 1000.0 * i, "auction_date": "2027-01-01"})
            for i in range(1, ui.ALERT_LIMIT + 4)
        ]
        text, markup = ui.alert_view("x", alerts)
        self.assertIn(f"还有 {len(alerts) - ui.ALERT_LIMIT} 条", text)
        self.assertEqual(len(markup["inline_keyboard"]), ui.ALERT_LIMIT + 1)


class WatchListViewTest(unittest.TestCase):
    def test_empty(self):
        text, markup = ui.watch_list_view([])
        self.assertIn("还没有关注", text)
        self.assertEqual(markup["inline_keyboard"][0][0]["callback_data"], "m")

    def test_entries_and_delete_buttons(self):
        watch = type("W", (), {"id": "abc123", "kind": "active", "last_check": None})()
        text, markup = ui.watch_list_view([(watch, "Mont Kiara")])
        self.assertIn("我的关注（1）", text)
        self.assertIn("Mont Kiara", text)
        self.assertIn("未检查", text)
        self.assertEqual(markup["inline_keyboard"][0][0]["callback_data"], "w:del:abc123")

    def test_added_message(self):
        text = ui.watch_added_view("Mont Kiara", 24)
        self.assertIn("Mont Kiara", text)
        self.assertIn("24 条", text)
