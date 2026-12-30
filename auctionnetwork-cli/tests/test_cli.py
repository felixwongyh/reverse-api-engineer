import argparse
import contextlib
import io
import unittest

from auctionnetwork_cli.cli import ITEM_COLUMNS, emit, flatten, print_detail, render_table


def item(**overrides):
    data = {
        "auction_date": "2027-01-28",
        "auction_time": "11:00",
        "reserved_price": 228000.0,
        "subtype": "Single Storey Terrace House",
        "tenure": "Leasehold",
        "state": "Perak",
        "address": "Dataran Setia 5, Taman Bemban Setia, 31000 Batu Gajah, Perak",
    }
    data.update(overrides)
    return data


class RenderTest(unittest.TestCase):
    def test_table_has_header_and_values(self):
        table = render_table(ITEM_COLUMNS, [item()], width=160)
        lines = table.splitlines()
        self.assertTrue(lines[0].startswith("DATE"))
        self.assertIn("228,000", lines[2])
        self.assertIn("Perak", lines[2])

    def test_missing_values_are_dashes(self):
        table = render_table(ITEM_COLUMNS, [item(auction_time=None, tenure=None)], width=160)
        self.assertIn(" - ", table.splitlines()[2])


class DetailTest(unittest.TestCase):
    def test_print_detail(self):
        detail = {
            "property_id": 227984,
            "address": "Dataran Setia 5, Perak",
            "subtype": "Single Storey Terrace House",
            "property_type": "Terrace / Link / Townhouse",
            "state": "Perak",
            "tenure": "Leasehold",
            "restriction": None,
            "land_area": 1399.0,
            "land_area_unit": "sq. ft.",
            "built_up": None,
            "built_up_unit": None,
            "reserved_price": 228000.0,
            "auction_date": "2027-01-28",
            "auction_time": "11:00",
            "auction_date_label": "28th January 2027 (Thurs), 11.00AM",
            "listing_type": "Auction",
            "status": "Active",
            "photos": ["https://example.test/1.jpg"],
            "previous_auctions": [
                {"auction_date": "2026-08-18", "reserved_price": None},
            ],
            "premium_gated": True,
            "url": "https://www.auctionnetwork.com.my/properties/demo",
        }
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            print_detail(detail)
        output = buffer.getvalue()
        self.assertIn("Property #227984", output)
        self.assertIn("RM 228,000", output)
        self.assertIn("Previous auctions (1)", output)
        self.assertIn("members-only", output)


class EmitTest(unittest.TestCase):
    def run_emit(self, **flags):
        args = argparse.Namespace(**{"json": False, "csv": False, **flags})
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            emit([item()], args, ITEM_COLUMNS, total=3504)
        return buffer.getvalue()

    def test_json_output(self):
        output = self.run_emit(json=True)
        self.assertIn('"reserved_price": 228000.0', output)
        self.assertIn('"auction_date": "2027-01-28"', output)

    def test_csv_output(self):
        output = self.run_emit(csv=True)
        self.assertIn("auction_date,auction_time,reserved_price", output)
        self.assertIn("2027-01-28,11:00,228000.0", output)

    def test_table_output_mentions_total(self):
        output = self.run_emit()
        self.assertIn("1 result(s) of 3,504 matching", output)

    def test_empty(self):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            emit([], argparse.Namespace(json=False, csv=False), ITEM_COLUMNS)
        self.assertIn("No results.", buffer.getvalue())

    def test_flatten_drops_nested(self):
        self.assertEqual(flatten({"a": 1, "b": [1, 2], "c": {"d": 1}}), {"a": 1})


if __name__ == "__main__":
    unittest.main()
