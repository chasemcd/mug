"""A study that asks each participant to sign in with Google."""

from __future__ import annotations

import time
import urllib.parse
from typing import Any, cast

import httpx
import pytest
from fastapi.testclient import TestClient

import mug.login
from mug import Form, Google, Page, Study, Text
from mug.app import build_study_app
from mug.gateway import Gateway
from mug.login import LoginRefused, participant_emails
from mug.returns import verify_return_link
from mug.storage import InMemoryStore

_KEY = b"k" * 32
_CLIENT = "client-id.apps.googleusercontent.com"


@pytest.fixture(autouse=True)
def google(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stand in for Google: the code of a sign-in is the account that signs in."""
    monkeypatch.setenv("MUG_GOOGLE_CLIENT_ID", _CLIENT)
    monkeypatch.setenv("MUG_GOOGLE_CLIENT_SECRET", "the-secret")

    async def claims(code: str, redirect_uri: str, *_: str) -> dict[str, Any]:
        assert redirect_uri.endswith("/login/google/callback")
        return {
            "iss": "https://accounts.google.com",
            "aud": _CLIENT,
            "exp": time.time() + 60,
            "sub": code,
            "email": f"{code}@example.org",
            "email_verified": code != "unverified",
        }

    monkeypatch.setattr(mug.login, "google_claims", claims)


def _browser(store: InMemoryStore, *, keep_email: bool = False) -> httpx.Client:
    study = Study(
        Form("survey", Text("name", "Your name")),
        Page("end", "# Thank you"),
        login=Google(keep_email=keep_email),
    )
    app = build_study_app(study=study, store=store, gateway=Gateway(), signing_key=_KEY)
    return TestClient(app, follow_redirects=False)


def _sign_in(browser: httpx.Client, account: str) -> str:
    """Walk the sign-in as a browser does. Return where it ends."""
    to_google = browser.get("/login/google").headers["location"]
    query = urllib.parse.parse_qs(urllib.parse.urlparse(to_google).query)
    assert to_google.startswith("https://accounts.google.com/")
    assert query["client_id"] == [_CLIENT]
    back = browser.get(
        "/login/google/callback", params={"code": account, "state": query["state"][0]}
    )
    return back.headers["location"]


def _flow(browser: httpx.Client) -> str:
    """Open the study and return the flow that this browser is given."""
    with cast("TestClient", browser).websocket_connect("/ws") as socket:
        ack = socket.receive_json()
    assert ack["type"] == "handshake_ack", ack
    claims = verify_return_link(_KEY, ack["resume_token"])
    assert claims is not None
    return claims.flow_id


def test_a_study_with_a_login_needs_the_google_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("MUG_GOOGLE_CLIENT_SECRET")
    with pytest.raises(LoginRefused, match="MUG_GOOGLE_CLIENT_SECRET"):
        _browser(InMemoryStore())


def test_nobody_enters_before_they_sign_in() -> None:
    browser = _browser(InMemoryStore())

    assert browser.get("/").headers["location"] == "/login"
    assert "Sign in with Google" in browser.get("/login").text
    with cast("TestClient", browser).websocket_connect("/ws") as socket:
        refused = socket.receive_json()
    assert refused["type"] != "handshake_ack"
    assert "sign in" in str(refused)


def test_one_account_has_one_participation_on_any_browser() -> None:
    store = InMemoryStore()
    first, second, other = _browser(store), _browser(store), _browser(store)

    assert _sign_in(first, "ada") == "/"
    assert first.get("/").status_code == 200
    ada = _flow(first)
    # The same account on a second browser continues the same flow.
    _sign_in(second, "ada")
    assert _flow(second) == ada
    # A different account gets a flow of its own.
    _sign_in(other, "grace")
    assert _flow(other) != ada


def test_a_signed_in_person_can_sign_out() -> None:
    browser = _browser(InMemoryStore())
    _sign_in(browser, "ada")
    assert 'action="/logout"' in browser.get("/").text

    assert browser.post("/logout").headers["location"] == "/login"

    assert browser.get("/").headers["location"] == "/login"


def test_a_sign_in_that_another_site_started_is_refused() -> None:
    browser = _browser(InMemoryStore())
    browser.get("/login/google")

    back = browser.get("/login/google/callback", params={"code": "ada", "state": "x"})

    assert back.headers["location"] == "/login?error=1"
    assert browser.get("/").headers["location"] == "/login"


def test_an_email_that_google_did_not_verify_is_refused() -> None:
    browser = _browser(InMemoryStore())

    assert _sign_in(browser, "unverified") == "/login?error=1"


async def test_the_email_is_kept_only_when_the_study_asks() -> None:
    kept, not_kept = InMemoryStore(), InMemoryStore()
    for store, keep in ((kept, True), (not_kept, False)):
        browser = _browser(store, keep_email=keep)
        _sign_in(browser, "ada")
        _flow(browser)

    ((visit_id, email),) = await participant_emails(kept)
    assert email == "ada@example.org"
    assert visit_id.startswith("visit_")
    assert await participant_emails(not_kept) == []
    # Without the choice, the address is in no record and no artifact.
    assert "ada@example.org" not in repr(not_kept.__dict__)
    # The same search does find the address in the store that keeps it.
    assert "ada@example.org" in repr(kept.__dict__)
    assert (
        "The researcher will see" in _browser(kept, keep_email=True).get("/login").text
    )
