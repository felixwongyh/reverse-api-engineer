import pathlib
import unittest

from lelongtips_cli import client as api

FIXTURES = pathlib.Path(__file__).parent / "fixtures"


class FakeHttp:
    def __init__(self, html: str):
        self.html = html
        self.calls = []

    def get(self, url, params=None):
        self.calls.append((url, params))
        return self.html


class SearchParamsTest(unittest.TestCase):
    def setUp(self):
        self.http = FakeHttp((FIXTURES / "search.html").read_text(encoding="utf-8"))
        self.client = api.LelongTipsClient(http=self.http)

    def test_defaults(self):
        result = self.client.search()
        url, params = self.http.calls[-1]
        self.assertTrue(url.endswith("/search/"))
        self.assertEqual(params["page"], 1)
        self.assertEqual(params["listing_status"], "upcoming")
        self.assertEqual(len(result["items"]), 2)

    def test_filters(self):
        self.client.search(
            state="Selangor",
            property_type=["Flat", 3],
            min_price=100000,
            max_price=300000,
            sort="bmv",
            page=2,
        )
        _, params = self.http.calls[-1]
        self.assertEqual(params["state"], "Selangor")
        self.assertEqual(params["property_type[]"], [2, 3])
        self.assertEqual(params["min_price"], 100000)
        self.assertEqual(params["max_price"], 300000)
        self.assertEqual(params["sort"], "bmv")
        self.assertEqual(params["page"], 2)

    def test_past_kind(self):
        self.client.search(kind="past")
        _, params = self.http.calls[-1]
        self.assertEqual(params["listing_status"], "past")

    def test_blank_filters_dropped(self):
        self.client.search(keyword="", min_price=None, bank="")
        _, params = self.http.calls[-1]
        self.assertNotIn("keyword", params)
        self.assertNotIn("min_price", params)
        self.assertNotIn("bank", params)


class ResolveTest(unittest.TestCase):
    def test_states(self):
        self.assertEqual(api.resolve_state("selangor"), "Selangor")
        self.assertEqual(api.resolve_state("KL"), "Kuala Lumpur")
        self.assertEqual(api.resolve_state("kl_sel"), "kl_sel")
        with self.assertRaises(ValueError):
            api.resolve_state("Singapore")

    def test_types(self):
        self.assertEqual(api.resolve_type("Flat"), 2)
        self.assertEqual(api.resolve_type("3"), 3)
        self.assertEqual(api.resolve_type("terrace"), 3)
        self.assertEqual(api.resolve_type("land"), 8)
        with self.assertRaises(ValueError):
            api.resolve_type("castle")


class DetailUrlTest(unittest.TestCase):
    def test_url_passthrough(self):
        url = "https://www.lelongtips.com.my/property/ABC/Lelong-Auction-Condo"
        self.assertEqual(api.detail_url(url), url)

    def test_token(self):
        self.assertEqual(api.detail_url("ABC=="), "https://www.lelongtips.com.my/property/ABC==")

    def test_numeric_id_rejected(self):
        with self.assertRaises(ValueError):
            api.detail_url("921696")


if __name__ == "__main__":
    unittest.main()
