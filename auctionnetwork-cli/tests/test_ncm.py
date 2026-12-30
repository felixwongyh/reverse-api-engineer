import contextlib
import datetime as dt
import io
import json
import unittest
from pathlib import Path

from auctionnetwork_cli import cli
from auctionnetwork_cli.http import HttpError
from auctionnetwork_cli.ncm import (
    BASE,
    NcmClient,
    SiteBlocked,
    _queries,
    parse_card,
    parse_date,
    parse_listing,
    parse_time,
    search_url,
)

FIXTURES = Path(__file__).parent / "fixtures"
MYT = dt.timezone(dt.timedelta(hours=8))
NOW = dt.datetime(2026, 7, 16, 10, 0, tzinfo=MYT)


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def listing() -> str:
    return fixture("ncm-listing.html")


class FakeHttp:
    def __init__(self, page: str | None = None, error: Exception | None = None) -> None:
        self.page = listing() if page is None else page
        self.error = error
        self.calls: list[tuple] = []

    def get(self, url, params=None):
        self.calls.append((url, {k: v for k, v in (params or {}).items() if v is not None}))
        if self.error:
            raise self.error
        return self.page

    def get_bytes(self, url, params=None):
        raise AssertionError(f"ncm must not download {url}")


class ParseCardTest(unittest.TestCase):
    def setUp(self):
        self.items = parse_listing(listing(), now=NOW)["items"]
        self.by_id = {item["id"]: item for item in self.items}

    def test_twelve_cards_and_page_count(self):
        self.assertEqual(len(self.items), 12)
        self.assertEqual(parse_listing(listing(), now=NOW)["total_pages"], 557)

    def test_card_fields(self):
        card = self.by_id["133619"]
        self.assertEqual(card["title"], "3 Storey Semi Detached House")
        self.assertEqual(card["area_name"], "Laman Seri, Shah Alam, Selangor")
        self.assertEqual(card["address"], "Jalan Memanah 13/55F, Seksyen 13, 40100 Shah Alam, Selangor")
        self.assertEqual(card["area_kind"], "Land Area")
        self.assertEqual(card["area"], 6857.0)
        self.assertEqual(card["area_unit"], "sq.ft")
        self.assertEqual(card["psf_price"], "RM259 psf")
        self.assertEqual(card["reserve_price"], 1782000.0)
        self.assertEqual(card["previous_price"], 2200000.0)
        self.assertTrue(card["has_document"])
        self.assertEqual(card["auction_time"], "09:00")
        self.assertEqual(card["auction_label"], "To be auctioned today at 9:00 AM")
        self.assertEqual(card["url"], f"{BASE}/property/133619/Seksyen-13-Shah-Alam-Selangor")
        self.assertEqual(card["slug"], "Seksyen-13-Shah-Alam-Selangor")
        self.assertTrue(card["photo"].endswith(".png"))

    def test_tenure_badge_and_rooms(self):
        self.assertEqual(self.by_id["133245"]["tenure"], "Freehold")
        self.assertIsNone(self.by_id["133619"]["tenure"])
        self.assertEqual(self.by_id["133794"]["rooms"], ["3"])

    def test_cards_without_a_price_cut_have_no_previous_price(self):
        self.assertIsNone(self.by_id["133245"]["previous_price"])
        self.assertIsNone(self.by_id["134309"]["previous_price"])

    def test_landmarks_are_kept(self):
        self.assertEqual(
            self.by_id["133619"]["landmarks"],
            ["4 min to Giant Hypermarket Shah Alam Stadium", "5 min to AEON Mall Shah Alam"],
        )

    def test_card_without_url_is_skipped(self):
        self.assertIsNone(parse_card("<article><p>nothing</p></article>"))

    def test_empty_page(self):
        self.assertEqual(parse_listing("<html><body>nothing</body></html>"), {"items": [], "total_pages": None})


class WhenTest(unittest.TestCase):
    def test_relative_wording_is_resolved_in_myt(self):
        self.assertEqual(parse_date("To be auctioned today at 9:00 AM", NOW), "2026-07-16")
        self.assertEqual(parse_date("To be auctioned tomorrow at 2:30 PM", NOW), "2026-07-17")

    def test_absolute_wording(self):
        self.assertEqual(parse_date("To be auctioned on 6 January 2027 at 10:00 AM", NOW), "2027-01-06")
        self.assertEqual(parse_date("To be auctioned 12 Jan 2027, 9:30 AM", NOW), "2027-01-12")
        self.assertEqual(parse_date("To be auctioned on 06/01/2027 at 11:00 AM", NOW), "2027-01-06")

    def test_unparseable_wording_keeps_only_the_label(self):
        self.assertIsNone(parse_date("To be auctioned (TBC)", NOW))
        self.assertIsNone(parse_date(None, NOW))

    def test_time(self):
        self.assertEqual(parse_time("today at 9:00 AM"), "09:00")
        self.assertEqual(parse_time("today at 2:30 PM"), "14:30")
        self.assertEqual(parse_time("12:00 PM"), "12:00")
        self.assertEqual(parse_time("12:15 AM"), "00:15")
        self.assertIsNone(parse_time("no time here"))


class ClientTest(unittest.TestCase):
    def test_listing_requests_the_property_page(self):
        http = FakeHttp()
        client = NcmClient(http=http)
        data = client.listing()
        self.assertEqual(len(data["items"]), 12)
        self.assertEqual(http.calls[0][0], f"{BASE}/property/")
        self.assertEqual(http.calls[0][1], {})

    def test_keyword_goes_to_the_search_route(self):
        http = FakeHttp()
        NcmClient(http=http).listing(keyword="Puchong", page=2)
        self.assertEqual(http.calls[0][0], f"{BASE}/property/search")
        self.assertEqual(http.calls[0][1], {"keyword": "Puchong", "page": 2})

    def test_state_and_type_pass_through(self):
        http = FakeHttp()
        NcmClient(http=http).listing(keyword="Puchong", state="Selangor", prop_type=1)
        self.assertEqual(http.calls[0][1], {"keyword": "Puchong", "state": "Selangor", "prop_type": 1})

    def test_find_scores_against_the_cards(self):
        client = NcmClient(http=FakeHttp())
        matches = client.find("Taman Mutiara Indah, Jalan Mutiara Indah 2/8, 47160 Puchong, Selangor")
        self.assertEqual([match["ref"] for match in matches], ["NCM-134260"])
        self.assertEqual(matches[0]["score"], 1.0)
        self.assertEqual(matches[0]["reserve_price"], 454000.0)
        self.assertEqual(matches[0]["detail"]["previous_price"], 870000.0)

    def test_find_rejects_a_different_street(self):
        client = NcmClient(http=FakeHttp())
        self.assertEqual(client.find("Somewhere else, Jalan Nusaputra 1/2E, 47100 Puchong"), [])

    def test_find_without_an_address_makes_no_request(self):
        http = FakeHttp()
        self.assertEqual(NcmClient(http=http).find(None), [])
        self.assertEqual(http.calls, [])

    def test_find_can_rank_a_saved_page(self):
        http = FakeHttp(error=AssertionError("must not fetch"))
        client = NcmClient(http=http)
        matches = client.find("Pangsapuri Laguna Biru, Jalan Tasik Biru 17, Kundang, 48050 Rawang", html=listing())
        self.assertEqual([match["ref"] for match in matches], ["NCM-134267"])

    def test_cloudflare_block_becomes_a_readable_error(self):
        http = FakeHttp(error=HttpError("HTTP 403 for https://www.ngchanmau.com/property/"))
        with self.assertRaises(SiteBlocked) as caught:
            NcmClient(http=http).listing()
        self.assertIn("Cloudflare", str(caught.exception))
        self.assertIn("--html", str(caught.exception))

    def test_block_page_served_with_200_is_detected(self):
        blocked = "<html><title>Attention Required! | Cloudflare</title><h1>Sorry, you have been blocked</h1></html>"
        with self.assertRaises(SiteBlocked):
            NcmClient(http=FakeHttp(page=blocked)).listing()

    def test_other_http_errors_pass_through(self):
        http = FakeHttp(error=HttpError("HTTP 500 for x"))
        with self.assertRaises(HttpError):
            NcmClient(http=http).listing()


class QueryTest(unittest.TestCase):
    def test_queries_start_with_the_street_then_the_full_address(self):
        queries = _queries("Unit No. 17-28, Suria Jaya, Jalan Padang Jawa, Seksyen 16, 40200 Shah Alam, Selangor")
        self.assertEqual(queries[0], "Padang Jawa")
        self.assertIn("Suria", queries)

    def test_queries_drop_containers_and_duplicates(self):
        queries = _queries("UNIT B-1-2, Block A, Taman Sri Hijau, 56100 Kuala Lumpur")
        self.assertNotIn("UNIT", queries)
        self.assertEqual(len(queries), len({query.lower() for query in queries}))

    def test_search_url(self):
        self.assertEqual(
            search_url("Puchong", state="Selangor", prop_type=1),
            f"{BASE}/property/search?keyword=Puchong&state=Selangor&prop_type=1",
        )


class CliTest(unittest.TestCase):
    def run_cli(self, argv, client, an_client=None):
        out, err = io.StringIO(), io.StringIO()
        original_ncm, original_client = cli.make_ncm, cli.make_client
        cli.make_ncm = lambda args: client
        if an_client is not None:
            cli.make_client = lambda args: an_client
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(argv)
        finally:
            cli.make_ncm, cli.make_client = original_ncm, original_client
        return code, out.getvalue(), err.getvalue()

    def client(self):
        return NcmClient(http=FakeHttp())

    def test_list_renders_the_cards(self):
        code, out, _err = self.run_cli(["ncm", "list", "--html", str(FIXTURES / "ncm-listing.html")], self.client())
        self.assertEqual(code, 0)
        self.assertIn("133619", out)
        self.assertIn("1,782,000", out)
        self.assertIn("2,200,000", out)
        self.assertIn("page 1 of 557", out)

    def test_list_max_price(self):
        code, out, _err = self.run_cli(
            ["ncm", "list", "--html", str(FIXTURES / "ncm-listing.html"), "--max-price", "200000"], self.client()
        )
        self.assertEqual(code, 0)
        self.assertIn("133904", out)
        self.assertNotIn("133619", out)

    def test_list_json(self):
        code, out, _err = self.run_cli(
            ["ncm", "list", "--html", str(FIXTURES / "ncm-listing.html"), "--json"], self.client()
        )
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["total_pages"], 557)
        self.assertEqual(payload["items"][0]["id"], "133245")

    def test_find(self):
        class FakeAuctionNetwork:
            def detail(self, target):
                return {
                    "address": "Pangsapuri Laguna Biru, Jalan Tasik Biru 17, Kundang, 48050 Rawang",
                    "auction_date": "2027-01-08",
                    "auction_time": "11:00",
                    "reserved_price": 135000.0,
                }

        code, out, _err = self.run_cli(
            ["ncm", "find", "227984", "--html", str(FIXTURES / "ncm-listing.html")],
            self.client(),
            an_client=FakeAuctionNetwork(),
        )
        self.assertEqual(code, 0)
        self.assertIn("NCM-134267", out)
        self.assertIn("原 RM 190,000", out)
        self.assertIn("有 POS", out)

    def test_find_without_a_match(self):
        class FakeAuctionNetwork:
            def detail(self, target):
                return {"address": "Somewhere else, Jalan Nusaputra 1/2E, 47100 Puchong"}

        code, _out, err = self.run_cli(
            ["ncm", "find", "227984", "--html", str(FIXTURES / "ncm-listing.html")],
            self.client(),
            an_client=FakeAuctionNetwork(),
        )
        self.assertEqual(code, 1)
        self.assertIn("没匹配到", err)

    def test_no_subcommand_prints_usage(self):
        code, _out, err = self.run_cli(["ncm"], self.client())
        self.assertEqual(code, 2)
        self.assertIn("usage: auction ncm", err)


if __name__ == "__main__":
    unittest.main()
