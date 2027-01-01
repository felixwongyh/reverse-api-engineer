import pathlib
import tempfile
import unittest

from elelong_cli.tg.watch import Watcher


class FakeClient:
    def __init__(self, pages):
        self.pages = pages
        self.calls = []

    def search(self, page=1, page_size=20, **filters):
        self.calls.append({"page": page, "page_size": page_size, "filters": filters})
        auctions = self.pages[min(page - 1, len(self.pages) - 1)]
        return {"auctions": auctions, "total": len(auctions), "page": page,
                "page_size": page_size, "last_page": len(self.pages)}


def auction(row_id, price):
    return {"id": row_id, "reserved_price": price, "case_number": f"BA-{row_id}"}


class WatchTest(unittest.TestCase):
    def test_add_primes_seen(self):
        client = FakeClient([[auction(1, 100.0)]])
        watcher = Watcher(client)
        watch = watcher.add(chat_id=7, filters={"address": "cheras"})
        self.assertEqual(watch.seen, {"1": 100.0})
        self.assertEqual(watcher.check(watch), [])

    def test_new_listing_reported(self):
        client = FakeClient([[auction(1, 100.0)]])
        watcher = Watcher(client)
        watch = watcher.add(chat_id=7, filters={})
        client.pages = [[auction(1, 100.0), auction(2, 200.0)]]
        events = watcher.check(watch)
        self.assertEqual([e["kind"] for e in events], ["new"])
        self.assertEqual(events[0]["auction"]["id"], 2)

    def test_price_drop_reported(self):
        client = FakeClient([[auction(1, 100.0)]])
        watcher = Watcher(client)
        watch = watcher.add(chat_id=7, filters={})
        client.pages = [[auction(1, 80.0)]]
        events = watcher.check(watch)
        self.assertEqual(events[0]["kind"], "drop")
        self.assertEqual(events[0]["old"], 100.0)
        self.assertEqual(watch.seen["1"], 80.0)

    def test_price_rise_is_silent(self):
        client = FakeClient([[auction(1, 100.0)]])
        watcher = Watcher(client)
        watch = watcher.add(chat_id=7, filters={})
        client.pages = [[auction(1, 120.0)]]
        self.assertEqual(watcher.check(watch), [])

    def test_remove_checks_owner(self):
        watcher = Watcher(FakeClient([[auction(1, 1.0)]]))
        watch = watcher.add(chat_id=7, filters={})
        self.assertFalse(watcher.remove(8, watch.key))
        self.assertTrue(watcher.remove(7, watch.key))

    def test_persistence_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "watches.json"
            client = FakeClient([[auction(1, 100.0)]])
            watcher = Watcher(client, path=path)
            watch = watcher.add(chat_id=7, filters={"state": "16"})
            again = Watcher(client, path=path)
            self.assertEqual(list(again.watches), [watch.key])
            self.assertEqual(again.watches[watch.key].seen, {"1": 100.0})
            self.assertEqual(again.watches[watch.key].filters, {"state": "16"})

    def test_broken_watch_does_not_stop_others(self):
        class Flaky(FakeClient):
            def search(self, page=1, page_size=20, **filters):
                if filters.get("address") == "bad":
                    raise RuntimeError("site down")
                return super().search(page=page, page_size=page_size, **filters)

        client = Flaky([[auction(1, 1.0)]])
        watcher = Watcher(client)
        bad = watcher.add(chat_id=1, filters={"address": "bad"})
        self.assertFalse(bad.primed)
        watcher.add(chat_id=2, filters={"address": "good"})
        client.pages = [[auction(1, 1.0), auction(2, 2.0)]]
        updates = watcher.check_all()
        self.assertEqual(len(updates), 1)
        self.assertEqual(updates[0][0].chat_id, 2)


if __name__ == "__main__":
    unittest.main()
