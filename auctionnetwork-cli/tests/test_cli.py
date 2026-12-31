import argparse
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from auctionnetwork_cli import cli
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


def detail(**overrides):
    data = {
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
        "previous_auctions": [{"auction_date": "2026-08-18", "reserved_price": None}],
        "premium_gated": True,
        "auction_info": {},
        "auction_info_gated": [],
        "documents": [],
        "document_labels": [],
        "url": "https://www.auctionnetwork.com.my/properties/demo",
    }
    data.update(overrides)
    return data


class DetailTest(unittest.TestCase):
    def output(self, **overrides):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            print_detail(detail(**overrides))
        return buffer.getvalue()

    def test_print_detail(self):
        output = self.output(
            auction_info={
                "plaintiff_assignee": None,
                "auctioneer": None,
                "auction_venue": None,
                "auction_time": None,
                "borrower": None,
                "solicitor": None,
                "description": None,
            },
            auction_info_gated=["PLAINTIFF / ASSIGNEE", "Auctioneer"],
            document_labels=["Other Document"],
        )
        self.assertIn("Property #227984", output)
        self.assertIn("RM 228,000", output)
        self.assertIn("Previous auctions (1)", output)
        self.assertIn("Full auction info", output)
        self.assertIn("Plaintiff    (members only)", output)
        self.assertIn("Documents    Other Document (members only)", output)

    def test_print_detail_with_values(self):
        output = self.output(
            auction_info={
                "plaintiff_assignee": "CIMB Bank Berhad",
                "auctioneer": "Rajan Auctioneers Sdn Bhd",
                "auction_venue": "www.rajanauctioneers.com",
                "auction_time": "2.30 PM",
                "borrower": "Tan Ah Kow",
                "solicitor": "Tan & Partners",
                "description": "2 storey terrace, 4 bedrooms",
            },
            documents=[{"url": "https://x/POS.pdf", "name": "POS.pdf", "label": "Proclamation of Sale"}],
        )
        self.assertIn("Plaintiff    CIMB Bank Berhad", output)
        self.assertIn("Auctioneer   Rajan Auctioneers Sdn Bhd", output)
        self.assertIn("Description  2 storey terrace, 4 bedrooms", output)
        self.assertIn("Documents    POS.pdf", output)
        self.assertNotIn("members only", output)


class ParserTest(unittest.TestCase):
    def test_fair_for_command_is_wired(self):
        from auctionnetwork_cli.cli import build_parser

        args = build_parser().parse_args(["fair-for", "227984", "--month", "2027-01"])
        self.assertEqual(args.command, "fair-for")
        self.assertEqual(args.month, ["2027-01"])

    def test_docs_command_is_wired(self):
        from auctionnetwork_cli.cli import build_parser

        args = build_parser().parse_args(["docs", "227984"])
        self.assertEqual(args.command, "docs")
        self.assertEqual(args.out, ".")
        self.assertFalse(args.force)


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


class ShowFromSavedPageTest(unittest.TestCase):
    """A premium member can hand over a saved page instead of a session cookie."""

    FIXTURES = Path(__file__).resolve().parent / "fixtures"
    SLUG = "https://www.auctionnetwork.com.my/properties/kampung-bemban-setia"

    def member_page(self) -> Path:
        html = (self.FIXTURES / "property-detail.html").read_text(encoding="utf-8")
        page = html.replace(
            '<a class="upgrade-inline" href="https://www.auctionnetwork.com.my/premium-memberships">'
            "Upgrade membership to view</a>",
            "<span>Hidden Value</span>",
        )
        path = Path(tempfile.mkdtemp()) / "member-view.html"
        path.write_text(page, encoding="utf-8")
        return path

    def run_cli(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_member_fields_come_out_of_the_saved_page(self):
        code, out, _err = self.run_cli(["show", self.SLUG, "--html", str(self.member_page())])
        self.assertEqual(code, 0)
        self.assertIn("Full auction info", out)
        self.assertEqual(out.count("Hidden Value"), 7)
        self.assertNotIn("Upgrade membership", out)

    def test_json_carries_the_member_fields(self):
        code, out, _err = self.run_cli(["show", self.SLUG, "--html", str(self.member_page()), "--json"])
        self.assertEqual(code, 0)
        detail = json.loads(out)
        self.assertEqual(detail["auction_info"]["borrower"], "Hidden Value")
        self.assertEqual(detail["auction_info_gated"], [])

    def test_anonymous_page_still_marks_the_fields_as_gated(self):
        code, out, _err = self.run_cli(
            ["show", self.SLUG, "--html", str(self.FIXTURES / "property-detail.html")]
        )
        self.assertEqual(code, 0)
        self.assertIn("members only", out)

    def test_missing_file_is_reported(self):
        code, _out, err = self.run_cli(["show", self.SLUG, "--html", "/tmp/does-not-exist.html"])
        self.assertEqual(code, 1)
        self.assertIn("cannot read", err)
