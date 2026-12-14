"""A workspace: a person and a model work on one shared document."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from mug import Game, Human, Model, Page, Study, Workspace
from mug.app import build_study_app
from mug.conversation.workspace import split_reply
from mug.export.tables import write_tables
from mug.gateway import Gateway
from mug.labels import edit_kept
from mug.providers.runtime import ModelCall, ModelCompletion
from mug.providers.types import Usage
from mug.storage import InMemoryStore

# What the model was sent, one prompt for each call.
_ASKED: list[str] = []


def _replies(*scripted: str) -> Any:
    """Return an adapter that answers with each scripted reply in turn."""
    left = list(scripted)

    async def adapter(call: ModelCall) -> ModelCompletion:
        payload: Any = call.payload
        _ASKED.append(str(payload["messages"][0]["content"]))
        return ModelCompletion(
            outcome="completed",
            resolved_model="fake-local",
            usage=Usage(input_tokens=1, output_tokens=1, cost_micros=0),
            output={"text": left.pop(0) if left else "WAIT"},
        )

    return adapter


def flights(origin: str, destination: str) -> list[str]:
    """Find the flights between two cities."""
    if origin == destination:
        raise ValueError("the two cities are the same")
    return [f"{origin}-{destination} 09:00"]


def _client(*scripted: str, idle_after: float | None = None) -> Any:
    _ASKED.clear()
    study = Study(
        Workspace(
            "plan",
            Model(
                "fake-local",
                prompt="Help to plan.",
                adapter=_replies(*scripted),
                tools=[flights],
            ),
            document="# Plan\n",
            idle_after=idle_after,
        ),
        Page("debrief", "# Thank you"),
    )
    store = InMemoryStore()
    client = TestClient(build_study_app(study=study, store=store, gateway=Gateway()))
    return client, store


def _open(socket: Any) -> dict[str, Any]:
    """Read to the document that opens the workspace, and past the greeting."""
    for _ in range(10):
        frame = cast("dict[str, Any]", socket.receive_json())
        if frame["type"] == "doc":
            assert socket.receive_json()["type"] == "chat"
            return frame
    raise AssertionError("the workspace never sent its document")


def _transcript_of(store: InMemoryStore, holds: str) -> dict[str, Any]:
    """Return the one recorded transcript that holds the named list."""
    (state,) = [
        cast("dict[str, Any]", one)
        for _, one in store.scan_aggregates()
        if isinstance(one, dict) and cast("dict[str, Any]", one).get(holds)
    ]
    return state


def test_a_reply_is_split_into_a_message_and_a_document() -> None:
    assert split_reply("Done.\n<document>\n# A\nb\n</document>") == ("Done.", "# A\nb")
    assert split_reply("Only words.") == ("Only words.", None)
    assert split_reply("WAIT") == ("", None)
    assert split_reply("<document>x</document>") == ("", "x")


def test_the_participant_gets_the_document_and_the_model_can_change_it() -> None:
    client, _ = _client("I added a day.\n<document>\n# Plan\nDay 1\n</document>")
    with client.websocket_connect("/ws") as socket:
        assert _open(socket)["text"] == "# Plan\n"
        socket.send_json({"type": "chat", "text": "Add a first day."})
        changed = cast("dict[str, Any]", socket.receive_json())
        said = cast("dict[str, Any]", socket.receive_json())

    assert (changed["type"], changed["text"]) == ("doc", "# Plan\nDay 1")
    assert (said["type"], said["text"]) == ("chat", "I added a day.")
    # The model was shown the document and told what happened.
    assert "<document>\n# Plan\n\n</document>" in _ASKED[0]
    assert "Your partner wrote a message." in _ASKED[0]


def test_an_edit_by_the_participant_wakes_the_model() -> None:
    client, _ = _client("Good start.")
    with client.websocket_connect("/ws") as socket:
        _open(socket)
        socket.send_json({"type": "doc", "text": "# Plan\nFly to Rome"})
        said = cast("dict[str, Any]", socket.receive_json())

    assert said["text"] == "Good start."
    assert "Fly to Rome" in _ASKED[0]
    assert "Your partner changed the document." in _ASKED[0]


def test_a_model_that_waits_says_nothing() -> None:
    client, _ = _client("WAIT", "Now I speak.")
    with client.websocket_connect("/ws") as socket:
        _open(socket)
        socket.send_json({"type": "doc", "text": "# Plan\nx"})
        socket.send_json({"type": "doc", "text": "# Plan\nxy"})
        said = cast("dict[str, Any]", socket.receive_json())

    assert said["text"] == "Now I speak."
    assert len(_ASKED) == 2


def test_an_idle_participant_is_asked_about_one_time() -> None:
    client, _ = _client("Shall I start?", idle_after=0.05)
    with client.websocket_connect("/ws") as socket:
        _open(socket)
        said = cast("dict[str, Any]", socket.receive_json())
        socket.send_json({"type": "chat_end"})

    assert said["text"] == "Shall I start?"
    assert "did nothing for some time" in _ASKED[0]
    assert len(_ASKED) == 1


async def test_each_version_of_the_document_is_recorded_with_its_author(
    tmp_path: Path,
) -> None:
    client, store = _client("<document>\n# Plan\nmine and yours\n</document>")
    with client.websocket_connect("/ws") as socket:
        _open(socket)
        socket.send_json({"type": "doc", "text": "# Plan\nmine"})
        assert socket.receive_json()["type"] == "doc"

    state = _transcript_of(store, "work")
    versions = state["work"]
    texts = [
        (await store.read_artifact(one["artifact_id"])).decode() for one in versions
    ]
    assert texts == ["# Plan\nmine", "# Plan\nmine and yours"]
    assert versions[0]["author_actor_id"] != versions[1]["author_actor_id"]

    # The table export has one row for each version.
    assert (await write_tables(store, tmp_path))["documents"] == 2
    rows = (tmp_path / "documents.csv").read_text().splitlines()
    assert rows[0] == "visit_id,conversation,part,version,author,saved_at,text"


_CALL = (
    '<tool>{"name": "flights", "args": {"origin": "SFO", "destination": "ROM"}}</tool>'
)


async def test_a_model_uses_a_tool_and_the_call_is_recorded(tmp_path: Path) -> None:
    client, store = _client(_CALL, "There is one at 09:00.")
    with client.websocket_connect("/ws") as socket:
        _open(socket)
        socket.send_json({"type": "chat", "text": "Find a flight."})
        said = cast("dict[str, Any]", socket.receive_json())

    # The participant sees the answer and not the tool call.
    assert said["text"] == "There is one at 09:00."
    # The model was told about the tool, then shown the result.
    assert "flights(origin: str, destination: str)" in _ASKED[0]
    assert "Find the flights between two cities." in _ASKED[0]
    assert '-> ["SFO-ROM 09:00"]' in _ASKED[1]

    (used,) = _transcript_of(store, "tool_uses")["tool_uses"]
    assert json.loads(await store.read_artifact(used["artifact_id"])) == {
        "name": "flights",
        "args": {"origin": "SFO", "destination": "ROM"},
        "result": '["SFO-ROM 09:00"]',
    }
    # The broker recorded that the call ran.
    assert store.load_aggregate(used["tool_call_id"])["outcome"] == "executed"
    assert (await write_tables(store, tmp_path))["tools"] == 1


def test_a_tool_that_fails_tells_the_model_and_the_activity_goes_on() -> None:
    same = (
        '<tool>{"name": "flights", "args": {"origin": "A", "destination": "A"}}</tool>'
    )
    client, _ = _client(same, "Sorry, that did not work.")
    with client.websocket_connect("/ws") as socket:
        _open(socket)
        socket.send_json({"type": "chat", "text": "Find a flight."})
        said = cast("dict[str, Any]", socket.receive_json())

    assert said["text"] == "Sorry, that did not work."
    assert "error: ValueError: the two cities are the same" in _ASKED[1]


def test_a_model_that_only_calls_tools_is_stopped() -> None:
    client, _ = _client(*[_CALL] * 10)
    with client.websocket_connect("/ws") as socket:
        _open(socket)
        socket.send_json({"type": "chat", "text": "Find a flight."})
        assert socket.receive_json()["type"] == "chat_quiet"

    assert len(_ASKED) == 4


def test_tools_are_refused_on_a_game_seat() -> None:
    with pytest.raises(ValueError, match="in a Chat or a Workspace"):
        Game(
            "play",
            "MountainCar-v0",
            seats={"agent": Model("m", prompt="p", tools=[flights])},
        )


async def test_every_call_and_every_human_move_is_a_training_example(
    tmp_path: Path,
) -> None:
    client, store = _client(
        "Good.\n<document>\n# Plan\nmine\nyours\n</document>", "Yes."
    )
    with client.websocket_connect("/ws") as socket:
        _open(socket)
        socket.send_json({"type": "doc", "text": "# Plan\nmine"})
        got = {socket.receive_json()["type"], socket.receive_json()["type"]}
        assert got == {"doc", "chat"}
        socket.send_json({"type": "chat", "text": "Is it good?"})
        assert socket.receive_json()["text"] == "Yes."

    assert (await write_tables(store, tmp_path, [edit_kept]))["examples"] == 4
    lines = (tmp_path / "examples.jsonl").read_text().splitlines()
    rows = [json.loads(line) for line in lines]
    by = {(row["metadata"]["source"], row["metadata"]["event"]): row for row in rows}

    # A model row is the exact prompt that was sent, then the exact answer.
    model = by["model", "edit"]
    assert model["messages"][0] == {"role": "user", "content": _ASKED[0]}
    assert model["messages"][-1]["content"].startswith("Good.\n<document>")
    assert model["metadata"]["kind"] == "workspace"
    assert model["metadata"]["model"] == "fake-local"

    # A human row is the prompt a model would get in the person's place: the
    # document before the edit, and the edit as the answer.
    edit = by["human", "edit"]
    assert "<document>\n# Plan\n\n</document>" in edit["messages"][0]["content"]
    assert edit["messages"][-1] == {
        "role": "assistant",
        "content": "<document>\n# Plan\nmine\n</document>",
    }
    # In the human row the two sides are exchanged: the partner is the user.
    said = by["human", "message"]
    assert "user: Good." in said["messages"][0]["content"]
    assert said["messages"][-1]["content"] == "Is it good?"
    assert said["metadata"]["visit_id"] == model["metadata"]["visit_id"]
    # The person wrote "mine" and the last version has it. The model added
    # "yours", and that line is also in the last version.
    assert edit["metadata"]["labels"] == {"edit_kept": 1.0}
    assert model["metadata"]["labels"] == {"edit_kept": 1.0}
    assert said["metadata"]["labels"] == {}


def test_a_workspace_is_an_activity_kind_of_its_own() -> None:
    client, _ = _client()
    with client.websocket_connect("/ws") as socket:
        kinds = [
            frame["delivery"]["kind"]
            for frame in (socket.receive_json() for _ in range(3))
            if frame.get("type") == "delivery"
        ]
    assert kinds == ["workspace"]


def test_a_workspace_is_not_the_conversation_of_a_game() -> None:
    with pytest.raises(ValueError, match="an activity of its own"):
        Game(
            "play",
            "MountainCar-v0",
            seats={"agent": Human()},
            chat=Workspace("plan", Model("m", prompt="p")),
        )
