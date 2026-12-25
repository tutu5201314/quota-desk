"""SQLite-backed ledger for providers, balances and check-ins."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS providers (
    slug TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    url TEXT,
    created_at TEXT NOT NULL DEFAULT (date('now'))
);
CREATE TABLE IF NOT EXISTS checkins (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider_slug TEXT NOT NULL REFERENCES providers(slug),
    day TEXT NOT NULL,
    amount REAL NOT NULL DEFAULT 0,
    balance_after REAL,
    UNIQUE(provider_slug, day)
);
"""


@dataclass
class ProviderStatus:
    slug: str
    name: str
    balance: float | None
    streak: int
    last_checkin: str | None


class Store:
    def __init__(self, path: str | Path = "quota-desk.db") -> None:
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    def add_provider(self, slug: str, name: str, url: str | None = None) -> None:
        self.conn.execute(
            "INSERT OR IGNORE INTO providers(slug, name, url) VALUES (?, ?, ?)",
            (slug, name, url),
        )
        self.conn.commit()

    def record_checkin(
        self,
        slug: str,
        amount: float = 0,
        balance_after: float | None = None,
        day: date | None = None,
    ) -> bool:
        """Record today's check-in. Returns False if already recorded."""
        day = day or date.today()
        cur = self.conn.execute(
            "INSERT OR IGNORE INTO checkins(provider_slug, day, amount, balance_after)"
            " VALUES (?, ?, ?, ?)",
            (slug, day.isoformat(), amount, balance_after),
        )
        self.conn.commit()
        return cur.rowcount > 0

    def streak(self, slug: str, today: date | None = None) -> int:
        """Consecutive check-in days ending today or yesterday."""
        today = today or date.today()
        rows = self.conn.execute(
            "SELECT day FROM checkins WHERE provider_slug = ? ORDER BY day DESC",
            (slug,),
        ).fetchall()
        days = {date.fromisoformat(r["day"]) for r in rows}
        cursor = today if today in days else today - timedelta(days=1)
        count = 0
        while cursor in days:
            count += 1
            cursor -= timedelta(days=1)
        return count

    def status(self) -> list[ProviderStatus]:
        out: list[ProviderStatus] = []
        for p in self.conn.execute("SELECT slug, name FROM providers ORDER BY slug"):
            last = self.conn.execute(
                "SELECT day, balance_after FROM checkins WHERE provider_slug = ?"
                " ORDER BY day DESC LIMIT 1",
                (p["slug"],),
            ).fetchone()
            out.append(
                ProviderStatus(
                    slug=p["slug"],
                    name=p["name"],
                    balance=last["balance_after"] if last else None,
                    streak=self.streak(p["slug"]),
                    last_checkin=last["day"] if last else None,
                )
            )
        return out
