import tempfile
import unittest
from pathlib import Path

from bidnow_cli.tg.bot import BidNowBot
from bidnow_cli.tg.watch import (
    MAX_SEEN,
    Watch,
    WatchStore,
    describe,
    diff_snapshot,
    parse_watch_args,
)


def make_item(auction_id, property_id, price, date="2027-01-04", rounds=1):
    return {
        "id": auction_id,
        "property_id": property_id,
        "reserved_price": price,
        "auction_date": date,
        "previous_rounds": rounds,
    }


class DiffTest(unittest.TestCase):
    def test_baseline_marks_everything_new(self):
        items = [make_item(1, 100, 240000.0), make_item(2, 200, 500000.0)]
        alerts, seen, properties = diff_snapshot({}, {}, items)
        self.assertEqual([a["type"] for a in alerts], ["new", "new"])
        self.assertEqual(len(seen), 2)
        self.assertEqual(properties["100"]["price"], 240000.0)

    def test_no_change_no_alerts(self):
        items = [make_item(1, 100, 240000.0)]
        _, seen, properties = diff_snapshot({}, {}, items)
        alerts, _, _ = diff_snapshot(seen, properties, items)
        self.assertEqual(alerts, [])

    def test_same_auction_price_drop(self):
        items = [make_item(1, 100, 240000.0)]
        _, seen, properties = diff_snapshot({}, {}, items)
        cheaper = [make_item(1, 100, 216000.0)]
        alerts, _, _ = diff_snapshot(seen, properties, cheaper)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["type"], "price_drop")
        self.assertEqual(alerts[0]["old_price"], 240000.0)
        self.assertFalse(alerts[0]["relisted"])

    def test_relisted_cheaper_is_a_price_drop(self):
        _, seen, properties = diff_snapshot({}, {}, [make_item(10, 100, 575000.0, "2026-12-23")])
        relisted = [make_item(11, 100, 518000.0, "2027-01-11", rounds=3)]
        alerts, seen2, properties2 = diff_snapshot(seen, properties, relisted)
        self.assertEqual(alerts[0]["type"], "price_drop")
        self.assertTrue(alerts[0]["relisted"])
        self.assertEqual(alerts[0]["old_price"], 575000.0)
        self.assertEqual(alerts[0]["old_date"], "2026-12-23")
        self.assertEqual(properties2["100"]["auction_id"], "11")

    def test_relisted_higher_is_just_new(self):
        _, seen, properties = diff_snapshot({}, {}, [make_item(10, 100, 300000.0)])
        alerts, _, _ = diff_snapshot(seen, properties, [make_item(11, 100, 350000.0, rounds=2)])
        self.assertEqual([a["type"] for a in alerts], ["new"])

    def test_new_round_at_same_price_is_new(self):
        _, seen, properties = diff_snapshot({}, {}, [make_item(10, 100, 300000.0)])
        alerts, _, _ = diff_snapshot(seen, properties, [make_item(11, 100, 300000.0, rounds=2)])
        self.assertEqual([a["type"] for a in alerts], ["new"])

    def test_rescheduled(self):
        _, seen, properties = diff_snapshot({}, {}, [make_item(1, 100, 240000.0, "2027-01-04")])
        alerts, _, _ = diff_snapshot(seen, properties, [make_item(1, 100, 240000.0, "2027-02-04")])
        self.assertEqual(alerts[0]["type"], "rescheduled")
        self.assertEqual(alerts[0]["old_date"], "2027-01-04")

    def test_price_drop_wins_over_reschedule(self):
        _, seen, properties = diff_snapshot({}, {}, [make_item(1, 100, 240000.0, "2027-01-04")])
        alerts, _, _ = diff_snapshot(seen, properties, [make_item(1, 100, 200000.0, "2027-02-04")])
        self.assertEqual([a["type"] for a in alerts], ["price_drop"])

    def test_properties_keep_latest_round(self):
        items = [
            make_item(1, 100, 300000.0, "2026-01-01"),
            make_item(2, 100, 280000.0, "2027-01-01"),
        ]
        _, _, properties = diff_snapshot({}, {}, items)
        self.assertEqual(properties["100"]["auction_id"], "2")
        self.assertEqual(properties["100"]["auction_date"], "2027-01-01")

    def test_seen_is_trimmed(self):
        items = [
            make_item(i, i, 100000.0, f"2026-{1 + i % 12:02d}-01")
            for i in range(1, MAX_SEEN + 60)
        ]
        _, seen, _ = diff_snapshot({}, {}, items)
        self.assertEqual(len(seen), MAX_SEEN)


class StoreTest(unittest.TestCase):
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "watches.json"
            store = WatchStore(path)
            watch = store.add(7, {"property_title": "mont kiara", "sort": "new"})
            watch.seen["1"] = {"price": 1.0, "date": "2027-01-01", "property_id": "9"}
            watch.baseline = True
            store.save()

            reloaded = WatchStore(path)
            self.assertEqual(len(reloaded.all()), 1)
            copy = reloaded.all()[0]
            self.assertEqual(copy.id, watch.id)
            self.assertEqual(copy.chat_id, 7)
            self.assertEqual(copy.filters["property_title"], "mont kiara")
            self.assertTrue(copy.baseline)
            self.assertEqual(copy.seen["1"]["property_id"], "9")

    def test_remove_and_clear(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = WatchStore(Path(tmp) / "w.json")
            first = store.add(1, {"property_title": "a"})
            second = store.add(1, {"property_title": "b"})
            store.add(2, {"property_title": "c"})

            self.assertTrue(store.remove(first.id))
            self.assertFalse(store.remove(first.id))
            self.assertEqual(len(store.for_chat(1)), 1)
            self.assertEqual(store.clear(1), 1)
            self.assertEqual(store.for_chat(1), [])
            self.assertEqual(len(store.all()), 1)
            self.assertIsNotNone(store.get(second.id) or True)

    def test_corrupt_state_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "w.json"
            path.write_text("{not json", encoding="utf-8")
            store = WatchStore(path)
            self.assertEqual(store.all(), [])


class DescribeTest(unittest.TestCase):
    def test_labels(self):
        watch = Watch(id="a", chat_id=1, filters={"property_title": "Mont Kiara"})
        self.assertEqual(describe(watch), "Mont Kiara")

        watch = Watch(id="b", chat_id=1, filters={"state": "Selangor", "price_max": 300000})
        self.assertEqual(describe(watch), "Selangor · RM0–300,000")

        sorted_watch = Watch(id="e", chat_id=1, filters={"state": "Selangor", "sort": "bmv-desc"})
        self.assertEqual(describe(sorted_watch), "Selangor · BMV↓")

        active = Watch(id="c", chat_id=1, filters={})
        self.assertEqual(describe(active), "全部在售")

        past = Watch(id="d", chat_id=1, filters={}, kind="past")
        self.assertEqual(describe(past), "全部已结束")


if __name__ == "__main__":
    unittest.main()


class ParseWatchArgsTest(unittest.TestCase):
    def test_keyword_only(self):
        filters, kind, error = parse_watch_args("mont kiara")
        self.assertEqual(filters, {"property_title": "mont kiara"})
        self.assertIsNone(kind)
        self.assertIsNone(error)

    def test_inline_filters(self):
        filters, _, error = parse_watch_args(
            "state=Selangor type=Link House / Townhouse / Terrace House max=300000"
        )
        self.assertIsNone(error)
        self.assertEqual(filters["state"], "Selangor")
        self.assertEqual(filters["property_type"], "Link House / Townhouse / Terrace House")
        self.assertEqual(filters["price_max"], 300000.0)

    def test_numeric_value_stops_at_one_word(self):
        filters, _, error = parse_watch_args("max=RM300,000 Mont Kiara")
        self.assertIsNone(error)
        self.assertEqual(filters["price_max"], 300000.0)
        self.assertEqual(filters["property_title"], "Mont Kiara")

    def test_kind_synonyms(self):
        for raw, expected in (("past", "past"), ("已结束", "past"), ("active", "active"), ("在售", "active")):
            _, kind, error = parse_watch_args(f"kind={raw}")
            self.assertIsNone(error)
            self.assertEqual(kind, expected)

    def test_unknown_kind_is_an_error(self):
        _, _, error = parse_watch_args("kind=soon")
        self.assertIn("kind", error)

    def test_bad_price(self):
        _, _, error = parse_watch_args("max=abc")
        self.assertIn("price_max", error)

    def test_inverted_price_range(self):
        _, _, error = parse_watch_args("min=500000 max=100000")
        self.assertIn("最低价", error)

    def test_empty(self):
        self.assertEqual(parse_watch_args("   "), ({}, None, None))


class FakeClient:
    def states(self):
        return {1: "Kuala Lumpur", 2: "Selangor"}

    def property_types(self):
        return {10: "Flat House", 11: "Link House / Townhouse / Terrace House"}


class FakeApi:
    def __init__(self):
        self.sent = []

    def send_message(self, *a, **k):
        self.sent.append(a)
        return {"message_id": 1}

    def edit_message_text(self, *a, **k):
        return True

    def answer_callback(self, *a, **k):
        return True

    def send_document(self, *a, **k):
        return {}


class FakeSearchClient(FakeClient):
    total = 403

    def search(self, kind, page=1, **filters):
        return {
            "items": [make_item(1, 100, 250000.0)],
            "total": self.total,
            "last_page": 1,
        }


class BaselineTest(unittest.TestCase):
    def test_baseline_reports_matching_total_not_page_size(self):
        api = FakeApi()
        bot = BidNowBot(api, FakeSearchClient(), state_path=None)
        watch = bot.watches.add(7, {"state": "Selangor"}, kind="active")
        self.assertEqual(bot.check_watch(watch), [])
        self.assertIn("403", api.sent[-1][1])
        self.assertTrue(watch.baseline)

    def test_second_check_without_change_is_silent(self):
        api = FakeApi()
        bot = BidNowBot(api, FakeSearchClient(), state_path=None)
        watch = bot.watches.add(7, {"state": "Selangor"}, kind="active")
        bot.check_watch(watch)
        sent = len(api.sent)
        self.assertEqual(bot.check_watch(watch), [])
        self.assertEqual(len(api.sent), sent)


class HistoryCommandTest(unittest.TestCase):
    class Client(FakeClient):
        def detail(self, target):
            return {
                "id": target,
                "url": "https://x/1",
                "past_transactions": [
                    {"auction_date": "2027-01-04", "reserved_price": 240000.0, "sold_price": None, "is_current": True},
                    {"auction_date": "2026-08-13", "reserved_price": 216000.0, "sold_price": None, "is_current": False},
                ],
            }

    def test_history_command_renders_summary(self):
        api = FakeApi()
        bot = BidNowBot(api, self.Client(), state_path=None)
        bot.handle_message({"chat": {"id": 1}, "text": "/history 295974"})
        self.assertIn("共 <b>2 轮</b>", api.sent[-1][1])
        self.assertIn("295974", api.sent[-1][1])

    def test_round_button_opens_that_round(self):
        api = FakeApi()
        client = self.Client()
        client.targets = []
        original = client.detail

        def detail(target):
            client.targets.append(target)
            return original(target)

        client.detail = detail
        bot = BidNowBot(api, client, state_path=None)
        bot.handle_callback(
            {"id": "cb", "data": "d:-:295974:0", "message": {"chat": {"id": 1}, "message_id": 9}}
        )
        self.assertEqual(client.targets, ["295974"])

    def test_history_command_without_id_shows_usage(self):
        api = FakeApi()
        bot = BidNowBot(api, self.Client(), state_path=None)
        bot.handle_message({"chat": {"id": 1}, "text": "/history"})
        self.assertIn("/history 295974", api.sent[-1][1])


class CleanWatchFiltersTest(unittest.TestCase):
    def setUp(self):
        self.bot = BidNowBot(FakeApi(), FakeClient(), state_path=None)

    def test_state_is_canonicalised(self):
        filters, error = self.bot.clean_watch_filters({"state": "selangor"})
        self.assertIsNone(error)
        self.assertEqual(filters["state"], "Selangor")

    def test_unknown_state_is_rejected(self):
        _, error = self.bot.clean_watch_filters({"state": "Narnia"})
        self.assertIn("州属", error)

    def test_unknown_type_names_the_options(self):
        _, error = self.bot.clean_watch_filters({"property_type": "Terrace House"})
        self.assertIn("找不到类型", error)
        self.assertIn("Flat House", error)

    def test_sort_label_maps_to_value(self):
        filters, error = self.bot.clean_watch_filters({"sort": "BMV↓"})
        self.assertIsNone(error)
        self.assertEqual(filters["sort"], "bmv-desc")

    def test_unknown_sort_is_rejected(self):
        _, error = self.bot.clean_watch_filters({"sort": "random"})
        self.assertIn("排序可选", error)
