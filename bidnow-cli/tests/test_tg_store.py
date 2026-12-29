import unittest

from bidnow_cli.tg.store import Search, SearchStore


class StubClient:
    """Serves fixed listing pages so paging logic can be tested offline."""

    def __init__(self, pages: dict[int, dict]):
        self.pages = pages
        self.calls: list[int] = []

    def search(self, kind: str, page: int = 1, **filters):
        self.calls.append(page)
        return self.pages.get(page, {"items": [], "total": 0, "last_page": page})


def page(items: list[int], total: int, last_page: int) -> dict:
    return {
        "items": [{"id": value} for value in items],
        "total": total,
        "last_page": last_page,
    }


class SearchTest(unittest.TestCase):
    def test_ensure_fetches_only_when_needed(self):
        client = StubClient({1: page(list(range(1, 13)), total=16, last_page=2),
                             2: page(list(range(13, 17)), total=16, last_page=2)})
        search = Search(key="k", kind="active", filters={}, client=client)

        self.assertEqual(len(search.ensure(5)), 12)
        self.assertEqual(client.calls, [1])

        self.assertEqual(len(search.ensure(16)), 16)
        self.assertEqual(client.calls, [1, 2])
        self.assertTrue(search.done)

        search.ensure(40)
        self.assertEqual(client.calls, [1, 2])

    def test_stops_on_empty_page(self):
        client = StubClient({1: page([1, 2], total=2, last_page=5)})
        search = Search(key="k", kind="past", filters={}, client=client)
        search.ensure(10)
        self.assertTrue(search.done)

    def test_store_returns_same_search_and_expires(self):
        client = StubClient({1: page([1], total=1, last_page=1)})
        store = SearchStore(ttl=0.01)
        search = store.create("active", {"state": "Melaka"}, client)
        self.assertIs(store.get(search.key), search)
        self.assertEqual(search.filters, {"state": "Melaka"})

        search.created -= 1
        self.assertIsNone(store.get(search.key))

    def test_store_prunes_old_entries(self):
        client = StubClient({1: page([1], total=1, last_page=1)})
        store = SearchStore(ttl=60, max_entries=2)
        first = store.create("active", {}, client)
        first.created -= 100
        store.create("active", {}, client)
        store.create("active", {}, client)
        self.assertIsNone(store.get(first.key))


if __name__ == "__main__":
    unittest.main()
