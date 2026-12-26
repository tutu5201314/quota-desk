"""Markdown daily summary report."""

from __future__ import annotations

from datetime import date

from .store import Store


def render_report(store: Store, day: date | None = None) -> str:
    """Render a Markdown daily summary for `day` (defaults to today)."""
    day = day or date.today()
    statuses = store.status(today=day)
    checked_in = store.checked_in_on(day)

    lines = [
        f"# Quota report — {day.isoformat()}",
        "",
        "| provider | latest balance | streak | checked in today |",
        "| --- | ---: | ---: | --- |",
    ]
    for s in statuses:
        balance = f"{s.balance:.2f}" if s.balance is not None else "—"
        checked = "yes" if s.slug in checked_in else "no"
        lines.append(f"| {s.slug} | {balance} | {s.streak}d | {checked} |")

    lines += ["", "## Reminders", "", "### Not checked in today"]
    missing = [s.slug for s in statuses if s.slug not in checked_in]
    lines += [f"- {slug}" for slug in missing] or ["- none"]

    lines += ["", "### Expiring within 7 days"]
    expiring = store.expiring_grants(today=day)
    if expiring:
        for g in expiring:
            note = f" — {g.note}" if g.note else ""
            lines.append(
                f"- {g.provider_slug}: {g.amount:.2f} expires {g.expires_at}"
                f" ({g.days_left}d left){note}"
            )
    else:
        lines.append("- none")

    lines += ["", "### Expired"]
    expired = store.expired_grants(today=day)
    if expired:
        for g in expired:
            note = f" — {g.note}" if g.note else ""
            lines.append(f"- {g.provider_slug}: {g.amount:.2f} expired {g.expires_at}{note}")
    else:
        lines.append("- none")

    return "\n".join(lines) + "\n"
