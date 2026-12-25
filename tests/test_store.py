from datetime import date, timedelta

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
    store.add_grant("demo", 5, today - timedelta(days=1), granted_at=today)  # expired
    store.add_grant("demo", 10, today, granted_at=today)  # expires today
    store.add_grant("demo", 20, today + timedelta(days=7), granted_at=today)  # edge: 7 days
    store.add_grant("demo", 30, today + timedelta(days=8), granted_at=today)  # too far

    grants = store.expiring_grants(today=today)
    assert [(g.amount, g.days_left) for g in grants] == [(10, 0), (20, 7)]


def test_expiring_grants_includes_note_and_orders_by_expiry(tmp_path):
    store = make_store(tmp_path)
    today = date(2026, 1, 10)
    store.add_grant("demo", 20, today + timedelta(days=5), note="late")
    store.add_grant("demo", 10, today + timedelta(days=2), note="soon")

    grants = store.expiring_grants(today=today)
    assert [g.note for g in grants] == ["soon", "late"]
    assert grants[0].provider_slug == "demo"
    assert grants[0].expires_at == "2026-01-12"


def test_add_grant_returns_id_and_persists(tmp_path):
    store = make_store(tmp_path)
    first = store.add_grant("demo", 5, date(2026, 1, 1))
    second = store.add_grant("demo", 6, date(2026, 1, 2))
    assert second == first + 1
    row = store.conn.execute("SELECT * FROM grants WHERE id = ?", (first,)).fetchone()
    assert row["provider_slug"] == "demo"
    assert row["amount"] == 5
    assert row["expires_at"] == "2026-01-01"
    assert row["granted_at"] == date.today().isoformat()
