import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from auctionnetwork_cli.http import HttpClient, HttpError, redact
from auctionnetwork_cli.tg.api import TelegramApi, TelegramError, encode_multipart, fit, plain


class FakeTelegram(BaseHTTPRequestHandler):
    """Records the raw request so multipart/params can be asserted."""

    requests: list[dict] = []
    response: dict = {"ok": True, "result": {"message_id": 1}}

    def _record(self, body: bytes) -> None:
        type(self).requests.append(
            {
                "method": self.command,
                "path": self.path,
                "content_type": self.headers.get("Content-Type"),
                "body": body,
            }
        )

    def do_GET(self):
        self._record(b"")
        self._reply()

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        self._record(self.rfile.read(length))
        self._reply()

    def _reply(self):
        payload = json.dumps(type(self).response).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        pass


class RedactionTest(unittest.TestCase):
    """The bot token rides in the URL; it must never land in a log."""

    def test_token_is_masked_in_an_api_url(self):
        url = "https://api.telegram.org/bot123456:AAH-fake_token/sendMessage?chat_id=1"
        masked = redact(url)
        self.assertIn("/bot<redacted>/sendMessage", masked)
        self.assertNotIn("AAH-fake_token", masked)

    def test_a_400_keeps_the_reason_but_not_the_token(self):
        api = TelegramApi("123456:AAH-fake_token", base="http://127.0.0.1:9", http=HttpClient(retries=1, delay=0.0))
        with self.assertRaises(TelegramError) as caught:
            api.call("sendMessage", {"chat_id": 1, "text": "x"})
        self.assertNotIn("AAH-fake_token", str(caught.exception))


class FitTest(unittest.TestCase):
    def test_a_short_message_is_untouched(self):
        self.assertEqual(fit("<b>ok</b>"), "<b>ok</b>")

    def test_a_long_message_loses_its_tags_rather_than_its_tail(self):
        long = "<b>" + "x" * 5000 + "</b>"
        out = fit(long)
        self.assertLessEqual(len(out), 4096)
        self.assertTrue(out.endswith("…"))
        self.assertNotIn("<", out)
        self.assertGreater(out.count("x"), 4000)

    def test_the_caption_limit_is_respected(self):
        self.assertLessEqual(len(fit("y" * 2000, 1024)), 1024)


class PlainTest(unittest.TestCase):
    def test_known_tags_go_and_entities_are_decoded(self):
        self.assertEqual(plain("<b>a</b> &lt;id&gt;"), "a <id>")
        self.assertEqual(plain('<a href="https://x.test">x</a>'), "x")


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), FakeTelegram)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        FakeTelegram.requests = []
        FakeTelegram.response = {"ok": True, "result": {"message_id": 1}}
        self.api = TelegramApi("TOKEN", base=self.base, http=HttpClient(delay=0.0))

    def test_send_message_hits_expected_path(self):
        self.api.send_message(42, "hello world")
        request = FakeTelegram.requests[-1]
        self.assertTrue(request["path"].startswith("/botTOKEN/sendMessage?"))
        self.assertIn("chat_id=42", request["path"])
        self.assertIn("text=hello+world", request["path"])
        self.assertIn("parse_mode=HTML", request["path"])

    def test_markup_is_json_encoded(self):
        markup = {"inline_keyboard": [[{"text": "在售", "callback_data": "n:active"}]]}
        self.api.send_message(42, "x", markup)
        path = FakeTelegram.requests[-1]["path"]
        self.assertIn("reply_markup=", path)
        self.assertIn("%22callback_data%22", path)

    def test_a_broken_tag_is_resent_as_plain_text(self):
        class FailingHttp:
            def __init__(self):
                self.calls = []

            def get_bytes(self, url, params=None):
                self.calls.append(params)
                if len(self.calls) == 1:
                    raise HttpError(
                        'HTTP 400 for /bot<redacted>/sendMessage — '
                        '{"ok":false,"description":"Bad Request: can\'t parse entities: '
                        'Unsupported start tag \\"id\\" at byte offset 30"}'
                    )
                return json.dumps({"ok": True, "result": {"message_id": 7}}).encode()

        http = FailingHttp()
        api = TelegramApi("TOKEN", base="http://example.invalid", http=http)
        result = api.send_message(42, "<b>Praise</b> /events/<id> 在 Disallow 里")
        self.assertEqual(result["message_id"], 7)
        self.assertEqual(len(http.calls), 2)
        self.assertIn("parse_mode", http.calls[0])
        self.assertNotIn("parse_mode", http.calls[1])
        self.assertNotIn("<b>", http.calls[1]["text"])
        self.assertIn("Praise", http.calls[1]["text"])

    def test_a_real_error_is_not_retried(self):
        class FailingHttp:
            def __init__(self):
                self.calls = 0

            def get_bytes(self, url, params=None):
                self.calls += 1
                raise HttpError("HTTP 400 for /bot<redacted>/sendMessage — chat not found")

        http = FailingHttp()
        api = TelegramApi("TOKEN", base="http://example.invalid", http=http)
        with self.assertRaises(TelegramError):
            api.send_message(42, "<b>x</b>")
        self.assertEqual(http.calls, 1)

    def test_send_document_is_multipart(self):
        content = b"%PDF-1.4 fake pdf bytes"
        self.api.send_document(42, "POS_X_1.pdf", content, caption="POS")
        request = FakeTelegram.requests[-1]
        self.assertEqual(request["method"], "POST")
        self.assertTrue(request["content_type"].startswith("multipart/form-data; boundary="))
        self.assertIn(b'filename="POS_X_1.pdf"', request["body"])
        self.assertIn(b"Content-Type: application/pdf", request["body"])
        self.assertIn(content, request["body"])
        self.assertIn(b'name="chat_id"', request["body"])

    def test_error_payload_raises(self):
        FakeTelegram.response = {"ok": False, "description": "Bad Request: chat not found"}
        with self.assertRaises(TelegramError) as ctx:
            self.api.send_message(1, "x")
        self.assertIn("chat not found", str(ctx.exception))

    def test_send_photo_uses_url(self):
        self.api.send_photo(42, "https://example.test/a.jpg", caption="photo")
        path = FakeTelegram.requests[-1]["path"]
        self.assertTrue(path.startswith("/botTOKEN/sendPhoto?"))
        self.assertIn("photo=https%3A%2F%2Fexample.test%2Fa.jpg", path)

    def test_send_document_image_content_type(self):
        self.api.send_document(42, "flyer.jpg", b"\xff\xd8", caption="flyer", content_type="image/jpeg")
        request = FakeTelegram.requests[-1]
        self.assertIn(b"Content-Type: image/jpeg", request["body"])

    def test_delete_message_targets_the_message(self):
        self.api.delete_message(42, 7)
        path = FakeTelegram.requests[-1]["path"]
        self.assertTrue(path.startswith("/botTOKEN/deleteMessage?"))
        self.assertIn("message_id=7", path)

    def test_get_file_returns_the_path(self):
        FakeTelegram.response = {"ok": True, "result": {"file_id": "F1", "file_path": "documents/file_1.txt"}}
        info = self.api.get_file("F1")
        self.assertEqual(info["file_path"], "documents/file_1.txt")
        self.assertTrue(FakeTelegram.requests[-1]["path"].startswith("/botTOKEN/getFile?"))

    def test_download_file_uses_the_file_endpoint_without_the_site_cookie(self):
        self.api.download_file("documents/file_1.txt")
        self.assertEqual(FakeTelegram.requests[-1]["path"], "/file/botTOKEN/documents/file_1.txt")

    def test_get_updates_requests_allowed_updates(self):
        self.api.get_updates(offset=7, timeout=0)
        path = FakeTelegram.requests[-1]["path"]
        self.assertTrue(path.startswith("/botTOKEN/getUpdates?"))
        self.assertIn("offset=7", path)
        self.assertIn("callback_query", path)


class MultipartTest(unittest.TestCase):
    def test_boundary_and_fields(self):
        body, content_type = encode_multipart(
            {"chat_id": 1, "caption": "hi"}, {"document": ("a.pdf", b"%PDF", "application/pdf")}
        )
        boundary = content_type.split("boundary=")[1]
        self.assertIn(f"--{boundary}".encode(), body)
        self.assertIn(b'name="caption"', body)
        self.assertTrue(body.endswith(f"--{boundary}--\r\n".encode()))

    def test_none_fields_are_skipped(self):
        body, _ = encode_multipart({"chat_id": 1, "caption": None})
        self.assertNotIn(b'name="caption"', body)


if __name__ == "__main__":
    unittest.main()
