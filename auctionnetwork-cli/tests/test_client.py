import tempfile
import unittest
from pathlib import Path

from auctionnetwork_cli.client import (
    SORT_KEYS,
    AuctionNetworkClient,
    NotFound,
    document_filename,
    flyer_filename,
    parse_auction_info,
    parse_calendar,
    parse_detail,
    parse_documents,
    parse_fair_detail,
    parse_fairs,
    parse_search,
    state_from_address,
)

FIXTURES = Path(__file__).parent / "fixtures"
EXPLORE_URL = "https://www.auctionnetwork.com.my/explore"
FAIR_URL = "https://www.auctionnetwork.com.my/auction-fairs/f261223visionhlb1030am"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class FakeHttp:
    """Serves fixtures by path and records the params each call used."""

    def __init__(self):
        self.calls = []
        self.body = b"\xff\xd8\xff\xe0fake-image"
        self.files = {}

    def get(self, url, params=None):
        self.calls.append((url, dict(params or {})))
        path = url.split("auctionnetwork.com.my", 1)[-1]
        if path.startswith("/explore"):
            if params and params.get("q") == "227984":
                return fixture("explore-page1.html")
            return fixture("explore-page1.html")
        if path.startswith("/properties/"):
            return fixture("property-detail.html")
        if path == "/auction-fairs":
            return fixture("fairs-calendar.html")
        if path.startswith("/auction-fairs/"):
            return fixture("fair-detail.html")
        raise AssertionError(f"unexpected url {url}")

    def get_bytes(self, url, params=None):
        self.calls.append((url, dict(params or {})))
        return self.body


class ParseSearchTest(unittest.TestCase):
    def test_counts_and_cards(self):
        result = parse_search(fixture("explore-page1.html"))
        self.assertEqual(result["total"], 3504)
        self.assertEqual(result["last_page"], 292)
        self.assertEqual(result["current_page"], 1)
        self.assertEqual(len(result["items"]), 12)

    def test_first_card(self):
        item = parse_search(fixture("explore-page1.html"))["items"][0]
        self.assertEqual(item["slug"], "dataran-setia-5-taman-bemban-setia-31000-batu-gajah-perak-1")
        self.assertEqual(item["reserved_price"], 228000.0)
        self.assertEqual(item["auction_date"], "2027-01-28")
        self.assertEqual(item["tenure"], "Leasehold")
        self.assertEqual(item["land_area"], 1399.0)
        self.assertEqual(item["state"], "Perak")
        self.assertEqual(item["status"], "Active")
        self.assertIsNone(item["photo"])

    def test_card_with_photo(self):
        page = (
            '<article class="listing-row">'
            '<a class="listing-photo" href="https://www.auctionnetwork.com.my/properties/laman-seri-harmoni-2"'
            " style=\"background-image:url('/storage/properties/2026/12/a.jpg')\""
            ' aria-label="View"><span class="listing-ribbon active">Active</span></a>'
            '<div class="listing-detail"><h3><a href="https://www.auctionnetwork.com.my/properties/laman-seri-harmoni-2">'
            "Laman Seri Harmoni, Kuala Lumpur</a></h3>"
            '<p class="listing-subtype">Apartment</p><p class="listing-price">RM 300,000.00</p>'
            '<table class="listing-specs"><tbody>'
            '<tr><th>Auction Date</th><td class="sep">:</td><td><span class="">11th January 2027 (Mon)</span></td></tr>'
            '<tr><th>Tenure</th><td class="sep">:</td><td>Leasehold</td></tr>'
            '<tr><th>Built Up</th><td class="sep">:</td><td>1,012.00 sq. ft.</td></tr>'
            '<tr><th>Restriction</th><td class="sep">:</td><td>Malay Reserve</td></tr>'
            "</tbody></table></div></article>"
        )
        item = parse_search(page)["items"][0]
        self.assertEqual(
            item["photo"], "https://www.auctionnetwork.com.my/storage/properties/2026/12/a.jpg"
        )
        self.assertEqual(item["built_up"], 1012.0)
        self.assertEqual(item["restriction"], "Malay Reserve")
        self.assertEqual(item["state"], "Kuala Lumpur")


class ParseDetailTest(unittest.TestCase):
    def setUp(self):
        self.detail = parse_detail(
            fixture("property-detail.html"),
            "https://www.auctionnetwork.com.my/properties/dataran-setia-5-taman-bemban-setia-31000-batu-gajah-perak-1",
        )

    def test_basic_fields(self):
        self.assertEqual(self.detail["property_id"], 227984)
        self.assertEqual(self.detail["auction_date"], "2027-01-28")
        self.assertEqual(self.detail["auction_time"], "11:00")
        self.assertEqual(self.detail["reserved_price"], 228000.0)
        self.assertEqual(self.detail["property_type"], "Terrace / Link / Townhouse")
        self.assertEqual(self.detail["state"], "Perak")
        self.assertEqual(self.detail["tenure"], "Leasehold")
        self.assertEqual(self.detail["land_area"], 1399.0)
        self.assertIsNone(self.detail["built_up"])
        self.assertEqual(self.detail["status"], "Active")
        self.assertEqual(self.detail["listing_type"], "Auction")

    def test_gated_flags(self):
        self.assertTrue(self.detail["premium_gated"])
        self.assertTrue(self.detail["documents_gated"])
        self.assertEqual(self.detail["previous_auctions"], [])

    def test_auction_info_is_gated_for_anonymous_visitors(self):
        info = self.detail["auction_info"]
        self.assertEqual(
            set(info),
            {
                "plaintiff_assignee",
                "auctioneer",
                "auction_venue",
                "auction_time",
                "borrower",
                "solicitor",
                "description",
            },
        )
        self.assertTrue(all(value is None for value in info.values()))
        self.assertEqual(len(self.detail["auction_info_gated"]), 7)
        self.assertIn("PLAINTIFF / ASSIGNEE", self.detail["auction_info_gated"])

    def test_documents_are_gated_for_anonymous_visitors(self):
        self.assertEqual(self.detail["documents"], [])
        self.assertEqual(self.detail["document_labels"], ["Other Document"])

    def test_previous_auctions_without_prices(self):
        detail = parse_detail(
            fixture("property-detail-history.html"),
            "https://www.auctionnetwork.com.my/properties/taman-manjung-point-seksyen-2-32040-seri-manjung-perak",
        )
        self.assertEqual(detail["property_id"], 227983)
        self.assertEqual(len(detail["previous_auctions"]), 1)
        row = detail["previous_auctions"][0]
        self.assertEqual(row["auction_date"], "2026-08-18")
        self.assertIsNone(row["reserved_price"])


PREMIUM_DETAIL = """
<section class="property-section">
  <div class="section-title-row"><h2>Full Auction Info</h2></div>
  <dl class="info-grid">
    <div><dt>PLAINTIFF / ASSIGNEE</dt><dd>CIMB Bank Berhad</dd></div>
    <div><dt>Auctioneer</dt><dd>Rajan Auctioneers Sdn Bhd 03-33749312</dd></div>
    <div><dt>Auction Venue</dt><dd><a href="https://www.rajanauctioneers.com">www.rajanauctioneers.com</a></dd></div>
    <div><dt>Auction Time</dt><dd>2.30 PM</dd></div>
    <div><dt>Borrower</dt><dd>Tan Ah Kow</dd></div>
    <div><dt>Solicitor</dt><dd>Tan &amp; Partners</dd></div>
    <div class="full"><dt>Description</dt><dd>2 storey terrace, 4 bedrooms, vacant possession</dd></div>
  </dl>
</section>
<aside>
  <div class="doc-actions">
    <a class="button doc-btn" href="/storage/documents/abc/POS_KLM26000001.pdf" download="POS_KLM26000001.pdf">Proclamation of Sale</a>
    <a class="button doc-btn" href="https://www.auctionnetwork.com.my/storage/documents/abc/report.pdf">Valuation Report</a>
    <small class="doc-hint">🔒 Members only — <a href="https://www.auctionnetwork.com.my/premium-memberships">upgrade to download</a></small>
  </div>
</aside>
"""


class ParseAuctionInfoTest(unittest.TestCase):
    """The valuable fields only render for members; the parser reads whatever is there."""

    def test_values_are_read(self):
        info, gated = parse_auction_info(PREMIUM_DETAIL)
        self.assertEqual(info["plaintiff_assignee"], "CIMB Bank Berhad")
        self.assertEqual(info["auctioneer"], "Rajan Auctioneers Sdn Bhd 03-33749312")
        self.assertEqual(info["auction_venue"], "www.rajanauctioneers.com")
        self.assertEqual(info["auction_time"], "2.30 PM")
        self.assertEqual(info["borrower"], "Tan Ah Kow")
        self.assertEqual(info["solicitor"], "Tan & Partners")
        self.assertEqual(info["description"], "2 storey terrace, 4 bedrooms, vacant possession")
        self.assertEqual(gated, [])

    def test_gated_block_reports_labels(self):
        page = (
            '<h2>Full Auction Info</h2><dl class="info-grid">'
            '<div><dt>Auctioneer</dt><dd>'
            '<a class="upgrade-inline" href="https://x/premium-memberships">Upgrade membership to view</a>'
            "</dd></div></dl></section>"
        )
        info, gated = parse_auction_info(page)
        self.assertIsNone(info["auctioneer"])
        self.assertEqual(gated, ["Auctioneer"])

    def test_unknown_labels_are_ignored(self):
        page = '<h2>Full Auction Info</h2><dl><div><dt>Case No</dt><dd>123</dd></div></dl></section>'
        info, gated = parse_auction_info(page)
        self.assertEqual(info, {})
        self.assertEqual(gated, [])


class ParseDocumentsTest(unittest.TestCase):
    def test_download_links(self):
        documents, gated = parse_documents(PREMIUM_DETAIL)
        self.assertEqual(gated, [])
        self.assertEqual(len(documents), 2)
        self.assertEqual(documents[0]["name"], "POS_KLM26000001.pdf")
        self.assertEqual(documents[0]["label"], "Proclamation of Sale")
        self.assertEqual(
            documents[0]["url"], "https://www.auctionnetwork.com.my/storage/documents/abc/POS_KLM26000001.pdf"
        )
        self.assertEqual(documents[1]["name"], "Valuation Report.pdf")
        self.assertEqual(documents[1]["url"], "https://www.auctionnetwork.com.my/storage/documents/abc/report.pdf")

    def test_upgrade_link_is_not_a_document(self):
        documents, gated = parse_documents(
            '<div class="doc-actions"><button data-gated-doc>Other Document</button>'
            '<small class="doc-hint"><a href="https://x/premium-memberships">upgrade to download</a></small></div>'
        )
        self.assertEqual(documents, [])
        self.assertEqual(gated, ["Other Document"])


class ParseFairsTest(unittest.TestCase):
    def test_table(self):
        result = parse_fairs(fixture("fairs-calendar.html"))
        self.assertEqual(result["month"], "January 2027")
        self.assertEqual(len(result["fairs"]), 36)
        first = result["fairs"][0]
        self.assertEqual(first["slug"], "f261223visionhlb1030am")
        self.assertEqual(first["date"], "2027-01-04")
        self.assertEqual(first["time"], "10:30")
        self.assertEqual(first["properties_url"], EXPLORE_URL + "?auction_fair=f261223visionhlb1030am")
        self.assertEqual(len(first["flyers"]), 1)
        self.assertTrue(first["flyers"][0]["url"].startswith("https://www.auctionnetwork.com.my/storage/"))

    def test_calendar(self):
        days = parse_calendar(fixture("fairs-calendar.html"))
        self.assertEqual(days[0], {"date": "2027-01-04", "day": 4, "count": 2})
        self.assertEqual(days[1]["count"], 15)

    def test_fair_detail(self):
        fair = parse_fair_detail(fixture("fair-detail.html"), FAIR_URL)
        self.assertEqual(fair["slug"], "f261223visionhlb1030am")
        self.assertEqual(fair["title"], "F261223VISIONHLB(10.30am)")
        self.assertEqual(fair["date"], "2027-01-04")
        self.assertEqual(fair["time"], "10:30")
        self.assertEqual(fair["auctioneer"], "Vision Skybidz Auction Centre Sdn Bhd 07-2763383")
        self.assertEqual(len(fair["properties"]), 2)
        self.assertEqual(fair["properties"][0]["reserved_price"], 1500000.0)
        self.assertEqual(len(fair["flyers"]), 1)
        self.assertEqual(fair["flyers"][0]["name"], "260104VISIONHLB.jpg")


class ClientTest(unittest.TestCase):
    def make(self):
        http = FakeHttp()
        client = AuctionNetworkClient(http=http, cache_dir=tempfile.mkdtemp())
        return client, http

    def test_search_maps_params(self):
        client, http = self.make()
        result = client.search(
            page=2,
            q="condo",
            state="Selangor",
            category="Terrace / Link / Townhouse",
            min_price=300000,
            max_price=500000,
            listing_type="Auction",
            auction_fair="270111-rajanmbb",
            sort="price-asc",
        )
        self.assertEqual(result["total"], 3504)
        _url, params = http.calls[-1]
        self.assertEqual(
            params,
            {
                "q": "condo",
                "state": "Selangor",
                "category": "Terrace / Link / Townhouse",
                "min_price": "300000",
                "max_price": "500000",
                "listing_type": "Auction",
                "auction_fair": "270111-rajanmbb",
                "sort": SORT_KEYS["price-asc"],
                "page": 2,
            },
        )

    def test_iter_items_stops_after_pages(self):
        client, http = self.make()
        items = list(client.iter_items(pages=2))
        self.assertEqual(len(items), 24)
        self.assertEqual(len(http.calls), 2)

    def test_detail_by_slug(self):
        client, http = self.make()
        detail = client.detail("dataran-setia-5-taman-bemban-setia-31000-batu-gajah-perak-1")
        self.assertEqual(detail["property_id"], 227984)
        self.assertEqual(
            http.calls[-1][0],
            "https://www.auctionnetwork.com.my/properties/dataran-setia-5-taman-bemban-setia-31000-batu-gajah-perak-1",
        )
        self.assertEqual(
            detail["url"],
            "https://www.auctionnetwork.com.my/properties/dataran-setia-5-taman-bemban-setia-31000-batu-gajah-perak-1",
        )

    def test_detail_by_id_searches_first(self):
        client, http = self.make()
        detail = client.detail("227984")
        self.assertEqual(detail["property_id"], 227984)
        self.assertEqual(http.calls[0][1], {"q": "227984", "page": 1})

    def test_missing_detail(self):
        client, _http = self.make()

        class Empty(FakeHttp):
            def get(self, url, params=None):
                return "<html><title>Not Found</title></html>"

        client.http = Empty()
        with self.assertRaises(NotFound):
            client.detail("nope")

    def test_fairs_and_calendar(self):
        client, http = self.make()
        fairs = client.fairs(month="2027-01", day="2027-01-04")
        self.assertEqual(http.calls[-1][1], {"month": "2027-01", "day": "2027-01-04"})
        self.assertEqual(len(fairs["fairs"]), 36)
        days = client.calendar()
        self.assertEqual(days[0]["date"], "2027-01-04")

    def test_fair_index_maps_properties_and_is_cached(self):
        client, http = self.make()
        index = client.fair_index(months=["2027-01"])
        entry = index["tropez-residence-jalan-persiaran-danga-perdana-80200-johor-bahru-johor-4"]
        self.assertTrue(entry["fair"])
        self.assertEqual(entry["auctioneer"], "Vision Skybidz Auction Centre Sdn Bhd 07-2763383")
        self.assertIn("Hong Leong Bank", entry["bank"])
        calls = len(http.calls)
        self.assertEqual(client.fair_index(), index)
        self.assertEqual(len(http.calls), calls)

    def test_fair(self):
        client, _http = self.make()
        fair = client.fair("f261223visionhlb1030am")
        self.assertEqual(fair["title"], "F261223VISIONHLB(10.30am)")

    def test_download_photos_and_flyers(self):
        client, http = self.make()
        folder = tempfile.mkdtemp()
        detail = {
            "slug": "demo-property",
            "photos": ["https://www.auctionnetwork.com.my/storage/properties/a.jpg"],
        }
        files = client.download_photos(detail, folder)
        self.assertEqual(files[0]["file"], str(Path(folder) / "demo-property-1.jpg"))
        self.assertTrue(Path(files[0]["file"]).exists())

        again = client.download_photos(detail, folder)
        self.assertFalse(again[0]["downloaded"])

        fair = {
            "slug": "f261223visionhlb1030am",
            "flyers": [{"url": "https://www.auctionnetwork.com.my/storage/auction-fairs/x.jpg", "name": "260104VISIONHLB.jpg"}],
        }
        documents = {
            "slug": "demo-property",
            "documents": [
                {
                    "url": "https://www.auctionnetwork.com.my/storage/documents/POS_KLM26000001.pdf",
                    "name": "POS_KLM26000001.pdf",
                    "label": "Proclamation of Sale",
                }
            ],
        }
        doc_files = client.download_documents(documents, folder)
        self.assertTrue(doc_files[0]["file"].endswith("demo-property-POS_KLM26000001.pdf"))
        self.assertTrue(Path(doc_files[0]["file"]).exists())

        saved = client.download_flyers(fair, folder)
        self.assertTrue(saved[0]["file"].endswith("-260104VISIONHLB.jpg"))
        self.assertTrue(Path(saved[0]["file"]).exists())
        self.assertEqual(http.body, b"\xff\xd8\xff\xe0fake-image")


class HelperTest(unittest.TestCase):
    def test_state_from_address(self):
        self.assertEqual(state_from_address("1, Jalan X, 43000 Kajang, Selangor"), "Selangor")
        self.assertEqual(state_from_address("Jalan Y, 50480 Kuala Lumpur"), "Kuala Lumpur")
        self.assertIsNone(state_from_address("Somewhere"))
        self.assertIsNone(state_from_address(None))

    def test_document_filename(self):
        document = {"name": "Proclamation of Sale.pdf", "url": "https://x/storage/documents/a.pdf"}
        self.assertEqual(
            document_filename(document, "demo-property"), "demo-property-Proclamation_of_Sale.pdf"
        )
        document = {"name": "report", "url": "https://x/storage/documents/a.pdf"}
        self.assertEqual(document_filename(document, "demo"), "demo-report.pdf")

    def test_flyer_filename(self):
        entry = {"url": "https://x/storage/auction-fairs/abc.jpg", "name": None}
        self.assertEqual(flyer_filename(entry, "270111-rajanmbb"), "270111-rajanmbb-abc.jpg")
        entry = {"url": "https://x/storage/auction-fairs/abc.jpg", "name": "260104VISIONHLB.jpg"}
        self.assertEqual(flyer_filename(entry, "270111-rajanmbb"), "270111-rajanmbb-260104VISIONHLB.jpg")


if __name__ == "__main__":
    unittest.main()
