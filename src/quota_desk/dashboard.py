"""Read-only local web dashboard (standard library only)."""

from __future__ import annotations

import html
from datetime import date
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlsplit

from .store import ExpiringGrant, Store

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765

STYLE = """
:root { color-scheme: light dark; --border: #8884; --muted: #888; --accent: #2f7d32; --warn: #b26a00; --bad: #b3261e; }
* { box-sizing: border-box; }
body { font-family: system-ui, -apple-system, "Segoe UI", sans-serif; margin: 0 auto; padding: 2rem 1rem; max-width: 960px; line-height: 1.5; }
h1 { margin: 0 0 0.25rem; font-size: 1.6rem; }
.subtitle { color: var(--muted); margin: 0 0 1.5rem; }
.cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 1rem; }
.card { border: 1px solid var(--border); border-radius: 10px; padding: 1rem; }
.card h2 { margin: 0; font-size: 1.1rem; overflow-wrap: anywhere; }
.slug { color: var(--muted); margin: 0 0 0.75rem; font-size: 0.85rem; overflow-wrap: anywhere; }
dl { display: grid; grid-template-columns: auto 1fr; gap: 0.25rem 0.75rem; margin: 0; }
dt { color: var(--muted); }
dd { margin: 0; font-variant-numeric: tabular-nums; }
.yes { color: var(--accent); font-weight: 600; }
.no { color: var(--bad); font-weight: 600; }
section { margin-top: 2rem; }
h2.section { font-size: 1.2rem; border-bottom: 1px solid var(--border); padding-bottom: 0.3rem; }
ul.grants { list-style: none; padding: 0; margin: 0.5rem 0 0; }
ul.grants li { padding: 0.45rem 0; border-bottom: 1px solid var(--border); overflow-wrap: anywhere; }
.expiring-tag { color: var(--warn); }
.expired-tag { color: var(--bad); }
.empty { color: var(--muted); font-style: italic; }
"""


def _e(value: object) -> str:
    """Escape a dynamic value for safe inclusion in HTML."""
    return html.escape(str(value), quote=True)


def _grant_items(grants: list[ExpiringGrant], kind: str) -> str:
    if not grants:
        return '<p class="empty">None</p>'
    items = []
    for g in grants:
        if kind == "expired":
            status = f'<span class="expired-tag">expired {_e(g.expires_at)}</span>'
        else:
            status = (
                f'<span class="expiring-tag">expires {_e(g.expires_at)}'
                f" ({_e(g.days_left)}d left)</span>"
            )
        note = f" — {_e(g.note)}" if g.note else ""
        items.append(
            f"<li><strong>{_e(g.provider_slug)}</strong> {_e(f'{g.amount:.2f}')}"
            f" {status}{note}</li>"
        )
    return '<ul class="grants">' + "".join(items) + "</ul>"


def render_dashboard(store: Store, day: date | None = None) -> str:
    """Render the read-only dashboard as a self-contained HTML document."""
    day = day or date.today()
    statuses = store.status(today=day)
    checked_in = store.checked_in_on(day)

    cards = []
    for s in statuses:
        balance = f"{s.balance:.2f}" if s.balance is not None else "—"
        is_checked = s.slug in checked_in
        checked_label = "yes" if is_checked else "no"
        checked_class = "yes" if is_checked else "no"
        cards.append(
            f'<article class="card">'
            f"<h2>{_e(s.name)}</h2>"
            f'<p class="slug">{_e(s.slug)}</p>'
            f"<dl>"
            f"<dt>Latest balance</dt><dd>{_e(balance)}</dd>"
            f"<dt>Streak</dt><dd>{_e(s.streak)}d</dd>"
            f'<dt>Checked in today</dt><dd class="{checked_class}">{checked_label}</dd>'
            f"</dl>"
            f"</article>"
        )
    if cards:
        cards_html = '<div class="cards">' + "".join(cards) + "</div>"
    else:
        cards_html = '<p class="empty">No providers yet.</p>'

    expiring_html = _grant_items(store.expiring_grants(today=day), "expiring")
    expired_html = _grant_items(store.expired_grants(today=day), "expired")

    return (
        "<!doctype html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>quota-desk — {_e(day.isoformat())}</title>\n"
        f"<style>{STYLE}</style>\n"
        "</head>\n"
        "<body>\n"
        f"<h1>quota-desk</h1>\n"
        f'<p class="subtitle">{_e(day.isoformat())}</p>\n'
        f"<main>\n{cards_html}\n"
        f'<section id="expiring">\n<h2 class="section">Expiring within 7 days</h2>\n'
        f"{expiring_html}\n</section>\n"
        f'<section id="expired">\n<h2 class="section">Expired</h2>\n'
        f"{expired_html}\n</section>\n"
        "</main>\n"
        "</body>\n"
        "</html>\n"
    )


class DashboardHandler(BaseHTTPRequestHandler):
    """Serves the read-only dashboard on GET /."""

    store: Store

    def do_GET(self) -> None:  # noqa: N802 (http.server naming)
        path = urlsplit(self.path).path
        if path in ("/", "/index.html"):
            body = render_dashboard(self.store).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            body = b"not found\n"
            self.send_response(404)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)


def make_server(store: Store, port: int = DEFAULT_PORT, host: str = DEFAULT_HOST) -> HTTPServer:
    if not (1 <= port <= 65535):
        raise ValueError(f"port must be between 1 and 65535, got {port}")
    handler = type("BoundDashboardHandler", (DashboardHandler,), {"store": store})
    return HTTPServer((host, port), handler)


def serve(store: Store, port: int = DEFAULT_PORT) -> None:
    """Serve the read-only dashboard on 127.0.0.1 until interrupted."""
    server = make_server(store, port)
    print(f"dashboard listening on http://{DEFAULT_HOST}:{port} (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
