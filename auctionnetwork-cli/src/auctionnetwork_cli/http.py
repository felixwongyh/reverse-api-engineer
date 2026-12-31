"""Small HTTP layer: browser-like headers, gzip, retries, polite delay."""

from __future__ import annotations

import gzip
import random
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


class HttpError(RuntimeError):
    """Raised when a request keeps failing after the retries."""


# Bot API URLs carry the token; it must never reach a log or a traceback.
_TOKEN_IN_URL = re.compile(r"/bot[^/\s]+/")


def redact(text: object) -> str:
    return _TOKEN_IN_URL.sub("/bot<redacted>/", str(text))


def _error_detail(exc: urllib.error.HTTPError) -> str:
    """The body usually says *why* (Telegram puts the reason there)."""
    try:
        body = exc.read() or b""
    except Exception:
        return ""
    text = body.decode("utf-8", "replace").strip().replace("\n", " ")
    return f" — {redact(text)[:300]}" if text else ""


class HttpClient:
    def __init__(
        self,
        cookie: str | None = None,
        timeout: float = 30.0,
        retries: int = 3,
        delay: float = 0.4,
    ) -> None:
        self.timeout = timeout
        self.retries = max(1, retries)
        self.delay = delay
        self._cookie = (cookie or "").strip()
        self._last_request = 0.0
        self._opener = urllib.request.build_opener()

    def get(self, url: str, params: dict | None = None) -> str:
        raw, charset = self.request(url, params)
        return raw.decode(charset, errors="replace")

    def get_bytes(self, url: str, params: dict | None = None) -> bytes:
        raw, _ = self.request(url, params)
        return raw

    def post_bytes(self, url: str, data: bytes, content_type: str) -> bytes:
        raw, _ = self.request(url, data=data, content_type=content_type)
        return raw

    def request(
        self,
        url: str,
        params: dict | None = None,
        data: bytes | None = None,
        content_type: str | None = None,
    ) -> tuple[bytes, str]:
        if params:
            clean = {k: v for k, v in params.items() if v is not None and v != ""}
            if clean:
                sep = "&" if "?" in url else "?"
                url = url + sep + urllib.parse.urlencode(clean, doseq=True)

        last_error: Exception | None = None
        for attempt in range(self.retries):
            self._wait_turn()
            try:
                return self._fetch(url, data, content_type)
            except urllib.error.HTTPError as exc:
                last_error = exc
                if exc.code not in (429, 500, 502, 503, 504):
                    raise HttpError(
                        f"HTTP {exc.code} for {redact(url)}{_error_detail(exc)}"
                    ) from exc
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_error = exc
            time.sleep(min(8.0, 1.5 * (attempt + 1)) + random.random() * 0.3)

        raise HttpError(
            f"request failed after {self.retries} attempts: {redact(url)} ({redact(last_error)})"
        )

    def _wait_turn(self) -> None:
        if self.delay <= 0:
            return
        elapsed = time.monotonic() - self._last_request
        if elapsed < self.delay:
            time.sleep(self.delay - elapsed)
        self._last_request = time.monotonic()

    def _fetch(
        self,
        url: str,
        data: bytes | None = None,
        content_type: str | None = None,
    ) -> tuple[bytes, str]:
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/pdf;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Accept-Encoding": "gzip, deflate",
        }
        if self._cookie:
            headers["Cookie"] = self._cookie
        if content_type:
            headers["Content-Type"] = content_type

        request = urllib.request.Request(url, data=data, headers=headers)
        with self._opener.open(request, timeout=self.timeout) as response:
            raw = response.read()
            encoding = (response.headers.get("Content-Encoding") or "").lower()
            charset = response.headers.get_content_charset() or "utf-8"

        if encoding == "gzip" or raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
        elif encoding == "deflate":
            try:
                raw = zlib.decompress(raw)
            except zlib.error:
                raw = zlib.decompress(raw, -zlib.MAX_WBITS)
        return raw, charset
