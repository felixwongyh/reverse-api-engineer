import tempfile
import unittest
from pathlib import Path

from lelongtips_cli.tg import watch


class ParseWatchArgsTest(unittest.TestCase):
    def test_state_and_price(self):
        filters, kind, error = watch.parse_watch_args("state=Selangor max=300000")
        self.assertIsNone(error)
        self.assertEqual(kind, "active")
        self.assertEqual(filters, {"state": "Selangor", "max_price": 300000.0})

    def test_keyword_tail(self):
        filters, _, error = watch.parse_watch_args("type=Flat Ampang Jaya")
        self.assertIsNone(error)
        self.assertEqual(filters["property_type"], "Flat")
        self.assertEqual(filters["keyword"], "Ampang Jaya")

    def test_bare_keyword(self):
        filters, _, _ = watch.parse_watch_args("Seri Kembangan")
        self.assertEqual(filters, {"keyword": "Seri Kembangan"})

    def test_past_status(self):
        _, kind, error = watch.parse_watch_args("status=past state=Perak")
        self.assertIsNone(error)
        self.assertEqual(kind, "past")

    def test_bad_status(self):
        _, _, error = watch.parse_watch_args("status=whatever")
        self.assertTrue(error)

    def test_bad_number(self):
        _, _, error = watch.parse_watch_args("max=cheap")
        self.assertTrue(error)

    def test_inverted_range(self):
        _, _, error = watch.parse_watch_args("min=500000 max=100000")
        self.assertTrue(error)

    def test_empty(self):
        filters, kind, error = watch.parse_watch_args("")
        self.assertEqual((filters, kind, error), ({}, "active", None))


def item(listing_id, price=200000.0, date="2027-01-05"):
    return {"id": listing_id, "price": price, "auction_date": date}


class DiffTest(unittest.TestCase):
    def test_new_listing(self):
        alerts, seen = watch.diff_snapshot({}, [item("1")])
        self.assertEqual([a["type"] for a in alerts], ["new"])
        self.assertEqual(seen["1"], {"price": 200000.0, "date": "2027-01-05"})

    def test_price_drop(self):
        alerts, _ = watch.diff_snapshot({"1": {"price": 250000.0, "date": "2027-01-05"}}, [item("1", 200000.0)])
        self.assertEqual(alerts[0]["type"], "price_drop")
        self.assertEqual(alerts[0]["old_price"], 250000.0)

    def test_rescheduled(self):
        alerts, _ = watch.diff_snapshot({"1": {"price": 200000.0, "date": "2027-01-05"}}, [item("1", date="2027-02-11")])
        self.assertEqual(alerts[0]["type"], "rescheduled")
        self.assertEqual(alerts[0]["old_date"], "2027-01-05")

    def test_no_change(self):
        alerts, _ = watch.diff_snapshot({"1": {"price": 200000.0, "date": "2027-01-05"}}, [item("1")])
        self.assertEqual(alerts, [])

    def test_items_without_id_ignored(self):
        alerts, seen = watch.diff_snapshot({}, [{"price": 1.0}])
        self.assertEqual((alerts, seen), ([], {}))


class WatchStoreTest(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "watches.json"
        self.store = watch.WatchStore(self.path)

    def test_add_and_persist(self):
        created = self.store.add(42, {"state": "Selangor"}, kind="past")
        self.assertEqual(len(created.id), 4)
        reloaded = watch.WatchStore(self.path)
        self.assertEqual(reloaded.get(created.id).filters, {"state": "Selangor"})
        self.assertEqual(reloaded.get(created.id).kind, "past")

    def test_remove(self):
        created = self.store.add(42, {})
        self.assertTrue(self.store.remove(created.id))
        self.assertFalse(self.store.remove(created.id))

    def test_for_chat(self):
        self.store.add(1, {})
        self.store.add(2, {})
        self.assertEqual(len(self.store.for_chat(1)), 1)

    def test_describe(self):
        created = self.store.add(1, {"state": "Selangor", "min_price": 100000.0, "max_price": 300000.0})
        label = watch.describe(created)
        self.assertIn("Selangor", label)
        self.assertIn("RM100,000", label)


if __name__ == "__main__":
    unittest.main()
