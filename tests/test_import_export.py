import json
from datetime import date, timedelta

from quota_desk.cli import main
from quota_desk.report import render_report
from quota_desk.store import Store

DAY = date(2026, 3, 10)


def populate(store):
    store.add_provider("zeta", "Zeta", "https://zeta.example")
    store.add_provider("alpha", "Alpha")
    store.record_checkin("alpha", amount=10, balance_after=100, day=DAY - timedelta(days=1))
    store.record_checkin("alpha", amount=10, balance_after=110, day=DAY)
    store.record_checkin("zeta", amount=5, balance_after=42.5, day=DAY - timedelta(days=2))
    store.add_grant("alpha", 15, DAY + timedelta(days=2), note="free tier", granted_at=DAY)
    store.add_grant("zeta", 8, DAY - timedelta(days=1), granted_at=DAY - timedelta(days=5))


def test_export_empty_database(tmp_path, capsys):
    db = tmp_path / "empty.db"
    assert main(["--db", str(db), "export"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data == {"version": 1, "providers": [], "checkins": [], "grants": []}


def test_export_import_roundtrip_status_and_report_match(tmp_path, capsys):
    src = tmp_path / "src.db"
    dst = tmp_path / "dst.db"
    populate(Store(src))

    assert main(["--db", str(src), "export"]) == 0
    exported_text = capsys.readouterr().out
    data = json.loads(exported_text)
    assert data["version"] == 1
    assert [p["slug"] for p in data["providers"]] == ["alpha", "zeta"]
    assert len(data["checkins"]) == 3
    assert len(data["grants"]) == 2

    backup = tmp_path / "backup.json"
    backup.write_text(exported_text, encoding="utf-8")
    assert main(["--db", str(dst), "import", str(backup)]) == 0
    assert "imported 2 providers, 3 check-ins, 2 grants" in capsys.readouterr().out

    assert Store(src).export_data() == Store(dst).export_data()

    assert main(["--db", str(src), "status"]) == 0
    src_status = capsys.readouterr().out
    assert main(["--db", str(dst), "status"]) == 0
    assert capsys.readouterr().out == src_status

    assert main(["--db", str(src), "report", "--date", DAY.isoformat()]) == 0
    src_report = capsys.readouterr().out
    assert main(["--db", str(dst), "report", "--date", DAY.isoformat()]) == 0
    assert capsys.readouterr().out == src_report
    assert render_report(Store(src), DAY) == render_report(Store(dst), DAY)


def test_import_missing_file_fails_cleanly(tmp_path, capsys):
    db = tmp_path / "cli.db"
    missing = tmp_path / "nope.json"
    code = main(["--db", str(db), "import", str(missing)])
    captured = capsys.readouterr()
    assert code == 1
    assert f"error: file not found: {missing}" in captured.err
    assert "Traceback" not in captured.err


def test_import_invalid_json_and_bad_version_fail_cleanly(tmp_path, capsys):
    db = tmp_path / "cli.db"
    bad = tmp_path / "bad.json"
    bad.write_text("{not valid json", encoding="utf-8")
    code = main(["--db", str(db), "import", str(bad)])
    captured = capsys.readouterr()
    assert code == 1
    assert "invalid JSON" in captured.err
    assert "Traceback" not in captured.err

    bad.write_text(json.dumps({"version": 99, "providers": [], "checkins": [], "grants": []}))
    code = main(["--db", str(db), "import", str(bad)])
    captured = capsys.readouterr()
    assert code == 1
    assert "unsupported export version: 99" in captured.err


def test_import_into_non_empty_database_requires_force(tmp_path, capsys):
    src = tmp_path / "src.db"
    dst = tmp_path / "dst.db"
    populate(Store(src))
    backup = tmp_path / "backup.json"
    backup.write_text(json.dumps(Store(src).export_data()), encoding="utf-8")

    existing = Store(dst)
    existing.add_provider("keepme", "Keep Me")

    code = main(["--db", str(dst), "import", str(backup)])
    captured = capsys.readouterr()
    assert code == 1
    assert "database is not empty" in captured.err
    assert "--force" in captured.err
    assert [p["slug"] for p in Store(dst).export_data()["providers"]] == ["keepme"]

    code = main(["--db", str(dst), "import", str(backup), "--force"])
    assert code == 0
    capsys.readouterr()
    assert Store(dst).export_data() == Store(src).export_data()


def test_invalid_export_data_does_not_modify_database(tmp_path):
    store = Store(tmp_path / "cli.db")
    store.add_provider("keepme", "Keep Me")
    bad = {
        "version": 1,
        "providers": [{"slug": "a", "name": "A"}],
        "checkins": [{"provider_slug": "ghost", "day": "2026-01-01", "amount": 1}],
        "grants": [],
    }
    try:
        store.import_data(bad, force=True)
    except ValueError as exc:
        assert "ghost" in str(exc)
    else:
        raise AssertionError("expected ValueError")
    assert [p["slug"] for p in store.export_data()["providers"]] == ["keepme"]
