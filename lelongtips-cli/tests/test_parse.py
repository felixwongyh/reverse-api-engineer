import pathlib
import unittest

from lelongtips_cli import parse

FIXTURES = pathlib.Path(__file__).parent / "fixtures"


def load(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class SearchParseTest(unittest.TestCase):
    def setUp(self):
        self.result = parse.parse_search(load("search.html"), page=2)

    def test_cards(self):
        self.assertEqual(len(self.result["items"]), 2)

    def test_last_page(self):
        self.assertEqual(self.result["last_page"], 530)

    def test_total_estimate(self):
        self.assertEqual(self.result["total"], (530 - 1) * parse.PER_PAGE + 1)

    def test_card_fields(self):
        card = self.result["items"][0]
        self.assertEqual(card["id"], "921696")
        self.assertEqual(card["price"], 230900.0)
        self.assertEqual(card["auction_date"], "2027-01-05")
        self.assertEqual(card["property_type"], "Condominium")
        self.assertEqual(card["built_up"], "1,377 sq.ft")
        self.assertEqual(card["discount"], "-47%")
        self.assertTrue(card["laca"])
        self.assertTrue(card["token"])
        self.assertTrue(card["url"].startswith("https://www.lelongtips.com.my/property/"))

    def test_second_card_uses_land_area(self):
        card = self.result["items"][1]
        self.assertEqual(card["id"], "919525")
        self.assertEqual(card["property_type"], "2 Storey Terrace House")
        self.assertIsNone(card["built_up"])
        self.assertEqual(card["land_area"], "1,200 sq.ft")

    def test_prices_not_masked(self):
        self.assertFalse(self.result["masked"])


class DetailParseTest(unittest.TestCase):
    def setUp(self):
        self.detail = parse.parse_detail(load("detail.html"))

    def test_identity(self):
        self.assertEqual(self.detail["id"], "921696")
        self.assertTrue(self.detail["token"])
        self.assertEqual(self.detail["property_type"], "Condominium")

    def test_price_and_date(self):
        self.assertEqual(self.detail["price"], 230900.0)
        self.assertEqual(self.detail["auction_date"], "2027-01-05")
        self.assertEqual(self.detail["auction_time"], "10:30")

    def test_past_auction(self):
        self.assertEqual(self.detail["past_price"], 440000.0)
        self.assertEqual(self.detail["past_price_date"], "Mar 2025")
        self.assertEqual(self.detail["reduced_percent"], "-47%")
        self.assertEqual(self.detail["reduced_amount"], 209100.0)

    def test_facts(self):
        self.assertEqual(self.detail["built_up"], "1,377 sq.ft")
        self.assertEqual(self.detail["tenure"], "Leasehold")
        self.assertEqual(self.detail["tenure_expiry"], "2105-03-22")
        self.assertEqual(self.detail["deposit"], "10%")

    def test_locked_fields(self):
        self.assertIn("Solicitor", self.detail["locked_fields"])
        self.assertTrue(self.detail["pos_request_only"])


class HelpersTest(unittest.TestCase):
    def test_money(self):
        self.assertEqual(parse.money("RM230,900.00"), 230900.0)
        self.assertIsNone(parse.money("RM1,42x,xxx"))
        self.assertIsNone(parse.money(""))

    def test_masked(self):
        self.assertTrue(parse.is_masked("RM1,42x,xxx"))
        self.assertFalse(parse.is_masked("RM230,900"))

    def test_datetime(self):
        self.assertEqual(parse.parse_datetime("5th Jan 2027 (Tue), 10.30AM"), ("2027-01-05", "10:30"))
        self.assertEqual(parse.parse_datetime("22nd Dec 2026 (Tue), 3.00PM"), ("2026-12-22", "15:00"))
        self.assertEqual(parse.parse_datetime(None), (None, None))


if __name__ == "__main__":
    unittest.main()
