import contextlib
import io
import unittest
from pathlib import Path

from auctionnetwork_cli import cli
from auctionnetwork_cli.arena import (
    ArenaClient,
    _queries,
    document_filename,
    parse_detail,
    parse_list,
    parse_when,
    pos_pdf_url,
    property_id,
)

FIXTURES = Path(__file__).parent / "fixtures"
DETAIL_URL = "https://arenaauctioneers.com/property/100807"
PDF_BYTES = b"%PDF-1.7 arena pos"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class FakeHttp:
    def __init__(self):
        self.calls = []

    def get(self, url, params=None):
        self.calls.append((url, params))
        if url.endswith("/properties/"):
            addr = (params or {}).get("addr") or ""
            if addr.startswith("somewhere"):
                return "<html><body>no cards</body></html>"
            return fixture("arena-list.html")
        if "/property/" in url:
            return fixture("arena-detail.html")
        if "/pos/" in url:
            return "<script>window.location.href = 'https://arenaauctioneers.com/pos-pdf?bank=AMBANK (M) BERHAD (P)&lotid=100807&type=none&watermark=true';</script>"
        raise FileNotFoundError(url)

    def get_bytes(self, url, params=None):
        self.calls.append((url, params))
        return PDF_BYTES


class ParseListTest(unittest.TestCase):
    def test_cards(self):
        result = parse_list(fixture("arena-list.html"))
        self.assertEqual(result["count"], 3)
        first = result["items"][0]
        self.assertEqual(first["ref"], "100823")
        self.assertEqual(first["auction_date"], "2027-01-08")
        self.assertEqual(first["auction_time"], "10:30 AM")
        self.assertEqual(first["reserve_price"], 200000.0)
        self.assertEqual(first["bank"], "AMBANK")
        self.assertTrue(first["laca"])
        self.assertEqual(first["location"], "Kota Kinabalu, Sabah")
        self.assertIn("UNIVERSITY APARTMENTS", first["address"])
        self.assertEqual(first["url"], "https://arenaauctioneers.com/property/100823")

    def test_empty(self):
        self.assertEqual(parse_list("<html></html>")["items"], [])


class ParseDetailTest(unittest.TestCase):
    def test_fields(self):
        detail = parse_detail(fixture("arena-detail.html"), "100807")
        self.assertEqual(detail["bank"], "AMBANK (M) BERHAD (P)")
        self.assertEqual(detail["firm"], "NOR DING & CO (JOHOR BAHRU)")
        self.assertEqual(detail["reserve_price"], 330000.0)
        self.assertEqual(detail["market_price"], 396000.0)
        self.assertEqual(detail["auction_date"], "2027-01-08")
        self.assertEqual(detail["auction_time"], "11:30 AM")
        self.assertEqual(detail["pos_status"], "Available Download")
        self.assertTrue(detail["pos_available"])
        self.assertIn("RESIDENSI ENCORP", detail["address"])
        self.assertIn("LACA", detail["tags"])
        self.assertEqual(detail["pos_page"], "https://arenaauctioneers.com/pos/100807")


class HelperTest(unittest.TestCase):
    def test_ids(self):
        self.assertEqual(property_id("100807"), "100807")
        self.assertEqual(property_id(DETAIL_URL), "100807")
        self.assertEqual(property_id("https://arenaauctioneers.com/pos/100807"), "100807")
        self.assertIsNone(property_id("encorp"))

    def test_when(self):
        self.assertEqual(parse_when("8 Jan 2027, 11:30 AM"), ("2027-01-08", "11:30 AM"))
        self.assertEqual(parse_when("31 Dec 2026"), ("2026-12-31", None))
        self.assertEqual(parse_when("soon"), (None, None))

    def test_pos_urls(self):
        url = pos_pdf_url("AMBANK (M) BERHAD (P)", "100807")
        self.assertIn("/pos-pdf?", url)
        self.assertIn("lotid=100807", url)
        self.assertIn("watermark=true", url)
        self.assertEqual(document_filename("100807"), "arena-100807-pos.pdf")

    def test_queries_get_looser(self):
        queries = _queries("NO. T1-L29-08, RESIDENSI ENCORP, PUTERI HARBOUR, 79000 ISKANDAR PUTERI")
        self.assertTrue(queries[0].startswith("NO. T1-L29-08"))
        self.assertGreater(len(queries), 1)
        self.assertEqual(len(queries), len(set(queries)))


class ClientTest(unittest.TestCase):
    def test_search_passes_filters_and_page(self):
        http = FakeHttp()
        ArenaClient(http=http).search(addr="Residensi Encorp", state="Johor", page=2)
        url, params = http.calls[-1]
        self.assertEqual(url, "https://arenaauctioneers.com/properties/")
        self.assertEqual(params["addr"], "Residensi Encorp")
        self.assertEqual(params["states"], "Johor")
        self.assertEqual(params["pg"], 2)

    def test_first_page_sends_no_paging(self):
        http = FakeHttp()
        ArenaClient(http=http).search(addr="Encorp")
        _url, params = http.calls[-1]
        self.assertIsNone(params["pg"])

    def test_property(self):
        detail = ArenaClient(http=FakeHttp()).property("100807")
        self.assertEqual(detail["ref"], "100807")
        self.assertEqual(detail["market_price"], 396000.0)

    def test_property_rejects_junk(self):
        with self.assertRaises(Exception):
            ArenaClient(http=FakeHttp()).property("encorp")

    def test_pos_link_does_not_fetch_pos_paths(self):
        http = FakeHttp()
        link = ArenaClient(http=http).pos_link("100807")
        self.assertIn("%28M%29", link["url"])
        self.assertNotIn(" ", link["url"])
        self.assertIn("lotid=100807", link["url"])
        self.assertEqual(link["page"], "https://arenaauctioneers.com/pos/100807")
        # only the allowed detail page was touched
        self.assertEqual([url for url, _params in http.calls], [DETAIL_URL])

    def test_download_pos(self):
        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            saved = ArenaClient(http=FakeHttp()).download_pos("100807", directory=directory)
            self.assertTrue(saved["downloaded"])
            self.assertEqual(Path(saved["file"]).read_bytes(), PDF_BYTES)
            again = ArenaClient(http=FakeHttp()).download_pos("100807", directory=directory)
            self.assertFalse(again["downloaded"])

    def test_find_attaches_detail(self):
        http = FakeHttp()
        matches = ArenaClient(http=http).find(
            "UNIT NO. V12-2 (DBKK NO. V-2-12) 2ND FLOOR BLOCK V UNIVERSITY APARTMENTS OFF JALAN UMS"
        )
        self.assertTrue(matches)
        self.assertIn("detail", matches[0])
        self.assertEqual(matches[0]["detail"]["firm"], "NOR DING & CO (JOHOR BAHRU)")

    def test_find_without_hits(self):
        self.assertEqual(ArenaClient(http=FakeHttp()).find("somewhere with no lots"), [])

    def test_find_needs_address(self):
        self.assertEqual(ArenaClient(http=FakeHttp()).find(None), [])


class CliTest(unittest.TestCase):
    def run_cli(self, argv, client):
        args = cli.build_parser().parse_args(argv)
        out, err = io.StringIO(), io.StringIO()
        original = cli.make_arena
        cli.make_arena = lambda _args: client
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.cmd_arena(args)
        finally:
            cli.make_arena = original
        return code, out.getvalue(), err.getvalue()

    def test_list(self):
        code, out, _err = self.run_cli(["arena", "list", "--addr", "Residensi Encorp"], ArenaClient(http=FakeHttp()))
        self.assertEqual(code, 0)
        self.assertIn("100823", out)
        self.assertIn("200,000", out)
        self.assertIn("lots on page 1", out)

    def test_show(self):
        code, out, _err = self.run_cli(["arena", "show", "100807"], ArenaClient(http=FakeHttp()))
        self.assertEqual(code, 0)
        self.assertIn("NOR DING & CO (JOHOR BAHRU)", out)
        self.assertIn("RM 396,000", out)

    def test_pos_download(self):
        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            code, out, _err = self.run_cli(
                ["arena", "pos", "100807", "--download", "-o", directory], ArenaClient(http=FakeHttp())
            )
            self.assertEqual(code, 0)
            self.assertIn("arena-100807-pos.pdf", out)
            self.assertTrue((Path(directory) / "arena-100807-pos.pdf").exists())

    def test_pos_prints_link_by_default(self):
        code, out, _err = self.run_cli(["arena", "pos", "100807"], ArenaClient(http=FakeHttp()))
        self.assertEqual(code, 0)
        self.assertIn("/pos-pdf?", out)
        self.assertIn("lotid=100807", out)
        self.assertIn("--download", out)

    def test_no_subcommand(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["arena"]), 2)

    def test_show_failure(self):
        code, _out, err = self.run_cli(["arena", "show", "nope"], ArenaClient(http=FakeHttp()))
        self.assertEqual(code, 1)
        self.assertIn("error:", err)
