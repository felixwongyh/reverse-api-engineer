import pathlib
import unittest

from elelong_cli import parse


class MoneyTest(unittest.TestCase):
    def test_rm(self):
        self.assertEqual(parse.money("RM 1,234,567.00"), 1234567.0)
        self.assertEqual(parse.money("Harga Reserve RM250,000"), 250000.0)

    def test_empty(self):
        self.assertIsNone(parse.money(""))
        self.assertIsNone(parse.money(None))
        self.assertIsNone(parse.money("tiada"))


class DateTest(unittest.TestCase):
    def test_numeric(self):
        self.assertEqual(parse.malay_date("12/03/2027"), "2027-03-12")
        self.assertEqual(parse.malay_date("12-03-2027"), "2027-03-12")
        self.assertEqual(parse.malay_date("2027-03-12"), "2027-03-12")

    def test_malay_month(self):
        self.assertEqual(parse.malay_date("5 Mac 2027"), "2027-03-05")
        self.assertEqual(parse.malay_date("22 Dis 2026"), "2026-12-22")
        self.assertEqual(parse.malay_date("3 Ogos 2026"), "2026-08-03")

    def test_unknown(self):
        self.assertIsNone(parse.malay_date("akan diumumkan"))
        self.assertIsNone(parse.malay_date(None))


class CleanTest(unittest.TestCase):
    def test_strips_tags_and_entities(self):
        self.assertEqual(parse.clean("<b>Rumah</b>&nbsp;Terrace\n  Lot"), "Rumah Terrace Lot")

    def test_title(self):
        self.assertEqual(parse.title("<html><head><title> e-Lelong : Utama </title></head>"), "e-Lelong : Utama")


if __name__ == "__main__":
    unittest.main()


FIXTURES = pathlib.Path(__file__).parent / "fixtures"


class DetailParseTest(unittest.TestCase):
    def setUp(self):
        self.page = (FIXTURES / "detail.html").read_text(encoding="utf-8")
        self.detail = parse.parse_detail(self.page, "99586")

    def test_auction_fields(self):
        self.assertEqual(self.detail["case_number"], "WA-38-2673-06/2026")
        self.assertEqual(self.detail["reserved_price"], 480000.0)
        self.assertEqual(self.detail["deposit"], 48000.0)
        self.assertEqual(self.detail["auction_at"], "2027-01-07T09:00")
        self.assertEqual(self.detail["number_of_properties"], "1")

    def test_pos_document(self):
        self.assertEqual(self.detail["pos_document_id"], "0f0f0f0f-1111-2222-3333-444444444444")
        self.assertIn("DocDownloader.aspx?DocumentID=", self.detail["pos_url"])
        self.assertNotIn("Inline", self.detail["pos_url"])

    def test_other_auctions_sidebar_is_not_this_listing_photos(self):
        """The sidebar shows five other listings on the same DocDownloader endpoint."""
        self.assertEqual(self.detail["photo_document_ids"], [])

    def test_own_photo_is_kept(self):
        page = (FIXTURES / "detail.html").read_text(encoding="utf-8").replace(
            '<div class="col-md-4 col-xs-12 other-auctions-col">',
            '<div class="property-photo"><img src="https://efs.kehakiman.gov.my/EFSWeb/'
            'DocDownloader.aspx?DocumentID=bbbbbbbb-0000-0000-0000-000000000009" /></div>'
            '<div class="col-md-4 col-xs-12 other-auctions-col">',
        )
        self.assertEqual(parse.photo_document_ids(page, "99586"),
                         ["bbbbbbbb-0000-0000-0000-000000000009"])

    def test_photo_linked_to_another_listing_is_dropped(self):
        page = ('<a href="/BidderWeb/Home/Detail/100320">'
                '<img src="https://efs.kehakiman.gov.my/EFSWeb/DocDownloader.aspx'
                '?DocumentID=cccccccc-0000-0000-0000-000000000001"></a>')
        self.assertEqual(parse.photo_document_ids(page, "99586"), [])
        self.assertEqual(parse.photo_document_ids(page, "100320"),
                         ["cccccccc-0000-0000-0000-000000000001"])

    def test_pos_is_never_one_of_the_photos(self):
        self.assertNotIn(self.detail["pos_document_id"], self.detail["photo_document_ids"])

    def test_property_fields(self):
        prop = self.detail["property"]
        self.assertIn("Jalan Damai Perdana", prop["address"])
        self.assertEqual(prop["property_id"], "210141")
        self.assertEqual(prop["title_number"], "H.S.(D) 138664")
        self.assertEqual(prop["lot_number"], "PT 52621")
        self.assertEqual(prop["state"], "Selangor")
        self.assertEqual(prop["district"], "Ulu Langat")
        self.assertEqual(prop["tenure"], "Freehold")
        self.assertEqual(prop["land_title"], "Building")
        self.assertEqual(prop["property_type"], "Terrace")
        self.assertEqual(prop["annual_rent"], 53.0)


class MsDateTest(unittest.TestCase):
    def test_dotnet_epoch(self):
        self.assertEqual(parse.ms_date("/Date(1799110800000)/"), "2027-01-05T09:00")

    def test_negative_epoch_is_none(self):
        self.assertIsNone(parse.ms_date("/Date(-2209017600000)/"))
        self.assertIsNone(parse.ms_date(None))
        self.assertIsNone(parse.ms_date("bukan tarikh"))

    def test_english_date(self):
        self.assertEqual(parse.english_date("Thu, 7 Jan 2027 09:00:00"), "2027-01-07T09:00")
        self.assertIsNone(parse.english_date(""))
