import argparse
import contextlib
import io
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

from auctionnetwork_cli import cli, session

NETSCAPE = """# Netscape HTTP Cookie File
.example.com\tTRUE\t/\tFALSE\t1900000000\tother\tkeep-out
#HttpOnly_.ngchanmau.com\tTRUE\t/\tTRUE\t1900000000\tlaravel_session\tabc123
.www.ngchanmau.com\tTRUE\t/\tFALSE\t1900000000\tXSRF-TOKEN\tdef456
"""


class ParseTest(unittest.TestCase):
    def test_header_line(self):
        self.assertEqual(
            session.parse("Cookie: laravel_session=abc; XSRF-TOKEN=def"),
            "laravel_session=abc; XSRF-TOKEN=def",
        )

    def test_bare_pairs_with_newlines(self):
        self.assertEqual(session.parse("a=1;\nb=2\n"), "a=1; b=2")

    def test_cookies_txt_keeps_only_this_site(self):
        self.assertEqual(session.parse(NETSCAPE), "laravel_session=abc123; XSRF-TOKEN=def456")

    def test_attribute_lines_are_ignored(self):
        self.assertIsNone(session.parse("path=/\ndomain=ngchanmau.com"))

    def test_empty_input(self):
        self.assertIsNone(session.parse("   \n"))

    def test_names_and_session_detection(self):
        cookie = "laravel_session=abc; XSRF-TOKEN=def"
        self.assertEqual(session.names(cookie), ["laravel_session", "XSRF-TOKEN"])
        self.assertTrue(session.looks_signed_in(cookie))
        self.assertFalse(session.looks_signed_in("_ga=1; _gid=2"))

    def test_looks_like_cookie_separates_a_paste_from_a_search(self):
        self.assertTrue(session.looks_like_cookie("Cookie: laravel_session=abc; XSRF-TOKEN=def"))
        self.assertTrue(session.looks_like_cookie(NETSCAPE))
        self.assertTrue(session.looks_like_cookie("a=1; b=2; c=3"))
        self.assertFalse(session.looks_like_cookie("Klang"))
        self.assertFalse(session.looks_like_cookie("max=300000"))
        self.assertFalse(session.looks_like_cookie("state=Selangor; type=Terrace"))
        self.assertFalse(session.looks_like_cookie(""))

    def test_mask_hides_values(self):
        masked = session.mask("laravel_session=abcdefghij; short=ab")
        self.assertIn("laravel_session=abcd…(10)", masked)
        self.assertIn("short=…(2)", masked)
        self.assertNotIn("abcdefghij", masked)


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / "nested" / "ncm-cookie"
        self.env = {"AUCTIONNETWORK_COOKIE_FILE": str(self.path)}
        self.saved_env = {key: os.environ.get(key) for key in self.env}
        os.environ.update(self.env)
        self.addCleanup(self._restore_env)

    def _restore_env(self):
        for key, value in self.saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def test_roundtrip_with_private_permissions(self):
        session.save("laravel_session=abc")
        self.assertEqual(session.load(), "laravel_session=abc")
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)

    def test_load_without_a_file(self):
        self.assertIsNone(session.load())

    def test_clear(self):
        session.save("a=b")
        self.assertTrue(session.clear())
        self.assertFalse(session.clear())
        self.assertIsNone(session.load())


class CliSessionTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / "ncm-cookie"
        self.saved = {key: os.environ.get(key) for key in ("AUCTIONNETWORK_COOKIE_FILE", "AUCTIONNETWORK_COOKIE")}
        os.environ["AUCTIONNETWORK_COOKIE_FILE"] = str(self.path)
        os.environ.pop("AUCTIONNETWORK_COOKIE", None)
        self.addCleanup(self._restore_env)
        self.stdin = sys.stdin
        self.addCleanup(self._restore_stdin)

    def _restore_env(self):
        for key, value in self.saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def _restore_stdin(self):
        sys.stdin = self.stdin

    def run_cli(self, argv, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        sys.stdin = io.StringIO(stdin)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_login_from_stdin_then_auto_use(self):
        code, out, _err = self.run_cli(["ncm", "login"], "Cookie: laravel_session=abc; XSRF-TOKEN=def\n")
        self.assertEqual(code, 0)
        self.assertIn("已保存 2 个 Cookie", out)
        self.assertEqual(self.path.read_text(encoding="utf-8").strip(), "laravel_session=abc; XSRF-TOKEN=def")

        parser = cli.build_parser()
        client = cli.make_ncm(parser.parse_args(["ncm", "show", "155336"]))
        self.assertEqual(client.http._cookie, "laravel_session=abc; XSRF-TOKEN=def")

    def test_login_from_file(self):
        source = Path(self.dir.name) / "cookies.txt"
        source.write_text(NETSCAPE, encoding="utf-8")
        code, out, _err = self.run_cli(["ncm", "login", "--file", str(source)])
        self.assertEqual(code, 0)
        self.assertIn("laravel_session=abc123", out + self.path.read_text(encoding="utf-8"))

    def test_login_rejects_junk(self):
        code, _out, err = self.run_cli(["ncm", "login"], "not a cookie\n")
        self.assertEqual(code, 2)
        self.assertIn("没解析出 Cookie", err)
        self.assertFalse(self.path.exists())

    def test_login_print_masks_the_value(self):
        code, out, _err = self.run_cli(["ncm", "login", "--print"], "laravel_session=supersecretvalue\n")
        self.assertEqual(code, 0)
        self.assertIn("laravel_session=supe…", out)
        self.assertNotIn("supersecretvalue", out)

    def test_session_and_logout(self):
        self.run_cli(["ncm", "login"], "laravel_session=abc\n")
        code, out, _err = self.run_cli(["ncm", "session"])
        self.assertEqual(code, 0)
        self.assertIn("laravel_session=…(3)", out)
        code, out, _err = self.run_cli(["ncm", "logout"])
        self.assertEqual(code, 0)
        self.assertIn("已删除", out)
        self.assertFalse(self.path.exists())

    def test_anonymous_page_warns_about_a_stale_cookie(self):
        try:
            from tests.test_ncm import NcmClient, FakeHttp, detail
        except ImportError:  # discovery from the repo root imports `tests` itself
            from test_ncm import NcmClient, FakeHttp, detail

        self.run_cli(["ncm", "login"], "laravel_session=abc\n")
        client = NcmClient(http=FakeHttp(page=detail()))
        original = cli.make_ncm
        cli.make_ncm = lambda args: client
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                cli.main(["ncm", "show", "155336"])
        finally:
            cli.make_ncm = original
        self.assertIn("Cookie 可能已过期", out.getvalue())


if __name__ == "__main__":
    unittest.main()


class FirefoxImportTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.db = self.folder / "cookies.sqlite"
        import sqlite3

        conn = sqlite3.connect(self.db)
        self.addCleanup(conn.close)
        with conn:
            conn.execute(
                "CREATE TABLE moz_cookies (id INTEGER PRIMARY KEY, host TEXT, name TEXT, value TEXT, "
                "path TEXT, expiry INTEGER, lastAccessed INTEGER)"
            )
            rows = [
                (".ngchanmau.com", "laravel_session", "fresh123", "/", 4102444800, 300),
                (".ngchanmau.com", "XSRF-TOKEN", "tok456", "/", 4102444800, 200),
                (".ngchanmau.com", "stale", "gone", "/", 1000000000, 100),
                (".example.com", "other", "nope", "/", 4102444800, 100),
            ]
            conn.executemany(
                "INSERT INTO moz_cookies (host, name, value, path, expiry, lastAccessed) VALUES (?,?,?,?,?,?)",
                rows,
            )
            conn.commit()

    def test_reads_only_this_site_and_drops_expired(self):
        cookie = session.from_firefox(self.db)
        self.assertEqual(cookie, "laravel_session=fresh123; XSRF-TOKEN=tok456")
        self.assertTrue(session.looks_signed_in(cookie))

    def test_missing_profile_returns_none(self):
        self.assertIsNone(session.from_firefox(self.folder / "nope.sqlite"))

    def test_profile_path_is_used_when_given(self):
        self.assertEqual(session.firefox_profile(self.db), self.db)

    def test_login_command_saves_the_browser_cookie(self):
        store = self.folder / "ncm-cookie"
        old = os.environ.get("AUCTIONNETWORK_COOKIE_FILE")
        os.environ["AUCTIONNETWORK_COOKIE_FILE"] = str(store)
        try:
            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                code = cli.main(["ncm", "login", "--firefox", str(self.db)])
            self.assertEqual(code, 0)
            self.assertEqual(store.read_text(encoding="utf-8").strip(), "laravel_session=fresh123; XSRF-TOKEN=tok456")
            self.assertIn("已保存 2 个 Cookie", buffer.getvalue())
            self.assertNotIn("fresh123", buffer.getvalue())
        finally:
            if old is None:
                os.environ.pop("AUCTIONNETWORK_COOKIE_FILE", None)
            else:
                os.environ["AUCTIONNETWORK_COOKIE_FILE"] = old

    def test_login_command_explains_when_nothing_is_found(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = cli.main(["ncm", "login", "--firefox", str(self.folder / "nope.sqlite")])
        self.assertEqual(code, 2)
        self.assertIn("Chrome/Edge", err.getvalue())


class AnStoreTest(unittest.TestCase):
    """The same store, pointed at AuctionNetwork instead of Ng Chan Mau."""

    NETSCAPE = (
        "# Netscape HTTP Cookie File\n"
        ".auctionnetwork.com.my\tTRUE\t/\tTRUE\t1900000000\tlaravel_session\tan-session\n"
        ".ngchanmau.com\tTRUE\t/\tFALSE\t1900000000\tlaravel_session\tncm-session\n"
    )

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        os.environ["AUCTIONNETWORK_AN_COOKIE_FILE"] = str(self.folder / "cookie")
        self.addCleanup(os.environ.pop, "AUCTIONNETWORK_AN_COOKIE_FILE", None)

    def test_only_this_site_survives_the_netscape_import(self):
        self.assertEqual(session.AN_STORE.parse(self.NETSCAPE), "laravel_session=an-session")

    def test_default_path_sits_next_to_the_ncm_one(self):
        os.environ.pop("AUCTIONNETWORK_AN_COOKIE_FILE")
        os.environ["XDG_CONFIG_HOME"] = str(self.folder)
        self.addCleanup(os.environ.pop, "XDG_CONFIG_HOME", None)
        self.assertEqual(session.AN_STORE.path(), self.folder / "auctionnetwork" / "cookie")
        self.assertEqual(session.NCM_STORE.path(), self.folder / "auctionnetwork" / "ncm-cookie")

    def test_signed_in_needs_a_session_name(self):
        self.assertTrue(session.AN_STORE.looks_signed_in("laravel_session=abc"))
        self.assertTrue(session.AN_STORE.looks_signed_in("remember_web_59ba36=xyz"))
        self.assertFalse(session.AN_STORE.looks_signed_in("_ga=1; _gid=2; XSRF-TOKEN=3"))

    def test_cli_login_writes_the_an_store(self):
        cookie_file = self.folder / "pasted.txt"
        cookie_file.write_text("Cookie: laravel_session=abcdef; XSRF-TOKEN=ghijkl\n", encoding="utf-8")
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = cli.main(["login", "--file", str(cookie_file)])
        self.assertEqual(code, 0)
        self.assertEqual(
            session.AN_STORE.load(), "laravel_session=abcdef; XSRF-TOKEN=ghijkl"
        )
        self.assertIn("已保存 2 个 Cookie", buffer.getvalue())
        self.assertNotIn("abcdef", buffer.getvalue())

    def test_show_commands_use_the_stored_cookie(self):
        session.AN_STORE.save("laravel_session=fromfile")
        args = argparse.Namespace(cookie=None, timeout=5.0, delay=0)
        self.assertEqual(cli.make_client(args).http._cookie, "laravel_session=fromfile")

    def test_an_explicit_cookie_wins_over_the_store(self):
        session.AN_STORE.save("laravel_session=fromfile")
        args = argparse.Namespace(cookie="laravel_session=explicit", timeout=5.0, delay=0)
        self.assertEqual(cli.make_client(args).http._cookie, "laravel_session=explicit")


class CookieTextTest(unittest.TestCase):
    """Whatever the browser hands you, one paste is enough."""

    def test_a_doubled_cookie_prefix_keeps_the_session(self):
        cookie = session.parse("Cookie: Cookie: laravel_session=abc; XSRF-TOKEN=def")
        self.assertEqual(cookie, "laravel_session=abc; XSRF-TOKEN=def")

    def test_copy_as_curl_header(self):
        text = (
            "curl 'https://www.ngchanmau.com/search?q=1' \\\n"
            "  -H 'accept: text/html' \\\n"
            "  -H 'cookie: laravel_session=abc; XSRF-TOKEN=def' \\\n"
            "  --compressed"
        )
        self.assertEqual(session.parse(text), "laravel_session=abc; XSRF-TOKEN=def")

    def test_curl_cookie_jar_flag(self):
        self.assertEqual(
            session.parse("curl -b 'laravel_session=abc; XSRF-TOKEN=def' https://x"),
            "laravel_session=abc; XSRF-TOKEN=def",
        )
