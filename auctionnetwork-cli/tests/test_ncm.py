import contextlib
import datetime as dt
import io
import json
import tempfile
import unittest
from pathlib import Path

from auctionnetwork_cli import cli
from auctionnetwork_cli.http import HttpError
from auctionnetwork_cli.ncm import (
    BASE,
    NcmClient,
    SiteBlocked,
    _queries,
    detail_url,
    parse_card,
    parse_date,
    parse_detail,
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


def detail() -> str:
    return fixture("ncm-detail.html")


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


class ParseDetailTest(unittest.TestCase):
    def setUp(self):
        self.detail = parse_detail(detail())

    def test_json_ld_carries_the_core_fields(self):
        self.assertEqual(self.detail["id"], "155336")
        self.assertEqual(self.detail["slug"], "Suria-Residence-Cheras-Selangor")
        self.assertEqual(self.detail["name"], "Suria Residence, Cheras, Selangor")
        self.assertEqual(self.detail["title"], "Apartment")
        self.assertEqual(
            self.detail["address"],
            "Suria Residence, Jalan Residence, Bandar Mahkota Cheras, 43200 Cheras, Selangor",
        )
        self.assertEqual(self.detail["reserve_price"], 261000.0)
        self.assertEqual(self.detail["auction_date"], "2026-12-31")
        self.assertEqual(self.detail["auction_time"], "09:30")
        self.assertEqual(self.detail["posted"], "2026-12-04T10:43:56+08:00")

    def test_label_grid_adds_deposit_and_venue(self):
        self.assertEqual(self.detail["deposit"], "10% of Reserve Price")
        self.assertEqual(self.detail["venue"], "Hulu Langat Land Office")
        self.assertIn("Bangunan Sultan Hisamuddin Alam Shah", self.detail["venue_address"])
        self.assertEqual(self.detail["auction_date_label"], "31st December 2026, Thursday")
        self.assertEqual(self.detail["auction_label"], "tomorrow at 9:30 AM")

    def test_badges(self):
        self.assertEqual(self.detail["bedrooms"], "3+1")
        self.assertEqual(self.detail["bathrooms"], "2")
        self.assertEqual(self.detail["tenure"], "Freehold")
        self.assertEqual(self.detail["psf_price"], "RM247 psf")
        self.assertEqual(self.detail["area"], 1055)
        self.assertEqual(self.detail["area_unit"], "sq.ft")
        self.assertEqual(self.detail["area_kind"], "Built Up")

    def test_anonymous_save_is_not_a_member_view(self):
        self.assertFalse(self.detail["member_view"])

    def test_login_only_parties_stay_empty(self):
        self.assertIsNone(self.detail["plaintiff"])
        self.assertIsNone(self.detail["defendant"])
        self.assertEqual(self.detail["gated"], ["Defendant / Assignor", "Plaintiff / Assignee"])

    def test_pos_is_a_request_form_not_a_file(self):
        self.assertTrue(self.detail["pos_request"])
        self.assertIsNone(self.detail.get("pos_url"))

    def test_quick_facts_and_register_link(self):
        self.assertEqual(self.detail["quick_facts"]["Developer"], "Cheras Hong Soon Development Sdn. Bhd.")
        self.assertEqual(self.detail["quick_facts"]["Total Units"], "144")
        self.assertEqual(self.detail["register_url"], f"{BASE}/reg-to-bid/155336")

    def test_empty_page_degrades_quietly(self):
        empty = parse_detail("<html><body>nothing</body></html>")
        self.assertIsNone(empty["reserve_price"])
        self.assertIsNone(empty["auction_date"])
        self.assertEqual(empty["gated"], [])
        self.assertFalse(empty["pos_request"])

    def test_detail_url(self):
        self.assertEqual(
            detail_url("155336/Suria-Residence-Cheras-Selangor"),
            f"{BASE}/property/155336/Suria-Residence-Cheras-Selangor",
        )
        self.assertEqual(detail_url("155336"), f"{BASE}/property/155336")
        self.assertEqual(detail_url(f"{BASE}/property/1/x"), f"{BASE}/property/1/x")


MEMBER_VIEW = """<html><head>
<script type="application/ld+json">
{"@context":"https://schema.org","@type":"RealEstateListing","name":"Demo Walk-Up",
 "url":"https://www.ngchanmau.com/property/9/Demo-Walk-Up",
 "mainEntity":{"floorSize":{"value":900,"unitCode":"FTK"}},
 "offers":{"price":300000}}
</script></head><body>
<p class="text-[#535353]">Reference No.</p><p class="font-semibold text-[#414141]">PTC1</p>
<p class="text-[#535353]">Plaintiff / Assignee</p><p class="font-semibold text-[#414141]">Some Bank Berhad</p>
<p class="text-[#535353]">Defendant / Assignor</p><p class="font-semibold text-[#414141]">Someone</p>
<p class="text-[#535353]">Address</p><p class="font-semibold text-[#414141]">Unit No. B-1-2, Jalan A, 43200 Cheras</p>
</body></html>"""


class MemberViewTest(unittest.TestCase):
    def setUp(self):
        self.detail = parse_detail(MEMBER_VIEW)

    def test_signed_in_save_is_detected(self):
        self.assertTrue(self.detail["member_view"])
        self.assertEqual(self.detail["gated"], [])

    def test_member_fields_are_read_by_default(self):
        self.assertTrue(self.detail["member_fields"])
        self.assertEqual(self.detail["plaintiff"], "Some Bank Berhad")
        self.assertEqual(self.detail["defendant"], "Someone")
        self.assertEqual(self.detail["reference"], "PTC1")
        self.assertEqual(self.detail["unit_address"], "Unit No. B-1-2, Jalan A, 43200 Cheras")

    def test_address_stays_public(self):
        self.assertEqual(self.detail["address"], "Jalan A, 43200 Cheras")

    def test_public_fields_still_parse(self):
        self.assertEqual(self.detail["reserve_price"], 300000.0)
        self.assertEqual(self.detail["area"], 900)

    def test_opt_out_drops_the_member_fields(self):
        parsed = parse_detail(MEMBER_VIEW, include_member=False)
        self.assertFalse(parsed["member_fields"])
        self.assertIsNone(parsed["plaintiff"])
        self.assertIsNone(parsed["defendant"])
        self.assertIsNone(parsed["reference"])
        self.assertIsNone(parsed["unit_address"])

    def test_anonymous_page_has_no_member_fields_either_way(self):
        for include in (True, False):
            parsed = parse_detail(detail(), include_member=include)
            self.assertFalse(parsed["member_view"])
            self.assertIsNone(parsed["plaintiff"])
            self.assertIsNone(parsed["reference"])


class DetailClientTest(unittest.TestCase):
    def test_detail_fetches_the_property_page(self):
        http = FakeHttp(page=detail())
        data = NcmClient(http=http).detail("155336/Suria-Residence-Cheras-Selangor")
        self.assertEqual(http.calls[0][0], f"{BASE}/property/155336/Suria-Residence-Cheras-Selangor")
        self.assertEqual(data["reserve_price"], 261000.0)

    def test_detail_blocked_becomes_site_blocked(self):
        http = FakeHttp(error=HttpError("HTTP 403 for x"))
        with self.assertRaises(SiteBlocked):
            NcmClient(http=http).detail("155336")

    def test_find_can_attach_details(self):
        class TwoPages:
            def __init__(self):
                self.calls = []

            def get(self, url, params=None):
                self.calls.append(url)
                return detail() if "/property/1" in url and "/search" not in url else listing()

        client = NcmClient(http=TwoPages())
        matches = client.find(
            "Pangsapuri Laguna Biru, Jalan Tasik Biru 17, Kundang, 48050 Rawang",
            with_detail=True,
        )
        self.assertEqual(matches[0]["detail"]["venue"], "Hulu Langat Land Office")
        self.assertEqual(matches[0]["detail"]["deposit"], "10% of Reserve Price")

    def test_detail_failure_keeps_the_card_match(self):
        class DetailFails:
            def get(self, url, params=None):
                if "/search" in url or url.rstrip("/").endswith("/property"):
                    return listing()
                raise HttpError("HTTP 500 for detail")

        client = NcmClient(http=DetailFails())
        matches = client.find(
            "Pangsapuri Laguna Biru, Jalan Tasik Biru 17, Kundang, 48050 Rawang",
            with_detail=True,
        )
        self.assertEqual(matches[0]["ref"], "NCM-134267")
        self.assertNotIn("venue", matches[0]["detail"])


class CliDetailTest(unittest.TestCase):
    def run_cli(self, argv, client):
        out, err = io.StringIO(), io.StringIO()
        original = cli.make_ncm
        cli.make_ncm = lambda args: client
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(argv)
        finally:
            cli.make_ncm = original
        return code, out.getvalue(), err.getvalue()

    def client(self):
        return NcmClient(http=FakeHttp(page=detail()))

    def test_show_prints_the_lot(self):
        code, out, _err = self.run_cli(
            ["ncm", "show", "155336/Suria-Residence-Cheras-Selangor", "--html", str(FIXTURES / "ncm-detail.html")],
            self.client(),
        )
        self.assertEqual(code, 0)
        self.assertIn("Suria Residence, Cheras, Selangor", out)
        self.assertIn("2026-12-31 09:30", out)
        self.assertIn("RM 261,000", out)
        self.assertIn("10% of Reserve Price", out)
        self.assertIn("Hulu Langat Land Office", out)
        self.assertIn("🔒", out)
        self.assertIn("Cheras Hong Soon Development", out)

    def test_show_json(self):
        code, out, _err = self.run_cli(
            ["ncm", "show", "155336", "--html", str(FIXTURES / "ncm-detail.html"), "--json"],
            self.client(),
        )
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["id"], "155336")
        self.assertEqual(payload["reserve_price"], 261000.0)

    def test_show_reads_member_fields_and_can_skip_them(self):
        with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, encoding="utf-8") as handle:
            handle.write(MEMBER_VIEW)
            path = handle.name
        try:
            _code, out, _err = self.run_cli(["ncm", "show", "9", "--html", path], self.client())
            self.assertIn("银行/原告 Some Bank Berhad", out)
            self.assertIn("参考号 PTC1", out)
            self.assertIn("门牌 Unit No. B-1-2", out)

            _code, public, _err = self.run_cli(["ncm", "show", "9", "--html", path, "--no-member"], self.client())
            self.assertNotIn("Some Bank Berhad", public)
            self.assertIn("--no-member", public)
        finally:
            Path(path).unlink()

    def test_cookie_reaches_the_http_client(self):
        parser = cli.build_parser()
        args = parser.parse_args(["ncm", "show", "155336", "--cookie", "laravel_session=abc"])
        client = cli.make_ncm(args)
        self.assertEqual(client.http._cookie, "laravel_session=abc")

        args = parser.parse_args(["ncm", "list"])
        self.assertIsNone(cli.make_ncm(args).http._cookie or None)

    def test_usage_mentions_show(self):
        code, _out, err = self.run_cli(["ncm"], self.client())
        self.assertEqual(code, 2)
        self.assertIn("list,show,find", err)


class ParseDetailFixtureTest(unittest.TestCase):
    def test_detail_fixture_is_the_saved_page(self):
        html = detail()
        self.assertIn("Suria-Residence-Cheras-Selangor", html)
        self.assertIn("RealEstateListing", html)
        self.assertIn("pos-request", html)


if __name__ == "__main__":
    unittest.main()
