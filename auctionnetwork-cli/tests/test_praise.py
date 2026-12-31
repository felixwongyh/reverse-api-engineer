import contextlib
import io
import json
import unittest
from pathlib import Path

from auctionnetwork_cli import cli
from auctionnetwork_cli.client import NotFound
from auctionnetwork_cli.praise import (
    AUCTION_PATH,
    BASE,
    COS_PATH,
    EVENTS_PATH,
    PraiseClient,
    _clock,
    login_page,
    parse_auction,
    parse_cos,
    parse_datetime,
    parse_events,
)

FIXTURES = Path(__file__).parent / "fixtures"
RHB_REF = "RHB-270105-1430"
AMB_REF = "AMB-270106-1100"
AN_ADDRESS = "RPR Matang Malihah II, Off Jalan Batu Kawa-Matang, 93050 Kuching, Sarawak"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


COS_PAGE = """
<ul>
  <li> RHB BANK : <a href="https://cdn.test/RHB-COS.pdf" target="_blank">[ Click to view file ]</a> </li>
  <li> MAYBANK : <a href="https://cdn.test/Maybank-COS.pdf" target="_blank">[ Click to view file ]</a> </li>
  <li> MAYBANK : <a href="https://cdn.test/Maybank-COS.pdf" target="_blank">[ Click to view file ]</a> </li>
  <li> Not a bank link </li>
</ul>
"""

LOGIN_PAGE = """
<form method="POST" action="/login">
  <input name="email">
  <input type="password" name="password">
  <a href="/password/reset">Forgot Your Password?</a>
</form>
"""

AUCTION_PAGE = """
<div class="card">
  <h4>Lot 12 · RPR Matang Malihah II</h4>
  <table>
    <tr><th>Reserve Price</th><td>RM 300,000.00</td></tr>
    <tr><th>Bank</th><td>AmBank (M) Berhad</td></tr>
  </table>
  <dl>
    <dt>Lot No.</dt><dd>12</dd>
  </dl>
  <div class="small font-weight-bolder">Solicitor</div>
  <div class="bg-light">Messrs Foo &amp; Co</div>
  <a href="https://cdn.test/pos-1279.pdf">Proclamation of Sale</a>
  <a href="/properties/98765">View lot page</a>
  <script>var x = 1;</script>
</div>
"""


class FakeHttp:
    """Serves the captured events page; anything else must be declared."""

    def __init__(self, page: str | None = None, pages: dict | None = None) -> None:
        self.calls: list[tuple] = []
        self.page = fixture("praise-events.html") if page is None else page
        self.pages = pages or {}

    def get(self, url, params=None):
        self.calls.append((url, dict(params or {})))
        if url in self.pages:
            return self.pages[url]
        if url != f"{BASE}{EVENTS_PATH}":
            raise NotFound(f"refusing to fetch {url} (not allowed by robots.txt)")
        return self.page

    def get_bytes(self, url, params=None):
        raise AssertionError(f"praise must never download {url}")


class HelpersTest(unittest.TestCase):
    def test_parse_datetime(self):
        self.assertEqual(parse_datetime("Wed, Jan 6, 2027 11:00 AM"), ("2027-01-06", "11:00", "Wed"))
        self.assertEqual(parse_datetime("Tue, Jan 5, 2027 2:30 PM"), ("2027-01-05", "14:30", "Tue"))
        self.assertEqual(parse_datetime("Mon, Dec 7, 2026 12:05 PM"), ("2026-12-07", "12:05", "Mon"))
        self.assertEqual(parse_datetime("Sun, Feb 7, 2027 12:30 AM"), ("2027-02-07", "00:30", "Sun"))

    def test_parse_datetime_handles_junk(self):
        self.assertEqual(parse_datetime(None), (None, None, None))
        self.assertEqual(parse_datetime("next tuesday"), (None, None, None))
        self.assertEqual(parse_datetime("Mon, Foo 7, 2027 10:00 AM"), (None, None, None))

    def test_clock(self):
        self.assertEqual(_clock("14:30"), 870)
        self.assertEqual(_clock("09:05"), 545)
        self.assertIsNone(_clock(""))
        self.assertIsNone(_clock(None))


class ParseEventsTest(unittest.TestCase):
    def setUp(self):
        self.data = parse_events(fixture("praise-events.html"))

    def test_every_card_is_read(self):
        self.assertEqual(self.data["count"], 4)
        self.assertEqual([event["ref"] for event in self.data["events"]], [
            "V-261230-1400", "V-270102-1000", RHB_REF, AMB_REF,
        ])

    def test_property_event_fields(self):
        amb = [event for event in self.data["events"] if event["ref"] == AMB_REF][0]
        self.assertEqual(amb["kind"], "property")
        self.assertEqual(amb["event_type"], "Property Auction Event")
        self.assertEqual(amb["date"], "2027-01-06")
        self.assertEqual(amb["time"], "11:00")
        self.assertEqual(amb["weekday"], "Wed")
        self.assertEqual(amb["lots"], 11)
        self.assertTrue(amb["ebidding"])
        self.assertEqual(amb["bank_code"], "AMB")
        self.assertEqual(amb["bank"], "AmBank (M) Berhad")
        self.assertEqual(amb["event_id"], "1279")
        self.assertEqual(amb["url"], f"{BASE}/events/1279")
        self.assertIn("ONLINE BIDDING ONLY", amb["venue"])

    def test_second_property_event(self):
        rhb = [event for event in self.data["events"] if event["ref"] == RHB_REF][0]
        self.assertEqual(rhb["date"], "2027-01-05")
        self.assertEqual(rhb["time"], "14:30")
        self.assertEqual(rhb["lots"], 2)
        self.assertEqual(rhb["bank"], "RHB Bank Berhad")
        self.assertEqual(rhb["event_id"], "1278")

    def test_vehicle_events_are_kept_separate(self):
        vehicles = [event for event in self.data["events"] if event["kind"] == "vehicle"]
        self.assertEqual(len(vehicles), 2)
        self.assertEqual([event["lots"] for event in vehicles], [44, 217])
        self.assertIsNone(vehicles[0]["bank_code"])
        self.assertIsNone(vehicles[0]["bank"])

    def test_empty_page(self):
        self.assertEqual(parse_events("<html><body>nothing</body></html>"), {"events": [], "count": 0})

    def test_a_card_without_the_fields_is_skipped(self):
        page = '<div class="card border-secondary shadow my-3"><div class="card-header">oops</div></div>'
        self.assertEqual(parse_events(page)["count"], 0)


class ClientTest(unittest.TestCase):
    def setUp(self):
        self.http = FakeHttp()
        self.client = PraiseClient(http=self.http)

    def test_only_the_events_page_is_requested(self):
        self.client.events()
        self.assertEqual([url for url, _params in self.http.calls], [f"{BASE}{EVENTS_PATH}"])

    def test_events_are_cached_between_calls(self):
        self.client.events()
        self.client.events()
        self.assertEqual(len(self.http.calls), 1)

    def test_refresh_refetches(self):
        self.client.events()
        self.client.events(refresh=True)
        self.assertEqual(len(self.http.calls), 2)

    def test_property_and_vehicle_views(self):
        self.assertEqual([event["ref"] for event in self.client.properties()], [RHB_REF, AMB_REF])
        self.assertEqual(len(self.client.vehicles()), 2)

    def test_event_by_reference_is_case_insensitive(self):
        self.assertEqual(self.client.event("amb-270106-1100")["ref"], AMB_REF)

    def test_event_by_page_id(self):
        self.assertEqual(self.client.event("1278")["ref"], RHB_REF)

    def test_unknown_event_lists_what_is_on(self):
        with self.assertRaises(NotFound) as caught:
            self.client.event("MBB-270101-1000")
        self.assertIn(AMB_REF, str(caught.exception))

    def test_match_on_same_date_and_time(self):
        matches = self.client.match("2027-01-06", "11:00")
        self.assertEqual([entry["ref"] for entry in matches], [AMB_REF])
        self.assertEqual(matches[0]["score"], 1.0)
        self.assertEqual(matches[0]["detail"]["lots"], 11)

    def test_match_tolerates_a_half_hour_drift(self):
        matches = self.client.match("2027-01-05", "15:00")
        self.assertEqual(matches[0]["ref"], RHB_REF)
        self.assertEqual(matches[0]["score"], 0.9)

    def test_match_without_a_time_still_finds_the_day(self):
        matches = self.client.match("2027-01-05")
        self.assertEqual(matches[0]["ref"], RHB_REF)
        self.assertEqual(matches[0]["score"], 0.6)

    def test_match_ignores_vehicle_events_and_other_days(self):
        self.assertEqual(self.client.match("2027-01-02", "10:00"), [])
        self.assertEqual(self.client.match("2027-01-09", "11:00"), [])
        self.assertEqual(self.client.match(None, "11:00"), [])

    def test_match_respects_the_limit(self):
        self.assertEqual(len(self.client.match("2027-01-05", limit=1)), 1)

    def test_nothing_is_downloaded(self):
        self.client.events()
        self.client.match("2027-01-06", "11:00")
        self.assertEqual(len(self.http.calls), 1)


class ParseCosTest(unittest.TestCase):
    def test_rows_are_parsed_and_deduplicated(self):
        rows = parse_cos(COS_PAGE)
        self.assertEqual([row["bank"] for row in rows], ["MAYBANK", "RHB BANK"])
        self.assertEqual(rows[0]["url"], "https://cdn.test/Maybank-COS.pdf")

    def test_empty_page(self):
        self.assertEqual(parse_cos(""), [])


class LoginPageTest(unittest.TestCase):
    def test_a_guest_page_is_recognised(self):
        self.assertTrue(login_page(LOGIN_PAGE))

    def test_a_lot_page_is_not_a_login_page(self):
        self.assertFalse(login_page(AUCTION_PAGE))


class ParseAuctionTest(unittest.TestCase):
    def setUp(self):
        self.data = parse_auction(AUCTION_PAGE, {"ref": AMB_REF, "event_id": "1279"})

    def test_table_definition_list_and_bold_labels_are_all_read(self):
        self.assertEqual(self.data["fields"]["Reserve Price"], "RM 300,000.00")
        self.assertEqual(self.data["fields"]["Bank"], "AmBank (M) Berhad")
        self.assertEqual(self.data["fields"]["Lot No."], "12")
        self.assertEqual(self.data["fields"]["Solicitor"], "Messrs Foo & Co")

    def test_pdf_is_kept_as_a_link_only(self):
        self.assertEqual(
            self.data["documents"],
            [{"label": "Proclamation of Sale", "url": "https://cdn.test/pos-1279.pdf"}],
        )

    def test_lot_links_are_kept(self):
        self.assertEqual(self.data["lots"], [{"label": "View lot page", "url": "/properties/98765"}])

    def test_excerpt_drops_scripts(self):
        self.assertNotIn("var x", self.data["excerpt"])
        self.assertIn("Reserve Price", self.data["excerpt"])

    def test_event_context_is_attached(self):
        self.assertEqual(self.data["ref"], AMB_REF)
        self.assertEqual(self.data["url"], f"{BASE}{AUCTION_PATH}/1279")
        self.assertTrue(self.data["has_fields"])


class CosForTest(unittest.TestCase):
    def setUp(self):
        self.client = PraiseClient(http=FakeHttp(pages={f"{BASE}{COS_PATH}": COS_PAGE}))

    def test_bank_name(self):
        self.assertEqual(self.client.cos_for("RHB Bank Berhad")["bank"], "RHB BANK")

    def test_three_letter_code(self):
        self.assertEqual(self.client.cos_for(None, "MBB")["bank"], "MAYBANK")

    def test_bare_code_in_the_bank_slot(self):
        self.assertEqual(self.client.cos_for("MBB")["bank"], "MAYBANK")

    def test_a_bank_they_do_not_list(self):
        self.assertIsNone(self.client.cos_for("Bank Islam Malaysia Berhad", "BIMB"))

    def test_nothing_to_match(self):
        self.assertIsNone(self.client.cos_for(None))

    def test_the_page_is_fetched_once(self):
        self.client.cos_for("RHB Bank Berhad")
        self.client.cos_for("RHB Bank Berhad")
        self.assertEqual(len(self.client.http.calls), 1)


class AuctionTest(unittest.TestCase):
    def test_the_member_page_is_read(self):
        http = FakeHttp(pages={f"{BASE}{AUCTION_PATH}/1279": AUCTION_PAGE})
        client = PraiseClient(http=http)
        data = client.auction("1279")
        self.assertEqual(data["fields"]["Lot No."], "12")
        self.assertEqual(
            [url for url, _p in http.calls], [f"{BASE}{EVENTS_PATH}", f"{BASE}{AUCTION_PATH}/1279"]
        )

    def test_the_member_page_is_cached(self):
        http = FakeHttp(pages={f"{BASE}{AUCTION_PATH}/1279": AUCTION_PAGE})
        client = PraiseClient(http=http)
        client.auction("1279")
        client.auction("1279")
        self.assertEqual(len(http.calls), 2)

    def test_a_guest_is_told_about_the_login_wall(self):
        http = FakeHttp(pages={f"{BASE}{AUCTION_PATH}/1279": LOGIN_PAGE})
        with self.assertRaises(NotFound) as caught:
            PraiseClient(http=http).auction("1279")
        self.assertIn("会员", str(caught.exception))

    def test_signed_in_reflects_the_cookie(self):
        self.assertFalse(PraiseClient(http=FakeHttp()).signed_in)
        self.assertTrue(PraiseClient(cookie="praise_million_auction_house_session=x").signed_in)


class CliTest(unittest.TestCase):
    def run_cli(self, argv, client, an_client=None):
        out, err = io.StringIO(), io.StringIO()
        original_praise, original_client = cli.make_praise, cli.make_client
        cli.make_praise = lambda args: client
        if an_client is not None:
            cli.make_client = lambda args: an_client
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(argv)
        finally:
            cli.make_praise, cli.make_client = original_praise, original_client
        return code, out.getvalue(), err.getvalue()

    def client(self):
        return PraiseClient(http=FakeHttp())

    def test_events_defaults_to_property(self):
        code, out, _err = self.run_cli(["praise", "events"], self.client())
        self.assertEqual(code, 0)
        self.assertIn(RHB_REF, out)
        self.assertIn(AMB_REF, out)
        self.assertNotIn("V-261230-1400", out)
        self.assertIn("2 events", out)

    def test_events_all_types(self):
        code, out, _err = self.run_cli(["praise", "events", "--type", "all"], self.client())
        self.assertEqual(code, 0)
        self.assertIn("V-261230-1400", out)
        self.assertIn("4 events", out)

    def test_events_json(self):
        code, out, _err = self.run_cli(["praise", "events", "--json"], self.client())
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["count"], 2)
        self.assertEqual(payload["events"][0]["ref"], RHB_REF)

    def test_show_by_reference(self):
        code, out, _err = self.run_cli(["praise", "show", AMB_REF], self.client())
        self.assertEqual(code, 0)
        self.assertIn("AmBank (M) Berhad", out)
        self.assertIn("Wed, 2027-01-06 11:00", out)
        self.assertIn("robots.txt", out)

    def test_show_by_id(self):
        code, out, _err = self.run_cli(["praise", "show", "1278"], self.client())
        self.assertEqual(code, 0)
        self.assertIn(RHB_REF, out)

    def test_show_unknown_event(self):
        code, _out, err = self.run_cli(["praise", "show", "MBB-270101-1000"], self.client())
        self.assertEqual(code, 1)
        self.assertIn("no upcoming event", err)

    def cos_client(self):
        return PraiseClient(http=FakeHttp(pages={f"{BASE}{COS_PATH}": COS_PAGE}))

    def test_cos_lists_the_links(self):
        code, out, err = self.run_cli(["praise", "cos"], self.cos_client())
        self.assertEqual(code, 0)
        self.assertIn("https://cdn.test/Maybank-COS.pdf", out)
        self.assertIn("robots.txt", err)

    def test_cos_for_one_bank(self):
        code, out, _err = self.run_cli(["praise", "cos", "--bank", "MBB"], self.cos_client())
        self.assertEqual(code, 0)
        self.assertIn("MAYBANK", out)
        self.assertNotIn("RHB BANK", out)

    def test_cos_unknown_bank(self):
        code, _out, err = self.run_cli(["praise", "cos", "--bank", "Bank Islam"], self.cos_client())
        self.assertEqual(code, 1)
        self.assertIn("Conditions of Sale", err)

    def test_auction_prints_fields_and_links(self):
        client = PraiseClient(http=FakeHttp(pages={f"{BASE}{AUCTION_PATH}/1279": AUCTION_PAGE}))
        code, out, _err = self.run_cli(["praise", "auction", "1279"], client)
        self.assertEqual(code, 0)
        self.assertIn("Reserve Price: RM 300,000.00", out)
        self.assertIn("📄 Proclamation of Sale: https://cdn.test/pos-1279.pdf", out)

    def test_auction_json(self):
        client = PraiseClient(http=FakeHttp(pages={f"{BASE}{AUCTION_PATH}/1279": AUCTION_PAGE}))
        code, out, _err = self.run_cli(["praise", "auction", "1279", "--json"], client)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["fields"]["Bank"], "AmBank (M) Berhad")

    def test_no_subcommand_prints_usage(self):
        code, _out, err = self.run_cli(["praise"], self.client())
        self.assertEqual(code, 2)
        self.assertIn("usage: auction praise", err)

    def test_find(self):
        class FakeAuctionNetwork:
            def detail(self, target):
                return {"address": AN_ADDRESS, "auction_date": "2027-01-05", "auction_time": "14:30", "reserved_price": 68000.0}

        code, out, _err = self.run_cli(["praise", "find", "227984"], self.client(), an_client=FakeAuctionNetwork())
        self.assertEqual(code, 0)
        self.assertIn(RHB_REF, out)
        self.assertIn("RHB Bank Berhad", out)
        self.assertIn("RM 68,000", out)

    def test_find_json(self):
        class FakeAuctionNetwork:
            def detail(self, target):
                return {"address": AN_ADDRESS, "auction_date": "2027-01-06", "auction_time": "11:00"}

        code, out, _err = self.run_cli(
            ["praise", "find", "227984", "--json"], self.client(), an_client=FakeAuctionNetwork()
        )
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["matches"][0]["ref"], AMB_REF)

    def test_find_without_an_event_that_day(self):
        class FakeAuctionNetwork:
            def detail(self, target):
                return {"address": AN_ADDRESS, "auction_date": "2027-02-20", "auction_time": "10:00"}

        code, _out, err = self.run_cli(["praise", "find", "227984"], self.client(), an_client=FakeAuctionNetwork())
        self.assertEqual(code, 1)
        self.assertIn("没有这一天的在售场次", err)


if __name__ == "__main__":
    unittest.main()
