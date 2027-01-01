import io
import unittest
from contextlib import redirect_stdout

from datetime import datetime

from elelong_cli import cli, hours
from elelong_cli.http import HttpError


class FakeClient:
    def __init__(self, page='<input type="hidden" name="__RequestVerificationToken" value="t">', fail=False):
        self.page = page
        self.fail = fail
        self.cookie = None

    def home(self):
        if self.fail:
            raise HttpError("timed out")
        return self.page

    def search(self, **kwargs):
        return {"auctions": [{"id": "99586", "reserved_price": 480000.0,
                              "address": "No. 38, Jalan Damai Perdana 3/3A"}],
                "total": 1}


class Args:
    keyword = "cheras"


class CheckTest(unittest.TestCase):
    def run_check(self, client):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = cli.run_check(client, Args())
        return code, buffer.getvalue()

    def test_happy_path(self):
        code, out = self.run_check(FakeClient())
        self.assertEqual(code, 0)
        self.assertIn("session token found", out)
        self.assertIn("1 result(s)", out)
        self.assertIn("#99586", out)

    def test_reports_failure(self):
        code, out = self.run_check(FakeClient(fail=True))
        self.assertEqual(code, 1)
        self.assertIn("FAILED", out)

    def test_missing_token_is_a_failure(self):
        code, out = self.run_check(FakeClient(page="<html>maintenance</html>"))
        self.assertEqual(code, 1)
        self.assertIn("MISSING", out)

    def test_warns_during_the_closed_window(self):
        original = hours.now
        hours.now = lambda: datetime(2027, 1, 2, 21, 30)
        try:
            code, out = self.run_check(FakeClient())
        finally:
            hours.now = original
        self.assertEqual(code, 0)
        self.assertIn("closed 20:00-06:00 MYT", out)
        self.assertIn("reopens at 06:05", out)


if __name__ == "__main__":
    unittest.main()


class ExportTest(unittest.TestCase):
    def build(self, tmpdir, pos_fails=()):
        class Client:
            cookie = None

            def search(self, **kwargs):
                return {
                    "auctions": [
                        {"id": "99316", "auction_at": "2027-01-05T09:00", "reserved_price": 660000.0,
                         "address": "No. 33, Jalan Damai Perdana", "case_number": "BA-1",
                         "url": "u1", "state": "Selangor", "property_type": "Terrace"},
                        {"id": "99586", "auction_at": "2027-01-07T09:00", "reserved_price": 480000.0,
                         "address": "No. 38, Jalan Damai Perdana", "case_number": "BA-2",
                         "url": "u2", "state": "Selangor", "property_type": "Terrace"},
                    ],
                    "total": 2, "page": kwargs.get("page", 1),
                    "page_size": kwargs.get("page_size", 20), "last_page": 1,
                }

            def pos(self, row_id):
                if row_id in pos_fails:
                    raise HttpError("boom")
                return {"id": row_id, "content": b"%PDF", "content_type": "application/pdf",
                        "filename": f"{row_id} - POS.pdf"}

            def photos(self, row_id):
                return [{"filename": f"{row_id}-1.jpg", "content": b"JPEG"}]

        args = cli.build_parser().parse_args(["export", "-o", str(tmpdir)])
        return Client(), args

    def test_writes_index_and_pos(self):
        import pathlib
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            client, args = self.build(tmp)
            self.assertEqual(cli.run_export(client, args), 0)
            out = pathlib.Path(tmp)
            self.assertTrue((out / "listings.csv").exists())
            self.assertTrue((out / "listings.json").exists())
            self.assertEqual(len(list((out / "pos").iterdir())), 2)
            self.assertIn("Jalan Damai Perdana", (out / "listings.csv").read_text(encoding="utf-8"))

    def test_second_run_skips_existing(self):
        import pathlib
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            client, args = self.build(tmp)
            cli.run_export(client, args)
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                cli.run_export(client, args)
            self.assertIn("0 new, 2 already there", buffer.getvalue())
            self.assertEqual(len(list((pathlib.Path(tmp) / "pos").iterdir())), 2)

    def test_dry_run_downloads_nothing(self):
        import pathlib
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            client, args = self.build(tmp)
            args.dry_run = True
            self.assertEqual(cli.run_export(client, args), 0)
            self.assertFalse((pathlib.Path(tmp) / "pos").exists())

    def test_failure_sets_exit_code(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            client, args = self.build(tmp, pos_fails={"99586"})
            self.assertEqual(cli.run_export(client, args), 1)

    def test_photos_flag(self):
        import pathlib
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            client, args = self.build(tmp)
            args.photos = True
            cli.run_export(client, args)
            self.assertEqual(len(list((pathlib.Path(tmp) / "photos").iterdir())), 2)


class RenderDetailTest(unittest.TestCase):
    def test_photo_count_is_shown(self):
        text = cli.render_detail({"id": "1", "photo_count": 1, "property": {}})
        self.assertIn("photos     1", text)
