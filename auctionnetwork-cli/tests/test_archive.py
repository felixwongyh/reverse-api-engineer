import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from auctionnetwork_cli import archive
from auctionnetwork_cli import cli
from auctionnetwork_cli.client import NotFound


def detail(slug="demo-house", status="Active", reserve=250000.0, date="2027-01-28", pid=227984):
    return {
        "slug": slug,
        "property_id": pid,
        "address": "0 Jalan Demo, 43000 Kajang, Selangor",
        "state": "Selangor",
        "property_type": "Terrace / Link / Townhouse",
        "status": status,
        "auction_date": date,
        "reserved_price": reserve,
    }


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "archive.sqlite"
        self.store = archive.Archive(self.path)
        self.addCleanup(self.store.close)

    def test_records_and_reports_changes(self):
        self.assertTrue(self.store.record(detail()))
        self.assertFalse(self.store.record(detail()))
        self.assertTrue(self.store.record(detail(status="Sold")))
        rows = self.store.rows(status="Sold")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["address"], "0 Jalan Demo, 43000 Kajang, Selangor")

    def test_a_price_cut_counts_as_a_change(self):
        self.store.record(detail(reserve=250000.0))
        self.assertTrue(self.store.record(detail(reserve=220000.0)))
        self.assertEqual(self.store.rows()[0]["reserved_price"], 220000.0)

    def test_a_page_that_disappears_becomes_gone(self):
        self.store.record(detail())
        self.assertTrue(self.store.mark_gone("demo-house"))
        self.assertFalse(self.store.mark_gone("demo-house"))
        self.assertEqual(self.store.rows()[0]["status"], "Gone")

    def test_queries_filter_by_status_state_and_text(self):
        self.store.record(detail(), status="Sold")
        other = detail(slug="other-house", status="Called Off", pid=999999)
        other["address"] = "12 Jalan Lain, 11900 Bayan Lepas, Penang"
        self.store.record(other, status="Called Off")
        self.assertEqual([r["slug"] for r in self.store.rows(status="Sold")], ["demo-house"])
        self.assertEqual([r["slug"] for r in self.store.rows(q="227984")], ["demo-house"])
        self.assertEqual([r["slug"] for r in self.store.rows(q="jalan demo")], ["demo-house"])
        self.assertEqual(self.store.rows(state="Penang"), [])

    def test_gone_rows_get_a_readable_label(self):
        self.store.mark_gone("residensi-ksl-kangkar-tebrau-81100-johor-bahru-3")
        row = self.store.rows()[0]
        self.assertEqual(row["label"], "Residensi Ksl Kangkar Tebrau 81100 Johor Bahru")
        self.assertIsNone(row["address"])

    def test_stats_count_each_status(self):
        self.store.record(detail(), status="Sold")
        self.store.mark_gone("vanished-house")
        stats = self.store.stats()
        self.assertEqual(stats["total"], 2)
        self.assertEqual(stats["by_status"]["Sold"], 1)
        self.assertEqual(stats["by_status"]["Gone"], 1)


class FakeArchiveClient:
    """Just enough of the client for the scan: a sitemap and per-URL details."""

    def __init__(self, pages):
        self.pages = pages

    def sitemap(self):
        return [f"https://auctionnetwork.com.my/properties/{slug}" for slug in self.pages]

    def detail(self, url):
        slug = url.rsplit("/", 1)[-1]
        page = self.pages[slug]
        if page is None:
            raise NotFound(f"no property detail found for {url}")
        return page


class ScanTest(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "archive.sqlite"
        self.pages = {
            "sold-house": detail(slug="sold-house", status="Sold", date="2026-12-24"),
            "active-house": detail(slug="active-house"),
            "deleted-house": None,
        }

    def run_scan(self, argv=()):
        out, err = io.StringIO(), io.StringIO()
        original = cli.make_client
        cli.make_client = lambda args: FakeArchiveClient(self.pages)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["archive", "scan", "--file", str(self.path), *argv])
        finally:
            cli.make_client = original
        return code, out.getvalue()

    def test_scan_records_every_status(self):
        code, out = self.run_scan()
        self.assertEqual(code, 0)
        self.assertIn("Active 1", out)
        self.assertIn("Sold 1", out)
        self.assertIn("Gone 1", out)
        with archive.Archive(self.path) as store:
            self.assertEqual(
                {row["slug"]: row["status"] for row in store.rows()},
                {"sold-house": "Sold", "active-house": "Active", "deleted-house": "Gone"},
            )

    def test_scan_can_stop_early(self):
        code, out = self.run_scan(["--limit", "1"])
        self.assertEqual(code, 0)
        self.assertIn("scanned 1 pages", out)
        with archive.Archive(self.path) as store:
            self.assertEqual(store.stats()["total"], 1)

    def test_second_scan_changes_nothing(self):
        self.run_scan()
        _code, out = self.run_scan()
        self.assertIn("0 rows added or changed", out)


class ArchiveCliTest(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "archive.sqlite"
        with archive.Archive(self.path) as store:
            store.record(detail(), status="Sold")
            store.mark_gone("vanished-house")

    def run_cli(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_ls_prints_the_sold_row(self):
        code, out, _err = self.run_cli(["archive", "ls", "--file", str(self.path), "--status", "Sold"])
        self.assertEqual(code, 0)
        self.assertIn("0 Jalan Demo", out)
        self.assertIn("Gold", out)

    def test_ls_json_and_csv(self):
        code, out, _err = self.run_cli(
            ["archive", "ls", "--file", str(self.path), "--json"]
        )
        self.assertEqual(code, 0)
        self.assertEqual(len(json.loads(out)), 2)
        code, out, _err = self.run_cli(["archive", "ls", "--file", str(self.path), "--csv"])
        self.assertEqual(code, 0)
        self.assertIn("status,auction_date,reserved_price", out)

    def test_ls_explains_an_empty_filter(self):
        code, _out, err = self.run_cli(["archive", "ls", "--file", str(self.path), "--status", "Called Off"])
        self.assertEqual(code, 0)
        self.assertIn("scan", err)

    def test_stats(self):
        code, out, _err = self.run_cli(["archive", "stats", "--file", str(self.path)])
        self.assertEqual(code, 0)
        self.assertIn("Sold", out)
        self.assertIn("Gone", out)
