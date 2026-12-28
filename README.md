# quota-desk

Local-first AI quota manager. Track balances, daily check-ins, streaks and
expiring free credits across API providers — without sending your keys or
usage data anywhere.

## Why

Free tiers and community relay sites are generous but fragmented: every
provider has its own balance, daily check-in, streak rules and expiry dates.
quota-desk keeps one ledger for all of them and reminds you before quota
expires or a streak breaks.

## Features (planned)

- [x] Provider registry with balance snapshots (SQLite, local only)
- [x] Daily check-in log with streak calculation
- [x] Expiry tracking for time-limited credits
- [x] Daily summary report (Markdown / terminal)
- [x] Web dashboard
- [ ] Provider health checks (model list, latency, success rate)
- [x] Import/export (JSON)
- [x] Automated daily check-in via local browser (Playwright, optional)

## Quick start

```bash
pip install -e .
quota-desk init
quota-desk provider add anyrouter --name "AnyRouter" --url https://anyrouter.top
quota-desk checkin anyrouter --amount 25
quota-desk status
```

## Design principles

- **Local-first**: data lives in a single SQLite file you own.
- **No keys required**: quota-desk tracks quota, it never needs your API keys.
- **Boring tech**: Python standard library first, dependencies only when earned.

## License

MIT
