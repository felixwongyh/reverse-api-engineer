import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from auctionnetwork_cli import cli
from auctionnetwork_cli.client import NotFound
from auctionnetwork_cli.pah import (
    API,
    PahClient,
    document_filename,
    document_url,
    iso_date,
    lot_url,
    lot_uuid,
    myt,
    parse_banks,
    parse_item,
    parse_rooms,
)

FIXTURES = Path(__file__).parent / "fixtures"
REF = "PAH42520"
NOPOS_REF = "PAHJ/8065(1)/11/2026 (SA)"
ASSET_UUID = "399deabb-4725-45ec-aa46-77b592ead52e"
ROOM_ASSET_UUID = "571baed7-dfaf-4cf0-9381-66881f7d998c"
POS_UUID = "77090068-ef29-43f6-812c-9ee32400e218"
IMAGE_UUID = "326bef70-1782-4b18-ba12-70039aa0cc54"
POS_URL = f"{API}/asset-property/pub/download-property-pos-file?uuid={POS_UUID}"
NADAYU_ADDRESS = (
    "No. C-16-10, Block C, Pangsapuri Nadayu 801, No. 1, Jalan Zuhrah U5/163, "
    "Subang Murni, Seksyen U5, 40150 Shah Alam, Selangor Darul Ehsan"
)
BAYVIEW_ADDRESS = (
    "UNIT NO. 52-00-14, BLOCK 52, BAYVIEW COURT 1D, JALAN SERI SENTOSA 8 (JALAN 8/133), "
    "TAMAN SRI SENTOSA, OFF JALAN KLANG LAMA, 58000 KUALA LUMPUR"
)
PUBLIC_BANK_UUID = "025d33c0-5c60-44e4-b9dc-1ce3deaea1c9"


def fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def first_lot() -> dict:
    return fixture("pah-search.json")["result"]["content"][0]


class FakeHttp:
    """Replays the captured eBid JSON instead of hitting the portal."""

    def __init__(self, search: dict | None = None, pdf: bytes = b"%PDF-1.7 pah") -> None:
        self.calls: list[tuple] = []
        self.search_body = search if search is not None else fixture("pah-search.json")
        self.pdf = pdf

    def post_bytes(self, url, data, content_type):
        payload = json.loads(data.decode())
        self.calls.append(("POST", url, payload, content_type))
        if url != f"{API}/pub/search-property-room-asset":
            raise NotFound(f"unexpected POST {url}")
        items = self.search_body["result"]["content"]
        if payload.get("address") == "MONT KIARA":
            return json.dumps(fixture("pah-search-empty.json")).encode()
        ref = (payload.get("fileReference") or "").lower()
        if ref:
            items = [item for item in items if ref in (item["assetProperty"]["fileReference"] or "").lower()]
        if not items:
            return json.dumps(fixture("pah-search-empty.json")).encode()
        body = json.loads(json.dumps(self.search_body))
        body["result"]["content"] = items
        return json.dumps(body).encode()

    def get(self, url, params=None):
        self.calls.append(("GET", url, dict(params or {})))
        if url.endswith("/pub/room/active-room-list"):
            return json.dumps(fixture("pah-rooms.json"))
        if url.endswith("/bank-config/pub/get-active-room-bank-list"):
            return json.dumps(fixture("pah-banks.json"))
        raise NotFound(f"unexpected GET {url}")

    def get_bytes(self, url, params=None):
        self.calls.append(("BYTES", url, dict(params or {})))
        return self.pdf


class HelpersTest(unittest.TestCase):
    def test_myt_converts_utc_to_malaysia_time(self):
        self.assertEqual(myt("2027-01-05T03:00:00.000+00:00"), ("2027-01-05", "11:00 AM"))
        self.assertEqual(myt("2026-12-31T02:30:00.000+00:00"), ("2026-12-31", "10:30 AM"))
        self.assertEqual(myt("2027-01-05T16:30:00.000+00:00"), ("2027-01-06", "12:30 AM"))

    def test_myt_tolerates_missing_and_broken_values(self):
        self.assertEqual(myt(None), (None, None))
        self.assertEqual(myt("next tuesday"), (None, None))

    def test_iso_date_accepts_both_spellings(self):
        self.assertEqual(iso_date("2027-01-19"), "2027-01-19")
        self.assertEqual(iso_date("19-01-2027"), "2027-01-19")
        self.assertEqual(iso_date("19/01/2027"), "2027-01-19")
        self.assertIsNone(iso_date(None))
        with self.assertRaises(ValueError):
            iso_date("Jan 19")

    def test_document_url_and_filename(self):
        self.assertEqual(document_url("/asset-property/pub/download-property-pos-file", POS_UUID), POS_URL)
        self.assertIsNone(document_url("/x", None))
        self.assertEqual(document_filename(REF), "pah-PAH42520-pos.pdf")
        self.assertEqual(document_filename("PAH42549(3)"), "pah-PAH42549-3-pos.pdf")
        self.assertEqual(document_filename("PAHJ/8065(1)/11/2026 (SA)"), "pah-PAHJ-8065-1-11-2026-SA-pos.pdf")
        self.assertEqual(document_filename(None), "pah-lot-pos.pdf")

    def test_lot_uuid_and_url(self):
        self.assertEqual(lot_uuid(ROOM_ASSET_UUID), ROOM_ASSET_UUID)
        self.assertEqual(lot_uuid(f"https://ebid.auctions.com.my/#/public/property-details/{ROOM_ASSET_UUID}"), ROOM_ASSET_UUID)
        self.assertIsNone(lot_uuid(REF))
        self.assertEqual(lot_url(ROOM_ASSET_UUID), f"https://ebid.auctions.com.my/#/public/property-details/{ROOM_ASSET_UUID}")
        self.assertIsNone(lot_url(None))


class ParseTest(unittest.TestCase):
    def setUp(self):
        self.lot = parse_item(first_lot())

    def test_cross_reference_fields(self):
        self.assertEqual(self.lot["ref"], REF)
        self.assertEqual(self.lot["uuid"], ROOM_ASSET_UUID)
        self.assertEqual(self.lot["bank"], "Koperasi Co-opbank Pertama Malaysia Berhad")
        self.assertEqual(self.lot["solicitor"], "M/S Goh Rafidah Tan")
        self.assertEqual(self.lot["reserve_price"], 550000.0)
        self.assertEqual(self.lot["property_type"], "Apartment")
        self.assertEqual(self.lot["tenure"], "Leasehold")
        self.assertEqual(self.lot["size"], "1079")
        self.assertEqual(self.lot["size_unit"], "Square Feet")
        self.assertEqual(self.lot["lot"], 1)
        self.assertEqual(self.lot["status"], "Withdrawn")
        self.assertEqual(self.lot["auction_date"], "2026-12-31")
        self.assertEqual(self.lot["auction_time"], "10:30 AM")
        self.assertEqual(self.lot["room"], "(Koperasi) KUALA LUMPUR 31-12-2026")
        self.assertEqual(self.lot["auction_venue"], "ebid.auctions.com.my")

    def test_pos_and_photos_are_public_endpoints(self):
        self.assertTrue(self.lot["pos_available"])
        self.assertEqual(self.lot["pos_url"], POS_URL)
        self.assertEqual(
            self.lot["images"],
            [f"{API}/asset-property/pub/download-property-image?uuid={IMAGE_UUID}"],
        )

    def test_a_lot_without_pos_says_so(self):
        lot = parse_item(fixture("pah-search.json")["result"]["content"][1])
        self.assertEqual(lot["ref"], NOPOS_REF)
        self.assertFalse(lot["pos_available"])
        self.assertIsNone(lot["pos_url"])
        self.assertIn("BAYVIEW COURT", lot["address"])

    def test_parse_rooms_and_banks(self):
        rooms = parse_rooms(fixture("pah-rooms.json")["result"])
        self.assertEqual(len(rooms), 3)
        self.assertEqual(rooms[0]["auction_date"], "2026-12-31")
        self.assertEqual(rooms[0]["auction_time"], "10:30 AM")
        self.assertEqual(rooms[0]["bank"], "Koperasi Co-opbank Pertama Malaysia Berhad")
        banks = parse_banks(fixture("pah-banks.json")["result"])
        self.assertEqual({bank["name"] for bank in banks}, {"CIMB Bank Berhad", "Public Bank Berhad"})
        public = [bank for bank in banks if bank["name"] == "Public Bank Berhad"][0]
        self.assertEqual(public["short_name"], "Public Bank Berhad")
        self.assertEqual(public["uuid"], PUBLIC_BANK_UUID)


class ClientTest(unittest.TestCase):
    def setUp(self):
        self.http = FakeHttp()
        self.client = PahClient(http=self.http)

    def test_search_maps_filters_onto_the_json_body(self):
        self.client.search(
            keyword="Shah Alam",
            bank="public bank",
            auction_date="19-01-2027",
            page=2,
            page_size=50,
        )
        _method, url, payload, content_type = self.http.calls[-1]
        self.assertEqual(url, f"{API}/pub/search-property-room-asset")
        self.assertEqual(content_type, "application/json")
        self.assertEqual(payload["address"], "Shah Alam")
        self.assertEqual(payload["selectedBankUuid"], PUBLIC_BANK_UUID)
        self.assertEqual(payload["auctionDate"], "2027-01-19")
        self.assertEqual(payload["currentPage"], 1)
        self.assertEqual(payload["pageSize"], 50)

    def test_unknown_bank_is_rejected_with_the_available_names(self):
        with self.assertRaises(ValueError) as caught:
            self.client.search(bank="Bank Of Nowhere")
        self.assertIn("unknown bank", str(caught.exception))
        self.assertIn("Public Bank", str(caught.exception))

    def test_pagination_is_read_from_the_spring_page(self):
        result = self.client.search(page_size=2)
        self.assertEqual(result["page"], 1)
        self.assertEqual(result["pages"], 71)
        self.assertEqual(result["total"], 141)
        self.assertEqual(len(result["items"]), 2)

    def test_page_size_is_capped(self):
        self.client.search(page_size=5000)
        self.assertEqual(self.http.calls[-1][2]["pageSize"], 100)

    def test_empty_result_is_not_an_error(self):
        result = self.client.search(keyword="MONT KIARA")
        self.assertEqual(result["items"], [])
        self.assertEqual(result["pages"], 1)

    def test_iter_search_stops_when_the_page_repeats(self):
        lots = list(self.client.iter_search(max_pages=5))
        self.assertEqual([lot["ref"] for lot in lots], [REF, NOPOS_REF])

    def test_detail_by_reference_is_case_insensitive(self):
        lot = self.client.detail("pah42520")
        self.assertEqual(lot["ref"], REF)
        self.assertEqual(self.http.calls[-1][2]["fileReference"], "pah42520")

    def test_detail_by_uuid_scans_the_live_lots(self):
        lot = self.client.detail(ROOM_ASSET_UUID)
        self.assertEqual(lot["ref"], REF)

    def test_detail_by_url(self):
        lot = self.client.detail(f"https://ebid.auctions.com.my/#/public/property-details/{ROOM_ASSET_UUID}")
        self.assertEqual(lot["uuid"], ROOM_ASSET_UUID)

    def test_unknown_lot_raises(self):
        with self.assertRaises(NotFound):
            self.client.detail("PAH99999")

    def test_rooms_get_lot_counts_from_the_search(self):
        rooms = self.client.rooms()
        self.assertEqual(rooms[0]["lots"], 1)
        self.assertEqual(rooms[1]["lots"], 1)
        self.assertEqual(rooms[2]["lots"], 0)

    def test_pos_link_and_download(self):
        link = self.client.pos_link(REF)
        self.assertEqual(link["url"], POS_URL)
        self.assertEqual(link["filename"], "pah-PAH42520-pos.pdf")
        with tempfile.TemporaryDirectory() as folder:
            saved = self.client.download_pos(REF, directory=folder)
            self.assertTrue(saved["downloaded"])
            path = Path(folder) / "pah-PAH42520-pos.pdf"
            self.assertEqual(path.read_bytes(), b"%PDF-1.7 pah")
            again = self.client.download_pos(REF, directory=folder)
            self.assertFalse(again["downloaded"])
            forced = self.client.download_pos(REF, directory=folder, force=True)
            self.assertTrue(forced["downloaded"])

    def test_pos_without_a_file_raises(self):
        with self.assertRaises(NotFound):
            self.client.download_pos(NOPOS_REF, directory=tempfile.mkdtemp())

    def test_find_scores_the_full_listing_address(self):
        matches = self.client.find(NADAYU_ADDRESS, limit=3)
        self.assertTrue(matches)
        self.assertEqual(matches[0]["ref"], REF)
        self.assertGreaterEqual(matches[0]["score"], 0.5)

    def test_find_rejects_a_different_estate(self):
        self.assertEqual(self.client.find("Empire Damansara, No. 2, Jalan PJU 8/8A, 47820 Petaling Jaya"), [])

    def test_find_without_an_address_does_not_hit_the_api(self):
        self.assertEqual(self.client.find(""), [])
        self.assertEqual(self.http.calls, [])


class CliTest(unittest.TestCase):
    def run_cli(self, argv, client, an_client=None):
        out, err = io.StringIO(), io.StringIO()
        original_pah, original_client = cli.make_pah, cli.make_client
        cli.make_pah = lambda args: client
        if an_client is not None:
            cli.make_client = lambda args: an_client
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(argv)
        finally:
            cli.make_pah, cli.make_client = original_pah, original_client
        return code, out.getvalue(), err.getvalue()

    def client(self):
        return PahClient(http=FakeHttp())

    def test_list(self):
        code, out, _err = self.run_cli(["pah", "list", "--keyword", "Shah Alam"], self.client())
        self.assertEqual(code, 0)
        self.assertIn(REF, out)
        self.assertIn("550,000", out)
        self.assertIn("2 lots", out)

    def test_list_json(self):
        code, out, _err = self.run_cli(["pah", "list", "--json"], self.client())
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["total"], 141)
        self.assertEqual(payload["items"][0]["ref"], REF)

    def test_list_walks_pages(self):
        code, out, _err = self.run_cli(["pah", "list", "--pages", "2"], self.client())
        self.assertEqual(code, 0)
        self.assertIn(REF, out)

    def test_list_rejects_an_unknown_bank(self):
        code, _out, err = self.run_cli(["pah", "list", "--bank", "Nowhere Bank"], self.client())
        self.assertEqual(code, 1)
        self.assertIn("unknown bank", err)

    def test_show(self):
        code, out, _err = self.run_cli(["pah", "show", REF], self.client())
        self.assertEqual(code, 0)
        self.assertIn("Koperasi Co-opbank Pertama", out)
        self.assertIn("M/S Goh Rafidah Tan", out)
        self.assertIn("RM 550,000", out)
        self.assertIn("POS          yes", out)

    def test_show_json(self):
        code, out, _err = self.run_cli(["pah", "show", REF, "--json"], self.client())
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["ref"], REF)

    def test_pos_link_only(self):
        code, out, _err = self.run_cli(["pah", "pos", REF, "--link"], self.client())
        self.assertEqual(code, 0)
        self.assertIn(POS_URL, out)
        self.assertIn("pah-PAH42520-pos.pdf", out)

    def test_pos_downloads(self):
        with tempfile.TemporaryDirectory() as folder:
            code, out, _err = self.run_cli(["pah", "pos", REF, "-o", folder], self.client())
            self.assertEqual(code, 0)
            self.assertIn("saved", out)
            self.assertTrue((Path(folder) / "pah-PAH42520-pos.pdf").exists())

    def test_pos_without_a_file_exits_non_zero(self):
        code, _out, err = self.run_cli(["pah", "pos", NOPOS_REF, "--link"], self.client())
        self.assertEqual(code, 1)
        self.assertIn("has no POS file", err)

    def test_rooms(self):
        code, out, _err = self.run_cli(["pah", "rooms"], self.client())
        self.assertEqual(code, 0)
        self.assertIn("(Koperasi) KUALA LUMPUR 31-12-2026", out)
        self.assertIn("3 rooms", out)

    def test_banks(self):
        code, out, _err = self.run_cli(["pah", "banks"], self.client())
        self.assertEqual(code, 0)
        self.assertIn("Public Bank Berhad", out)

    def test_no_subcommand_prints_usage(self):
        code, _out, err = self.run_cli(["pah"], self.client())
        self.assertEqual(code, 2)
        self.assertIn("usage: auction pah", err)

    def test_match(self):
        class FakeAuctionNetwork:
            def detail(self, target):
                return {"address": NADAYU_ADDRESS}

        code, out, _err = self.run_cli(["pah", "match", REF], self.client(), an_client=FakeAuctionNetwork())
        self.assertEqual(code, 0)
        self.assertIn("Property Auction House candidates", out)
        self.assertIn(REF, out)
        self.assertIn("Koperasi Co-opbank Pertama", out)

    def test_match_reports_no_candidate(self):
        class NoHits(PahClient):
            def find(self, address, limit=3, **kwargs):
                return []

        class FakeAuctionNetwork:
            def detail(self, target):
                return {"address": NADAYU_ADDRESS}

        code, _out, err = self.run_cli(
            ["pah", "match", REF], NoHits(http=FakeHttp()), an_client=FakeAuctionNetwork()
        )
        self.assertEqual(code, 1)
        self.assertIn("no PAH lot matched", err)


if __name__ == "__main__":
    unittest.main()
