"""The address of the study says who the participant is: ``/<id>``."""

from __future__ import annotations

import csv
import uuid
from pathlib import Path
from typing import Any, cast

import httpx
from fastapi.testclient import TestClient

from mug import Form, Page, Study, Text
from mug.app import build_study_app
from mug.export.tables import write_tables
from mug.gateway import Gateway
from mug.returns import verify_return_link
from mug.storage import InMemoryStore

_KEY = b"k" * 32


def _server(
    store: InMemoryStore, *, question: str = "Your name", key: bytes = _KEY
) -> httpx.Client:
    study = Study(Form("survey", Text("name", question)), Page("end", "# Thank you"))
    app = build_study_app(study=study, store=store, gateway=Gateway(), signing_key=key)
    return TestClient(app, follow_redirects=False)


def _enter(server: httpx.Client, query: str) -> dict[str, Any]:
    with cast("TestClient", server).websocket_connect("/ws?" + query) as socket:
        return socket.receive_json()


def _flow(ack: dict[str, Any], key: bytes = _KEY) -> str:
    assert ack["type"] == "handshake_ack", ack
    claims = verify_return_link(key, ack["resume_token"])
    assert claims is not None
    return claims.flow_id


def test_each_window_at_the_plain_address_is_a_new_person() -> None:
    server = _server(InMemoryStore())

    first, second = (server.get("/").headers["location"] for _ in range(2))

    assert first != second
    assert str(uuid.UUID(first[1:])) == first[1:]
    page = server.get(first)
    assert page.status_code == 200 and "bootstrap.js" in page.text


def test_a_participant_id_does_not_hide_another_address() -> None:
    server = _server(InMemoryStore())

    assert server.get("/healthz").json() == {"status": "ok"}
    assert server.get("/favicon.ico").status_code == 404


def test_one_id_is_one_person_and_the_shared_token_does_not_count() -> None:
    server = _server(InMemoryStore())
    alice = _enter(server, "participant=alice")

    # A second window of the same browser sends the token of the first one.
    bob = _enter(server, "participant=bob&resume_token=" + alice["resume_token"])

    assert _flow(bob) != _flow(alice)
    assert _flow(_enter(server, "participant=alice")) == _flow(alice)


def test_an_id_continues_after_the_server_starts_again() -> None:
    store, other_key = InMemoryStore(), b"x" * 32
    alice = _flow(_enter(_server(store), "participant=alice"))

    again = _enter(_server(store, key=other_key), "participant=alice")
    assert _flow(again, other_key) == alice
    # The steps of a changed study are not the steps that alice was in.
    changed = _enter(_server(store, question="Your age"), "participant=alice")
    assert _flow(changed) != alice


def test_an_id_that_is_not_valid_is_refused() -> None:
    refused = _enter(_server(InMemoryStore()), "participant=../x")

    assert "not valid" in str(refused)


async def test_the_data_says_which_visit_an_id_has(tmp_path: Path) -> None:
    store = InMemoryStore()
    server = _server(store)
    _enter(server, "participant=alice")
    _enter(server, "resume_from=0")  # a connection with no ID

    await write_tables(store, tmp_path)

    with (tmp_path / "participants.csv").open(encoding="utf-8") as file:
        (row,) = csv.DictReader(file)
    assert row["participant_id"] == "alice" and row["visit_id"].startswith("visit_")
