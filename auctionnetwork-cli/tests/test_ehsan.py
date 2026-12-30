import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from auctionnetwork_cli import cli
from auctionnetwork_cli.ehsan import EhsanClient, clock, parse_list, parse_property
from auctionnetwork_cli.match import score, tokens

FIXTURES = Path(__file__).parent / "fixtures"
LIST_URL = "https://www.ehsanauctioneers.com/Page/allProperty"
PROPERTY_URL = "https://www.ehsanauctioneers.com/Page/projectDetails/MBBT3075"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class FakeHttp:
    def __init__(self, pages=None, missing=()):
        self.calls = []
        self.pages = pages or {}
        self.missing = set(missing)

    def get(self, url, params=None):
        self.calls.append(url)
        for key, body in self.pages.items():
            if url.endswith(key):
                return body
        if url in self.missing:
            raise AssertionError(f"unexpected fetch {url}")
        raise FileNotFoundError(url)


class ListParseTest(unittest.TestCase):
    def test_cards_and_pagination(self):
        result = parse_list(fixture("ehsan-list.html"))
        self.assertEqual(result["total"], 285)
        self.assertEqual(result["last_page"], 19)
        self.assertEqual([item["ref"] for item in result["items"]], ["RHB6141", "RHI1285"])
        first = result["items"][0]
        self.assertEqual(first["lot"], "Lot 18")
        self.assertEqual(first["reserve_price"], 300000.0)
        self.assertTrue(first["address"].startswith("UNIT NO. A-20-22"))
        self.assertTrue(first["url"].endswith("/Page/projectDetails/RHB6141"))

    def test_card_without_badge_or_address(self):
        page = """<div class="thumbnail thumbnail-property">
        <a href="/Page/projectDetails/MBBT3100"><img src="/upload/propertyMain/x.jpg" /></a>
        <div class="thumbnail-ratings">RM430,000 <a href="#"><div class="viewDetail">View Detail &gt;</div></a></div>
        </div>"""
        item = parse_list(page)["items"][0]
        self.assertEqual(item["ref"], "MBBT3100")
        self.assertIsNone(item["lot"])
        self.assertIsNone(item["address"])
        self.assertEqual(item["reserve_price"], 430000.0)


class PropertyParseTest(unittest.TestCase):
    def test_fields(self):
        detail = parse_property(fixture("ehsan-property.html"), PROPERTY_URL)
        self.assertEqual(detail["ref"], "MBBT3075")
        self.assertEqual(detail["bank"], "MALAYAN BANKING BERHAD / MAYBANK ISLAMIC BERHAD")
        self.assertEqual(detail["borrower"], "MOHD SYAFIQ BIN ABDUL")
        self.assertEqual(detail["auction_date"], "2027-01-27")
        self.assertEqual(detail["auction_time"], "09:00")
        self.assertEqual(detail["auction_venue"], "KUANTAN LAND OFFICE")
        self.assertEqual(detail["reserve_price"], 220000.0)
        self.assertEqual(detail["size"], 1195.0)
        self.assertEqual(detail["state"], "Pahang")
        self.assertEqual(detail["pos"], "on-request")
        self.assertEqual(len(detail["photos"]), 1)
        self.assertIn("/upload/propertyMain/", detail["photos"][0])

    def test_clock(self):
        self.assertEqual(clock("9:00 am"), "09:00")
        self.assertEqual(clock("2.30PM"), "14:30")
        self.assertEqual(clock("12:00 pm"), "12:00")
        self.assertIsNone(clock(None))

    def test_missing_fields_stay_absent(self):
        detail = parse_property("<h1 class='title'>X</h1>", PROPERTY_URL)
        self.assertNotIn("bank", detail)
        self.assertIsNone(detail["auction_time"])


class MatchTest(unittest.TestCase):
    def test_tokens_keep_postcode(self):
        self.assertIn("PC43300", tokens("Jalan Karunmas 10, 43300 Seri Kembangan"))

    def test_identical_address_scores_one(self):
        address = "Residensi Bukit Tiara, Jalan Karunmas 10, 43300 Seri Kembangan, Selangor"
        self.assertEqual(score(address, address.upper()), 1.0)

    def test_unrelated_address_scores_zero(self):
        self.assertEqual(score("Jalan Karunmas 10, Selangor", "LORONG SELASIH 3A/5, KEDAH"), 0.0)

    def test_find_ranks_and_limits(self):
        client = EhsanClient(http=FakeHttp({"/Page/allProperty": fixture("ehsan-list.html")}))
        with tempfile.TemporaryDirectory() as tmp:
            client._cache_dir = Path(tmp)
            client._index_file = Path(tmp) / "ehsan-index.json"
            matches = client.find("Residensi Bukit Tiara, Jalan Karunmas 10, 43300 Seri Kembangan", limit=1, max_pages=1)
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["ref"], "RHB6141")
        self.assertEqual(matches[0]["score"], 1.0)

    def test_find_without_match(self):
        client = EhsanClient(http=FakeHttp({"/Page/allProperty": fixture("ehsan-list.html")}))
        with tempfile.TemporaryDirectory() as tmp:
            client._cache_dir = Path(tmp)
            client._index_file = Path(tmp) / "ehsan-index.json"
            self.assertEqual(client.find("Lorong Selasih 3A/5, Kulim, Kedah", limit=3, max_pages=1), [])


class ClientTest(unittest.TestCase):
    def test_listing_page_two_uses_offset(self):
        http = FakeHttp({"/Page/allProperty/15": fixture("ehsan-list.html")})
        client = EhsanClient(http=http)
        result = client.listing(page=2)
        self.assertEqual(http.calls, [f"{LIST_URL}/15"])
        self.assertEqual(result["page"], 2)
        self.assertEqual(result["source"], "all")

    def test_unknown_source_raises(self):
        with self.assertRaises(ValueError):
            EhsanClient(http=FakeHttp()).listing(source="nope")

    def test_property_accepts_url(self):
        client = EhsanClient(http=FakeHttp({"/Page/projectDetails/MBBT3075": fixture("ehsan-property.html")}))
        detail = client.property("https://www.ehsanauctioneers.com/Page/projectDetails/MBBT3075")
        self.assertEqual(detail["ref"], "MBBT3075")

    def test_index_is_cached(self):
        page = fixture("ehsan-list.html").replace("285 Results Found", "2 Results Found")
        http = FakeHttp({"/Page/allProperty": page})
        client = EhsanClient(http=http)
        with tempfile.TemporaryDirectory() as tmp:
            client._cache_dir = Path(tmp)
            client._index_file = Path(tmp) / "ehsan-index.json"
            first = client.index()
            calls = len(http.calls)
            second = client.index()
        self.assertEqual(first, second)
        self.assertEqual(len(http.calls), calls)
        self.assertEqual(sorted(first), ["RHB6141", "RHI1285"])


class CliTest(unittest.TestCase):
    def run_cli(self, argv, ehsan_client):
        args = cli.build_parser().parse_args(argv)
        out = io.StringIO()
        original = cli.make_ehsan
        cli.make_ehsan = lambda _args: ehsan_client
        try:
            with contextlib.redirect_stdout(out):
                code = cli.cmd_ehsan(args)
        finally:
            cli.make_ehsan = original
        return code, out.getvalue()

    def client(self):
        return EhsanClient(http=FakeHttp({"/Page/allProperty": fixture("ehsan-list.html"), "/Page/projectDetails/MBBT3075": fixture("ehsan-property.html")}))

    def test_list(self):
        client = self.client()
        code, out = self.run_cli(["ehsan", "list"], client)
        self.assertEqual(code, 0)
        self.assertIn("RHB6141", out)
        self.assertIn("300,000", out)
        self.assertIn("of 285", out)

    def test_show(self):
        client = self.client()
        code, out = self.run_cli(["ehsan", "show", "MBBT3075"], client)
        self.assertEqual(code, 0)
        self.assertIn("MOHD SYAFIQ BIN ABDUL", out)
        self.assertIn("KUANTAN LAND OFFICE", out)
        self.assertIn("on request", out)

    def test_show_json(self):
        client = self.client()
        code, out = self.run_cli(["ehsan", "show", "MBBT3075", "--json"], client)
        self.assertEqual(code, 0)
        self.assertIn('"bank": "MALAYAN BANKING BERHAD / MAYBANK ISLAMIC BERHAD"', out)

    def test_no_subcommand_prints_usage(self):
        code, _ = self.run_cli(["ehsan"], None)
        self.assertEqual(code, 2)

    def test_match_renders_property_and_candidates(self):
        client = self.client()
        property_detail = {"address": "Residensi Bukit Tiara, Jalan Karunmas 10, 43300 Seri Kembangan", "reserved_price": 300000.0, "auction_date": "2027-01-05", "auction_time": "15:30"}

        class FakeAuctionNetwork:
            def detail(self, target):
                return property_detail

        args = cli.build_parser().parse_args(["ehsan", "match", "residensi-bukit-tiara-8", "--pages", "1"])
        with tempfile.TemporaryDirectory() as tmp:
            client._cache_dir = Path(tmp)
            client._index_file = Path(tmp) / "ehsan-index.json"
            out = io.StringIO()
            original_make, original_ehsan = cli.make_client, cli.make_ehsan
            cli.make_client = lambda _args: FakeAuctionNetwork()
            cli.make_ehsan = lambda _args: client
            try:
                with contextlib.redirect_stdout(out):
                    code = cli.cmd_ehsan(args)
            finally:
                cli.make_client, cli.make_ehsan = original_make, original_ehsan
        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn("Residensi Bukit Tiara", text)
        self.assertIn("[1.00]", text)
        self.assertIn("RHB6141", text)
