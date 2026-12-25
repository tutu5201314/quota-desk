"""Command-line interface for quota-desk."""

from __future__ import annotations

import argparse
import sys

from .store import Store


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

    sub.add_parser("status", help="show balances and streaks")

    args = parser.parse_args(argv)
    store = Store(args.db)

    if args.command == "init":
        print(f"initialized {args.db}")
    elif args.command == "provider" and args.provider_command == "add":
        store.add_provider(args.slug, args.name, args.url)
        print(f"provider {args.slug} ready")
    elif args.command == "checkin":
        ok = store.record_checkin(args.slug, args.amount, args.balance)
        print("recorded" if ok else "already checked in today")
    elif args.command == "status":
        for s in store.status():
            balance = f"{s.balance:.2f}" if s.balance is not None else "-"
            print(f"{s.slug:<16} balance={balance:<10} streak={s.streak}d last={s.last_checkin or '-'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
