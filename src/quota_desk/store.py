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
CREATE TABLE IF NOT EXISTS grants (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider_slug TEXT NOT NULL REFERENCES providers(slug),
    amount REAL NOT NULL,
    granted_at TEXT NOT NULL DEFAULT (date('now')),
    expires_at TEXT NOT NULL,
    note TEXT
);
"""

EXPIRING_SOON_DAYS = 7


@dataclass
class ProviderStatus:
    slug: str
    name: str
    balance: float | None
    streak: int
    last_checkin: str | None


@dataclass
class ExpiringGrant:
    id: int
    provider_slug: str
    amount: float
    expires_at: str
    note: str | None
    days_left: int


class Store:
    def __init__(self, path: str | Path = "quota-desk.db") -> None:
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        # SQLite does not enforce REFERENCES unless enabled per connection.
        self.conn.execute("PRAGMA foreign_keys = ON")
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
        try:
            cur = self.conn.execute(
                "INSERT OR IGNORE INTO checkins(provider_slug, day, amount, balance_after)"
                " VALUES (?, ?, ?, ?)",
                (slug, day.isoformat(), amount, balance_after),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"unknown provider: {slug}") from exc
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

    def add_grant(
        self,
        slug: str,
        amount: float,
        expires_at: date,
        note: str | None = None,
        granted_at: date | None = None,
    ) -> int:
        """Record a time-limited credit grant. Returns the new grant id."""
        if not (amount > 0):
            raise ValueError(f"amount must be positive, got {amount}")
        granted_at = granted_at or date.today()
        if expires_at < granted_at:
            raise ValueError(
                f"expires_at {expires_at.isoformat()} is earlier than"
                f" granted_at {granted_at.isoformat()}"
            )
        try:
            cur = self.conn.execute(
                "INSERT INTO grants(provider_slug, amount, granted_at, expires_at, note)"
                " VALUES (?, ?, ?, ?, ?)",
                (slug, amount, granted_at.isoformat(), expires_at.isoformat(), note),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"unknown provider: {slug}") from exc
        self.conn.commit()
        return cur.lastrowid

    def _grants_between(
        self, start: date, end: date, today: date
    ) -> list[ExpiringGrant]:
        rows = self.conn.execute(
            "SELECT id, provider_slug, amount, expires_at, note FROM grants"
            " WHERE expires_at >= ? AND expires_at <= ?"
            " ORDER BY expires_at, id",
            (start.isoformat(), end.isoformat()),
        ).fetchall()
        return [
            ExpiringGrant(
                id=r["id"],
                provider_slug=r["provider_slug"],
                amount=r["amount"],
                expires_at=r["expires_at"],
                note=r["note"],
                days_left=(date.fromisoformat(r["expires_at"]) - today).days,
            )
            for r in rows
        ]

    def expiring_grants(
        self, days: int = EXPIRING_SOON_DAYS, today: date | None = None
    ) -> list[ExpiringGrant]:
        """Grants that expire within the next `days` days (including today)."""
        today = today or date.today()
        return self._grants_between(today, today + timedelta(days=days), today)

    def expired_grants(self, today: date | None = None) -> list[ExpiringGrant]:
        """Grants whose expiry date is before today."""
        today = today or date.today()
        return self._grants_between(date.min, today - timedelta(days=1), today)

    def checked_in_on(self, day: date | None = None) -> set[str]:
        """Provider slugs that have a check-in on `day`."""
        day = day or date.today()
        rows = self.conn.execute(
            "SELECT provider_slug FROM checkins WHERE day = ?", (day.isoformat(),)
        ).fetchall()
        return {r["provider_slug"] for r in rows}

    def status(self, today: date | None = None) -> list[ProviderStatus]:
        today = today or date.today()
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
                    streak=self.streak(p["slug"], today=today),
                    last_checkin=last["day"] if last else None,
                )
            )
        return out
