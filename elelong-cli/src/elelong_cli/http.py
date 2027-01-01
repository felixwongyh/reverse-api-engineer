"""HTTP session with a cookie jar, built for ASP.NET WebForms sites.

BidderWeb is a classic WebForms app: every search is a POST carrying
``__VIEWSTATE`` / ``__EVENTVALIDATION`` back to the server, and the session cookie
must survive between those posts. urllib's default opener keeps no cookies, so
this wraps a real CookieJar and exposes ``get``/``post_form``.
"""

from __future__ import annotations

import gzip
import http.cookiejar
import random
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


class HttpError(RuntimeError):
    """Raised when a request keeps failing after the retries."""


class HttpClient:
    def __init__(
        self,
        cookie: str | None = None,
        timeout: float = 45.0,
        retries: int = 3,
        delay: float = 0.5,
    ) -> None:
        self.timeout = timeout
        self.retries = max(1, retries)
        self.delay = delay
        self.jar = http.cookiejar.CookieJar()
        self._opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self._last_request = 0.0
        if cookie:
            self.set_cookie_header(cookie)

    # ------------------------------------------------------------------ setup

    def set_cookie_header(self, header: str) -> None:
        """Seed the jar from a browser `Cookie:` header value."""
        for chunk in (header or "").split(";"):
            name, sep, value = chunk.strip().partition("=")
            if not sep or not name:
                continue
            cookie = http.cookiejar.Cookie(
                version=0,
                name=name,
                value=value,
                port=None,
                port_specified=False,
                domain="elelong.kehakiman.gov.my",
                domain_specified=True,
                domain_initial_dot=False,
                path="/",
                path_specified=True,
                secure=False,
                expires=None,
                discard=True,
                comment=None,
                comment_url=None,
                rest={},
            )
            self.jar.set_cookie(cookie)

    def cookies(self) -> dict[str, str]:
        return {cookie.name: cookie.value for cookie in self.jar}

    # --------------------------------------------------------------- requests

    def get(self, url: str, params: dict | None = None, headers: dict | None = None) -> str:
        return self.request(url, params=params, headers=headers)

    def post_form(self, url: str, data: dict, headers: dict | None = None) -> str:
        return self.request(url, data=data, headers=headers)

    def post_bytes(self, url: str, body: bytes, content_type: str, headers: dict | None = None) -> str:
        merged = {"Content-Type": content_type}
        merged.update(headers or {})
        return self.request(url, data=body, headers=merged)

    def get_bytes(self, url: str, headers: dict | None = None) -> tuple[bytes, str, dict]:
        """Download a file: (body, content_type, response headers)."""
        return self.request(url, headers=headers, raw=True)

    def request(
        self,
        url: str,
        params: dict | None = None,
        data=None,
        headers: dict | None = None,
        raw: bool = False,
    ):
        if params:
            clean = {k: v for k, v in params.items() if v is not None and v != ""}
            if clean:
                sep = "&" if "?" in url else "?"
                url = f"{url}{sep}{urllib.parse.urlencode(clean, doseq=True)}"

        body = None
        if isinstance(data, bytes):
            body = data
        elif data is not None:
            clean = {k: v for k, v in data.items() if v is not None}
            body = urllib.parse.urlencode(clean, doseq=True).encode()

        last_error: Exception | None = None
        for attempt in range(self.retries):
            self._throttle()
            request = urllib.request.Request(url, data=body, method="POST" if body is not None else "GET")
            request.add_header("User-Agent", USER_AGENT)
            request.add_header("Accept", "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8")
            request.add_header("Accept-Language", "en-US,en;q=0.9,ms;q=0.8")
            request.add_header("Accept-Encoding", "gzip, deflate")
            for name, value in (headers or {}).items():
                request.add_header(name, value)
            if body is not None and not (headers or {}).get("Content-Type"):
                request.add_header("Content-Type", "application/x-www-form-urlencoded")
            try:
                with self._opener.open(request, timeout=self.timeout) as response:
                    payload = response.read()
                    encoding = (response.headers.get("Content-Encoding") or "").lower()
                    charset = response.headers.get_content_charset() or "utf-8"
                    meta = dict(response.headers.items())
                if encoding == "gzip":
                    payload = gzip.decompress(payload)
                elif encoding == "deflate":
                    payload = zlib.decompress(payload)
                if raw:
                    return payload, meta.get("Content-Type", ""), meta
                return payload.decode(charset, errors="replace")
            except urllib.error.HTTPError as exc:
                last_error = exc
                if exc.code < 500 and exc.code != 429:
                    raise HttpError(f"HTTP {exc.code} for {url}") from exc
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_error = exc
            time.sleep(min(2 ** attempt, 8) + random.random())

        raise HttpError(f"failed after {self.retries} attempts: {url} ({last_error})")

    def _throttle(self) -> None:
        wait = self.delay - (time.monotonic() - self._last_request)
        if wait > 0:
            time.sleep(wait)
        self._last_request = time.monotonic()
