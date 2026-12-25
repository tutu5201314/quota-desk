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
