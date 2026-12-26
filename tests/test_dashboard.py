import re
from datetime import date, timedelta

from quota_desk.dashboard import render_dashboard
from quota_desk.store import Store

DAY = date(2026, 3, 10)


def make_store(tmp_path):
    return Store(tmp_path / "test.db")


def section(html_text, name):
    match = re.search(rf'<section id="{name}">(.*?)</section>', html_text, re.S)
    assert match, f"missing section {name}"
    return match.group(1)


def card_for(html_text, provider_name):
    cards = re.findall(r"<article class=\"card\">.*?</article>", html_text, re.S)
    matches = [c for c in cards if f">{provider_name}<" in c]
    assert len(matches) == 1, f"expected one card for {provider_name}"
    return matches[0]


def test_dashboard_empty_database(tmp_path):
    html_text = render_dashboard(make_store(tmp_path), DAY)
    assert html_text.startswith("<!doctype html>")
    assert '<meta charset="utf-8">' in html_text
    assert "2026-03-10" in html_text
    assert "No providers yet." in html_text
    assert "<article" not in html_text
    assert "<p class=\"empty\">None</p>" in section(html_text, "expiring")
    assert "<p class=\"empty\">None</p>" in section(html_text, "expired")
    assert 'http://' not in html_text and 'https://' not in html_text
    assert '<link' not in html_text and '<script' not in html_text


def test_dashboard_missing_balance_shows_dash(tmp_path):
    store = make_store(tmp_path)
    store.add_provider("demo", "Demo")

    html_text = render_dashboard(store, DAY)
    card = card_for(html_text, "Demo")
    assert "<dt>Latest balance</dt><dd>—</dd>" in card
    assert "<dt>Streak</dt><dd>0d</dd>" in card
    assert '<dd class="no">no</dd>' in card
    assert "0.00" not in card


def test_dashboard_cards_show_balance_streak_and_checkin(tmp_path):
    store = make_store(tmp_path)
    store.add_provider("alpha", "Alpha")
    store.add_provider("beta", "Beta")
    for offset in (1, 0):
        store.record_checkin(
            "alpha", amount=25, balance_after=125.5, day=DAY - timedelta(days=offset)
        )
    store.record_checkin("beta", amount=10, balance_after=40, day=DAY - timedelta(days=1))

    html_text = render_dashboard(store, DAY)
    alpha = card_for(html_text, "Alpha")
    assert "<dt>Latest balance</dt><dd>125.50</dd>" in alpha
    assert "<dt>Streak</dt><dd>2d</dd>" in alpha
    assert '<dd class="yes">yes</dd>' in alpha

    beta = card_for(html_text, "Beta")
    assert "<dt>Latest balance</dt><dd>40.00</dd>" in beta
    assert "<dt>Streak</dt><dd>1d</dd>" in beta
    assert '<dd class="no">no</dd>' in beta


def test_dashboard_expiring_and_expired_grants(tmp_path):
    store = make_store(tmp_path)
    store.add_provider("demo", "Demo")
    granted = DAY - timedelta(days=10)
    store.add_grant("demo", 1, DAY - timedelta(days=1), note="old", granted_at=granted)
    store.add_grant("demo", 2, DAY, note="today", granted_at=granted)
    store.add_grant("demo", 3, DAY + timedelta(days=7), granted_at=granted)
    store.add_grant("demo", 4, DAY + timedelta(days=8), granted_at=granted)

    html_text = render_dashboard(store, DAY)
    expiring = section(html_text, "expiring")
    expired = section(html_text, "expired")

    assert "2.00" in expiring and "expires 2026-03-10 (0d left)" in expiring
    assert "3.00" in expiring and "expires 2026-03-17 (7d left)" in expiring
    assert "4.00" not in expiring and "4.00" not in expired
    assert "today" in expiring
    assert "1.00" in expired and "expired 2026-03-09" in expired
    assert "old" in expired
    assert "1.00" not in expiring


def test_dashboard_escapes_dynamic_text(tmp_path):
    store = make_store(tmp_path)
    store.add_provider("evil", '<script>alert("x")</script>')
    store.add_grant(
        "evil",
        5,
        DAY + timedelta(days=2),
        note='<b>&"note"</b>',
        granted_at=DAY,
    )
    store.add_grant(
        "evil",
        6,
        DAY - timedelta(days=2),
        note="<img src=x onerror=alert(1)>",
        granted_at=DAY - timedelta(days=5),
    )

    html_text = render_dashboard(store, DAY)
    assert "<script>alert" not in html_text
    assert "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;" in html_text
    assert '<b>&"note"' not in html_text
    assert "&lt;b&gt;&amp;&quot;note&quot;&lt;/b&gt;" in html_text
    assert "<img src=x" not in html_text
    assert "&lt;img src=x onerror=alert(1)&gt;" in html_text
