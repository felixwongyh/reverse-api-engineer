import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from auctionnetwork_cli import cli
from auctionnetwork_cli.client import NotFound
from auctionnetwork_cli.vision import (
    VisionClient,
    document_filename,
    normalize_date,
    normalize_time,
    parse_list,
    parse_property,
    property_id,
)

FIXTURES = Path(__file__).parent / "fixtures"
PROPERTY_URL = "https://www.vsauction.com.my/details.php?id=3134"
PDF = b"%PDF-1.7 fake proclamation"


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

    def get_bytes(self, url, params=None):
        self.calls.append((url, None))
        return PDF


class ListParseTest(unittest.TestCase):
    def test_cards(self):
        result = parse_list(fixture("vision-list.html"))
        self.assertEqual([item["ref"] for item in result["items"]], ["3134", "3135", "3144"])
        first = result["items"][0]
        self.assertEqual(first["title"], "HLB LACA (LOT 001) - JB")
        self.assertEqual(first["auction_date"], "2027-01-04")
        self.assertEqual(first["auction_time"], "10:30")
        self.assertEqual(first["reserve_price"], 1500000.0)
        self.assertTrue(first["address"].startswith("No. 75, Jalan Eko Botani 1/8"))
        self.assertTrue(first["photo"].startswith("https://www.vsauction.com.my/upload/"))
        self.assertTrue(first["url"].endswith("details.php?id=3134"))

    def test_empty_page(self):
        self.assertEqual(parse_list("<html><body>no lots</body></html>")["items"], [])


class PropertyParseTest(unittest.TestCase):
    def test_fields(self):
        detail = parse_property(fixture("vision-property.html"), PROPERTY_URL)
        self.assertEqual(detail["ref"], "3134")
        self.assertEqual(detail["title"], "HLB LACA (LOT 001) - JB")
        self.assertEqual(detail["lot"], "LOT 001")
        self.assertEqual(detail["bank"], "Hong Leong Bank Berhad")
        self.assertEqual(detail["borrower"], "Feng, Yong & Gai, Jiaxing")
        self.assertEqual(detail["solicitor"], "Messrs Manjit Singh Sachdev, Mohammad Radzi & Partners")
        self.assertEqual(detail["state"], "Johor")
        self.assertEqual(detail["area"], "Johor Bahru")
        self.assertEqual(detail["auction_date"], "2027-01-04")
        self.assertEqual(detail["reserve_price"], 1500000.0)
        self.assertEqual(detail["min_bid"], 0.0)
        self.assertEqual(detail["deposit"], "10%")
        self.assertEqual(detail["tenure"], "Freehold")
        self.assertEqual(detail["restriction"], "0")
        self.assertEqual(detail["land_area_size"], 195.08)

    def test_pos_document(self):
        detail = parse_property(fixture("vision-property.html"), PROPERTY_URL)
        self.assertEqual(len(detail["documents"]), 1)
        self.assertTrue(detail["documents"][0]["url"].startswith("https://www.vsauction.com.my/upload/"))
        self.assertTrue(detail["documents"][0]["url"].endswith(".pdf"))
        self.assertEqual(document_filename(detail["documents"][0], "3134")[:15], "vision-3134-8ce")

    def test_missing_fields(self):
        detail = parse_property("<html><body>nothing</body></html>", PROPERTY_URL)
        self.assertIsNone(detail["bank"])
        self.assertIsNone(detail["address"])
        self.assertEqual(detail["documents"], [])

    def test_id_and_datetime_helpers(self):
        self.assertEqual(property_id("3134"), "3134")
        self.assertEqual(property_id(PROPERTY_URL), "3134")
        self.assertIsNone(property_id("details.php"))
        self.assertEqual(normalize_date("2027-1-4"), "2027-01-04")
        self.assertIsNone(normalize_date("4th January 2027"))
        self.assertEqual(normalize_time("10:30:00"), "10:30")
        self.assertIsNone(normalize_time("--"))


class ClientTest(unittest.TestCase):
    def client(self, **pages):
        return VisionClient(http=FakeHttp(pages))

    def test_listing_filters(self):
        http = FakeHttp({"/bidding.php": fixture("vision-list.html")})
        client = VisionClient(http=http)
        client.listing(keyword="Eko Botani", page=2, price_to=750000)
        url, params = http.calls[-1]
        self.assertEqual(url, "https://www.vsauction.com.my/bidding.php")
        self.assertEqual(params, {"p": 2, "keyword": "Eko Botani", "price_to": 750000})

    def test_iter_listings_stops_on_short_page(self):
        client = self.client(**{"/bidding.php": fixture("vision-list.html")})
        self.assertEqual([item["ref"] for item in client.iter_listings()], ["3134", "3135", "3144"])

    def test_property_and_unknown(self):
        client = self.client(**{"/details.php?id=3134": fixture("vision-property.html")})
        self.assertEqual(client.property("3134")["bank"], "Hong Leong Bank Berhad")
        with self.assertRaises(NotFound):
            client.property("a-slug")
        blank = self.client(**{"/details.php?id=9": "<html><body>nothing</body></html>"})
        with self.assertRaises(NotFound):
            blank.property("9")

    def test_find_uses_keyword_search_and_expands_details(self):
        client = self.client(
            **{
                "/bidding.php": fixture("vision-list.html"),
                "/details.php?id=3134": fixture("vision-property.html"),
            }
        )
        matches = client.find("No. 75, Jalan Eko Botani 1/8, 79100 Iskandar Puteri", limit=1)
        self.assertEqual([entry["ref"] for entry in matches], ["3134"])
        self.assertEqual(matches[0]["detail"]["bank"], "Hong Leong Bank Berhad")
        self.assertGreaterEqual(matches[0]["score"], 0.9)

    def test_download_documents_writes_and_reuses(self):
        client = self.client(**{"/details.php?id=3134": fixture("vision-property.html")})
        with tempfile.TemporaryDirectory() as tmp:
            saved = client.download_documents("3134", tmp)
            self.assertEqual(len(saved), 1)
            self.assertTrue(saved[0]["downloaded"])
            self.assertEqual(Path(saved[0]["file"]).read_bytes(), PDF)
            self.assertFalse(client.download_documents("3134", tmp)[0]["downloaded"])

    def test_download_without_document(self):
        client = self.client(**{"/details.php?id=9": "<strong>Bank</strong><br> RHB<br>"})
        with self.assertRaises(NotFound):
            client.download_documents("9", ".")


class CliTest(unittest.TestCase):
    def run_cli(self, argv, vision_client):
        args = cli.build_parser().parse_args(argv)
        out = io.StringIO()
        original = cli.make_vision
        cli.make_vision = lambda _args: vision_client
        try:
            with contextlib.redirect_stdout(out):
                code = cli.cmd_vision(args)
        finally:
            cli.make_vision = original
        return code, out.getvalue()

    def client(self):
        return VisionClient(
            http=FakeHttp(
                {
                    "/bidding.php": fixture("vision-list.html"),
                    "/details.php?id=3134": fixture("vision-property.html"),
                }
            )
        )

    def test_list(self):
        code, out = self.run_cli(["vision", "list"], self.client())
        self.assertEqual(code, 0)
        self.assertIn("3134", out)
        self.assertIn("1,500,000", out)
        self.assertIn("HLB LACA (LOT 001)", out)
        self.assertIn("3 listings", out)

    def test_show(self):
        code, out = self.run_cli(["vision", "show", "3134"], self.client())
        self.assertEqual(code, 0)
        self.assertIn("Hong Leong Bank Berhad", out)
        self.assertIn("Messrs Manjit Singh Sachdev", out)
        self.assertIn("upload/", out)

    def test_pos(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out = self.run_cli(["vision", "pos", "3134", "-o", tmp], self.client())
        self.assertEqual(code, 0)
        self.assertIn("saved", out)
        self.assertIn("vision-3134-", out)

    def test_no_subcommand(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["vision"]), 2)

    def test_show_failure_is_reported(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code, _ = self.run_cli(["vision", "show", "999"], self.client())
        self.assertEqual(code, 1)
        self.assertIn("error:", err.getvalue())
