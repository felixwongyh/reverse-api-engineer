import tempfile
import unittest
from pathlib import Path

from auctionnetwork_cli.tg.watch import (
    MAX_SEEN,
    Watch,
    WatchStore,
    describe,
    diff_snapshot,
    parse_watch_args,
)


def item(slug, price, date="2027-01-04"):
    return {
        "slug": slug,
        "reserved_price": price,
        "auction_date": date,
        "state": "Selangor",
        "address": "Somewhere",
    }


class ParseWatchArgsTest(unittest.TestCase):
    def test_bare_keyword(self):
        filters, error = parse_watch_args("Mont Kiara")
        self.assertIsNone(error)
        self.assertEqual(filters, {"q": "Mont Kiara"})

    def test_greedy_text_values(self):
        filters, error = parse_watch_args("type=Terrace / Link / Townhouse max=300000")
        self.assertIsNone(error)
        self.assertEqual(filters["category"], "Terrace / Link / Townhouse")
        self.assertEqual(filters["max_price"], 300000.0)

    def test_trailing_keyword_after_number(self):
        filters, _ = parse_watch_args("max=300000 Selangor terrace")
        self.assertEqual(filters["max_price"], 300000.0)
        self.assertEqual(filters["q"], "Selangor terrace")

    def test_aliases(self):
        filters, _ = parse_watch_args("state=Penang kw=flat min=100000 sort=price-asc fair=270111-rajanmbb")
        self.assertEqual(filters["state"], "Penang")
        self.assertEqual(filters["q"], "flat")
        self.assertEqual(filters["min_price"], 100000.0)
        self.assertEqual(filters["sort"], "price-asc")
        self.assertEqual(filters["auction_fair"], "270111-rajanmbb")

    def test_bad_number(self):
        filters, error = parse_watch_args("max=cheap")
        self.assertEqual(filters, {})
        self.assertIn("max_price", error)

    def test_low_above_high(self):
        _, error = parse_watch_args("min=500000 max=300000")
        self.assertIsNotNone(error)

    def test_rm_and_commas(self):
        filters, _ = parse_watch_args("max=RM350,000")
        self.assertEqual(filters["max_price"], 350000.0)


class DiffTest(unittest.TestCase):
    def test_first_snapshot_marks_everything_new(self):
        alerts, seen = diff_snapshot({}, [item("a", 240000.0), item("b", 500000.0)])
        self.assertEqual([alert["type"] for alert in alerts], ["new", "new"])
        self.assertEqual(seen["a"]["price"], 240000.0)

    def test_no_change_no_alerts(self):
        _alerts, seen = diff_snapshot({}, [item("a", 240000.0)])
        alerts, _ = diff_snapshot(seen, [item("a", 240000.0)])
        self.assertEqual(alerts, [])

    def test_price_drop(self):
        _alerts, seen = diff_snapshot({}, [item("a", 240000.0)])
        alerts, _ = diff_snapshot(seen, [item("a", 216000.0)])
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["type"], "price_drop")
        self.assertEqual(alerts[0]["old_price"], 240000.0)

    def test_price_rise_is_quiet(self):
        _alerts, seen = diff_snapshot({}, [item("a", 240000.0)])
        alerts, _ = diff_snapshot(seen, [item("a", 250000.0)])
        self.assertEqual(alerts, [])

    def test_rescheduled(self):
        _alerts, seen = diff_snapshot({}, [item("a", 240000.0, "2027-01-04")])
        alerts, _ = diff_snapshot(seen, [item("a", 240000.0, "2027-02-04")])
        self.assertEqual(alerts[0]["type"], "rescheduled")
        self.assertEqual(alerts[0]["old_date"], "2027-01-04")

    def test_price_drop_wins_over_reschedule(self):
        _alerts, seen = diff_snapshot({}, [item("a", 240000.0, "2027-01-04")])
        alerts, _ = diff_snapshot(seen, [item("a", 200000.0, "2027-02-04")])
        self.assertEqual([alert["type"] for alert in alerts], ["price_drop"])

    def test_ignores_items_without_slug(self):
        alerts, seen = diff_snapshot({}, [{"reserved_price": 1.0}])
        self.assertEqual(alerts, [])
        self.assertEqual(seen, {})

    def test_trim_keeps_latest(self):
        items = [item(f"s{index}", 100000.0, f"2026-01-{index + 1:02d}") for index in range(MAX_SEEN + 10)]
        _alerts, seen = diff_snapshot({}, items)
        self.assertEqual(len(seen), MAX_SEEN)
        self.assertIn(f"s{MAX_SEEN + 9}", seen)
        self.assertNotIn("s0", seen)


class StoreTest(unittest.TestCase):
    def test_persists_and_reloads(self):
        path = Path(tempfile.mkdtemp()) / "watches.json"
        store = WatchStore(path)
        watch = store.add(42, {"q": "Klang", "max_price": 300000.0})
        watch.seen = {"a": {"price": 1.0, "date": "2027-01-01"}}
        watch.baseline = True
        store.save()

        reloaded = WatchStore(path)
        loaded = reloaded.get(watch.id)
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.chat_id, 42)
        self.assertEqual(loaded.filters, {"q": "Klang", "max_price": 300000.0})
        self.assertEqual(loaded.seen, {"a": {"price": 1.0, "date": "2027-01-01"}})
        self.assertTrue(loaded.baseline)

    def test_remove_and_clear(self):
        store = WatchStore()
        first = store.add(1, {"q": "a"})
        store.add(1, {"q": "b"})
        other = store.add(2, {"q": "c"})
        self.assertEqual(len(store.for_chat(1)), 2)
        self.assertTrue(store.remove(first.id))
        self.assertIsNone(store.get(first.id))
        self.assertEqual(store.clear(1), 1)
        self.assertEqual(store.for_chat(1), [])
        self.assertIsNotNone(store.get(other.id))

    def test_describe(self):
        watch = Watch(id="x", chat_id=1, filters={"q": "Klang", "state": "Selangor", "max_price": 300000.0})
        label = describe(watch)
        self.assertIn("Klang", label)
        self.assertIn("Selangor", label)
        self.assertIn("RM0–300,000", label)
        self.assertEqual(describe(Watch(id="y", chat_id=1)), "全部在售")


if __name__ == "__main__":
    unittest.main()
