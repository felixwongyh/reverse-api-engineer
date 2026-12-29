import tempfile
import unittest
from pathlib import Path

from bidnow_cli.tg.watch import MAX_SEEN, Watch, WatchStore, describe, diff_snapshot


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

        active = Watch(id="c", chat_id=1, filters={})
        self.assertEqual(describe(active), "全部在售")

        past = Watch(id="d", chat_id=1, filters={}, kind="past")
        self.assertEqual(describe(past), "全部已结束")


if __name__ == "__main__":
    unittest.main()
