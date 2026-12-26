from datetime import date, timedelta

from quota_desk.cli import main
from quota_desk.report import render_report
from quota_desk.store import Store

DAY = date(2026, 3, 10)


def make_store(tmp_path):
    return Store(tmp_path / "test.db")


def test_report_empty_database(tmp_path):
    report = render_report(make_store(tmp_path), DAY)
    assert report.startswith("# Quota report — 2026-03-10\n")
    assert "| provider | latest balance | streak | checked in today |" in report
    table_rows = [line for line in report.splitlines() if line.startswith("| ")][2:]
    assert table_rows == []
    assert report.count("- none") == 3


def test_report_missing_balance_snapshot_shows_dash(tmp_path):
    store = make_store(tmp_path)
    store.add_provider("demo", "Demo")

    report = render_report(store, DAY)
    assert "| demo | — | 0d | no |" in report
    assert "| demo | 0" not in report
    assert "| demo | 0.00 |" not in report


def test_report_sorted_by_slug_with_streak_and_balance(tmp_path):
    store = make_store(tmp_path)
    for slug in ("zeta", "alpha"):
        store.add_provider(slug, slug.title())
    for offset in (2, 1, 0):
        store.record_checkin(
            "alpha",
            amount=10,
            balance_after=100 + offset,
            day=DAY - timedelta(days=offset),
        )
    store.record_checkin("zeta", amount=5, balance_after=42.5, day=DAY)

    rows = [line for line in render_report(store, DAY).splitlines() if line.startswith("| ")]
    assert rows[2:] == [
        "| alpha | 100.00 | 3d | yes |",
        "| zeta | 42.50 | 1d | yes |",
    ]


def test_report_flags_providers_not_checked_in_today(tmp_path):
    store = make_store(tmp_path)
    store.add_provider("alpha", "Alpha")
    store.add_provider("beta", "Beta")
    store.record_checkin("alpha", day=DAY)
    store.record_checkin("beta", day=DAY - timedelta(days=1))

    report = render_report(store, DAY)
    assert "| alpha | — | 1d | yes |" in report
    assert "| beta | — | 1d | no |" in report
    missing_section = report.split("### Not checked in today\n")[1].split("\n\n")[0]
    assert missing_section.splitlines() == ["- beta"]


def test_report_expiry_window_boundaries(tmp_path):
    store = make_store(tmp_path)
    store.add_provider("demo", "Demo")
    granted = DAY - timedelta(days=10)
    store.add_grant("demo", 1, DAY - timedelta(days=1), granted_at=granted)  # expired
    store.add_grant("demo", 2, DAY, granted_at=granted)  # today
    store.add_grant("demo", 3, DAY + timedelta(days=7), granted_at=granted)  # day 7
    store.add_grant("demo", 4, DAY + timedelta(days=8), granted_at=granted)  # day 8

    report = render_report(store, DAY)
    expiring = report.split("### Expiring within 7 days\n")[1].split("\n\n")[0].splitlines()
    expired = report.split("### Expired\n")[1].strip().splitlines()
    assert expiring == [
        "- demo: 2.00 expires 2026-03-10 (0d left)",
        "- demo: 3.00 expires 2026-03-17 (7d left)",
    ]
    assert expired == ["- demo: 1.00 expired 2026-03-09"]


def test_report_expired_matches_store_expired_grants(tmp_path):
    store = make_store(tmp_path)
    store.add_provider("demo", "Demo")
    store.add_grant(
        "demo",
        8,
        DAY - timedelta(days=3),
        note="old credit",
        granted_at=DAY - timedelta(days=9),
    )
    store.add_grant("demo", 9, DAY + timedelta(days=30), granted_at=DAY)

    report = render_report(store, DAY)
    expired_grants = store.expired_grants(today=DAY)
    assert [g.expires_at for g in expired_grants] == ["2026-03-07"]
    assert "- demo: 8.00 expired 2026-03-07 — old credit" in report
    assert "9.00" not in report


def test_report_cli_end_to_end(tmp_path, capsys):
    db = tmp_path / "cli.db"
    store = Store(db)
    store.add_provider("demo", "Demo")
    store.record_checkin("demo", amount=25, balance_after=100, day=DAY - timedelta(days=1))
    store.add_grant(
        "demo",
        15,
        DAY + timedelta(days=2),
        note="free tier",
        granted_at=DAY - timedelta(days=1),
    )

    code = main(["--db", str(db), "report", "--date", DAY.isoformat()])
    assert code == 0
    out = capsys.readouterr().out
    assert out.startswith("# Quota report — 2026-03-10\n")
    assert "| demo | 100.00 | 1d | no |" in out
    assert "### Not checked in today\n- demo" in out
    assert "- demo: 15.00 expires 2026-03-12 (2d left) — free tier" in out
    assert "### Expired\n- none" in out


def test_report_cli_rejects_invalid_date(tmp_path, capsys):
    db = tmp_path / "cli.db"
    for bad in ("not-a-date", "2026-13-40"):
        code = main(["--db", str(db), "report", "--date", bad])
        captured = capsys.readouterr()
        assert code == 1
        assert f"error: invalid date {bad!r}, expected YYYY-MM-DD" in captured.err
        assert "Traceback" not in captured.err
