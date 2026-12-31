"""A local record of AuctionNetwork listings over time.

The site keeps past auctions behind a Gold/Platinum wall ("Expired Listing",
"Transacted Sales"), but the listing pages themselves stay public and carry
`Status: Active | Sold | Called Off`, and `sitemap.xml` still points at pages
that have since been deleted. So instead of paying for — or going around —
that wall, the tool walks the public pages and remembers what it saw:

* `Sold` / `Called Off` → the auction happened; reserve price and date are the
  public figures (the *transacted* price is members-only and is not recorded).
* `Gone` → the page returned 404 after we had seen it, i.e. the listing expired.
* `Active` → still on the market.

Everything lands in one SQLite file outside the repository.
"""

from __future__ import annotations

import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path

STATUSES = ("Active", "Sold", "Called Off", "Gone")

SCHEMA = """
CREATE TABLE IF NOT EXISTS listings (
    slug TEXT PRIMARY KEY,
    property_id TEXT,
    address TEXT,
    state TEXT,
    property_type TEXT,
    status TEXT,
    auction_date TEXT,
    reserved_price REAL,
    first_seen INTEGER NOT NULL,
    last_seen INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS listings_by_status ON listings(status);
CREATE INDEX IF NOT EXISTS listings_by_date ON listings(auction_date);
"""

COLUMNS = (
    "slug",
    "property_id",
    "address",
    "state",
    "property_type",
    "status",
    "auction_date",
    "reserved_price",
)


def humanise_slug(slug: str) -> str:
    """`residensi-ksl-kangkar-tebrau-81100-johor-bahru-3` → readable-ish address."""
    parts = [part for part in slug.split("-") if part]
    while parts and parts[-1].isdigit():
        parts.pop()
    return " ".join(part.capitalize() for part in parts)


def default_path() -> Path:
    override = os.environ.get("AUCTIONNETWORK_ARCHIVE_FILE")
    if override:
        return Path(override).expanduser()
    base = os.environ.get("XDG_CONFIG_HOME") or "~/.config"
    return Path(base).expanduser() / "auctionnetwork" / "archive.sqlite"


class Archive:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else default_path()
        if not self.path.parent.exists():
            self.path.parent.mkdir(parents=True, mode=0o700)
        self._db = sqlite3.connect(str(self.path))
        self._db.row_factory = sqlite3.Row
        self._db.executescript(SCHEMA)
        self._db.commit()

    def close(self) -> None:
        self._db.close()

    def __enter__(self) -> "Archive":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def record(self, detail: dict, status: str | None = None) -> bool:
        """Upsert one property; return True when its status or reserve changed."""
        row = {name: detail.get(name) for name in COLUMNS}
        row["status"] = status or row["status"] or "Active"
        if row.get("property_id") is not None:
            row["property_id"] = str(row["property_id"])
        row["slug"] = row["slug"] or ""
        if not row["slug"]:
            return False
        now = int(time.time())
        previous = self._db.execute(
            "SELECT status, reserved_price FROM listings WHERE slug = ?", (row["slug"],)
        ).fetchone()
        changed = previous is None or previous["status"] != row["status"] or (
            previous["reserved_price"] != row["reserved_price"]
        )
        self._db.execute(
            """
            INSERT INTO listings (slug, property_id, address, state, property_type,
                                  status, auction_date, reserved_price, first_seen, last_seen)
            VALUES (:slug, :property_id, :address, :state, :property_type,
                    :status, :auction_date, :reserved_price, :now, :now)
            ON CONFLICT(slug) DO UPDATE SET
                property_id = excluded.property_id,
                address = excluded.address,
                state = excluded.state,
                property_type = excluded.property_type,
                status = excluded.status,
                auction_date = excluded.auction_date,
                reserved_price = excluded.reserved_price,
                last_seen = excluded.last_seen
            """,
            {**row, "now": now},
        )
        self._db.commit()
        return changed

    def mark_gone(self, slug: str) -> bool:
        previous = self._db.execute(
            "SELECT status FROM listings WHERE slug = ?", (slug,)
        ).fetchone()
        if previous is None:
            self._db.execute(
                "INSERT INTO listings (slug, status, first_seen, last_seen) VALUES (?, 'Gone', ?, ?)",
                (slug, int(time.time()), int(time.time())),
            )
            self._db.commit()
            return True
        if previous["status"] == "Gone":
            self._db.execute(
                "UPDATE listings SET last_seen = ? WHERE slug = ?", (int(time.time()), slug)
            )
            self._db.commit()
            return False
        self._db.execute(
            "UPDATE listings SET status = 'Gone', last_seen = ? WHERE slug = ?",
            (int(time.time()), slug),
        )
        self._db.commit()
        return True

    def rows(
        self,
        status: str | None = None,
        state: str | None = None,
        q: str | None = None,
        since: str | None = None,
        limit: int | None = None,
    ) -> list[dict]:
        sql = "SELECT * FROM listings"
        where, params = [], []
        if status:
            where.append("lower(status) = lower(?)")
            params.append(status)
        if state:
            where.append("lower(state) = lower(?)")
            params.append(state)
        if since:
            where.append("auction_date >= ?")
            params.append(since)
        if q:
            where.append("(lower(address) LIKE ? OR lower(slug) LIKE ? OR property_id = ?)")
            params += [f"%{q.lower()}%", f"%{q.lower()}%", q]
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY auction_date DESC NULLS LAST, last_seen DESC"
        if limit:
            sql += f" LIMIT {int(limit)}"
        rows = [dict(row) for row in self._db.execute(sql, params).fetchall()]
        for row in rows:
            row["label"] = row["address"] or humanise_slug(row["slug"])
        return rows

    def stats(self) -> dict:
        total = self._db.execute("SELECT COUNT(*) FROM listings").fetchone()[0]
        by_status = {
            row["status"]: row["n"]
            for row in self._db.execute(
                "SELECT status, COUNT(*) AS n FROM listings GROUP BY status ORDER BY n DESC"
            )
        }
        window = self._db.execute(
            "SELECT MIN(auction_date), MAX(auction_date) FROM listings WHERE status != 'Active'"
        ).fetchone()
        return {"total": total, "by_status": by_status, "past_window": tuple(window)}
