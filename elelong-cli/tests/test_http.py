import http.server
import threading
import unittest
import urllib.parse

from elelong_cli.http import HttpClient, HttpError

STATE = {"flaky": 0}


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, body: str, status: int = 200, headers: dict | None = None):
        raw = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path == "/set":
            self._send("ok", headers={"Set-Cookie": "ASP.NET_SessionId=abc123; Path=/"})
        elif path == "/echo":
            self._send(f"cookie={self.headers.get('Cookie') or ''}|query={self.path}")
        elif path == "/flaky":
            STATE["flaky"] += 1
            self._send("boom", status=500) if STATE["flaky"] == 1 else self._send("recovered")
        else:
            self._send("missing", status=404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode()
        ctype = self.headers.get("Content-Type") or ""
        self._send(f"body={body}|type={ctype}")


class HttpClientTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def client(self):
        return HttpClient(delay=0.0, retries=2, timeout=10)

    def test_cookies_survive_requests(self):
        client = self.client()
        client.get(f"{self.base}/set")
        page = client.get(f"{self.base}/echo")
        self.assertIn("ASP.NET_SessionId=abc123", page)
        self.assertEqual(client.cookies().get("ASP.NET_SessionId"), "abc123")

    def test_cookie_header_seeds_jar(self):
        client = HttpClient(cookie="ASP.NET_SessionId=seeded; other=1", delay=0.0)
        self.assertEqual(client.cookies()["other"], "1")

    def test_post_form(self):
        client = self.client()
        page = client.post_form(
            f"{self.base}/post",
            {"__VIEWSTATE": "abc/def==", "txtKeyword": "rumah", "empty": None},
        )
        self.assertIn("type=application/x-www-form-urlencoded", page)
        self.assertIn("__VIEWSTATE=abc%2Fdef%3D%3D", page)
        self.assertIn("txtKeyword=rumah", page)
        self.assertNotIn("empty=", page)

    def test_blank_params_dropped(self):
        client = self.client()
        page = client.get(f"{self.base}/echo", params={"a": "1", "b": "", "c": None})
        self.assertIn("a=1", page)
        self.assertNotIn("b=", page)
        self.assertNotIn("c=", page)

    def test_retries_server_errors(self):
        client = self.client()
        self.assertEqual(client.get(f"{self.base}/flaky"), "recovered")

    def test_client_error_raises_immediately(self):
        client = self.client()
        with self.assertRaises(HttpError) as ctx:
            client.get(f"{self.base}/nope")
        self.assertIn("404", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
