"""Automated daily check-in through a local persistent browser profile."""

from __future__ import annotations

import os
import re
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Callable, Iterable, Iterator, Mapping, Sequence

from .store import Store

DEFAULT_PROFILE_DIR = Path.home() / ".quota-desk" / "browser-profile"

AGENTROUTER_EMAIL_ENV = "QUOTA_DESK_AGENTROUTER_EMAIL"
AGENTROUTER_PASSWORD_ENV = "QUOTA_DESK_AGENTROUTER_PASSWORD"

SITE_NAMES = {
    "anyrouter": "AnyRouter",
    "xingchi": "星驰API",
    "apikey-casa": "大肥鱼",
    "tokenfuture": "TokenFuture",
    "agentrouter": "Agent Router",
}

# Default site pages. Override per site with QUOTA_DESK_URL_<SLUG> (e.g.
# QUOTA_DESK_URL_TOKENFUTURE for the user's personal TokenFuture page).
DEFAULT_URLS = {
    "anyrouter": "https://anyrouter.top/profile",
    "xingchi": "https://xingchiapi.com/dashboard",
    "apikey-casa": "https://apikey.casa/redeem",
    "tokenfuture": "https://tokenfuture.si",
    "agentrouter": "https://ps.air-outer.com/",
}

# Button labels to click in order for each site (last click performs check-in).
CHECKIN_STEPS = {
    "anyrouter": ("立即签到",),
    "xingchi": ("签到领 300",),
    "apikey-casa": ("立即签到",),
    "tokenfuture": ("公益福利", "每日签到", "签到领额度"),
    "agentrouter": ("立即签到",),
}

_LOGIN_URL_MARKERS = ("/login", "/signin", "/sign-in", "/auth", "linux.do")
_ALREADY_MARKERS = ("已签到", "今日已签到", "already checked in", "already signed in")

_NUMBER = r"(\d[\d,]*(?:\.\d+)?)"
_AMOUNT_RE = re.compile(
    rf"(?:获得|奖励|赠送|到账|earned|got)\s*[:：+]?\s*{_NUMBER}"
    rf"|签到成功[^\d]{{0,12}}{_NUMBER}",
    re.IGNORECASE,
)
_BALANCE_RE = re.compile(rf"(?:当前余额|余额|balance)\s*[:：]?\s*{_NUMBER}", re.IGNORECASE)


class CheckinError(Exception):
    """Base error for a failed automated check-in."""


class LoginRequired(CheckinError):
    """The site needs a manual login (or configured credentials are rejected)."""


class ParseError(CheckinError):
    """The page could not be driven or its result could not be parsed."""


@dataclass
class SiteOutcome:
    state: str  # "checked_in" | "already"
    amount: float | None
    balance: float | None


@dataclass
class SiteRunResult:
    slug: str
    status: str  # "recorded" | "already" | "skipped" | "failed"
    amount: float | None = None
    balance: float | None = None
    message: str = ""


def _to_float(raw: str) -> float:
    return float(raw.replace(",", ""))


def parse_amount(text: str) -> float | None:
    match = _AMOUNT_RE.search(text)
    if not match:
        return None
    raw = match.group(1) or match.group(2)
    return _to_float(raw) if raw else None


def parse_balance(text: str) -> float | None:
    match = _BALANCE_RE.search(text)
    return _to_float(match.group(1)) if match else None


def _is_already(text: str) -> bool:
    lowered = text.lower()
    return any(marker in lowered for marker in _ALREADY_MARKERS)


def _is_login_page(page: object) -> bool:
    url = (getattr(page, "current_url", "") or "").lower()
    return any(marker in url for marker in _LOGIN_URL_MARKERS)


def _click_checkin(page: object, label: str, steps: Sequence[str]) -> bool:
    """Click the site's check-in button(s) in order. False if any step is missing."""
    for step in steps:
        if not page.click_text(step):  # type: ignore[attr-defined]
            raise ParseError(f"{label}: check-in button not found: {step}")
        page.wait(600)  # type: ignore[attr-defined]
    return True


def _checkin_page(page: object, label: str, steps: Sequence[str]) -> SiteOutcome:
    page.wait(300)  # type: ignore[attr-defined]
    text = page.text("body") or ""  # type: ignore[attr-defined]
    if _is_login_page(page):
        raise LoginRequired(
            f"{label}: login required; log in manually in the browser profile"
        )
    if _is_already(text):
        return SiteOutcome("already", None, parse_balance(text))
    _click_checkin(page, label, steps)
    page.wait(1000)  # type: ignore[attr-defined]
    if _is_login_page(page):
        raise LoginRequired(
            f"{label}: login required; log in manually in the browser profile"
        )
    text = page.text("body") or ""  # type: ignore[attr-defined]
    amount = parse_amount(text)
    balance = parse_balance(text)
    if amount is None or balance is None:
        missing = " and ".join(
            name
            for name, value in (("amount", amount), ("balance", balance))
            if value is None
        )
        raise ParseError(f"{label}: could not parse {missing} after check-in")
    return SiteOutcome("checked_in", amount, balance)


def checkin_anyrouter(page: object, url: str, *, environ: Mapping[str, str] | None = None) -> SiteOutcome:
    """AnyRouter uses LinuxDO login. Never fills credentials; expired session fails."""
    page.goto(url)  # type: ignore[attr-defined]
    if _is_login_page(page):
        raise LoginRequired(
            "AnyRouter: login required — session expired or not logged in; log in"
            " manually with LinuxDO in the browser profile (credentials are never"
            " filled automatically)"
        )
    return _checkin_page(page, "AnyRouter", CHECKIN_STEPS["anyrouter"])


def _manual_login_site(
    page: object, url: str, slug: str, label: str
) -> SiteOutcome:
    page.goto(url)  # type: ignore[attr-defined]
    if _is_login_page(page):
        raise LoginRequired(f"{label}: login required; log in manually in the browser profile")
    return _checkin_page(page, label, CHECKIN_STEPS[slug])


def checkin_xingchi(page: object, url: str, *, environ: Mapping[str, str] | None = None) -> SiteOutcome:
    return _manual_login_site(page, url, "xingchi", "星驰API")


def checkin_apikey_casa(page: object, url: str, *, environ: Mapping[str, str] | None = None) -> SiteOutcome:
    return _manual_login_site(page, url, "apikey-casa", "大肥鱼")


def checkin_tokenfuture(page: object, url: str, *, environ: Mapping[str, str] | None = None) -> SiteOutcome:
    return _manual_login_site(page, url, "tokenfuture", "TokenFuture")


def checkin_agentrouter(
    page: object, url: str, *, environ: Mapping[str, str] | None = None
) -> SiteOutcome:
    """Agent Router: logout, then email/password relogin. Never uses GitHub OAuth."""
    env = os.environ if environ is None else environ
    email = env.get(AGENTROUTER_EMAIL_ENV)
    password = env.get(AGENTROUTER_PASSWORD_ENV)
    if not email or not password:
        raise CheckinError(
            f"Agent Router: set {AGENTROUTER_EMAIL_ENV} and {AGENTROUTER_PASSWORD_ENV}"
            " environment variables"
        )

    page.goto(url)  # type: ignore[attr-defined]
    if not _is_login_page(page):
        logged_out = False
        for label in ("退出登录", "退出", "Logout", "Sign out"):
            if page.click_text(label, exact=True):  # type: ignore[attr-defined]
                logged_out = True
                break
        if not logged_out:
            logged_out = page.click("a[href*='logout']") or page.click("button[data-logout]")  # type: ignore[attr-defined]
        if not logged_out:
            raise ParseError("Agent Router: could not find logout button")
        page.wait(800)  # type: ignore[attr-defined]
        if not _is_login_page(page):
            page.goto(url.rstrip("/") + "/login")  # type: ignore[attr-defined]
    if not _is_login_page(page):
        raise LoginRequired("Agent Router: could not reach the email/password login page")

    filled_email = False
    for selector in ("input[type='email']", "input[name='email']", "input[name='username']"):
        if page.fill(selector, email):  # type: ignore[attr-defined]
            filled_email = True
            break
    filled_password = False
    for selector in ("input[type='password']", "input[name='password']"):
        if page.fill(selector, password):  # type: ignore[attr-defined]
            filled_password = True
            break
    if not (filled_email and filled_password):
        raise ParseError("Agent Router: email/password login form not found")

    submitted = page.click("button[type='submit']")  # type: ignore[attr-defined]
    if not submitted:
        for label in ("登录", "Login", "Sign in"):
            if "github" in label.lower():
                continue
            if page.click_text(label, exact=True):  # type: ignore[attr-defined]
                submitted = True
                break
    if not submitted:
        raise ParseError("Agent Router: email/password login button not found")
    page.wait(1500)  # type: ignore[attr-defined]
    if _is_login_page(page):
        raise LoginRequired(
            "Agent Router: login failed; check the configured email/password"
            " environment variables"
        )
    return _checkin_page(page, "Agent Router", CHECKIN_STEPS["agentrouter"])


SITE_FUNCS: dict[str, Callable[..., SiteOutcome]] = {
    "anyrouter": checkin_anyrouter,
    "xingchi": checkin_xingchi,
    "apikey-casa": checkin_apikey_casa,
    "tokenfuture": checkin_tokenfuture,
    "agentrouter": checkin_agentrouter,
}


def site_url(slug: str, environ: Mapping[str, str] | None = None) -> str:
    env = os.environ if environ is None else environ
    key = f"QUOTA_DESK_URL_{slug.upper().replace('-', '_')}"
    return env.get(key) or DEFAULT_URLS[slug]


def _redact(message: str, environ: Mapping[str, str]) -> str:
    secret = environ.get(AGENTROUTER_PASSWORD_ENV)
    if secret:
        message = message.replace(secret, "***")
    return message


def run_auto_checkin(
    store: Store,
    open_page: Callable[[str], object],
    *,
    sites: Sequence[str] | None = None,
    day: date | None = None,
    environ: Mapping[str, str] | None = None,
) -> list[SiteRunResult]:
    """Run each site independently; one failure never blocks the others."""
    day = day or date.today()
    env = os.environ if environ is None else environ
    slugs = list(sites) if sites is not None else list(SITE_FUNCS)
    already_recorded = store.checked_in_on(day)
    results: list[SiteRunResult] = []

    for slug in slugs:
        if slug not in SITE_FUNCS:
            results.append(SiteRunResult(slug, "failed", message=f"unknown site: {slug}"))
            continue
        if slug in already_recorded:
            results.append(
                SiteRunResult(slug, "skipped", message="already recorded today")
            )
            continue
        page = None
        try:
            page = open_page(slug)
            outcome = SITE_FUNCS[slug](page, site_url(slug, env), environ=env)
            amount = outcome.amount if outcome.amount is not None else 0
            inserted = store.record_checkin(
                slug, amount=amount, balance_after=outcome.balance, day=day
            )
            if outcome.state == "already":
                results.append(
                    SiteRunResult(
                        slug, "already", balance=outcome.balance, message="already checked in on site"
                    )
                )
            elif inserted:
                results.append(
                    SiteRunResult(
                        slug, "recorded", amount=outcome.amount, balance=outcome.balance
                    )
                )
            else:
                results.append(
                    SiteRunResult(
                        slug, "already", balance=outcome.balance, message="already recorded today"
                    )
                )
        except CheckinError as exc:
            results.append(SiteRunResult(slug, "failed", message=_redact(str(exc), env)))
        except Exception as exc:  # isolate unexpected errors per site
            results.append(
                SiteRunResult(
                    slug, "failed", message=_redact(f"{type(exc).__name__}: {exc}", env)
                )
            )
        finally:
            if page is not None and hasattr(page, "close"):
                try:
                    page.close()  # type: ignore[attr-defined]
                except Exception:
                    pass
    return results


def format_results(results: Iterable[SiteRunResult]) -> list[str]:
    lines = []
    for r in results:
        if r.status == "recorded":
            lines.append(
                f"{r.slug}: recorded amount={r.amount:.2f} balance={r.balance:.2f}"
            )
        elif r.status == "already":
            balance = f" balance={r.balance:.2f}" if r.balance is not None else ""
            lines.append(f"{r.slug}: already checked in{balance}")
        elif r.status == "skipped":
            lines.append(f"{r.slug}: skipped ({r.message})")
        else:
            lines.append(f"{r.slug}: failed: {r.message}")
    return lines


class PlaywrightPage:
    """Small adapter around a Playwright sync Page."""

    def __init__(self, page: object, timeout_ms: int = 5000) -> None:
        self._page = page
        self._timeout = timeout_ms

    @property
    def current_url(self) -> str:
        return self._page.url  # type: ignore[attr-defined]

    def goto(self, url: str) -> None:
        self._page.goto(url, wait_until="domcontentloaded", timeout=30000)  # type: ignore[attr-defined]

    def wait(self, ms: int) -> None:
        self._page.wait_for_timeout(ms)  # type: ignore[attr-defined]

    def text(self, selector: str) -> str | None:
        try:
            return self._page.locator(selector).first.inner_text(timeout=self._timeout)  # type: ignore[attr-defined]
        except Exception:
            return None

    def click(self, selector: str) -> bool:
        try:
            self._page.locator(selector).first.click(timeout=self._timeout)  # type: ignore[attr-defined]
            return True
        except Exception:
            return False

    def click_text(self, text: str, exact: bool = False) -> bool:
        if "github" in text.lower():
            return False
        try:
            self._page.get_by_text(text, exact=exact).first.click(timeout=self._timeout)  # type: ignore[attr-defined]
            return True
        except Exception:
            return False

    def fill(self, selector: str, value: str) -> bool:
        try:
            self._page.locator(selector).first.fill(value, timeout=self._timeout)  # type: ignore[attr-defined]
            return True
        except Exception:
            return False

    def close(self) -> None:
        try:
            self._page.close()  # type: ignore[attr-defined]
        except Exception:
            pass


@contextmanager
def browser_pages(
    profile_dir: str | Path = DEFAULT_PROFILE_DIR, *, headless: bool = False
) -> Iterator[Callable[[str], PlaywrightPage]]:
    """Launch Chromium with a dedicated persistent profile and yield a page factory."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise CheckinError(
            "Playwright is not installed; install the 'auto' extra and run"
            " 'playwright install chromium'"
        ) from exc

    profile = Path(profile_dir)
    profile.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        context = pw.chromium.launch_persistent_context(
            user_data_dir=str(profile), headless=headless
        )
        try:
            yield lambda slug: PlaywrightPage(context.new_page())
        finally:
            context.close()


def run_auto_checkin_cli(
    store: Store,
    *,
    profile_dir: str | Path = DEFAULT_PROFILE_DIR,
    headless: bool = False,
    sites: Sequence[str] | None = None,
    environ: Mapping[str, str] | None = None,
) -> int:
    env = os.environ if environ is None else environ
    try:
        with browser_pages(profile_dir, headless=headless) as open_page:
            results = run_auto_checkin(store, open_page, sites=sites, environ=env)
    except CheckinError as exc:
        results = [
            SiteRunResult(slug, "failed", message=str(exc))
            for slug in (sites or list(SITE_FUNCS))
        ]
    for line in format_results(results):
        print(line)
    return 1 if any(r.status == "failed" for r in results) else 0
