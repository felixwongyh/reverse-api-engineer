import tempfile
import unittest

from bidnow_cli.client import (
    BidNowClient,
    absolute,
    normalise_detail,
    normalise_item,
    pos_filename,
    to_float,
)


class ToFloatTest(unittest.TestCase):
    def test_values(self):
        self.assertEqual(to_float("1,300,000.00"), 1300000.0)
        self.assertIsNone(to_float(None))
        self.assertIsNone(to_float(""))
        self.assertIsNone(to_float("n/a"))


class NormaliseItemTest(unittest.TestCase):
    def test_active_record(self):
        record = {
            "id": 295976,
            "auction_date": "2027-01-04",
            "auction_time": "11:00 AM",
            "reserved_price": "240000.00",
            "bmv_percent": 0,
            "reference_number": "MLC26120159",
            "ap_auction_type_id": 2,
            "ap_listing_type_id": 1,
            "auction_result_price": None,
            "listing_type": {"id": 1, "name": "Bank Auction"},
            "auction_type": {"id": 2, "name": "LACA"},
            "property": {
                "title": "Unit A",
                "full_address": "No. 1, Jalan X",
                "slug_title": "unit-a",
                "ap_state_id": 5,
                "ap_property_type_id": 3,
                "built_up_size": "885.000",
                "aps": [{"auction_date": "2026-08-13"}],
            },
        }
        item = normalise_item(record, {5: "Melaka"}, {3: "Condominium / SOHO House / Apartment"}, "active")
        self.assertEqual(item["reserved_price"], 240000.0)
        self.assertEqual(item["state"], "Melaka")
        self.assertEqual(item["property_type"], "Condominium / SOHO House / Apartment")
        self.assertEqual(item["url"], "https://www.bidnow.my/auction-property/unit-a/295976")
        self.assertEqual(item["past_auction_dates"], ["2026-08-13"])

    def test_past_record_uses_nested_names(self):
        record = {
            "id": 1,
            "reserved_price": "100000.00",
            "auction_result_price": "120000.00",
            "property": {
                "title": "Unit B",
                "slug_title": "unit-b",
                "state": {"id": 4, "name": "Kuala Lumpur"},
                "property_type": {"id": 4, "name": "Flat House"},
            },
        }
        item = normalise_item(record, {}, {}, "past")
        self.assertEqual(item["state"], "Kuala Lumpur")
        self.assertEqual(item["sold_price"], 120000.0)


class NormaliseDetailTest(unittest.TestCase):
    def test_history_sorted_and_current_flagged(self):
        ap = {
            "id": 30,
            "reference_number": "R3",
            "auction_date": "2027-01-04",
            "auction_time": "11:00 AM",
            "reserved_price": "240000.00",
            "deposit_type_id": 1,
            "deposit_percent": 10,
            "listing_type": {"name": "Bank Auction"},
            "auction_type": {"name": "LACA"},
            "plaintiff_assignee": {"name": "Hong Leong Bank Berhad"},
        }
        prop = {
            "title": "Unit A",
            "aps": [
                {"id": 10, "auction_date": "2026-08-13", "reserved_price": "216000.00"},
                {"id": 30, "auction_date": "2027-01-04", "reserved_price": "240000.00"},
                {"id": 20, "auction_date": "2026-12-01", "reserved_price": "230000.00"},
            ],
        }
        detail = normalise_detail(ap, prop, "https://example.test/a/30")
        dates = [row["auction_date"] for row in detail["past_transactions"]]
        self.assertEqual(dates, ["2027-01-04", "2026-12-01", "2026-08-13"])
        self.assertTrue(detail["past_transactions"][0]["is_current"])
        self.assertEqual(detail["deposit"], "10%")
        self.assertEqual(detail["plaintiff_assignee"], "Hong Leong Bank Berhad")


class DetailUrlTest(unittest.TestCase):
    def test_build_url(self):
        self.assertEqual(
            BidNowClient._detail_url("295976"),
            "https://www.bidnow.my/auction-property/_/295976",
        )
        self.assertEqual(
            BidNowClient._detail_url("some-slug/12"),
            "https://www.bidnow.my/auction-property/some-slug/12",
        )
        url = "https://www.bidnow.my/auction-property/some-slug/12"
        self.assertEqual(BidNowClient._detail_url(url), url)


if __name__ == "__main__":
    unittest.main()


class FakeHttp:
    def __init__(self, payload: bytes):
        self.payload = payload
        self.calls = []

    def get_bytes(self, url, params=None):
        self.calls.append(url)
        return self.payload


class PosTest(unittest.TestCase):
    def test_absolute_encodes_spaces(self):
        self.assertEqual(
            absolute("files/upload/ap/1/pos_file/a b.pdf"),
            "https://www.bidnow.my/files/upload/ap/1/pos_file/a%20b.pdf",
        )
        self.assertIsNone(absolute(None))

    def test_pos_filename(self):
        self.assertEqual(pos_filename({"ap_id": 5, "reference": "KL26/12 34"}), "POS_KL26_12_34_5.pdf")
        self.assertEqual(pos_filename({"id": 7}), "POS_AP7_7.pdf")

    def test_history_carries_pos_url(self):
        ap = {"id": 2, "auction_date": "2027-01-01", "pos_file_path": "files/pos a.pdf"}
        prop = {
            "aps": [
                {"id": 1, "auction_date": "2026-01-01", "pos_file_path": "files/old.pdf"},
                {"id": 2, "auction_date": "2027-01-01", "pos_file_path": None},
            ]
        }
        detail = normalise_detail(ap, prop, "u")
        self.assertTrue(detail["pos_url"].endswith("files/pos%20a.pdf"))
        self.assertTrue(detail["past_transactions"][1]["pos_url"].endswith("files/old.pdf"))
        self.assertIsNone(detail["past_transactions"][0]["pos_url"])

    def test_pos_files_current_and_history(self):
        detail = {
            "id": 2,
            "reference_number": "R2",
            "auction_date": "2027-01-01",
            "pos_url": "https://x/2.pdf",
            "past_transactions": [
                {"id": 1, "reference_number": "R1", "auction_date": "2026-01-01",
                 "pos_url": "https://x/1.pdf", "is_current": False},
                {"id": 2, "reference_number": "R2", "auction_date": "2027-01-01",
                 "pos_url": "https://x/2.pdf", "is_current": True},
            ],
        }
        self.assertEqual(len(BidNowClient.pos_files(detail)), 1)
        self.assertEqual(len(BidNowClient.pos_files(detail, include_history=True)), 2)

    def test_download_writes_pdf_once(self):
        payload = b"%PDF-1.7\nhello"
        with tempfile.TemporaryDirectory() as tmp:
            client = BidNowClient(http=FakeHttp(payload), cache_dir=tmp)
            path, created = client.download("https://x/a.pdf", tmp, "a.pdf")
            self.assertTrue(created)
            self.assertEqual(path.read_bytes(), payload)
            _, created_again = client.download("https://x/a.pdf", tmp, "a.pdf")
            self.assertFalse(created_again)

    def test_download_rejects_html(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = BidNowClient(http=FakeHttp(b"<html>login</html>"), cache_dir=tmp)
            with self.assertRaises(Exception):
                client.download("https://x/a.pdf", tmp, "a.pdf")
