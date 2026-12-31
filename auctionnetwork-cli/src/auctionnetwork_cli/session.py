"""Store the session cookie you exported from your own browser.

The tool never signs in: you log in in a browser once, hand over the resulting
cookie, and every later run reuses it. The file lives outside the repository
with 0600 permissions and is never printed in full.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import sqlite3
import tempfile
import time
from pathlib import Path

STORE_ENV = "AUCTIONNETWORK_COOKIE_FILE"
DOMAIN = "ngchanmau.com"
SESSION_NAMES = ("laravel_session", "ncm_session", "session", "PHPSESSID", "ci_session")

_PAIR = re.compile(r"^\s*([A-Za-z0-9_.\-]+)\s*=\s*(.*?)\s*$")
_SKIP_NAMES = {"path", "domain", "expires", "max-age", "secure", "httponly", "samesite", "priority"}


def store_path() -> Path:
    override = os.environ.get(STORE_ENV)
    if override:
        return Path(override).expanduser()
    base = os.environ.get("XDG_CONFIG_HOME") or "~/.config"
    return Path(base).expanduser() / "auctionnetwork" / "ncm-cookie"


def _from_header(text: str) -> str | None:
    """`Cookie: a=b; c=d` or bare `a=b; c=d`."""
    body = text.strip()
    if body.lower().startswith("cookie:"):
        body = body.split(":", 1)[1]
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


def _from_netscape(text: str) -> str | None:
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
        domain, _flag, _path, _secure, _expiry, name, value = fields[:7]
        if DOMAIN not in domain or not name:
            continue
        pairs.append(f"{name}={value}")
    return "; ".join(pairs) if pairs else None


def parse(text: str) -> str | None:
    """Normalise pasted cookie text (header line, pairs or cookies.txt) or None."""
    if not text or not text.strip():
        return None
    netscape = _from_netscape(text)
    if netscape:
        return netscape
    return _from_header(text)


FIREFOX_DIRS = (
    "~/.mozilla/firefox",
    "~/snap/firefox/common/.mozilla/firefox",
    "~/Library/Application Support/Firefox/Profiles",
    "~/AppData/Roaming/Mozilla/Firefox/Profiles",
)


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


def from_firefox(path: str | Path | None = None) -> str | None:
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
                    (f"%{DOMAIN}",),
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


def names(cookie: str) -> list[str]:
    return [chunk.split("=", 1)[0].strip() for chunk in cookie.split(";") if "=" in chunk]


def looks_signed_in(cookie: str) -> bool:
    lowered = {name.lower() for name in names(cookie)}
    return any(name in lowered for name in SESSION_NAMES)


def looks_like_cookie(text: str) -> bool:
    """Tell a pasted cookie apart from a search query ("Klang", "max=300000")."""
    parsed = parse(text)
    if not parsed:
        return False
    if looks_signed_in(parsed):
        return True
    return ";" in parsed and len(names(parsed)) >= 3


def save(cookie: str) -> Path:
    path = store_path()
    if not path.parent.exists():
        path.parent.mkdir(parents=True, mode=0o700)
        os.chmod(path.parent, 0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(cookie.strip() + "\n")
    os.chmod(path, 0o600)
    return path


def load() -> str | None:
    path = store_path()
    try:
        text = path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return text or None


def clear() -> bool:
    path = store_path()
    try:
        path.unlink()
    except FileNotFoundError:
        return False
    return True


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
