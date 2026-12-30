import contextlib
import io
import unittest
import urllib.parse
from pathlib import Path

from auctionnetwork_cli import cli
from auctionnetwork_cli.match import THRESHOLD, score
from auctionnetwork_cli.heritage import (
    HeritageClient,
    detail_url,
    lot_id,
    parse_detail,
    parse_list,
    parse_upcoming,
    state_id,
    type_id,
)

FIXTURES = Path(__file__).parent / "fixtures"
DETAIL_REF = "g4RdOthLO5t+cTtxO9XXoA=="
PLAIN_REF = "IudPXzF1rZ4EPnlC/wF7vw=="
POS_URL = "https://www.heritageauctioneers.my/assets/uploads/pos/2245-1796278534.pdf"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class FakeHttp:
    """Serves the captured pages and refuses everything under /assets (robots)."""

    def __init__(self, list_page: str | None = None, details: dict | None = None):
        self.calls: list[tuple] = []
        self.list_page = list_page if list_page is not None else fixture("heritage-list.html")
        self.details = details or {}

    def get(self, url, params=None):
        self.calls.append((url, params))
        if "/assets/" in url:
            raise AssertionError(f"robots.txt disallows /assets: {url}")
        if (params or {}).get("menu") == "list":
            return self.list_page
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        ref = (query.get("id") or [""])[0]
        if query.get("menu") == ["list"]:
            return self.list_page
        if ref in self.details:
            return self.details[ref]
        return "<html><body><h4>Useful Links</h4></body></html>"

    def get_bytes(self, url, params=None):
        raise AssertionError(f"no download expected, got {url}")


class ParseListTest(unittest.TestCase):
    def test_cards(self):
        result = parse_list(fixture("heritage-list.html"))
        self.assertEqual(result["count"], 5)
        self.assertEqual(result["last_page"], 2)
        first = result["items"][0]
        self.assertEqual(first["ref"], "IudPXzF1rZ4EPnlC/wF7vw==")
        self.assertEqual(first["reserve_price"], 71442.0)
        self.assertEqual(first["tenure"], "LEASEHOLD")
        self.assertEqual(first["location"], "Papar, Sabah")
        self.assertEqual(first["size_sf"], 0.0)
        self.assertEqual(first["listing_id"], "5792")
        self.assertIn("menu=property", first["url"])
        self.assertIn("MELINSUNG", first["title"])

    def test_money_and_state(self):
        self.assertEqual(parse_list("<html></html>")["items"], [])
        self.assertEqual(state_id("Kedah"), 1002)
        self.assertEqual(state_id("Penang"), 1003)
        self.assertEqual(state_id("WP Kuala Lumpur"), 1014)
        self.assertIsNone(state_id("Atlantis"))
        self.assertEqual(type_id("Apartment/ Flat"), 1008)
        self.assertEqual(type_id("terrace"), 1004)
        self.assertIsNone(type_id("Spaceship"))

    def test_lot_id(self):
        self.assertEqual(lot_id(DETAIL_REF), DETAIL_REF)
        self.assertEqual(lot_id(f"https://www.heritageauctioneers.my/index.php?module=property&menu=detail&id={DETAIL_REF}"), DETAIL_REF)
        self.assertEqual(lot_id("https://x/index.php?id=IudPXzF1rZ4EPnlC%2FwF7vw%3D%3D"), PLAIN_REF)
        self.assertIsNone(lot_id("not-a-lot"))

    def test_detail_url_quotes_the_id(self):
        url = detail_url(DETAIL_REF, "detail")
        self.assertIn("menu=detail", url)
        self.assertIn("%2B", url)


class ParseUpcomingTest(unittest.TestCase):
    def test_cards(self):
        result = parse_upcoming(fixture("heritage-upcoming.html"))
        self.assertEqual(result["count"], 7)
        first = result["items"][0]
        self.assertEqual(first["auction_date"], "2027-01-04")
        self.assertEqual(first["auction_time"], "09:00 AM")
        self.assertEqual(first["reserve_price"], 1385100.0)
        self.assertEqual(first["lot"], "1")
        self.assertEqual(first["menu"], "detail")
        self.assertIn("SEPANG", (first["location"] or "").upper())

    def test_missing_section(self):
        self.assertEqual(parse_upcoming("<html></html>")["items"], [])


class ParseDetailTest(unittest.TestCase):
    def test_auction_fields(self):
        detail = parse_detail(fixture("heritage-detail.html"), DETAIL_REF, "detail")
        self.assertTrue(detail["found"])
        self.assertEqual(detail["title"], "A SINGLE STOREY LOW COST INTERMEDIATE TERRACE HOUSE")
        self.assertEqual(detail["address"], "NO. 316, JALAN ANGGERIK 4/12, BANDAR AMANJAYA, 08000 Sungai Petani, Kedah")
        self.assertEqual(detail["reserve_price"], 145800.0)
        self.assertEqual(detail["bank"], "AmBank (M) Berhad")
        self.assertEqual(detail["auction_date"], "2027-01-05")
        self.assertEqual(detail["auction_time"], "11:00 AM")
        self.assertEqual(detail["venue"], "E-LELONG HIGH COURT")
        self.assertEqual(detail["solicitor"], "LEE YUEN SYAKIRA & NG (PENANG)")
        self.assertEqual(detail["borrower"], "KUNAVATHI A/P SHANMUGAM")
        self.assertEqual(detail["borrower_race"], "Indian")
        self.assertEqual(detail["deposit"], "10%")
        self.assertEqual(detail["reference"], "T-HC-0639")
        self.assertEqual(detail["size_sf"], 1206.0)
        self.assertEqual(detail["pos_url"], POS_URL)
        self.assertTrue(detail["pos_available"])

    def test_lot_without_auction_block(self):
        detail = parse_detail(fixture("heritage-detail-plain.html"), PLAIN_REF, "property")
        self.assertTrue(detail["found"])
        self.assertEqual(detail["borrower"], "RUSTINAH BT AG DAMIT")
        self.assertIsNone(detail["bank"])
        self.assertIsNone(detail["auction_date"])
        self.assertIsNone(detail["pos_url"])
        self.assertFalse(detail["pos_available"])
        self.assertEqual(detail["restriction"], "Bumiputra Lot")

    def test_missing_page_is_not_found(self):
        detail = parse_detail("<html><body><h4>Useful Links</h4></body></html>", "abc", "property")
        self.assertFalse(detail["found"])
        self.assertIsNone(detail["address"])


class PosTest(unittest.TestCase):
    def test_pos_is_link_only(self):
        http = FakeHttp(details={DETAIL_REF: fixture("heritage-detail.html")})
        client = HeritageClient(http=http)
        link = client.pos_link(DETAIL_REF)
        self.assertEqual(link["url"], POS_URL)
        self.assertTrue(link["available"])
        self.assertIn("robots", link["note"])
        self.assertFalse([call for call in http.calls if "/assets/" in str(call)])


def list_pointing_at(ref: str) -> str:
    return fixture("heritage-list.html").replace(PLAIN_REF, ref)


class FindTest(unittest.TestCase):
    def test_exact_lot_matches(self):
        http = FakeHttp(
            list_page=list_pointing_at(DETAIL_REF),
            details={DETAIL_REF: fixture("heritage-detail.html")},
        )
        matches = HeritageClient(http=http).find(
            "NO. 316, JALAN ANGGERIK 4/12, BANDAR AMANJAYA, 08000 Sungai Petani, Kedah", limit=2
        )
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["score"], 1.0)
        self.assertEqual(matches[0]["detail"]["bank"], "AmBank (M) Berhad")

    def test_same_road_different_number_is_rejected(self):
        nusa = "Jalan Nusaputra 1/2E, Bandar Nusaputra, 47130 Puchong, Selangor"
        other = "No. 2A, Jalan Nusaputra 4/1C, Bandar Nusaputra, 47130 Puchong, Selangor"
        self.assertLess(score(nusa, other), THRESHOLD)
        same = "No. 2A, Jalan Nusaputra 1/2E, Bandar Nusaputra, 47130 Puchong, Selangor"
        self.assertGreaterEqual(score(nusa, same), THRESHOLD)

    def test_other_road_in_same_taman_is_rejected(self):
        page = fixture("heritage-detail.html").replace("JALAN ANGGERIK 4/12", "JALAN KENANGA 7/5")
        http = FakeHttp(list_page=list_pointing_at(DETAIL_REF), details={DETAIL_REF: page})
        matches = HeritageClient(http=http).find("NO. 316, JALAN ANGGERIK 4/12, BANDAR AMANJAYA, 08000 Sungai Petani, Kedah")
        self.assertEqual(matches, [])

    def test_empty_address(self):
        self.assertEqual(HeritageClient(http=FakeHttp()).find(None), [])


class CliTest(unittest.TestCase):
    def run_cli(self, argv, client):
        out, err = io.StringIO(), io.StringIO()
        original = cli.make_heritage
        cli.make_heritage = lambda args: client
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(argv)
        finally:
            cli.make_heritage = original
        return code, out.getvalue(), err.getvalue()

    def client(self):
        return HeritageClient(http=FakeHttp(details={DETAIL_REF: fixture("heritage-detail.html")}))

    def test_list(self):
        code, out, _err = self.run_cli(["heritage", "list", "--address", "SUMMER BAY"], self.client())
        self.assertEqual(code, 0)
        self.assertIn("MELINSUNG SUMMER BAY", out)
        self.assertIn("71,442", out)

    def test_show(self):
        code, out, _err = self.run_cli(["heritage", "show", DETAIL_REF], self.client())
        self.assertEqual(code, 0)
        self.assertIn("AmBank (M) Berhad", out)
        self.assertIn("T-HC-0639", out)
        self.assertIn("2027-01-05 11:00 AM", out)
        self.assertIn(POS_URL, out)

    def test_upcoming(self):
        class WithUpcoming(HeritageClient):
            def upcoming(self):
                return parse_upcoming(fixture("heritage-upcoming.html"))

        code, out, _err = self.run_cli(["heritage", "upcoming"], WithUpcoming(http=FakeHttp()))
        self.assertEqual(code, 0)
        self.assertIn("SEPANG, SELANGOR", out.upper())
        self.assertIn("7 lots", out)

    def test_pos_prints_link(self):
        code, out, _err = self.run_cli(["heritage", "pos", DETAIL_REF], self.client())
        self.assertEqual(code, 0)
        self.assertIn(POS_URL, out)
        self.assertIn("robots", out)

    def test_match_reports_no_candidate(self):
        class NoHits(HeritageClient):
            def find(self, address, limit=3, **kwargs):
                return []

        code, _out, err = self.run_cli(
            ["heritage", "match", "dataran-setia-5-taman-bemban-setia-31000-batu-gajah-perak-1"],
            NoHits(http=FakeHttp()),
        )
        self.assertEqual(code, 1)
        self.assertIn("no Heritage lot matched", err)


if __name__ == "__main__":
    unittest.main()
