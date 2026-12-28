from datetime import date
from pathlib import Path

from quota_desk import auto_checkin
from quota_desk.auto_checkin import (
    AGENTROUTER_EMAIL_ENV,
    AGENTROUTER_PASSWORD_ENV,
    CHECKIN_STEPS,
    DEFAULT_PROFILE_DIR,
    DEFAULT_URLS,
    SiteOutcome,
    format_results,
    parse_amount,
    parse_balance,
    run_auto_checkin,
    run_auto_checkin_cli,
    site_url,
)
from quota_desk.cli import main
from quota_desk.store import Store

DAY = date(2026, 3, 10)
HOME_URL = "https://example.test/"
LOGIN_URL = "https://example.test/login"
SECRET = "not-a-real-password-123"


class MockPage:
    """In-memory stand-in for a Playwright page (no browser, no network)."""

    def __init__(
        self,
        *,
        body: str = "",
        url: str = HOME_URL,
        goto_url: str | None = None,
        on_click=None,
        buttons: tuple[str, ...] = (),
        selectors: tuple[str, ...] = (),
        inputs: tuple[str, ...] = (),
    ):
        self.url = url
        self.body = body
        self.goto_url = goto_url
        self.on_click = on_click
        self.buttons = set(buttons)
        self.selectors = set(selectors)
        self.inputs = set(inputs)
        self.filled: dict[str, str] = {}
        self.clicked: list[str] = []
        self.visited: list[str] = []
        self.closed = False

    @property
    def current_url(self) -> str:
        return self.url

    def goto(self, url: str) -> None:
        self.visited.append(url)
        self.url = self.goto_url or url

    def wait(self, ms: int) -> None:
        pass

    def text(self, selector: str) -> str:
        return self.body

    def click(self, selector: str) -> bool:
        if selector in self.selectors:
            self.clicked.append(selector)
            if self.on_click:
                self.on_click(self, selector)
            return True
        return False

    def click_text(self, text: str, exact: bool = False) -> bool:
        if text in self.buttons:
            self.clicked.append(text)
            if self.on_click:
                self.on_click(self, text)
            return True
        return False

    def fill(self, selector: str, value: str) -> bool:
        if selector in self.inputs:
            self.filled[selector] = value
            return True
        return False

    def close(self) -> None:
        self.closed = True


def make_store(tmp_path):
    store = Store(tmp_path / "test.db")
    for slug in ("anyrouter", "xingchi", "apikey-casa", "tokenfuture", "agentrouter"):
        store.add_provider(slug, slug.title())
    return store


def test_parse_amount_and_balance():
    text = "签到成功，获得 25 额度，当前余额：2,368.84"
    assert parse_amount(text) == 25
    assert parse_balance(text) == 2368.84
    assert parse_amount("nothing here") is None
    assert parse_balance("nothing here") is None


def test_already_checked_in_path(tmp_path):
    store = make_store(tmp_path)
    page = MockPage(body="今日已签到 余额 100.5")

    results = run_auto_checkin(store, lambda slug: page, sites=["anyrouter"], day=DAY)

    assert len(results) == 1
    assert results[0].status == "already"
    assert results[0].balance == 100.5
    assert page.clicked == []  # never clicks when already checked in
    assert store.checked_in_on(DAY) == {"anyrouter"}
    row = store.conn.execute("SELECT amount, balance_after FROM checkins").fetchone()
    assert row["amount"] == 0
    assert row["balance_after"] == 100.5


def test_already_checked_in_on_site_still_recorded_then_skipped(tmp_path):
    store = make_store(tmp_path)
    page = MockPage(body="今日已签到 余额 100")
    first = run_auto_checkin(store, lambda slug: page, sites=["xingchi"], day=DAY)
    assert first[0].status == "already"
    assert store.checked_in_on(DAY) == {"xingchi"}

    second = run_auto_checkin(store, lambda slug: page, sites=["xingchi"], day=DAY)
    assert second[0].status == "skipped"
    assert second[0].message == "already recorded today"
    assert page.visited == ["https://xingchiapi.com/dashboard"]  # not opened twice


def test_login_expired_path_anyrouter_never_fills_credentials(tmp_path):
    store = make_store(tmp_path)
    page = MockPage(body="LinuxDO 登录", goto_url=LOGIN_URL, inputs=("input[type='email']",))

    results = run_auto_checkin(store, lambda slug: page, sites=["anyrouter"], day=DAY)

    assert results[0].status == "failed"
    assert "login required" in results[0].message
    assert "log in manually" in results[0].message
    assert page.filled == {}
    assert page.clicked == []
    assert store.checked_in_on(DAY) == set()


def test_parse_failure_path(tmp_path):
    store = make_store(tmp_path)
    page = MockPage(
        body="欢迎回来",
        buttons=("签到领 300",),
        on_click=lambda p, _: setattr(p, "body", "签到失败，请稍后再试"),
    )

    results = run_auto_checkin(store, lambda slug: page, sites=["xingchi"], day=DAY)

    assert results[0].status == "failed"
    assert "could not parse" in results[0].message
    assert page.clicked == ["签到领 300"]
    assert store.checked_in_on(DAY) == set()


def test_click_checkin_success_records_amount_and_balance(tmp_path):
    store = make_store(tmp_path)
    page = MockPage(
        body="欢迎回来",
        buttons=("签到领 300",),
        on_click=lambda p, _: setattr(p, "body", "签到成功 获得 300 余额 15,371.55"),
    )

    results = run_auto_checkin(store, lambda slug: page, sites=["xingchi"], day=DAY)

    assert results[0].status == "recorded"
    assert results[0].amount == 300
    assert results[0].balance == 15371.55
    row = store.conn.execute(
        "SELECT amount, balance_after FROM checkins WHERE provider_slug = 'xingchi'"
    ).fetchone()
    assert (row["amount"], row["balance_after"]) == (300, 15371.55)


def test_agentrouter_relogin_with_env_credentials(tmp_path):
    store = make_store(tmp_path)
    env = {AGENTROUTER_EMAIL_ENV: "user@example.test", AGENTROUTER_PASSWORD_ENV: SECRET}
    inputs = ("input[type='email']", "input[type='password']")

    def on_click(page, target):
        if target == "退出":
            page.url = LOGIN_URL
            page.body = "登录"
        elif target == "登录":
            page.url = HOME_URL
            page.body = "欢迎回来 立即签到"
        elif target == "立即签到":
            page.body = "签到成功 获得 25 余额 2,168.77"

    page = MockPage(
        body="已登录 退出",
        buttons=("退出", "登录", "立即签到"),
        inputs=inputs,
        on_click=on_click,
    )

    results = run_auto_checkin(
        store, lambda slug: page, sites=["agentrouter"], day=DAY, environ=env
    )

    assert results[0].status == "recorded"
    assert results[0].amount == 25
    assert results[0].balance == 2168.77
    assert page.filled == {
        "input[type='email']": "user@example.test",
        "input[type='password']": SECRET,
    }
    assert "GitHub" not in page.clicked and "github" not in page.clicked
    # Password never lands in DB rows or the result message.
    dump = str(store.export_data())
    assert SECRET not in dump
    assert SECRET not in str(results)
    assert SECRET not in "\n".join(format_results(results))


def test_agentrouter_missing_env_reports_var_names_without_blocking_others(tmp_path):
    store = make_store(tmp_path)
    ok_page = MockPage(
        body="欢迎回来",
        buttons=("公益福利", "每日签到", "签到领额度"),
        on_click=lambda p, _: setattr(p, "body", "签到成功 获得 5 余额 31"),
    )
    results = run_auto_checkin(
        store,
        lambda slug: ok_page,
        sites=["agentrouter", "tokenfuture"],
        day=DAY,
        environ={},
    )
    by_slug = {r.slug: r for r in results}
    assert by_slug["agentrouter"].status == "failed"
    assert AGENTROUTER_PASSWORD_ENV in by_slug["agentrouter"].message
    assert by_slug["tokenfuture"].status == "recorded"
    assert store.checked_in_on(DAY) == {"tokenfuture"}


def test_one_site_failure_does_not_block_others(tmp_path):
    store = make_store(tmp_path)
    pages = {
        "anyrouter": MockPage(body="登录", goto_url=LOGIN_URL),
        "xingchi": MockPage(
            body="欢迎",
            buttons=("签到领 300",),
            on_click=lambda p, _: setattr(p, "body", "签到成功 获得 300 余额 15071.55"),
        ),
    }
    results = run_auto_checkin(
        store, lambda slug: pages[slug], sites=["anyrouter", "xingchi"], day=DAY
    )
    by_slug = {r.slug: r for r in results}
    assert by_slug["anyrouter"].status == "failed"
    assert by_slug["xingchi"].status == "recorded"
    assert store.checked_in_on(DAY) == {"xingchi"}


def test_unexpected_exception_is_isolated_and_password_redacted(tmp_path):
    store = make_store(tmp_path)
    env = {AGENTROUTER_EMAIL_ENV: "user@example.test", AGENTROUTER_PASSWORD_ENV: SECRET}

    def open_page(slug):
        raise RuntimeError(f"boom with {SECRET}")

    results = run_auto_checkin(
        store, open_page, sites=["agentrouter"], day=DAY, environ=env
    )
    assert results[0].status == "failed"
    assert "RuntimeError: boom with ***" == results[0].message
    assert SECRET not in results[0].message


def test_run_auto_checkin_cli_exit_code_and_output(tmp_path, monkeypatch, capsys):
    store = make_store(tmp_path)
    pages = {
        "anyrouter": MockPage(body="登录", goto_url=LOGIN_URL),
        "tokenfuture": MockPage(
            body="欢迎",
            buttons=("公益福利", "每日签到", "签到领额度"),
            on_click=lambda p, _: setattr(p, "body", "签到成功 获得 5 余额 31"),
        ),
    }

    class FakeCtx:
        def __enter__(self):
            return lambda slug: pages[slug]

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(auto_checkin, "browser_pages", lambda *a, **k: FakeCtx())

    code = run_auto_checkin_cli(store, sites=["anyrouter", "tokenfuture"])

    out = capsys.readouterr().out
    assert code == 1
    assert "anyrouter: failed:" in out
    assert "tokenfuture: recorded amount=5.00 balance=31.00" in out


def test_cli_checkin_auto_wires_profile_dir(tmp_path, monkeypatch, capsys):
    db = tmp_path / "cli.db"
    store = Store(db)
    store.add_provider("tokenfuture", "TokenFuture")
    seen = {}

    class FakeCtx:
        def __init__(self, profile_dir):
            seen["profile_dir"] = Path(profile_dir)

        def __enter__(self):
            page = MockPage(
                body="欢迎",
                buttons=("公益福利", "每日签到", "签到领额度"),
                on_click=lambda p, _: setattr(p, "body", "签到成功 获得 5 余额 26"),
            )
            return lambda slug: page

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(auto_checkin, "browser_pages", lambda profile_dir, **k: FakeCtx(profile_dir))
    profile = tmp_path / "profile"

    code = main(
        [
            "--db",
            str(db),
            "checkin-auto",
            "--profile-dir",
            str(profile),
            "--sites",
            "tokenfuture",
        ]
    )
    assert code == 0
    assert seen["profile_dir"] == profile
    assert "tokenfuture: recorded amount=5.00 balance=26.00" in capsys.readouterr().out
    assert Store(db).checked_in_on(date.today()) == {"tokenfuture"}


def test_default_profile_dir_and_gitignore():
    assert DEFAULT_PROFILE_DIR == Path.home() / ".quota-desk" / "browser-profile"
    gitignore = (Path(__file__).resolve().parents[1] / ".gitignore").read_text(encoding="utf-8")
    assert ".quota-desk/" in gitignore
    assert "browser-profile/" in gitignore


def test_default_urls_and_checkin_steps():
    assert DEFAULT_URLS == {
        "anyrouter": "https://anyrouter.top/profile",
        "xingchi": "https://xingchiapi.com/dashboard",
        "apikey-casa": "https://apikey.casa/redeem",
        "tokenfuture": "https://tokenfuture.si",
        "agentrouter": "https://ps.air-outer.com/",
    }
    assert CHECKIN_STEPS["anyrouter"] == ("立即签到",)
    assert CHECKIN_STEPS["xingchi"] == ("签到领 300",)
    assert CHECKIN_STEPS["apikey-casa"] == ("立即签到",)
    assert CHECKIN_STEPS["tokenfuture"] == ("公益福利", "每日签到", "签到领额度")
    assert CHECKIN_STEPS["agentrouter"] == ("立即签到",)


def test_tokenfuture_url_override_and_sequential_clicks(tmp_path):
    store = make_store(tmp_path)
    page = MockPage(
        body="欢迎",
        buttons=("公益福利", "每日签到", "签到领额度"),
        on_click=lambda p, _: setattr(p, "body", "签到成功 获得 5 余额 31"),
    )
    env = {"QUOTA_DESK_URL_TOKENFUTURE": "https://tokenfuture.si/u/private"}
    assert site_url("tokenfuture", env) == "https://tokenfuture.si/u/private"
    assert site_url("tokenfuture", {}) == "https://tokenfuture.si"

    results = run_auto_checkin(
        store, lambda slug: page, sites=["tokenfuture"], day=DAY, environ=env
    )
    assert results[0].status == "recorded"
    assert page.visited == ["https://tokenfuture.si/u/private"]
    assert page.clicked == ["公益福利", "每日签到", "签到领额度"]


def test_xingchi_clicks_specific_label_and_opens_dashboard(tmp_path):
    store = make_store(tmp_path)
    page = MockPage(
        body="欢迎",
        buttons=("立即签到", "签到领 300"),
        on_click=lambda p, _: setattr(p, "body", "签到成功 获得 300 余额 15671.55"),
    )
    results = run_auto_checkin(store, lambda slug: page, sites=["xingchi"], day=DAY)
    assert results[0].status == "recorded"
    assert page.visited == ["https://xingchiapi.com/dashboard"]
    assert page.clicked == ["签到领 300"]
