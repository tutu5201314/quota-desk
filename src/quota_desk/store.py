"""SQLite-backed ledger for providers, balances and check-ins."""

from __future__ import annotations

import math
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
EXPORT_VERSION = 1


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

    def export_data(self) -> dict:
        """Return all ledger data as a versioned, JSON-serializable dict."""
        providers = [
            dict(r)
            for r in self.conn.execute(
                "SELECT slug, name, url, created_at FROM providers ORDER BY slug"
            )
        ]
        checkins = [
            dict(r)
            for r in self.conn.execute(
                "SELECT id, provider_slug, day, amount, balance_after"
                " FROM checkins ORDER BY id"
            )
        ]
        grants = [
            dict(r)
            for r in self.conn.execute(
                "SELECT id, provider_slug, amount, granted_at, expires_at, note"
                " FROM grants ORDER BY id"
            )
        ]
        return {
            "version": EXPORT_VERSION,
            "providers": providers,
            "checkins": checkins,
            "grants": grants,
        }

    def is_empty(self) -> bool:
        for table in ("providers", "checkins", "grants"):
            if self.conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
                return False
        return True

    @staticmethod
    def _check_date(value: object, where: str) -> str:
        if not isinstance(value, str):
            raise ValueError(f"invalid export data: {where} must be a YYYY-MM-DD string")
        try:
            date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError(
                f"invalid export data: {where} {value!r} is not a valid YYYY-MM-DD date"
            ) from exc
        return value

    @staticmethod
    def _check_number(value: object, where: str) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"invalid export data: {where} must be a number")
        if not math.isfinite(value):
            raise ValueError(f"invalid export data: {where} must be a finite number")
        return value

    @staticmethod
    def _check_id(value: object, where: str) -> int | None:
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"invalid export data: {where}.id must be an integer or null")
        return value

    def _validate_export_data(
        self, data: object
    ) -> tuple[list[dict], list[dict], list[dict]]:
        if not isinstance(data, dict):
            raise ValueError("invalid export data: expected a JSON object")
        version = data.get("version")
        if version != EXPORT_VERSION:
            raise ValueError(
                f"unsupported export version: {version!r} (expected {EXPORT_VERSION})"
            )
        tables = []
        for key in ("providers", "checkins", "grants"):
            rows = data.get(key)
            if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
                raise ValueError(f"invalid export data: {key!r} must be a list of objects")
            tables.append(rows)
        providers, checkins, grants = tables

        slugs: set[str] = set()
        for i, p in enumerate(providers):
            where = f"providers[{i}]"
            slug = p.get("slug")
            if not isinstance(slug, str) or not slug:
                raise ValueError(f"invalid export data: {where}.slug must be a non-empty string")
            if slug in slugs:
                raise ValueError(f"invalid export data: duplicate provider slug {slug!r}")
            if not isinstance(p.get("name"), str):
                raise ValueError(f"invalid export data: {where}.name must be a string")
            if p.get("url") is not None and not isinstance(p.get("url"), str):
                raise ValueError(f"invalid export data: {where}.url must be a string or null")
            if p.get("created_at") is not None:
                self._check_date(p["created_at"], f"{where}.created_at")
            slugs.add(slug)

        seen_checkin_ids: set[int] = set()
        seen_checkin_days: set[tuple[str, str]] = set()
        for i, c in enumerate(checkins):
            where = f"checkins[{i}]"
            if c.get("provider_slug") not in slugs:
                raise ValueError(
                    f"invalid export data: {where}.provider_slug"
                    f" {c.get('provider_slug')!r} is not in providers"
                )
            day = self._check_date(c.get("day"), f"{where}.day")
            key = (c["provider_slug"], day)
            if key in seen_checkin_days:
                raise ValueError(
                    f"invalid export data: {where}: duplicate check-in for"
                    f" provider {c['provider_slug']!r} on {day}"
                )
            seen_checkin_days.add(key)
            checkin_id = self._check_id(c.get("id"), where)
            if checkin_id is not None:
                if checkin_id in seen_checkin_ids:
                    raise ValueError(
                        f"invalid export data: {where}: duplicate check-in id {checkin_id}"
                    )
                seen_checkin_ids.add(checkin_id)
            self._check_number(c.get("amount", 0), f"{where}.amount")
            if c.get("balance_after") is not None:
                self._check_number(c["balance_after"], f"{where}.balance_after")

        seen_grant_ids: set[int] = set()
        for i, g in enumerate(grants):
            where = f"grants[{i}]"
            if g.get("provider_slug") not in slugs:
                raise ValueError(
                    f"invalid export data: {where}.provider_slug"
                    f" {g.get('provider_slug')!r} is not in providers"
                )
            grant_id = self._check_id(g.get("id"), where)
            if grant_id is not None:
                if grant_id in seen_grant_ids:
                    raise ValueError(
                        f"invalid export data: {where}: duplicate grant id {grant_id}"
                    )
                seen_grant_ids.add(grant_id)
            amount = self._check_number(g.get("amount"), f"{where}.amount")
            if not (amount > 0):
                raise ValueError(f"invalid export data: {where}.amount must be positive")
            granted_at = self._check_date(g.get("granted_at"), f"{where}.granted_at")
            expires_at = self._check_date(g.get("expires_at"), f"{where}.expires_at")
            if expires_at < granted_at:
                raise ValueError(
                    f"invalid export data: {where}.expires_at is earlier than granted_at"
                )
            if g.get("note") is not None and not isinstance(g.get("note"), str):
                raise ValueError(f"invalid export data: {where}.note must be a string or null")

        return providers, checkins, grants

    def import_data(self, data: object, force: bool = False) -> None:
        """Replace ledger contents with a previously exported dict."""
        providers, checkins, grants = self._validate_export_data(data)
        if not force and not self.is_empty():
            raise ValueError("database is not empty; use --force to overwrite existing data")
        try:
            with self.conn:
                self.conn.execute("DELETE FROM grants")
                self.conn.execute("DELETE FROM checkins")
                self.conn.execute("DELETE FROM providers")
                for p in providers:
                    self.conn.execute(
                        "INSERT INTO providers(slug, name, url, created_at)"
                        " VALUES (?, ?, ?, ?)",
                        (
                            p["slug"],
                            p["name"],
                            p.get("url"),
                            p.get("created_at") or date.today().isoformat(),
                        ),
                    )
                for c in checkins:
                    self.conn.execute(
                        "INSERT INTO checkins(id, provider_slug, day, amount, balance_after)"
                        " VALUES (?, ?, ?, ?, ?)",
                        (
                            c.get("id"),
                            c["provider_slug"],
                            c["day"],
                            c.get("amount", 0),
                            c.get("balance_after"),
                        ),
                    )
                for g in grants:
                    self.conn.execute(
                        "INSERT INTO grants(id, provider_slug, amount, granted_at,"
                        " expires_at, note) VALUES (?, ?, ?, ?, ?, ?)",
                        (
                            g.get("id"),
                            g["provider_slug"],
                            g["amount"],
                            g["granted_at"],
                            g["expires_at"],
                            g.get("note"),
                        ),
                    )
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"invalid export data: {exc}") from exc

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
