"""Sign in with Google before a study.

An author writes ``Study(..., login=Google())``. A participant then signs in
with a Google account before the study starts, and one account can take the
study one time: a person who signs in again continues the visit that they have.

What MUG keeps:

- By default, only a one-way handle of the Google account (ADR-0014). MUG can
  tell that the same person came back, and nobody can read an email address out
  of the data.
- With ``Google(keep_email=True)``, also the email address, as an artifact apart
  from the research data. ``mug data`` does not write it. ``mug participants``
  lists which visit belongs to which email address.

The sign-in is the OpenID Connect code flow. The server gets the identity from
Google directly, over TLS, so it needs no library to check a signature. The
deployment gives the client id and the client secret of a Google OAuth client in
``MUG_GOOGLE_CLIENT_ID`` and ``MUG_GOOGLE_CLIENT_SECRET``, and registers
``<the address of the study>/login/google/callback`` as a redirect URI. Set
``MUG_PUBLIC_URL`` when the study is behind a proxy.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import time
import urllib.parse
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, cast

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from mug.gateway import Gateway
from mug.identity import blind_external_id
from mug.identity.linking import participant_artifact_id
from mug.kernel import (
    CommandTypeRef,
    DataHandlingRef,
    Digest,
    PrincipalRef,
    SchemaRef,
    TypedObject,
    WireCommandEnvelope,
    compute_digest,
)
from mug.runtime import issue_token_command
from mug.storage import ArtifactStore, StorageError, Store, stage_artifact

# What a participant ID in the address can be, for example a Prolific ID.
PARTICIPANT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")

_COOKIE = "mug_login"
_STATE_COOKIE = "mug_login_state"
# How long a sign-in lasts, and how long a person has to finish signing in.
_LOGIN_SECONDS = 12 * 60 * 60
_STATE_SECONDS = 10 * 60
_GOOGLE_ISSUERS = ("https://accounts.google.com", "accounts.google.com")
_PII = DataHandlingRef(privacy_labels=["research", "pii"])
_LINK = CommandTypeRef(name="identity.login", version=0)
_ZERO = Digest(algorithm="sha-256", hex="0" * 64)
_SERVER = PrincipalRef(
    kind="service", id="service_019b6000-0000-7000-8000-00000000106a"
)


@dataclass(frozen=True)
class Google:
    """Ask each participant to sign in with a Google account.

    ``keep_email=True`` keeps the email address of each participant, apart from
    the research data. Without it, MUG keeps no email address.
    """

    keep_email: bool = False


class LoginRefused(Exception):
    """The deployment cannot offer the sign-in that the study asks for."""


def _sign(key: bytes, claims: Mapping[str, Any]) -> str:
    """Return the claims as a token that only this server can make."""
    body = base64.urlsafe_b64encode(json.dumps(claims, sort_keys=True).encode())
    mac = hmac.new(key, body, hashlib.sha256).hexdigest()
    return body.decode() + "." + mac


def _verify(key: bytes, token: str | None) -> dict[str, Any] | None:
    """Return the claims of a token of this server that is still in its time."""
    body, dot, mac = (token or "").partition(".")
    wanted = hmac.new(key, body.encode(), hashlib.sha256).hexdigest()
    if not dot or not hmac.compare_digest(wanted, mac):
        return None
    try:
        claims: Any = json.loads(base64.urlsafe_b64decode(body.encode()))
    except ValueError:
        return None
    if not isinstance(claims, dict):
        return None
    read = cast("dict[str, Any]", claims)
    expires = read.get("exp")
    if not isinstance(expires, (int, float)) or expires < time.time():
        return None
    return read


def checked(claims: Mapping[str, Any], client_id: str) -> tuple[str, str] | None:
    """Return the account and the email address of Google identity claims.

    The answer is None unless Google made the claims for this client, they are
    still in their time, and Google has verified the email address.
    """
    subject, email = claims.get("sub"), claims.get("email")
    good = (
        claims.get("iss") in _GOOGLE_ISSUERS
        and claims.get("aud") == client_id
        and isinstance(claims.get("exp"), (int, float))
        and claims["exp"] > time.time()
        and claims.get("email_verified") in (True, "true")
        and isinstance(subject, str)
        and isinstance(email, str)
    )
    return (cast("str", subject), cast("str", email)) if good else None


def _ask_google(
    code: str, redirect_uri: str, client_id: str, client_secret: str
) -> dict[str, Any]:
    """Change the code of a sign-in into the identity claims, at Google."""
    form = urllib.parse.urlencode(
        {
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        }
    ).encode()
    request = urllib.request.Request(
        "https://oauth2.googleapis.com/token", data=form, method="POST"
    )
    with urllib.request.urlopen(request, timeout=10) as answer:
        token = json.loads(answer.read())["id_token"]
    # The token came from Google over TLS, so its signature is not checked again.
    payload = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))


async def google_claims(
    code: str, redirect_uri: str, client_id: str, client_secret: str
) -> dict[str, Any]:
    """Return the identity claims for the code of one sign-in."""
    return await asyncio.to_thread(
        _ask_google, code, redirect_uri, client_id, client_secret
    )


def flow_of_person(store: Store, handle: str) -> str | None:
    """Return the flow that this person has, or None for a new person."""
    linked: Any = store.load_token(handle)
    if not isinstance(linked, dict):
        return None
    flow_id = cast("dict[str, Any]", linked).get("flow_id")
    return flow_id if isinstance(flow_id, str) else None


async def _link(
    gateway: Gateway, store: Store, handle: str, provider: str, flow_id: str
) -> None:
    """Record that the person with this handle has this flow."""
    record = {
        "flow_id": flow_id,
        "provider": provider,
        "external_subject_handle": handle,
        "data_handling": _PII.model_dump(mode="json"),
    }
    idem = base64.urlsafe_b64encode(
        hashlib.sha256(b"identity.login" + handle.encode()).digest()[:16]
    )
    envelope = WireCommandEnvelope.model_validate(
        {
            "schema": {
                "name": "mug.command-envelope",
                "version": 0,
                "digest": _ZERO,
            },
            "protocol_version": "0.1.0",
            "command": {"name": _LINK.name, "version": 0},
            "request_id": gateway.new_id("request"),
            "idempotency_key": "idem_" + idem.decode().rstrip("="),
            "target": {"id": flow_id},
            "payload": {
                "schema": {
                    "name": "mug.edge.payload",
                    "version": 0,
                    "digest": _ZERO,
                },
                "data": record,
            },
        }
    )
    context = gateway.mint(
        envelope, principal=_SERVER, data_handling=_PII, handle=handle
    )
    await issue_token_command(
        context,
        command=_LINK,
        new_state=record,
        result=TypedObject(
            schema=SchemaRef(
                name="mug.login-link",
                version=0,
                digest=compute_digest(sorted(record)),
            ),
            data=record,
        ),
        store=store,
    )


async def _keep(store: Store, artifact_id: str, text: str) -> None:
    """Keep what names a person, apart from the research records."""
    await stage_artifact(
        cast("ArtifactStore", store),
        data=text.encode(),
        media_type="text/plain",
        new_artifact_id=lambda: artifact_id,
        new_upload_id=lambda: "upload_" + artifact_id.split("_", 1)[1],
        now=lambda: time.strftime("%Y-%m-%dT%H:%M:%S.000000Z", time.gmtime()),
        data_handling=_PII,
    )


# -- the participant ID in the address of the study ----------------------------


def participant_handle(participant: str, study_digest: str) -> str:
    """Return the handle under which one participant ID of one study is linked.

    The study is part of it. When the author changes the study, the same ID starts
    again: the steps that it was in are perhaps not there any more.
    """
    return blind_external_id(study_digest.encode(), "institution", participant)


async def link_participant(
    gateway: Gateway,
    store: Store,
    handle: str,
    participant: str,
    flow_id: str,
    visit_id: str,
) -> None:
    """Record that this participant ID has this flow, and keep the ID."""
    await _keep(store, participant_artifact_id(visit_id), participant)
    await _link(gateway, store, handle, "url", flow_id)


def email_artifact_id(flow_id: str) -> str:
    """Return where the email address of the participant of one flow is kept."""
    return "artifact_" + flow_id.split("_", 1)[1]


def _page(keep_email: bool, failed: bool) -> str:
    """Return the page that asks a participant to sign in."""
    kept = (
        "The researcher will see the email address of your account."
        if keep_email
        else "The study does not keep your email address."
    )
    problem = (
        "<p role='alert'>The sign-in did not work. Try again.</p>" if failed else ""
    )
    return (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        "<title>Sign in</title><link rel='stylesheet' href='/static/app.css'></head>"
        "<body><main class='app' style='padding:3rem 1.5rem;max-width:32rem;"
        "margin:0 auto'><h1>Sign in to start</h1>"
        "<p>This study asks you to sign in with a Google account, so that each "
        f"person takes part one time. {html.escape(kept)}</p>{problem}"
        "<p><a class='btn' href='/login/google'>Sign in with Google</a></p>"
        "</main></body></html>"
    )


class LoginGate:
    """The sign-in of one running study: its pages, its cookie, and its links."""

    def __init__(
        self,
        login: Google,
        *,
        gateway: Gateway,
        store: Store,
        signing_key: bytes,
    ) -> None:
        client_id = os.environ.get("MUG_GOOGLE_CLIENT_ID")
        client_secret = os.environ.get("MUG_GOOGLE_CLIENT_SECRET")
        if not client_id or not client_secret:
            raise LoginRefused(
                "the study asks for a Google sign-in. Set MUG_GOOGLE_CLIENT_ID and "
                "MUG_GOOGLE_CLIENT_SECRET to the id and the secret of a Google "
                "OAuth client, and register <address>/login/google/callback there."
            )
        self.keep_email = login.keep_email
        self._gateway = gateway
        self._store = store
        self._key = signing_key
        self._client_id = client_id
        self._client_secret = client_secret
        # The key that makes the one-way handle of an account. Without its own
        # variable it is made from the client secret, so the same account gives
        # the same handle after the server starts again.
        named = os.environ.get("MUG_IDENTITY_BLINDING_KEY")
        self._blinding_key = (
            named.encode()
            if named
            else hmac.new(
                client_secret.encode(), b"mug-identity", hashlib.sha256
            ).digest()
        )

    # -- who is signed in ------------------------------------------------------

    def signed_in(self, cookies: Mapping[str, str]) -> tuple[str, str | None] | None:
        """Return the handle, and the kept email address, of a signed-in person."""
        claims = _verify(self._key, cookies.get(_COOKIE))
        if claims is None or not isinstance(claims.get("handle"), str):
            return None
        return claims["handle"], claims.get("email")

    async def link(self, handle: str, email: str | None, flow_id: str) -> None:
        """Record that this account has this flow, and keep the email if asked."""
        await _link(self._gateway, self._store, handle, "google", flow_id)
        if self.keep_email and email is not None:
            await _keep(self._store, email_artifact_id(flow_id), email)

    # -- the pages -------------------------------------------------------------

    def add_routes(self, app: FastAPI) -> None:
        """Add the sign-in page and the two addresses of the Google flow."""

        def callback_address(request: Request) -> str:
            base = os.environ.get("MUG_PUBLIC_URL") or str(request.base_url)
            return base.rstrip("/") + "/login/google/callback"

        def cookie(response: Response, request: Request, name: str, value: str) -> None:
            # A session cookie: the browser drops it when it closes. Lax keeps it
            # off requests that another site makes, the socket included.
            response.set_cookie(
                name,
                value,
                httponly=True,
                samesite="lax",
                secure=callback_address(request).startswith("https"),
            )

        @app.get("/login")
        async def page(error: str = "") -> HTMLResponse:  # pyright: ignore[reportUnusedFunction]
            return HTMLResponse(_page(self.keep_email, bool(error)))

        @app.post("/logout")
        async def leave() -> Response:  # pyright: ignore[reportUnusedFunction]
            # 303: the browser gets the sign-in page with GET after this POST.
            response = RedirectResponse("/login", status_code=303)
            response.delete_cookie(_COOKIE)
            return response

        @app.get("/login/google")
        async def start(request: Request) -> Response:  # pyright: ignore[reportUnusedFunction]
            state = secrets.token_urlsafe(24)
            query = urllib.parse.urlencode(
                {
                    "client_id": self._client_id,
                    "redirect_uri": callback_address(request),
                    "response_type": "code",
                    "scope": "openid email",
                    "state": state,
                }
            )
            response = RedirectResponse(
                "https://accounts.google.com/o/oauth2/v2/auth?" + query
            )
            held = {"state": state, "exp": time.time() + _STATE_SECONDS}
            cookie(response, request, _STATE_COOKIE, _sign(self._key, held))
            return response

        @app.get("/login/google/callback")
        async def finish(  # pyright: ignore[reportUnusedFunction]
            request: Request, code: str = "", state: str = ""
        ) -> Response:
            failed = RedirectResponse("/login?error=1")
            held = _verify(self._key, request.cookies.get(_STATE_COOKIE))
            # The state must be the one this browser started with, or another
            # site could finish a sign-in that the person did not start.
            if (
                held is None
                or not code
                or not hmac.compare_digest(str(held.get("state")), state)
            ):
                return failed
            try:
                claims = await google_claims(
                    code,
                    callback_address(request),
                    self._client_id,
                    self._client_secret,
                )
            except (OSError, ValueError, KeyError, IndexError):
                return failed
            who = checked(claims, self._client_id)
            if who is None:
                return failed
            subject, email = who
            signed = {
                "handle": blind_external_id(
                    self._blinding_key, "oidc", f"google:{subject}"
                ),
                "exp": time.time() + _LOGIN_SECONDS,
            }
            if self.keep_email:
                signed["email"] = email
            response = RedirectResponse("/")
            cookie(response, request, _COOKIE, _sign(self._key, signed))
            response.delete_cookie(_STATE_COOKIE)
            return response


async def participant_emails(store: Any) -> list[tuple[str, str]]:
    """Return each visit and the email address that its participant signed in with.

    Only a study with ``Google(keep_email=True)`` has any.
    """
    rows: list[tuple[str, str]] = []
    for flow_id, state in sorted(store.scan_aggregates(), key=lambda one: one[0]):
        if not str(flow_id).startswith("visitplan_") or not isinstance(state, dict):
            continue
        try:
            email = await store.read_artifact(email_artifact_id(str(flow_id)))
        except StorageError:
            continue
        visit_id = cast("dict[str, Any]", state).get("visit_id", "")
        rows.append((str(visit_id), email.decode()))
    return rows


__all__ = [
    "PARTICIPANT_ID",
    "Google",
    "LoginGate",
    "LoginRefused",
    "checked",
    "email_artifact_id",
    "google_claims",
    "participant_emails",
]
