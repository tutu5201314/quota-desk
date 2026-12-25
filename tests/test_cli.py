from datetime import date, timedelta

import pytest

from quota_desk.cli import main
from quota_desk.store import Store


def test_grant_add_and_status_shows_expiring(tmp_path, capsys):
    db = tmp_path / "cli.db"
    assert main(["--db", str(db), "provider", "add", "demo", "--name", "Demo"]) == 0
    expires = (date.today() + timedelta(days=3)).isoformat()
    assert main(
        ["--db", str(db), "grant", "add", "demo", "--amount", "15", "--expires", expires]
    ) == 0
    capsys.readouterr()

    assert main(["--db", str(db), "status"]) == 0
    out = capsys.readouterr().out
    assert "expiring: demo" in out
    assert f"expires={expires} (3d left)" in out


def test_status_hides_grants_outside_window(tmp_path, capsys):
    db = tmp_path / "cli.db"
    store = Store(db)
    store.add_provider("demo", "Demo")
    store.add_grant("demo", 15, date.today() + timedelta(days=30))

    assert main(["--db", str(db), "status"]) == 0
    assert "expiring:" not in capsys.readouterr().out


def test_grant_add_rejects_bad_date(tmp_path):
    db = tmp_path / "cli.db"
    with pytest.raises(SystemExit):
        main(["--db", str(db), "grant", "add", "demo", "--amount", "5", "--expires", "nope"])


def test_status_shows_expired_grants(tmp_path, capsys):
    db = tmp_path / "cli.db"
    store = Store(db)
    store.add_provider("demo", "Demo")
    yesterday = date.today() - timedelta(days=1)
    store.add_grant("demo", 7, yesterday, note="old", granted_at=yesterday)

    assert main(["--db", str(db), "status"]) == 0
    out = capsys.readouterr().out
    assert f"expired: demo" in out
    assert f"expired={yesterday.isoformat()}" in out
    assert "note=old" in out
    assert "expiring:" not in out
    # Still in the database.
    assert len(store.expired_grants()) == 1


def test_grant_add_unknown_provider_fails_cleanly(tmp_path, capsys):
    db = tmp_path / "cli.db"
    code = main(
        ["--db", str(db), "grant", "add", "ghost", "--amount", "5", "--expires", "2030-01-01"]
    )
    assert code == 1
    assert "unknown provider: ghost" in capsys.readouterr().err


def test_checkin_unknown_provider_fails_cleanly(tmp_path, capsys):
    db = tmp_path / "cli.db"
    code = main(["--db", str(db), "checkin", "ghost", "--amount", "5"])
    assert code == 1
    assert "unknown provider: ghost" in capsys.readouterr().err


def test_grant_add_rejects_non_positive_amount(tmp_path, capsys):
    db = tmp_path / "cli.db"
    Store(db).add_provider("demo", "Demo")
    code = main(
        ["--db", str(db), "grant", "add", "demo", "--amount", "0", "--expires", "2030-01-01"]
    )
    assert code == 1
    assert "amount must be positive" in capsys.readouterr().err


def test_grant_add_rejects_past_expiry(tmp_path, capsys):
    db = tmp_path / "cli.db"
    Store(db).add_provider("demo", "Demo")
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    code = main(
        ["--db", str(db), "grant", "add", "demo", "--amount", "5", "--expires", yesterday]
    )
    assert code == 1
    assert "earlier than granted_at" in capsys.readouterr().err
