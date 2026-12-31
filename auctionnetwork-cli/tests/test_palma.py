import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from auctionnetwork_cli import cli
from auctionnetwork_cli.client import NotFound
from auctionnetwork_cli.match import THRESHOLD
from auctionnetwork_cli.palma import (
    BASE,
    LOOKUP_URL,
    PalmaClient,
    detail_url,
    document_filename,
    document_url,
    embedded,
    lot_id,
    parse_detail,
    parse_list,
    to_money,
)

FIXTURES = Path(__file__).parent / "fixtures"
EMPIRE_REF = "294224"
RIA_REF = "294718"
EMPIRE_POS = (
    "https://palma.bidnow.my/files/upload/ap/294224/pos_file/20261230_173906%2032992.pdf"
)
EMPIRE_ADDRESS = (
    "Empire Damansara, No. 2, Jalan PJU 8/8A, Damansara Perdana, 47820 Petaling Jaya, Selangor"
)

NAMES = {
    "state": {"13": "Selangor", "7": "Penang"},
    "property_type": {"3": "Condominium / SOHO House / Apartment", "9": "Flat House"},
    "tenure": {"1": "Leasehold", "2": "Freehold"},
    "auction_type": {"LACA": "LACA", "Non-LACA": "Non-LACA", "JomBid": "JomBid"},
}


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class FakeHttp:
    """Serves the captured pages plus BidNow's select2 vocabulary."""

    def __init__(self, listing: str | None = None, details: dict | None = None, pos: bytes = b"%PDF-1.4 palma"):
        self.calls: list[tuple] = []
        self.listing = fixture("palma-list.html") if listing is None else listing
        self.details = details if details is not None else {
            EMPIRE_REF: fixture("palma-detail.html"),
            RIA_REF: fixture("palma-detail-nopos.html"),
        }
        self.pos = pos

    def get(self, url, params=None):
        self.calls.append((url, dict(params or {})))
        if "/select2/auction_property/" in url:
            kind = url.rsplit("/", 1)[-1]
            results = [{"id": key, "text": label} for key, label in sorted(NAMES[kind].items())]
            return json.dumps({"results": results, "pagination": {"more": False}})
        if "/auction-property/" in url:
            ref = url.rstrip("/").rsplit("/", 1)[-1]
            if ref not in self.details:
                raise NotFound(f"no detail for {ref}")
            return self.details[ref]
        return self.listing

    def get_bytes(self, url, params=None):
        self.calls.append((url, dict(params or {})))
        return self.pos


class TempCacheClient(PalmaClient):
    def __init__(self, http=None, **kwargs):
        import tempfile as _tempfile

        self._tmp = Path(_tempfile.mkdtemp()) / "cache"
        super().__init__(http=http, cache_dir=self._tmp, **kwargs)


class HelpersTest(unittest.TestCase):
    def test_lot_id_from_id_url_and_slugless_url(self):
        self.assertEqual(lot_id("294224"), "294224")
        self.assertEqual(lot_id(f"{BASE}/auction-property/empire-soho/{EMPIRE_REF}"), EMPIRE_REF)
        self.assertEqual(lot_id(f"{BASE}/auction-property/-/{EMPIRE_REF}"), EMPIRE_REF)
        self.assertIsNone(lot_id("empire-soho"))
        self.assertIsNone(lot_id(""))

    def test_detail_url_keeps_the_id_and_accepts_a_placeholder_slug(self):
        self.assertEqual(detail_url("294224"), f"{BASE}/auction-property/-/294224")
        self.assertEqual(detail_url("294224", "empire-soho"), f"{BASE}/auction-property/empire-soho/294224")

    def test_document_url_quotes_the_space_in_the_file_name(self):
        self.assertEqual(
            document_url("files/upload/ap/294224/pos_file/20261230_173906 32992.pdf"),
            EMPIRE_POS,
        )
        self.assertIsNone(document_url(None))

    def test_document_filename_and_money(self):
        self.assertEqual(document_filename("294224"), "palma-294224-pos.pdf")
        self.assertEqual(to_money("250000.00"), 250000.0)
        self.assertEqual(to_money("RM 1,250,000"), 1250000.0)
        self.assertIsNone(to_money("pending"))
        self.assertIsNone(to_money(None))

    def test_embedded_returns_none_when_the_variable_is_missing(self):
        self.assertIsNone(embedded("<html></html>", "aps"))
        self.assertEqual(embedded(fixture("palma-list.html"), "aps")["total"], 118)


class ParseListTest(unittest.TestCase):
    def setUp(self):
        self.result = parse_list(fixture("palma-list.html"), NAMES)

    def test_pagination_comes_from_the_embedded_json(self):
        self.assertEqual(self.result["total"], 118)
        self.assertEqual(self.result["last_page"], 10)
        self.assertEqual(self.result["page"], 1)
        self.assertEqual(len(self.result["items"]), 2)

    def test_item_fields(self):
        empire = self.result["items"][0]
        self.assertEqual(empire["ref"], EMPIRE_REF)
        self.assertEqual(empire["reserve_price"], 250000.0)
        self.assertEqual(empire["auction_date"], "2027-01-08")
        self.assertEqual(empire["auction_time"], "11:00 AM")
        self.assertEqual(empire["reference"], "SL26120904")
        self.assertEqual(empire["auction_type"], "LACA")
        self.assertIn("Empire Soho 1", empire["address"])
        self.assertEqual(empire["url"], detail_url(EMPIRE_REF, "3rd-floor-block-c-empire-soho-1-empire-damansara-no-2-jalan-pju-8-8a-damansara-perdana-47820-petaling-jaya-selangor"))

    def test_ids_are_translated_through_the_lookup_tables(self):
        empire = self.result["items"][0]
        self.assertEqual(empire["state"], "Selangor")
        self.assertEqual(empire["property_type"], "Condominium / SOHO House / Apartment")
        self.assertEqual(empire["tenure"], "Leasehold")

    def test_unknown_id_falls_back_to_the_description_not_a_crash(self):
        result = parse_list(fixture("palma-list.html"), {})
        self.assertIsNone(result["items"][0]["state"])
        self.assertEqual(result["items"][0]["property_type"], "SOHO")

    def test_empty_page_has_no_items(self):
        result = parse_list("<html><script>var aps = {\"data\": [], \"total\": 0};</script></html>", NAMES)
        self.assertEqual(result["items"], [])
        self.assertEqual(result["total"], 0)


class ParseDetailTest(unittest.TestCase):
    def setUp(self):
        self.detail = parse_detail(fixture("palma-detail.html"), EMPIRE_REF)

    def test_cross_reference_fields(self):
        self.assertEqual(self.detail["ref"], EMPIRE_REF)
        self.assertEqual(self.detail["bank"], "Ambank(M) Berhad")
        self.assertIn("Zain Megat & Murad", self.detail["solicitor"])
        self.assertEqual(self.detail["defendant"], "EXAMPLE HOLDINGS SDN BHD")
        self.assertEqual(self.detail["venue"], "palma.bidnow.my")
        self.assertEqual(self.detail["auction_type"], "LACA")
        self.assertEqual(self.detail["listing_type"], "Bank Auction")
        self.assertEqual(self.detail["reserve_price"], 250000.0)
        self.assertEqual(self.detail["reference"], "SL26120904")
        self.assertEqual(self.detail["deposit_percent"], 10)

    def test_pos_and_flyer_are_public_file_urls(self):
        self.assertTrue(self.detail["pos_available"])
        self.assertEqual(self.detail["pos_url"], EMPIRE_POS)
        self.assertTrue(self.detail["flyer_url"].startswith(f"{BASE}/files/upload/ap/{EMPIRE_REF}/eflyer_file/"))

    def test_rounds_include_earlier_auctions_and_their_pos(self):
        rounds = self.detail["rounds"]
        self.assertEqual([entry["ref"] for entry in rounds], [EMPIRE_REF, "172121"])
        earlier = rounds[1]
        self.assertEqual(earlier["auction_date"], "2024-10-02")
        self.assertEqual(earlier["reserve_price"], 230000.0)
        self.assertIn("/172121/pos_file/", earlier["pos_url"])

    def test_a_lot_without_pos_reports_it(self):
        detail = parse_detail(fixture("palma-detail-nopos.html"), RIA_REF)
        self.assertFalse(detail["pos_available"])
        self.assertIsNone(detail["pos_url"])
        self.assertIn("Pangsapuri Ria", detail["address"])

    def test_a_page_without_the_variables_is_not_found(self):
        with self.assertRaises(NotFound):
            parse_detail("<html><body>blocked</body></html>", "1")


class ClientTest(unittest.TestCase):
    def test_filters_are_mapped_to_bidnow_parameter_names(self):
        http = FakeHttp()
        client = TempCacheClient(http=http)
        result = client.search(state="penang", property_type="condominium / soho", sort="price", page=2)
        url, params = http.calls[-1]
        self.assertEqual(url, f"{BASE}/properties/auction")
        self.assertEqual(params["state"], "Penang")
        self.assertEqual(params["property_type"], "Condominium / SOHO House / Apartment")
        self.assertEqual(params["sort"], "asc_auction_price")
        self.assertEqual(params["page"], 2)
        self.assertEqual(result["total"], 118)

    def test_keyword_is_sent_as_property_title(self):
        http = FakeHttp()
        TempCacheClient(http=http).search(keyword="EMPIRE")
        self.assertEqual(http.calls[-1][1]["property_title"], "EMPIRE")

    def test_unknown_filter_values_are_rejected_instead_of_silently_ignored(self):
        client = TempCacheClient(http=FakeHttp())
        with self.assertRaises(ValueError) as caught:
            client.search(state="Narnia")
        self.assertIn("Selangor", str(caught.exception))
        with self.assertRaises(ValueError):
            client.search(property_type="Spaceship")

    def test_lookups_are_fetched_once_and_cached(self):
        http = FakeHttp()
        client = TempCacheClient(http=http)
        client.search()
        first = len([call for call in http.calls if "/select2/" in call[0]])
        client.search()
        second = len([call for call in http.calls if "/select2/" in call[0]])
        self.assertEqual(first, 4)
        self.assertEqual(second, 4)
        cached = json.loads(client._cache_file.read_text())
        self.assertEqual(cached["names"]["state"]["13"], "Selangor")

    def test_lookup_url_points_at_bidnow_not_the_tenant(self):
        self.assertEqual(LOOKUP_URL.format(kind="state"), "https://www.bidnow.my/select2/auction_property/state")

    def test_iter_search_stops_on_the_last_page(self):
        client = TempCacheClient(http=FakeHttp())
        items = list(client.iter_search(max_pages=3))
        self.assertEqual([item["ref"] for item in items], [EMPIRE_REF, RIA_REF])

    def test_detail_by_bare_id_and_by_url(self):
        client = TempCacheClient(http=FakeHttp())
        self.assertEqual(client.detail(EMPIRE_REF)["ref"], EMPIRE_REF)
        self.assertEqual(client.detail(f"{BASE}/auction-property/empire/{EMPIRE_REF}")["ref"], EMPIRE_REF)
        with self.assertRaises(NotFound):
            client.detail("empire-soho")

    def test_history_returns_the_rounds(self):
        history = TempCacheClient(http=FakeHttp()).history(EMPIRE_REF)
        self.assertEqual(len(history["rounds"]), 2)
        self.assertIn("Empire Soho 1", history["address"])


class PosTest(unittest.TestCase):
    def test_pos_link_carries_the_public_pdf_url(self):
        link = TempCacheClient(http=FakeHttp()).pos_link(EMPIRE_REF)
        self.assertEqual(link["url"], EMPIRE_POS)
        self.assertEqual(link["filename"], "palma-294224-pos.pdf")
        self.assertTrue(link["available"])

    def test_download_writes_once_then_reuses_the_file(self):
        http = FakeHttp()
        client = TempCacheClient(http=http)
        with tempfile.TemporaryDirectory() as tmp:
            first = client.download_pos(EMPIRE_REF, directory=tmp)
            self.assertTrue(first["downloaded"])
            self.assertEqual(Path(first["file"]).read_bytes(), http.pos)
            second = client.download_pos(EMPIRE_REF, directory=tmp)
            self.assertFalse(second["downloaded"])

    def test_a_lot_without_pos_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(NotFound):
                TempCacheClient(http=FakeHttp()).download_pos(RIA_REF, directory=tmp)


class FindTest(unittest.TestCase):
    def test_a_matching_address_is_found_and_enriched_with_the_detail(self):
        matches = TempCacheClient(http=FakeHttp()).find(EMPIRE_ADDRESS)
        self.assertEqual([entry["ref"] for entry in matches], [EMPIRE_REF])
        self.assertGreaterEqual(matches[0]["score"], THRESHOLD)
        self.assertEqual(matches[0]["detail"]["bank"], "Ambank(M) Berhad")

    def test_a_different_street_is_not_reported(self):
        client = TempCacheClient(http=FakeHttp())
        matches = client.find("No. 9, Jalan Kenanga 7/5, Bandar Amanjaya, 08000 Sungai Petani, Kedah")
        self.assertEqual(matches, [])

    def test_no_address_means_no_requests(self):
        http = FakeHttp()
        self.assertEqual(TempCacheClient(http=http).find(None), [])
        self.assertEqual(http.calls, [])


class CliTest(unittest.TestCase):
    def run_cli(self, argv, client, an_client=None):
        out, err = io.StringIO(), io.StringIO()
        original_palma, original_client = cli.make_palma, cli.make_client
        cli.make_palma = lambda args: client
        if an_client is not None:
            cli.make_client = lambda args: an_client
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(argv)
        finally:
            cli.make_palma, cli.make_client = original_palma, original_client
        return code, out.getvalue(), err.getvalue()

    def client(self):
        return TempCacheClient(http=FakeHttp())

    def test_list(self):
        code, out, _err = self.run_cli(["palma", "list", "--state", "Selangor"], self.client())
        self.assertEqual(code, 0)
        self.assertIn("294224", out)
        self.assertIn("250,000", out)
        self.assertIn("Selangor", out)

    def test_list_json(self):
        code, out, _err = self.run_cli(["palma", "list", "--json"], self.client())
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["total"], 118)
        self.assertEqual(payload["items"][0]["ref"], EMPIRE_REF)

    def test_list_with_several_pages(self):
        code, out, _err = self.run_cli(["palma", "list", "--pages", "2"], self.client())
        self.assertEqual(code, 0)
        self.assertIn("294718", out)

    def test_bad_state_is_reported(self):
        code, _out, err = self.run_cli(["palma", "list", "--state", "Narnia"], self.client())
        self.assertEqual(code, 1)
        self.assertIn("unknown state", err)

    def test_show(self):
        code, out, _err = self.run_cli(["palma", "show", EMPIRE_REF], self.client())
        self.assertEqual(code, 0)
        self.assertIn("Ambank(M) Berhad", out)
        self.assertIn("SL26120904", out)
        self.assertIn("2027-01-08 11:00 AM", out)
        self.assertIn("Rounds (this lot + earlier)", out)

    def test_history(self):
        code, out, _err = self.run_cli(["palma", "history", EMPIRE_REF], self.client())
        self.assertEqual(code, 0)
        self.assertIn("2024-10-02", out)
        self.assertIn("230,000", out)

    def test_pos_link_only(self):
        code, out, _err = self.run_cli(["palma", "pos", EMPIRE_REF, "--link"], self.client())
        self.assertEqual(code, 0)
        self.assertIn(EMPIRE_POS, out)

    def test_pos_writes_the_pdf(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out, _err = self.run_cli(["palma", "pos", EMPIRE_REF, "-o", tmp], self.client())
            self.assertEqual(code, 0)
            self.assertIn("palma-294224-pos.pdf", out)
            self.assertTrue((Path(tmp) / "palma-294224-pos.pdf").exists())

    def test_pos_without_a_file_exits_non_zero(self):
        code, _out, err = self.run_cli(["palma", "pos", RIA_REF, "--link"], self.client())
        self.assertEqual(code, 1)
        self.assertIn("no POS file", err)

    def test_match(self):
        class FakeAuctionNetwork:
            def detail(self, target):
                return {"address": EMPIRE_ADDRESS, "reserved_price": 250000.0}

        code, out, _err = self.run_cli(
            ["palma", "match", EMPIRE_REF], self.client(), an_client=FakeAuctionNetwork()
        )
        self.assertEqual(code, 0)
        self.assertIn("Palma Auctioneers candidates", out)
        self.assertIn("Ambank(M) Berhad", out)
        self.assertIn(EMPIRE_POS, out)

    def test_match_reports_no_candidate(self):
        class NoHits(PalmaClient):
            def find(self, address, limit=3, **kwargs):
                return []

        class FakeAuctionNetwork:
            def detail(self, target):
                return {"address": EMPIRE_ADDRESS}

        code, _out, err = self.run_cli(
            ["palma", "match", EMPIRE_REF],
            NoHits(http=FakeHttp(), cache_dir=tempfile.mkdtemp()),
            an_client=FakeAuctionNetwork(),
        )
        self.assertEqual(code, 1)
        self.assertIn("no Palma lot matched", err)

    def test_lookups(self):
        code, out, _err = self.run_cli(["palma", "lookups"], self.client())
        self.assertEqual(code, 0)
        self.assertIn("Selangor", out)
        self.assertIn("Condominium / SOHO House / Apartment", out)

    def test_no_subcommand_prints_usage(self):
        code, _out, err = self.run_cli(["palma"], self.client())
        self.assertEqual(code, 2)
        self.assertIn("usage: auction palma", err)


if __name__ == "__main__":
    unittest.main()
