"""Store the session cookie you exported from your own browser.

The tool never signs in: you log in in a browser once, hand over the resulting
cookie, and every later run reuses it. The file lives outside the repository
with 0600 permissions and is never printed in full.

Three sites, one mechanism: AuctionNetwork (``AN``), Ng Chan Mau (``NCM``) and
Praise Million (``PRAISE``, for their member-only lot pages).
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import sqlite3
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

_PAIR = re.compile(r"^\s*([A-Za-z0-9_.\-]+)\s*=\s*(.*?)\s*$")
_SKIP_NAMES = {"path", "domain", "expires", "max-age", "secure", "httponly", "samesite", "priority"}
_CURL_HEADER = re.compile(r"""['"]\s*Cookie:\s*([^'"]+)['"]""", re.I)
_CURL_JAR = re.compile(r"""-b\s+['"]([^'"]+)['"]""")

FIREFOX_DIRS = (
    "~/.mozilla/firefox",
    "~/snap/firefox/common/.mozilla/firefox",
    "~/Library/Application Support/Firefox/Profiles",
    "~/AppData/Roaming/Mozilla/Firefox/Profiles",
)


@dataclass(frozen=True)
class Site:
    key: str
    label: str
    domain: str
    filename: str
    env: str
    login_url: str
    session_names: tuple[str, ...] = ("laravel_session", "session", "PHPSESSID", "ci_session")
    session_prefixes: tuple[str, ...] = ()

    def signed_in(self, cookie_names: list[str]) -> bool:
        lowered = {name.lower() for name in cookie_names}
        if any(name in lowered for name in self.session_names):
            return True
        return any(name.startswith(self.session_prefixes) for name in lowered)


NCM = Site(
    key="ncm",
    label="Ng Chan Mau",
    domain="ngchanmau.com",
    filename="ncm-cookie",
    env="AUCTIONNETWORK_COOKIE_FILE",
    login_url="https://www.ngchanmau.com/login",
    session_names=("laravel_session", "ncm_session", "session", "PHPSESSID", "ci_session"),
)

# The site hands `laravel_session` to guests as well, and only the member view
# proves the session is a paid one, so `looks_signed_in` stays a rough check
# and `premium_gated` is the real signal.
AN = Site(
    key="an",
    label="Auction Network",
    domain="auctionnetwork.com.my",
    filename="cookie",
    env="AUCTIONNETWORK_AN_COOKIE_FILE",
    login_url="https://www.auctionnetwork.com.my/login",
    session_names=("laravel_session",),
    session_prefixes=("remember_web_",),
)


# /auctions/<id> redirects to /login for guests, so the lot details need your own
# session. Nothing is bypassed: the cookie is one your browser already has.
PRAISE = Site(
    key="praise",
    label="Praise Million",
    domain="praisemillion.com.my",
    filename="praise-cookie",
    env="AUCTIONNETWORK_PRAISE_COOKIE_FILE",
    login_url="https://praisemillion.com.my/login",
    session_names=("praise_million_auction_house_session", "laravel_session"),
    session_prefixes=("praise_million_auction_house_session", "remember_web_"),
)


def _from_netscape(text: str, domain: str) -> str | None:
    """Browser `cookies.txt`: domain, flag, path, secure, expiry, name, value."""
    pairs = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") and not line.startswith("#HttpOnly_"):
            continue
        if line.startswith("#HttpOnly_"):
            line = line[len("#HttpOnly_"):]
        fields = line.split("\t")
        if len(fields) < 7:
            continue
        host, _flag, _path, _secure, _expiry, name, value = fields[:7]
        if domain not in host or not name:
            continue
        pairs.append(f"{name}={value}")
    return "; ".join(pairs) if pairs else None


def _from_header(text: str) -> str | None:
    """`Cookie: a=b; c=d`, bare `a=b; c=d`, or DevTools' "Copy as cURL"."""
    quoted = _CURL_HEADER.search(text)
    jar = None if quoted else _CURL_JAR.search(text)
    body = (quoted or jar).group(1) if (quoted or jar) else text.strip()
    # People paste the header twice ("Cookie: Cookie: ..."), so peel every copy.
    while body.lower().startswith("cookie:"):
        body = body.split(":", 1)[1].strip()
    pairs = []
    for chunk in body.replace("\n", ";").split(";"):
        match = _PAIR.match(chunk)
        if not match:
            continue
        name, value = match.group(1), match.group(2)
        if name.lower() in _SKIP_NAMES:
            continue
        pairs.append(f"{name}={value}")
    return "; ".join(pairs) if pairs else None


def names(cookie: str) -> list[str]:
    return [chunk.split("=", 1)[0].strip() for chunk in cookie.split(";") if "=" in chunk]


def mask(cookie: str) -> str:
    """`laravel_session=abcd…(40), XSRF-TOKEN=efgh…(12)` — enough to eyeball, not to reuse."""
    parts = []
    for chunk in cookie.split(";"):
        if "=" not in chunk:
            continue
        name, value = chunk.split("=", 1)
        name, value = name.strip(), value.strip()
        head = value[:4]
        parts.append(f"{name}={head}…({len(value)})" if len(value) > 4 else f"{name}=…({len(value)})")
    return ", ".join(parts)


def firefox_profile(path: str | Path | None = None) -> Path | None:
    """Newest `cookies.sqlite` in a local Firefox profile, or None."""
    if path:
        candidate = Path(path).expanduser()
        return candidate if candidate.is_file() else None
    found = []
    for base in FIREFOX_DIRS:
        root = Path(base).expanduser()
        if not root.is_dir():
            continue
        found.extend(root.glob("*/cookies.sqlite"))
        found.extend(root.glob("*/*/cookies.sqlite"))
    if not found:
        return None
    return max(found, key=lambda item: item.stat().st_mtime)


class Store:
    """One site's cookie: parse it, keep it at 0600, read it back masked."""

    def __init__(self, site: Site):
        self.site = site

    def path(self) -> Path:
        override = os.environ.get(self.site.env)
        if override:
            return Path(override).expanduser()
        base = os.environ.get("XDG_CONFIG_HOME") or "~/.config"
        return Path(base).expanduser() / "auctionnetwork" / self.site.filename

    def parse(self, text: str) -> str | None:
        """Normalise pasted cookie text (header line, pairs or cookies.txt) or None."""
        if not text or not text.strip():
            return None
        netscape = _from_netscape(text, self.site.domain)
        if netscape:
            return netscape
        return _from_header(text)

    def save(self, cookie: str) -> Path:
        path = self.path()
        if not path.parent.exists():
            path.parent.mkdir(parents=True, mode=0o700)
            os.chmod(path.parent, 0o700)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(cookie.strip() + "\n")
        os.chmod(path, 0o600)
        return path

    def load(self) -> str | None:
        try:
            text = self.path().read_text(encoding="utf-8").strip()
        except OSError:
            return None
        return text or None

    def clear(self) -> bool:
        try:
            self.path().unlink()
        except FileNotFoundError:
            return False
        return True

    def looks_signed_in(self, cookie: str) -> bool:
        return self.site.signed_in(names(cookie))

    def looks_like_cookie(self, text: str) -> bool:
        """Tell a pasted cookie apart from a search query ("Klang", "max=300000")."""
        parsed = self.parse(text)
        if not parsed:
            return False
        if self.looks_signed_in(parsed):
            return True
        return ";" in parsed and len(names(parsed)) >= 3

    def from_firefox(self, path: str | Path | None = None) -> str | None:
        """Read this site's cookies out of the user's own Firefox profile.

        Firefox keeps them in plain SQLite, so this needs nothing but the stdlib.
        Chrome encrypts its cookie store with a keyring secret, so it is not offered.
        """
        profile = firefox_profile(path)
        if profile is None:
            return None
        # Firefox holds a lock on the live file; read a copy instead
        with tempfile.TemporaryDirectory() as folder:
            copy = Path(folder) / "cookies.sqlite"
            try:
                shutil.copy2(profile, copy)
            except OSError:
                return None
            try:
                with contextlib.closing(sqlite3.connect(str(copy))) as db:
                    rows = db.execute(
                        "SELECT name, value, expiry FROM moz_cookies "
                        "WHERE host LIKE ? ORDER BY lastAccessed DESC",
                        (f"%{self.site.domain}",),
                    ).fetchall()
            except sqlite3.Error:
                return None
        now = int(time.time())
        pairs = [
            f"{name}={value}"
            for name, value, expiry in rows
            if name and (not expiry or expiry > now)
        ]
        return "; ".join(pairs) if pairs else None


NCM_STORE = Store(NCM)
AN_STORE = Store(AN)
PRAISE_STORE = Store(PRAISE)

# The Ng Chan Mau helpers stay module-level: older callers and docs use them.
STORE_ENV = NCM.env
DOMAIN = NCM.domain


def store_path() -> Path:
    return NCM_STORE.path()


def parse(text: str) -> str | None:
    return NCM_STORE.parse(text)


def save(cookie: str) -> Path:
    return NCM_STORE.save(cookie)


def load() -> str | None:
    return NCM_STORE.load()


def clear() -> bool:
    return NCM_STORE.clear()


def looks_signed_in(cookie: str) -> bool:
    return NCM_STORE.looks_signed_in(cookie)


def looks_like_cookie(text: str) -> bool:
    return NCM_STORE.looks_like_cookie(text)


def from_firefox(path: str | Path | None = None) -> str | None:
    return NCM_STORE.from_firefox(path)
