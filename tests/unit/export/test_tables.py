"""The CSV tables hold what a participant answered and what they played."""

from __future__ import annotations

import csv
from pathlib import Path

from fastapi.testclient import TestClient

from mug.app import build_demo_app
from mug.export.tables import write_tables
from mug.gateway import Gateway
from mug.storage import InMemoryStore
from tests.unit.app.test_chat_flow import (
    _drive_to_chat,  # pyright: ignore[reportPrivateUsage]
    _say,  # pyright: ignore[reportPrivateUsage]
    _spec,  # pyright: ignore[reportPrivateUsage]
)
from tests.unit.app.test_form_response_flow import (
    _answer_the_form,  # pyright: ignore[reportPrivateUsage]
    _app,  # pyright: ignore[reportPrivateUsage]
)
from tests.unit.app.test_named_environment_plays import (
    _client,  # pyright: ignore[reportPrivateUsage]
    _drain,  # pyright: ignore[reportPrivateUsage]
    _study,  # pyright: ignore[reportPrivateUsage]
)


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8") as file:
        return list(csv.DictReader(file))


async def test_a_form_answer_is_one_row(tmp_path: Path) -> None:
    store = InMemoryStore()
    with _app(store).websocket_connect("/ws") as socket:
        _answer_the_form(socket)

    counts = await write_tables(store, tmp_path)

    answers = {row["question"]: row for row in _rows(tmp_path / "forms.csv")}
    assert counts["forms"] == 3
    assert answers["mood"]["answer"] == "4"
    assert answers["mood"]["form"] == "consent"
    assert answers["mood"]["visit_id"].startswith("visit_")


async def test_a_frame_of_a_game_is_one_row(tmp_path: Path) -> None:
    store = InMemoryStore()
    with _client(store, _study()).websocket_connect("/ws") as socket:
        socket.receive_json()
        socket.receive_json()
        _drain(socket)

    await write_tables(store, tmp_path)

    steps = _rows(tmp_path / "steps.csv")
    assert [row["frame"] for row in steps] == ["1", "2", "3", "4"]
    assert steps[0]["activity"] == "drive"
    assert steps[0]["round"] == "1"
    assert steps[0]["reward"] == "-1.0"
    assert steps[0]["visit_ids"].startswith("visit_")
    assert _rows(tmp_path / "messages.csv") == []


async def test_a_message_of_a_conversation_is_one_row(tmp_path: Path) -> None:
    store = InMemoryStore()
    client = TestClient(build_demo_app(store=store, gateway=Gateway(), chat=_spec()))
    with client, client.websocket_connect("/ws") as socket:
        _drive_to_chat(socket, ("01", "02"))
        _say(socket, "Hello there")

    await write_tables(store, tmp_path)

    said = _rows(tmp_path / "messages.csv")
    assert [row["text"] for row in said] == ["Hello there", "I heard 1 message(s)."]
    assert [row["sequence"] for row in said] == ["1", "2"]
    assert said[0]["author"] != said[1]["author"]
