from datetime import date, timedelta

import pytest

from quota_desk.store import Store


def make_store(tmp_path):
    store = Store(tmp_path / "test.db")
    store.add_provider("demo", "Demo Provider")
    return store


def test_checkin_is_idempotent_per_day(tmp_path):
    store = make_store(tmp_path)
    assert store.record_checkin("demo", amount=25, balance_after=100) is True
    assert store.record_checkin("demo", amount=25, balance_after=125) is False


def test_streak_counts_consecutive_days(tmp_path):
    store = make_store(tmp_path)
    today = date.today()
    for offset in (2, 1, 0):
        store.record_checkin("demo", day=today - timedelta(days=offset))
    assert store.streak("demo", today=today) == 3


def test_streak_survives_until_yesterday(tmp_path):
    store = make_store(tmp_path)
    today = date.today()
    store.record_checkin("demo", day=today - timedelta(days=1))
    assert store.streak("demo", today=today) == 1


def test_status_reports_latest_balance(tmp_path):
    store = make_store(tmp_path)
    store.record_checkin("demo", amount=25, balance_after=100)
    (status,) = store.status()
    assert status.balance == 100
    assert status.streak == 1


def test_expiring_grants_window(tmp_path):
    store = make_store(tmp_path)
    today = date(2026, 1, 10)
    grant_day = today - timedelta(days=2)
    store.add_grant("demo", 5, today - timedelta(days=1), granted_at=grant_day)  # expired
    store.add_grant("demo", 10, today, granted_at=grant_day)  # expires today
    store.add_grant("demo", 20, today + timedelta(days=7), granted_at=grant_day)  # edge: 7 days
    store.add_grant("demo", 30, today + timedelta(days=8), granted_at=grant_day)  # too far

    grants = store.expiring_grants(today=today)
    assert [(g.amount, g.days_left) for g in grants] == [(10, 0), (20, 7)]


def test_expiring_grants_includes_note_and_orders_by_expiry(tmp_path):
    store = make_store(tmp_path)
    today = date(2026, 1, 10)
    grant_day = today - timedelta(days=2)
    store.add_grant("demo", 20, today + timedelta(days=5), note="late", granted_at=grant_day)
    store.add_grant("demo", 10, today + timedelta(days=2), note="soon", granted_at=grant_day)

    grants = store.expiring_grants(today=today)
    assert [g.note for g in grants] == ["soon", "late"]
    assert grants[0].provider_slug == "demo"
    assert grants[0].expires_at == "2026-01-12"


def test_add_grant_returns_id_and_persists(tmp_path):
    store = make_store(tmp_path)
    first = store.add_grant("demo", 5, date(2026, 1, 1), granted_at=date(2025, 12, 31))
    second = store.add_grant("demo", 6, date(2026, 1, 2), granted_at=date(2025, 12, 31))
    assert second == first + 1
    row = store.conn.execute("SELECT * FROM grants WHERE id = ?", (first,)).fetchone()
    assert row["provider_slug"] == "demo"
    assert row["amount"] == 5
    assert row["expires_at"] == "2026-01-01"
    assert row["granted_at"] == "2025-12-31"


def test_expired_grants_excludes_today_and_future(tmp_path):
    store = make_store(tmp_path)
    today = date(2026, 1, 10)
    store.add_grant("demo", 5, today - timedelta(days=1), granted_at=today - timedelta(days=2))
    store.add_grant("demo", 10, today, granted_at=today)
    store.add_grant("demo", 20, today + timedelta(days=3), granted_at=today)

    expired = store.expired_grants(today=today)
    assert [(g.amount, g.expires_at) for g in expired] == [(5, "2026-01-09")]
    assert expired[0].days_left == -1
    # Expired grants are kept, not deleted.
    assert store.conn.execute("SELECT COUNT(*) FROM grants").fetchone()[0] == 3


def test_grant_for_unknown_provider_raises(tmp_path):
    store = Store(tmp_path / "test.db")
    with pytest.raises(ValueError, match="unknown provider: ghost"):
        store.add_grant("ghost", 10, date.today())


def test_checkin_for_unknown_provider_raises(tmp_path):
    store = Store(tmp_path / "test.db")
    with pytest.raises(ValueError, match="unknown provider: ghost"):
        store.record_checkin("ghost", amount=10)


def test_foreign_keys_enforced(tmp_path):
    store = Store(tmp_path / "test.db")
    assert store.conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1


@pytest.mark.parametrize("amount", [0, -5])
def test_grant_amount_must_be_positive(tmp_path, amount):
    store = make_store(tmp_path)
    with pytest.raises(ValueError, match="amount must be positive"):
        store.add_grant("demo", amount, date.today())


def test_grant_expires_before_granted_at_raises(tmp_path):
    store = make_store(tmp_path)
    granted = date(2026, 1, 10)
    with pytest.raises(ValueError, match="earlier than granted_at"):
        store.add_grant("demo", 10, granted - timedelta(days=1), granted_at=granted)
    # Same-day expiry is allowed.
    assert store.add_grant("demo", 10, granted, granted_at=granted)
