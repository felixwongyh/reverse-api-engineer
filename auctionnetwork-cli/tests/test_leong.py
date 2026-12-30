import contextlib
import io
import unittest
from pathlib import Path

from auctionnetwork_cli import cli
from auctionnetwork_cli.client import NotFound
from auctionnetwork_cli.leong import (
    LeongClient,
    normalize_date,
    parse_auctions,
    parse_list,
    pos_request_url,
    property_id,
    property_type_id,
    state_id,
)

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class FakeHttp:
    def __init__(self, pages=None):
        self.calls = []
        self.pages = pages or {}

    def get(self, url, params=None):
        self.calls.append((url, params))
        for suffix, body in self.pages.items():
            if url.endswith(suffix):
                return body
        raise FileNotFoundError(url)


class ParseListTest(unittest.TestCase):
    def test_cards(self):
        result = parse_list(fixture("leong-list.html"))
        self.assertEqual(result["total"], 71)
        self.assertEqual([item["ref"] for item in result["items"]], ["13106", "14523", "14691"])
        first = result["items"][0]
        self.assertEqual(first["address"], "DEMO 1, Bandar Bukit Puchong, 47120 Puchong, Selangor")
        self.assertEqual(first["property_type"], "APARTMENT")
        self.assertEqual(first["reserve_price"], 450000.0)
        self.assertEqual(first["built_up"], "879 square feet")
        self.assertEqual(first["auction_date"], "2026-12-31")
        self.assertEqual(first["bank_ref"], "Y/101/22")
        self.assertEqual(first["lot"], "1")
        self.assertEqual(first["pos_request"], "https://leongauctioneer.com/PosRequests/Create/13106")

    def test_empty(self):
        result = parse_list("<html><body>nothing</body></html>")
        self.assertEqual(result["items"], [])
        self.assertIsNone(result["total"])


class AuctionsTest(unittest.TestCase):
    def test_schedule(self):
        auctions = parse_auctions(fixture("leong-auctions.json"))
        self.assertEqual([a["ref"] for a in auctions], ["324", "480", "1608"])
        self.assertEqual(auctions[0]["auction_date"], "2027-01-04")
        self.assertIn("HONG LEONG", auctions[0]["bank"])
        self.assertIn("auctionId=324", auctions[0]["list_url"])

    def test_bad_payload(self):
        self.assertEqual(parse_auctions("{}"), [])


class HelperTest(unittest.TestCase):
    def test_ids(self):
        self.assertEqual(property_id("14691"), "14691")
        self.assertEqual(property_id("/property-for-auction/Details/14691-no-6-jalan"), "14691")
        self.assertIsNone(property_id("demo"))

    def test_dates(self):
        self.assertEqual(normalize_date("31 Dec 2026 (Thursday)"), "2026-12-31")
        self.assertEqual(normalize_date("4 Jan 2027"), "2027-01-04")
        self.assertIsNone(normalize_date("next week"))

    def test_filter_names(self):
        self.assertEqual(state_id("Selangor"), 10)
        self.assertEqual(state_id("kuala lumpur"), 14)
        self.assertEqual(state_id(10), 10)
        self.assertEqual(state_id("33"), "33")
        self.assertIsNone(state_id(None))
        self.assertEqual(property_type_id("Terrace"), 17)
        self.assertEqual(property_type_id("apartment"), 19)
        self.assertIsNone(property_type_id(""))

    def test_pos_request_url(self):
        self.assertEqual(pos_request_url("14691"), "https://leongauctioneer.com/PosRequests/Create/14691")


class ClientTest(unittest.TestCase):
    def client(self, **pages):
        return LeongClient(http=FakeHttp(pages))

    def test_listing_params(self):
        http = FakeHttp({"/property-for-auction/IndexLink": fixture("leong-list.html")})
        LeongClient(http=http).listing(page=2, state=state_id("Selangor"), type="expired")
        url, params = http.calls[-1]
        self.assertEqual(url, "https://leongauctioneer.com/property-for-auction/IndexLink")
        self.assertEqual(params, {"page": 2, "state": 10, "type": 23})

    def test_iter_tags_status(self):
        client = self.client(**{"/property-for-auction/IndexLink": fixture("leong-list.html")})
        items = list(client.iter_listings())
        self.assertEqual(len(items), 3)
        self.assertTrue(all(item["status"] == "active" for item in items))

    def test_show_and_unknown(self):
        client = self.client(**{"/property-for-auction/IndexLink": fixture("leong-list.html")})
        self.assertEqual(client.show("14691")["bank_ref"], "e-HC/195/26/KLHC/HLBB")
        with self.assertRaises(NotFound):
            client.show("999")
        with self.assertRaises(NotFound):
            client.show("not-an-id")

    def test_find_scores_address(self):
        client = self.client(**{"/property-for-auction/IndexLink": fixture("leong-list.html")})
        matches = client.find("7-1, 7, Lorong Haji Taib 5, Plaza GM, 50350, Kuala Lumpur", limit=1)
        self.assertEqual([entry["ref"] for entry in matches], ["14691"])
        self.assertGreaterEqual(matches[0]["score"], 0.9)
        self.assertEqual(client.find("somewhere else entirely", limit=1), [])

    def test_find_can_include_expired(self):
        http = FakeHttp({"/property-for-auction/IndexLink": fixture("leong-list.html")})
        client = LeongClient(http=http)
        client.find("DEMO 1, Bandar Bukit Puchong, 47120 Puchong", limit=1, include_expired=True)
        types = [params.get("type") for _url, params in http.calls]
        self.assertIn(22, types)
        self.assertIn(23, types)

    def test_pos_request_is_a_link_not_a_download(self):
        payload = LeongClient(http=FakeHttp()).pos_request("14691")
        self.assertEqual(payload["request_url"], "https://leongauctioneer.com/PosRequests/Create/14691")


class CliTest(unittest.TestCase):
    def run_cli(self, argv, client):
        args = cli.build_parser().parse_args(argv)
        out = io.StringIO()
        original = cli.make_leong
        cli.make_leong = lambda _args: client
        try:
            with contextlib.redirect_stdout(out):
                code = cli.cmd_leong(args)
        finally:
            cli.make_leong = original
        return code, out.getvalue()

    def client(self):
        return LeongClient(http=FakeHttp({"/property-for-auction/IndexLink": fixture("leong-list.html")}))

    def test_list(self):
        code, out = self.run_cli(["leong", "list", "--state", "Selangor"], self.client())
        self.assertEqual(code, 0)
        self.assertIn("14691", out)
        self.assertIn("2,200,000", out)
        self.assertIn("of 71 listings", out)

    def test_auctions(self):
        client = LeongClient(http=FakeHttp({"/Listing/GetMyAuctionData": fixture("leong-auctions.json")}))
        code, out = self.run_cli(["leong", "auctions"], client)
        self.assertEqual(code, 0)
        self.assertIn("2027-01-04", out)
        self.assertIn("HONG LEONG", out)

    def test_show(self):
        code, out = self.run_cli(["leong", "show", "14691"], self.client())
        self.assertEqual(code, 0)
        self.assertIn("e-HC/195/26/KLHC/HLBB", out)
        self.assertIn("PosRequests/Create/14691", out)

    def test_pos_points_at_the_request_form(self):
        code, out = self.run_cli(["leong", "pos", "14691"], self.client())
        self.assertEqual(code, 0)
        self.assertIn("does not publish the POS", out)
        self.assertIn("PosRequests/Create/14691", out)

    def test_no_subcommand(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["leong"]), 2)

    def test_show_failure_is_reported(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code, _ = self.run_cli(["leong", "show", "999"], self.client())
        self.assertEqual(code, 1)
        self.assertIn("error:", err.getvalue())
