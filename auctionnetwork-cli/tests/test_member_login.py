import contextlib
import http.server
import importlib.util
import io
import os
import socketserver
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent / "tools" / "member_login.py"


def load_tool():
    spec = importlib.util.spec_from_file_location("member_login", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


login = load_tool()


class FakeUpstream(http.server.BaseHTTPRequestHandler):
    """A stand-in for the auction site: one login page, one POST, one home page."""

    def log_message(self, *_args):
        return

    def _send(self, status, body="", headers=()):
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        for name, value in headers:
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/login":
            return self._send(
                200,
                '<html><body><form method="post" action="/login">'
                '<a href="https://www.ngchanmau.com/home">home</a></form></body></html>',
            )
        return self._send(200, "<html><body><h1>home</h1></body></html>")

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        return self._send(
            302,
            headers=[
                ("Location", "https://www.ngchanmau.com/home"),
                ("Set-Cookie", "laravel_session=secret123; Path=/; HttpOnly; Secure"),
                ("Set-Cookie", "cf_clearance=zzz; Path=/"),
            ],
        )


class Upstream(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class ProxyFlowTest(unittest.TestCase):
    """End to end: browser -> helper -> fake site -> cookie file."""

    def setUp(self):
        self.store = Path(tempfile.mkdtemp()) / "ncm-cookie"
        os.environ["AUCTIONNETWORK_COOKIE_FILE"] = str(self.store)
        self.addCleanup(os.environ.pop, "AUCTIONNETWORK_COOKIE_FILE", None)

        self.upstream = Upstream(("127.0.0.1", 0), FakeUpstream)
        threading.Thread(target=self.upstream.serve_forever, daemon=True).start()
        self.addCleanup(self.upstream.server_close)
        self.addCleanup(self.upstream.shutdown)

        self.state = login.ProxyState(
            login.SITES["ncm"], 0, f"http://127.0.0.1:{self.upstream.server_address[1]}"
        )
        self.server = login.make_server(self.state)
        self.state.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.state.port}"

    def get(self, path):
        return urllib.request.urlopen(self.base + path, timeout=10)

    def test_pages_come_back_rewritten_with_the_banner(self):
        with self.get("/login") as response:
            body = response.read().decode("utf-8")
        self.assertIn(f'http://127.0.0.1:{self.state.port}/home', body)
        self.assertNotIn("https://www.ngchanmau.com", body)
        self.assertIn("本机登录助手", body)

    def test_a_login_post_is_captured_and_the_redirect_stays_local(self):
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *_a, **_k):
                return None

        opener = urllib.request.build_opener(NoRedirect)
        with contextlib.suppress(urllib.error.HTTPError):
            opener.open(
                urllib.request.Request(self.base + "/login", data=b"email=a&password=b"), timeout=10
            )
        self.assertEqual(self.store.read_text(encoding="utf-8").strip(), "laravel_session=secret123")
        self.assertEqual(oct(self.store.stat().st_mode & 0o777), "0o600")
        self.assertTrue(login.looks_signed_in(login.SITES["ncm"], "laravel_session=secret123"))

    def test_cloudflare_cookies_are_not_kept(self):
        self.state.absorb([("Set-Cookie", "cf_clearance=zzz; Path=/")])
        self.assertEqual(self.state.cookie_line(), "")

    def test_the_banner_counts_what_was_caught(self):
        self.state.absorb([("Set-Cookie", "laravel_session=abc; Path=/")])
        with self.get("/home") as response:
            body = response.read().decode("utf-8")
        self.assertIn("抓到 <b>1</b>", body)

    def test_save_endpoint_writes_the_file(self):
        self.state.absorb([("Set-Cookie", "laravel_session=abcdefgh; Path=/")])
        with self.get("/__save") as response:
            body = response.read().decode("utf-8")
        self.assertIn("已保存", body)
        self.assertIn("laravel_session=abcd…(8)", body)
        self.assertNotIn("abcdefgh", body)
        self.assertEqual(self.store.read_text(encoding="utf-8").strip(), "laravel_session=abcdefgh")

    def test_save_endpoint_says_when_nothing_was_caught(self):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.get("/__save")
        self.assertIn("还没抓到", caught.exception.read().decode("utf-8"))


class HelperUnitTest(unittest.TestCase):
    def test_double_cookie_header_is_parsed(self):
        self.assertEqual(login.parse_set_cookie("laravel_session=abc; Path=/; Secure"), ("laravel_session", "abc"))

    def test_junk_set_cookie_is_ignored(self):
        self.assertIsNone(login.parse_set_cookie("nonsense"))
        self.assertIsNone(login.parse_set_cookie("__cf_bm=x; Path=/"))

    def test_mask_hides_values(self):
        self.assertEqual(login.mask("laravel_session=abcdefgh"), "laravel_session=abcd…(8)")

    def test_store_path_follows_the_env_override(self):
        old = os.environ.get("AUCTIONNETWORK_AN_COOKIE_FILE")
        os.environ["AUCTIONNETWORK_AN_COOKIE_FILE"] = "/tmp/x-cookie"
        try:
            self.assertEqual(str(login.store_path(login.SITES["an"])), "/tmp/x-cookie")
        finally:
            if old is None:
                os.environ.pop("AUCTIONNETWORK_AN_COOKIE_FILE", None)
            else:
                os.environ["AUCTIONNETWORK_AN_COOKIE_FILE"] = old
