import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from auctionnetwork_cli import cli
from auctionnetwork_cli.client import NotFound
from auctionnetwork_cli.rajan import (
    RajanClient,
    normalize_datetime,
    parse_list,
    parse_property,
    pos_filename,
    property_id,
)

FIXTURES = Path(__file__).parent / "fixtures"
PROPERTY_URL = "https://www.rajanauctioneers.com/viewdetails.php?Id=3919"
PDF = b"%PDF-1.4 fake proclamation"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class FakeHttp:
    def __init__(self, pages=None):
        self.calls = []
        self.pages = pages or {}

    def get(self, url, params=None):
        self.calls.append(url)
        for suffix, body in self.pages.items():
            if url.endswith(suffix):
                return body
        raise FileNotFoundError(url)

    def get_bytes(self, url, params=None):
        self.calls.append(url)
        return PDF


class ListParseTest(unittest.TestCase):
    def test_both_card_templates(self):
        result = parse_list(fixture("rajan-list.html"))
        self.assertEqual(result["count"], 154)
        self.assertEqual([item["ref"] for item in result["items"]], ["3919", "3928", "3655", "3656"])
        first = result["items"][0]
        self.assertEqual(first["property_type"], "OFFICE")
        self.assertEqual(first["reserve_price"], 250000.0)
        self.assertEqual(first["auction_date"], "2027-01-04")
        self.assertEqual(first["auction_time"], "15:00")
        self.assertEqual(first["url"], PROPERTY_URL)
        sold = result["items"][2]
        self.assertEqual(sold["status"], "Sold Out")
        self.assertIsNone(sold["auction_date"])

    def test_commented_out_markup_is_ignored(self):
        page = """<div class='row list-box'><a href='viewdetails.php?Id=1'>x</a>
        <h4 itemprop='address'><a href='viewdetails.php?Id=1'>Jalan A</a></h4></div>
        <!-- <div class='row list-box'><a href='viewdetails.php?Id=2'>y</a></div> -->"""
        items = parse_list(page)["items"]
        self.assertEqual([item["ref"] for item in items], ["1"])

    def test_duplicate_cards_collapse(self):
        page = """<div class='row list-box'><a href='viewdetails.php?Id=7'>x</a></div>
        <div class='agile_top_brands_grids'><a href='viewdetails.php?Id=7'>x</a></div>"""
        self.assertEqual(len(parse_list(page)["items"]), 1)


class PropertyParseTest(unittest.TestCase):
    def test_fields_and_pos(self):
        detail = parse_property(fixture("rajan-property.html"), PROPERTY_URL)
        self.assertEqual(detail["ref"], "3919")
        self.assertEqual(detail["property_type"], "office suite unit")
        self.assertEqual(detail["bank"], "AIA BHD")
        self.assertEqual(detail["borrower"], "RA1 Krishnan A/L Kuppan")
        self.assertEqual(detail["deposit"], "10 %")
        self.assertEqual(detail["tenure"], "Leasehold interest for a term of 94 years (ending on 09.07.2118)")
        self.assertEqual(detail["reserve_price"], 250000.0)
        self.assertEqual(detail["auction_date"], "2027-01-04")
        self.assertEqual(detail["auction_time"], "15:00")
        self.assertEqual(detail["auction_type"], "Online Bidding")
        self.assertTrue(detail["pos_url"].endswith("_krishnan_al_kuppan.pdf"))
        self.assertTrue(detail["pos_url"].startswith("https://www.rajanauctioneers.com/images/proclaim/"))
        self.assertEqual(detail["photos"], [
            "https://www.rajanauctioneers.com/images/propertyimage/1797840776_RA1_2421-27_KRISHNAN_.jpg"
        ])

    def test_normalize_datetime(self):
        self.assertEqual(normalize_datetime("04-01-2027 03:00 PM"), ("2027-01-04", "15:00"))
        self.assertEqual(normalize_datetime("24-09-2026 10:30 AM"), ("2026-09-24", "10:30"))
        self.assertEqual(normalize_datetime("nonsense"), (None, None))

    def test_property_id_reads_ids_and_urls(self):
        self.assertEqual(property_id("3919"), "3919")
        self.assertEqual(property_id(PROPERTY_URL), "3919")
        self.assertIsNone(property_id("viewdetails.php"))

    def test_pos_filename_prefixes_the_lot(self):
        detail = {"ref": "3919", "pos_filename": "1797840776_RA1_POS.pdf"}
        self.assertEqual(pos_filename(detail), "rajan-3919-1797840776_RA1_POS.pdf")

    def test_missing_pos_is_reported(self):
        detail = parse_property("<h3 class='page-header'><strong>FLAT</strong></h3>", PROPERTY_URL)
        self.assertIsNone(detail["pos_url"])
        self.assertIsNone(detail["bank"])


class ClientTest(unittest.TestCase):
    def client(self, **pages):
        return RajanClient(http=FakeHttp(pages))

    def test_listing_url_and_state_filter(self):
        http = FakeHttp({"/search.php": fixture("rajan-list.html"), "/search.php?state=Selangor": fixture("rajan-list.html")})
        client = RajanClient(http=http)
        client.listing(source="search")
        client.listing(source="search", state="Selangor")
        self.assertEqual(
            http.calls,
            [
                "https://www.rajanauctioneers.com/search.php",
                "https://www.rajanauctioneers.com/search.php?state=Selangor",
            ],
        )

    def test_unknown_source(self):
        with self.assertRaises(ValueError):
            self.client().listing(source="nope")

    def test_property_by_url_and_bad_target(self):
        client = self.client(**{"/viewdetails.php?Id=3919": fixture("rajan-property.html")})
        self.assertEqual(client.property(PROPERTY_URL)["bank"], "AIA BHD")
        with self.assertRaises(NotFound):
            client.property("some-slug")

    def test_property_without_fields_is_not_found(self):
        client = self.client(**{"/viewdetails.php?Id=9": "<html><body>nothing</body></html>"})
        with self.assertRaises(NotFound):
            client.property("9")

    def test_index_is_cached_and_unions_sources(self):
        page = fixture("rajan-list.html")
        http = FakeHttp({"/index.php": page, "/search.php": page, "/completed.php": page, "/current.php": page})
        client = RajanClient(http=http)
        with tempfile.TemporaryDirectory() as tmp:
            client._cache_dir = Path(tmp)
            client._index_file = Path(tmp) / "rajan-index.json"
            index = client.index()
            calls = len(http.calls)
            self.assertEqual(sorted(index), ["3655", "3656", "3919", "3928"])
            self.assertEqual(calls, 4)  # featured, current, completed, search
            self.assertEqual(sorted(client.index()), sorted(index))
            self.assertEqual(len(http.calls), calls)

    def test_find_ranks_by_address(self):
        page = fixture("rajan-list.html")
        client = RajanClient(
            http=FakeHttp({"/index.php": page, "/search.php": page, "/completed.php": page, "/current.php": page})
        )
        with tempfile.TemporaryDirectory() as tmp:
            client._cache_dir = Path(tmp)
            client._index_file = Path(tmp) / "rajan-index.json"
            matches = client.find("No. 32, Jalan Eco Forest 1/1B, 43500 Semenyih", limit=1)
        self.assertEqual([entry["ref"] for entry in matches], ["3928"])
        self.assertGreaterEqual(matches[0]["score"], 0.5)

    def test_download_pos(self):
        client = self.client(**{"/viewdetails.php?Id=3919": fixture("rajan-property.html")})
        with tempfile.TemporaryDirectory() as tmp:
            saved = client.download_pos("3919", tmp)
            self.assertTrue(saved["downloaded"])
            path = Path(saved["file"])
            self.assertEqual(path.read_bytes(), PDF)
            again = client.download_pos("3919", tmp)
            self.assertFalse(again["downloaded"])

    def test_download_pos_without_pos_raises(self):
        client = self.client(**{"/viewdetails.php?Id=99": "<h3 class='page-header'><strong>FLAT</strong></h3>"})
        with self.assertRaises(NotFound):
            client.download_pos("99", ".")


class CliTest(unittest.TestCase):
    def run_cli(self, argv, rajan_client):
        args = cli.build_parser().parse_args(argv)
        out = io.StringIO()
        original = cli.make_rajan
        cli.make_rajan = lambda _args: rajan_client
        try:
            with contextlib.redirect_stdout(out):
                code = cli.cmd_rajan(args)
        finally:
            cli.make_rajan = original
        return code, out.getvalue()

    def client(self):
        return RajanClient(
            http=FakeHttp(
                {
                    "/index.php": fixture("rajan-list.html"),
                    "/search.php": fixture("rajan-list.html"),
                    "/completed.php": fixture("rajan-list.html"),
                    "/current.php": "<html><body></body></html>",
                    "/viewdetails.php?Id=3919": fixture("rajan-property.html"),
                }
            )
        )

    def test_list(self):
        code, out = self.run_cli(["rajan", "list"], self.client())
        self.assertEqual(code, 0)
        self.assertIn("3919", out)
        self.assertIn("250,000", out)
        self.assertIn("Sold Out", out)
        self.assertIn("4 listings", out)

    def test_show(self):
        code, out = self.run_cli(["rajan", "show", "3919"], self.client())
        self.assertEqual(code, 0)
        self.assertIn("AIA BHD", out)
        self.assertIn("images/proclaim/", out)

    def test_show_json(self):
        code, out = self.run_cli(["rajan", "show", "3919", "--json"], self.client())
        self.assertEqual(code, 0)
        self.assertIn('"bank": "AIA BHD"', out)

    def test_pos_prints_saved_path(self):
        client = self.client()
        with tempfile.TemporaryDirectory() as tmp:
            code, out = self.run_cli(["rajan", "pos", "3919", "-o", tmp], client)
        self.assertEqual(code, 0)
        self.assertIn("saved", out)
        self.assertIn("rajan-3919-", out)

    def test_no_subcommand(self):
        with contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["rajan"])
        self.assertEqual(code, 2)

    def test_show_failure_is_reported(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code, _ = self.run_cli(["rajan", "show", "123"], self.client())
        self.assertEqual(code, 1)
        self.assertIn("error:", err.getvalue())
