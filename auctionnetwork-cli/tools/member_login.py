#!/usr/bin/env python3
"""Catch your own member session on your own machine — one page, no DevTools.

Run this on the computer where you browse:

    python3 tools/member_login.py --site ncm      # or --site an

It opens http://127.0.0.1:8765/ in your browser, loads the real site through
itself, and when you finish logging in it writes the session cookie to the
same 0600 file `auction login` and the Telegram bot already use. Nothing is
uploaded anywhere; the file never leaves your machine.

Two modes:

  proxy (default)  every request goes through this script, so it can see the
                   Set-Cookie the site sends after a successful login. The
                   login POST therefore passes through this process in memory:
                   the body is forwarded untouched, never logged, never stored.
                   Works with any browser.
  --read-firefox   no proxying at all: opens the site normally and reads
                   cookies.sqlite from your Firefox profile when you press
                   "我登录好了". The password never goes near this script.
                   Firefox only.

Both modes bind 127.0.0.1 only.
"""

from __future__ import annotations

import argparse
import contextlib
import http.server
import os
import re
import socketserver
import sqlite3
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

SITES = {
    "ncm": {
        "label": "Ng Chan Mau",
        "origin": "https://www.ngchanmau.com",
        "host": "www.ngchanmau.com",
        "domain": "ngchanmau.com",
        "login_path": "/login",
        "session_names": ("laravel_session", "remember_web_", "ncm_session"),
        "env": "AUCTIONNETWORK_COOKIE_FILE",
        "filename": "ncm-cookie",
    },
    "an": {
        "label": "AuctionNetwork",
        "origin": "https://www.auctionnetwork.com.my",
        "host": "www.auctionnetwork.com.my",
        "domain": "auctionnetwork.com.my",
        "login_path": "/login",
        "session_names": ("auctionnetwork_session", "laravel_session", "remember_web_"),
        "env": "AUCTIONNETWORK_AN_COOKIE_FILE",
        "filename": "cookie",
    },
}

# Cloudflare's own cookies are bound to the browser's IP and user agent, so
# keeping them would only make the CLI look like a browser it is not.
SKIP_COOKIES = {"cf_clearance", "__cf_bm", "_cfuvid", "__cflb", "cf_chl_2", "cf_chl_prog"}

HOP_BY_HOP = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "upgrade",
    "host",
    "accept-encoding",
}

STRIP_HEADERS = {
    "content-security-policy",
    "content-security-policy-report-only",
    "strict-transport-security",
    "content-encoding",
    "content-length",
    "transfer-encoding",
    "connection",
}

BANNER = (
    '<div id="local-login-helper" style="position:fixed;z-index:2147483647;left:0;right:0;bottom:0;'
    'font:14px/1.5 -apple-system,Segoe UI,sans-serif;background:#0b1220;color:#e6edf7;'
    'padding:10px 14px;box-shadow:0 -2px 12px rgba(0,0,0,.35)">'
    "🔑 本机登录助手 · 抓到 <b>{count}</b> 个 Cookie{state} · "
    '<a href="/__save" style="color:#7ee787">保存并结束</a> · '
    '<a href="/__stop" style="color:#9aa7b8">关闭助手</a>'
    "</div>"
)


def store_path(site: dict) -> Path:
    override = os.environ.get(site["env"])
    if override:
        return Path(override).expanduser()
    base = Path(os.environ.get("XDG_CONFIG_HOME") or "~/.config").expanduser()
    return base / "auctionnetwork" / site["filename"]


def save_session(site: dict, cookie: str) -> Path:
    path = store_path(site)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(cookie.strip() + "\n")
    os.chmod(path, 0o600)
    return path


def looks_signed_in(site: dict, cookie: str) -> bool:
    names = {part.split("=", 1)[0].strip() for part in cookie.split(";") if "=" in part}
    for name in names:
        for session in site["session_names"]:
            if name == session or (session.endswith("_") and name.startswith(session)):
                return True
    return False


def mask(cookie: str) -> str:
    shown = []
    for part in cookie.split(";"):
        if "=" not in part:
            continue
        name, value = part.split("=", 1)
        name, value = name.strip(), value.strip()
        shown.append(f"{name}={value[:4]}…({len(value)})" if len(value) > 4 else f"{name}=…")
    return ", ".join(shown)


def rewrite_html(body: bytes, charset: str, site: dict, port: int, cookie_count: int, saved: bool) -> bytes:
    """Point every absolute link at this proxy so the login stays on 127.0.0.1."""
    text = body.decode(charset or "utf-8", "replace")
    local = f"http://127.0.0.1:{port}"
    for origin in (site["origin"], site["origin"].replace("https://", "http://")):
        text = text.replace(origin, local)
    text = text.replace(f"//{site['host']}", f"//127.0.0.1:{port}")
    banner = BANNER.format(count=cookie_count, state="（已保存）" if saved else "")
    injected = re.sub(r"(<body[^>]*>)", lambda m: m.group(1) + banner, text, count=1, flags=re.I)
    if injected == text:
        injected = banner + text
    return injected.encode("utf-8")


def parse_set_cookie(value: str) -> tuple[str, str] | None:
    head = value.split(";", 1)[0].strip()
    if "=" not in head:
        return None
    name, raw = head.split("=", 1)
    name = name.strip()
    if not name or name in SKIP_COOKIES:
        return None
    return name, raw.strip()


class ProxyState:
    def __init__(self, site: dict, port: int, upstream: str | None = None):
        self.site = site
        self.port = port
        self.upstream = (upstream or site["origin"]).rstrip("/")
        self.jar: dict[str, str] = {}
        self.saved: Path | None = None
        self.lock = threading.Lock()

    def cookie_line(self) -> str:
        with self.lock:
            return "; ".join(f"{name}={value}" for name, value in self.jar.items())

    def absorb(self, headers: list[tuple[str, str]]) -> None:
        with self.lock:
            for name, value in headers:
                if name.lower() != "set-cookie":
                    continue
                parsed = parse_set_cookie(value)
                if parsed:
                    self.jar[parsed[0]] = parsed[1]

    def save(self) -> Path | None:
        cookie = self.cookie_line()
        if not cookie:
            return None
        self.saved = save_session(self.site, cookie)
        return self.saved


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Follow nothing: the browser has to see the 3xx so we can rewrite Location."""

    def redirect_request(self, *_args, **_kwargs):
        return None


OPENER = urllib.request.build_opener(NoRedirect)


class Handler(http.server.BaseHTTPRequestHandler):
    state: ProxyState
    server_version = "local-login-helper"

    def log_message(self, fmt, *args):
        return

    def _local(self) -> str:
        return f"http://127.0.0.1:{self.state.port}"

    def _page(self, status: int, body: str) -> None:
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _upstream_url(self) -> str:
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path.startswith("/__"):
            return ""
        query = f"?{parsed.query}" if parsed.query else ""
        return self.state.upstream + parsed.path + query

    def do_GET(self):
        if self.path.startswith("/__save"):
            return self._finish()
        if self.path.startswith("/__stop"):
            self._page(200, "<p>助手已关闭，可以关掉这个标签页了。</p>")
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return
        return self._proxy()

    do_POST = do_GET
    do_HEAD = do_GET
    do_PUT = do_GET
    do_DELETE = do_GET

    def _finish(self):
        path = self.state.save()
        if path is None:
            self._page(400, "<p>还没抓到任何 Cookie，先在站点上登录一次。</p>")
            return
        cookie = self.state.cookie_line()
        signed = looks_signed_in(self.state.site, cookie)
        self._page(
            200,
            "<h2>✅ 已保存</h2>"
            f"<p><code>{mask(cookie)}</code></p>"
            f"<p>文件：<code>{path}</code>（0600）</p>"
            + (
                "<p>看起来是登录状态。回到 Telegram 发一句 <code>/sync</code>，bot 立刻用上。</p>"
                if signed
                else "<p>⚠️ 没看到常见的会话 Cookie 名，确认一下是不是登录成功了。</p>"
            )
            + "<p>现在可以关掉这个标签页，终端里 Ctrl-C 结束助手。</p>",
        )

    def _proxy(self):
        url = self._upstream_url()
        if not url:
            return self._page(404, "<p>not found</p>")
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None
        headers = {
            name: value
            for name, value in self.headers.items()
            if name.lower() not in HOP_BY_HOP
        }
        headers["Accept-Encoding"] = "identity"
        cookie = self.state.cookie_line()
        if cookie:
            headers["Cookie"] = cookie
        request = urllib.request.Request(url, data=body, method=self.command, headers=headers)
        try:
            response = OPENER.open(request, timeout=45)
            status, raw_headers, payload = response.status, response.getheaders(), response.read()
        except urllib.error.HTTPError as exc:
            status, raw_headers, payload = exc.code, list(exc.headers.items()), exc.read()
        except urllib.error.URLError as exc:
            return self._page(502, f"<p>连不上 {self.state.site['host']}：{exc.reason}</p>")

        self.state.absorb(raw_headers)
        if self.command == "POST" and urllib.parse.urlsplit(url).path == self.state.site["login_path"]:
            self.state.save()

        content_type = next((v for k, v in raw_headers if k.lower() == "content-type"), "")
        charset = "utf-8"
        if "charset=" in content_type:
            charset = content_type.split("charset=", 1)[1].split(";")[0].strip()
        if "text/html" in content_type.lower() and payload:
            payload = rewrite_html(
                payload,
                charset,
                self.state.site,
                self.state.port,
                len(self.state.jar),
                self.state.saved is not None,
            )
            content_type = "text/html; charset=utf-8"

        self.send_response(status)
        for name, value in raw_headers:
            low = name.lower()
            if low in STRIP_HEADERS or low == "set-cookie":
                continue
            if low == "location":
                value = value.replace(self.state.site["origin"], self._local())
                value = value.replace(f"//{self.state.site['host']}", f"//127.0.0.1:{self.state.port}")
            if low == "content-type":
                value = content_type
            self.send_header(name, value)
        for name, value in raw_headers:
            if name.lower() != "set-cookie":
                continue
            parsed = parse_set_cookie(value)
            if parsed:
                self.send_header("Set-Cookie", f"{parsed[0]}={parsed[1]}; Path=/; SameSite=Lax")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def make_server(state: ProxyState, handler=Handler) -> Server:
    bound = type("BoundHandler", (handler,), {"state": state})
    return Server(("127.0.0.1", state.port), bound)


# -- firefox mode ---------------------------------------------------------
FIREFOX_DIRS = (
    "~/.mozilla/firefox",
    "~/snap/firefox/common/.mozilla/firefox",
    "~/Library/Application Support/Firefox/Profiles",
    "~/AppData/Roaming/Mozilla/Firefox/Profiles",
)


def firefox_profile() -> Path | None:
    found = []
    for base in FIREFOX_DIRS:
        root = Path(base).expanduser()
        if root.is_dir():
            found.extend(root.glob("*/cookies.sqlite"))
            found.extend(root.glob("*/*/cookies.sqlite"))
    return max(found, key=lambda item: item.stat().st_mtime) if found else None


def read_firefox(site: dict) -> str | None:
    profile = firefox_profile()
    if profile is None:
        return None
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "cookies.sqlite"
        try:
            with open(profile, "rb") as src, open(copy, "wb") as dst:
                dst.write(src.read())
        except OSError:
            return None
        with contextlib.closing(sqlite3.connect(str(copy))) as db:
            rows = db.execute(
                "SELECT name, value, expiry FROM moz_cookies WHERE host LIKE ? ORDER BY lastAccessed DESC",
                (f"%{site['domain']}",),
            ).fetchall()
    now = int(time.time())
    pairs = [
        f"{name}={value}"
        for name, value, expiry in rows
        if name and name not in SKIP_COOKIES and (not expiry or expiry > now)
    ]
    return "; ".join(pairs) or None


class FirefoxHandler(Handler):
    """No proxying: the page only reads the profile on demand."""

    site: dict

    def _firefox_page(self, status: int, body: str) -> None:
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.startswith("/__save"):
            cookie = read_firefox(self.site)
            if not cookie:
                return self._firefox_page(404, "<p>没在 Firefox 里找到这个站点的 Cookie，先登录一次再点。</p>")
            path = save_session(self.site, cookie)
            signed = looks_signed_in(self.site, cookie)
            return self._firefox_page(
                200,
                "<h2>✅ 已保存</h2>"
                f"<p><code>{mask(cookie)}</code></p><p>文件：<code>{path}</code>（0600）</p>"
                + ("<p>回 Telegram 发 <code>/sync</code>。</p>" if signed else "<p>⚠️ 不像登录状态。</p>"),
            )
        if self.path.startswith("/__stop"):
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return self._firefox_page(200, "<p>已关闭。</p>")
        return self._firefox_page(
            200,
            "<h2>🦊 读 Firefox 的 Cookie</h2>"
            f"<p>1. 在 Firefox 里登录 <a href=\"{self.site['origin']}{self.site['login_path']}\">"
            f"{self.site['host']}</a></p>"
            '<p>2. 登录好了以后回来点 <a href="/__save">我登录好了，读 Cookie</a></p>',
        )


def run_firefox_mode(site: dict, port: int, open_browser: bool = True) -> int:
    state = ProxyState(site, port)
    handler = type("BoundFirefoxHandler", (FirefoxHandler,), {"site": site})
    server = Server(("127.0.0.1", port), handler)
    local = f"http://127.0.0.1:{port}/"
    print(f"🦊 Firefox 模式：打开 {local} ，登录后点页面上的按钮。Ctrl-C 结束。")
    if open_browser:
        threading.Thread(target=webbrowser.open, args=(local,), daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="在本机抓自己的会员 Cookie，存成 auction login 用的那个文件")
    parser.add_argument("--site", choices=sorted(SITES), default="ncm")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--read-firefox", action="store_true", help="不代理，只读 Firefox 的 cookies.sqlite")
    parser.add_argument("--upstream", help="调试用：把请求转给另一个源站")
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    args = parser.parse_args(argv)

    site = SITES[args.site]
    if args.read_firefox:
        return run_firefox_mode(site, args.port, not args.no_browser)

    state = ProxyState(site, args.port, args.upstream)
    server = make_server(state)
    local = f"http://127.0.0.1:{args.port}/"
    print(f"🔑 {site['label']}：打开 {local} 登录（会自动帮你开浏览器）。")
    print("   登录表单经过本进程内存但不写日志、不外传；不放心就加 --read-firefox。")
    print(f"   抓到后存到 {store_path(site)}（0600）。Ctrl-C 结束。")
    if not args.no_browser:
        threading.Thread(target=webbrowser.open, args=(local,), daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        if state.saved:
            print(f"✅ 已保存到 {state.saved}")
        else:
            print("没有保存（还没登录或者没点保存）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
