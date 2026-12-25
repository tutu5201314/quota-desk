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
