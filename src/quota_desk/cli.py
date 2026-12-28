"""Command-line interface for quota-desk."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from .auto_checkin import DEFAULT_PROFILE_DIR, run_auto_checkin_cli
from .dashboard import serve
from .report import render_report
from .store import Store


def _parse_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid date {value!r}, expected YYYY-MM-DD") from exc


def _report_date(value: str | None) -> date:
    if value is None:
        return date.today()
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"invalid date {value!r}, expected YYYY-MM-DD") from exc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="quota-desk")
    parser.add_argument("--db", default="quota-desk.db", help="SQLite file path")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="create the database")

    p_add = sub.add_parser("provider", help="manage providers")
    add_sub = p_add.add_subparsers(dest="provider_command", required=True)
    p = add_sub.add_parser("add")
    p.add_argument("slug")
    p.add_argument("--name", required=True)
    p.add_argument("--url")

    p = sub.add_parser("checkin", help="record today's check-in")
    p.add_argument("slug")
    p.add_argument("--amount", type=float, default=0)
    p.add_argument("--balance", type=float)

    p_grant = sub.add_parser("grant", help="manage credit grants")
    grant_sub = p_grant.add_subparsers(dest="grant_command", required=True)
    p = grant_sub.add_parser("add")
    p.add_argument("slug")
    p.add_argument("--amount", type=float, required=True)
    p.add_argument("--expires", type=_parse_date, required=True)
    p.add_argument("--note")

    sub.add_parser("status", help="show balances, streaks and expiring grants")

    p = sub.add_parser("report", help="print a daily Markdown summary")
    p.add_argument("--date", help="report date as YYYY-MM-DD (default: today)")

    sub.add_parser("export", help="export all data as JSON to stdout")

    p = sub.add_parser("import", help="import data from a JSON export")
    p.add_argument("file")
    p.add_argument("--force", action="store_true", help="overwrite existing data")

    p = sub.add_parser("serve", help="serve the read-only web dashboard locally")
    p.add_argument("--port", type=int, default=8765, help="port on 127.0.0.1 (default: 8765)")

    p = sub.add_parser(
        "checkin-auto", help="run daily check-ins in a local browser profile"
    )
    p.add_argument(
        "--profile-dir",
        default=str(DEFAULT_PROFILE_DIR),
        help=f"persistent browser profile directory (default: {DEFAULT_PROFILE_DIR})",
    )
    p.add_argument("--headless", action="store_true", help="run the browser headless")
    p.add_argument("--sites", help="comma-separated subset of sites to run")

    args = parser.parse_args(argv)
    store = Store(args.db)

    try:
        if args.command == "init":
            print(f"initialized {args.db}")
        elif args.command == "provider" and args.provider_command == "add":
            store.add_provider(args.slug, args.name, args.url)
            print(f"provider {args.slug} ready")
        elif args.command == "checkin":
            ok = store.record_checkin(args.slug, args.amount, args.balance)
            print("recorded" if ok else "already checked in today")
        elif args.command == "grant" and args.grant_command == "add":
            grant_id = store.add_grant(args.slug, args.amount, args.expires, args.note)
            print(f"grant {grant_id} added for {args.slug}, expires {args.expires.isoformat()}")
        elif args.command == "status":
            for s in store.status():
                balance = f"{s.balance:.2f}" if s.balance is not None else "-"
                print(
                    f"{s.slug:<16} balance={balance:<10} streak={s.streak}d"
                    f" last={s.last_checkin or '-'}"
                )
            for g in store.expiring_grants():
                note = f" note={g.note}" if g.note else ""
                print(
                    f"expiring: {g.provider_slug:<16} amount={g.amount:.2f} "
                    f"expires={g.expires_at} ({g.days_left}d left){note}"
                )
            for g in store.expired_grants():
                note = f" note={g.note}" if g.note else ""
                print(
                    f"expired: {g.provider_slug:<16} amount={g.amount:.2f} "
                    f"expired={g.expires_at}{note}"
                )
        elif args.command == "report":
            print(render_report(store, _report_date(args.date)), end="")
        elif args.command == "export":
            print(json.dumps(store.export_data(), indent=2, ensure_ascii=False))
        elif args.command == "import":
            try:
                text = Path(args.file).read_text(encoding="utf-8")
            except FileNotFoundError as exc:
                raise ValueError(f"file not found: {args.file}") from exc
            except OSError as exc:
                raise ValueError(f"cannot read {args.file}: {exc.strerror or exc}") from exc
            try:
                data = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid JSON in {args.file}: {exc}") from exc
            store.import_data(data, force=args.force)
            print(
                f"imported {len(data['providers'])} providers,"
                f" {len(data['checkins'])} check-ins, {len(data['grants'])} grants"
            )
        elif args.command == "serve":
            serve(store, port=args.port)
        elif args.command == "checkin-auto":
            sites = (
                [s.strip() for s in args.sites.split(",") if s.strip()]
                if args.sites
                else None
            )
            return run_auto_checkin_cli(
                store,
                profile_dir=Path(args.profile_dir),
                headless=args.headless,
                sites=sites,
            )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
