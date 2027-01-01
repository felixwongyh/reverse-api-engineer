import io
import unittest
from contextlib import redirect_stdout

from elelong_cli import cli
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
        class Closed(cli.datetime):
            @classmethod
            def now(cls, tz=None):
                return cli.datetime(2027, 1, 2, 21, 30)

        original, cli.datetime = cli.datetime, Closed
        try:
            code, out = self.run_check(FakeClient())
        finally:
            cli.datetime = original
        self.assertEqual(code, 0)
        self.assertIn("closes 20:00-06:00", out)


if __name__ == "__main__":
    unittest.main()
