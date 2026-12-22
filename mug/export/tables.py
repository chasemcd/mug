"""Write the recorded data of a study as CSV tables.

These files, most of which open in a spreadsheet:

- ``participants.csv``: one row for each visit with a participant ID in its
  address. It names people, so do not share it with the other tables.
- ``forms.csv``: one row for each answer to a question of a form.
- ``steps.csv``: one row for each seat on each frame of a game. The
  ``observation`` column is empty unless the game records observations.
- ``messages.csv``: one row for each message of a conversation.
- ``documents.csv``: one row for each saved version of a workspace document.
- ``tools.csv``: one row for each tool call of a model in a conversation.
- ``examples.jsonl``: one line for each training example, in the chat format
  that fine-tuning tools read: ``{"messages": [...], "metadata": {...}}``. The
  last message is the answer. ``metadata.source`` is ``"model"`` (a real model
  call) or ``"human"`` (the prompt a model would get, with what the person did
  as the answer). The other metadata keys join a line to the tables.

The ndjson export (``mug export``) holds the same data with its digests. These
tables are the short form for analysis.
"""

from __future__ import annotations

import csv
import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol, cast

from mug.identity.linking import participant_artifact_id
from mug.providers.examples import example_artifact_id
from mug.storage import StorageError

PARTICIPANTS = ("visit_id", "participant_id")
FORMS = ("visit_id", "form", "question", "answer", "submitted_at")
STEPS = (
    "visit_ids",
    "activity",
    "episode_id",
    "round",
    "seed",
    "frame",
    "seat",
    "action",
    "reward",
    "terminated",
    "truncated",
    "observation",
    "info",
)
TOOLS = ("visit_id", "conversation", "author", "used_at", "tool", "args", "result")
DOCUMENTS = (
    "visit_id",
    "conversation",
    "part",
    "version",
    "author",
    "saved_at",
    "text",
)
MESSAGES = ("visit_id", "conversation", "sequence", "author", "text")


class _Recorded(Protocol):
    """The two things the tables read: the committed records and their artifacts."""

    def scan_aggregates(self) -> Any: ...

    async def read_artifact(self, artifact_id: str) -> bytes: ...


async def write_tables(
    store: _Recorded,
    out_dir: Path,
    labels: Sequence[Callable[..., Mapping[str, Any] | None]] = (),
) -> dict[str, int]:
    """Write the tables and the examples into ``out_dir``. Return the row counts.

    ``labels`` are the label functions of the study (``mug.labels``). Each one
    adds facts to ``metadata["labels"]`` of each training example.
    """
    found: list[tuple[str, Any]] = list(store.scan_aggregates())
    records: list[tuple[str, Mapping[str, Any]]] = [
        (record_id, cast("Mapping[str, Any]", state))
        for record_id, state in sorted(found, key=lambda one: one[0])
        if isinstance(state, Mapping)
    ]
    interactions = {
        str(state["interaction_id"]): state
        for _, state in records
        if "visit_ids" in state and "cast" in state
    }
    participants: list[list[Any]] = []
    forms: list[list[Any]] = []
    steps: list[list[Any]] = []
    messages: list[list[Any]] = []
    documents: list[list[Any]] = []
    tools: list[list[Any]] = []
    examples: list[dict[str, Any]] = []
    rounds: dict[tuple[str, str], int] = {}
    for record_id, state in records:
        if str(record_id).startswith("visitplan_"):
            visit_id = str(state["visit_id"])
            try:
                named = await store.read_artifact(participant_artifact_id(visit_id))
            except StorageError:
                continue  # a study with a sign-in or a launch ticket
            participants.append([visit_id, named.decode()])
        elif "form_key" in state and "answers" in state:
            forms += await _form_rows(store, state)
        elif "trajectory" in state and "frame_count" in state:
            played = (str(state["interaction_id"]), str(state.get("activity_key", "")))
            rounds[played] = rounds.get(played, 0) + 1
            steps += await _step_rows(store, state, interactions, rounds[played])
        elif "messages" in state and "channel_key" in state:
            messages += await _message_rows(store, state, interactions)
            documents += await _document_rows(store, state, interactions)
            tools += await _tool_rows(store, state, interactions)
            for artifact_id in state.get("examples", ()):
                examples += await _examples(store, artifact_id)
    for aggregate_id, state in records:
        # A model call keeps its example at an address made from its own id. An
        # episode keeps the human rows of the round the same way.
        owner = None
        if str(aggregate_id).startswith("modelcall_"):
            owner = str(aggregate_id)
        elif "trajectory" in state and "episode_id" in state:
            owner = str(state["episode_id"])
        if owner is None:
            continue
        try:
            examples += await _examples(store, example_artifact_id(owner))
        except StorageError:
            # A call with no answer, and a round with no person, keep nothing.
            continue

    out_dir.mkdir(parents=True, exist_ok=True)
    tables: dict[str, tuple[tuple[str, ...], list[list[Any]]]] = {
        "participants": (PARTICIPANTS, participants),
        "forms": (FORMS, forms),
        "steps": (STEPS, steps),
        "messages": (MESSAGES, messages),
        "documents": (DOCUMENTS, documents),
        "tools": (TOOLS, tools),
    }
    for name, (header, rows) in tables.items():
        with (out_dir / f"{name}.csv").open("w", newline="", encoding="utf-8") as file:
            writer = csv.writer(file)
            writer.writerow(header)
            writer.writerows(rows)
    if labels:
        # A label reads the tables as rows with the column names as keys.
        data = {
            name: [dict(zip(header, row, strict=True)) for row in rows]
            for name, (header, rows) in tables.items()
        }
        for example in examples:
            added: dict[str, Any] = {}
            for label in labels:
                added.update(label(example, data) or {})
            example["metadata"]["labels"] = added
    with (out_dir / "examples.jsonl").open("w", encoding="utf-8") as file:
        for example in examples:
            file.write(json.dumps(example, sort_keys=True) + "\n")
    return {
        **{name: len(rows) for name, (_, rows) in tables.items()},
        "examples": len(examples),
    }


async def _form_rows(store: _Recorded, state: Mapping[str, Any]) -> list[list[Any]]:
    """Return one row for each answer of one submitted form."""
    body = json.loads(await store.read_artifact(state["answers"]["artifact_id"]))
    return [
        [state["visit_id"], state["form_key"], question, answer, state["submitted_at"]]
        for question, answer in body["answers"].items()
    ]


async def _step_rows(
    store: _Recorded,
    state: Mapping[str, Any],
    interactions: Mapping[str, Mapping[str, Any]],
    round_number: int,
) -> list[list[Any]]:
    """Return one row for each seat on each frame of one episode."""
    interaction = interactions.get(str(state["interaction_id"]), {})
    visits = ";".join(interaction.get("visit_ids", ()))
    body = await store.read_artifact(state["trajectory"]["artifact_id"])
    rows: list[list[Any]] = []
    for line in body.decode("utf-8").splitlines():
        frame = json.loads(line)
        # A picture of the frame is large, so it stays out of the table.
        info = {key: value for key, value in frame["info"].items() if key != "scene"}
        observed = frame.get("observations", {})
        for seat, action in frame["actions"].items():
            rows.append(
                [
                    visits,
                    state.get("activity_key", ""),
                    state["episode_id"],
                    round_number,
                    state.get("seed", ""),
                    frame["frame_number"],
                    seat,
                    action,
                    frame["rewards"].get(seat),
                    frame["terminated"],
                    frame["truncated"],
                    # Empty unless the game has record_observations=True.
                    json.dumps(observed[seat]) if seat in observed else "",
                    json.dumps(info),
                ]
            )
    return rows


async def _message_rows(
    store: _Recorded,
    state: Mapping[str, Any],
    interactions: Mapping[str, Mapping[str, Any]],
) -> list[list[Any]]:
    """Return one row for each message of one conversation."""
    cast = interactions.get(str(state["interaction_id"]), {}).get("cast", {})
    seat_of = {actor: seat for seat, actor in cast.items()}
    rows: list[list[Any]] = []
    for message in state["messages"]:
        words = await store.read_artifact(message["artifact_id"])
        author = message["author_actor_id"]
        rows.append(
            [
                state["visit_id"],
                state["channel_key"],
                message["sequence"],
                seat_of.get(author, author),
                words.decode("utf-8"),
            ]
        )
    return rows


async def _document_rows(
    store: _Recorded,
    state: Mapping[str, Any],
    interactions: Mapping[str, Mapping[str, Any]],
) -> list[list[Any]]:
    """Return one row for each saved version of one workspace document."""
    cast = interactions.get(str(state["interaction_id"]), {}).get("cast", {})
    seat_of = {actor: seat for seat, actor in cast.items()}
    rows: list[list[Any]] = []
    for number, saved in enumerate(state.get("work", ()), start=1):
        text = await store.read_artifact(saved["artifact_id"])
        author = saved["author_actor_id"]
        rows.append(
            [
                state["visit_id"],
                state["channel_key"],
                saved["part"],
                number,
                seat_of.get(author, author),
                saved["saved_at"],
                text.decode("utf-8"),
            ]
        )
    return rows


async def _examples(store: _Recorded, artifact_id: str) -> list[dict[str, Any]]:
    """Return the training examples of one artifact, each as a line of chat JSONL."""
    kept = json.loads(await store.read_artifact(artifact_id))["examples"]
    return [_line(one, f"{artifact_id}#{number}") for number, one in enumerate(kept)]


def _line(kept: Mapping[str, Any], name: str) -> dict[str, Any]:
    """Return one kept example in the chat format."""
    payload, output = kept["payload"], kept["output"]
    answer: Any = (
        cast("dict[str, Any]", output).get("text")
        if isinstance(output, dict)
        else output
    )
    if not isinstance(answer, str):
        answer = json.dumps(output)
    # What the request held beside its messages, for example a temperature.
    request = {key: value for key, value in payload.items() if key != "messages"}
    return {
        "messages": [*payload["messages"], {"role": "assistant", "content": answer}],
        "metadata": {**kept["about"], "request": request, "example": name},
    }


async def _tool_rows(
    store: _Recorded,
    state: Mapping[str, Any],
    interactions: Mapping[str, Mapping[str, Any]],
) -> list[list[Any]]:
    """Return one row for each tool call of one conversation."""
    cast = interactions.get(str(state["interaction_id"]), {}).get("cast", {})
    seat_of = {actor: seat for seat, actor in cast.items()}
    rows: list[list[Any]] = []
    for used in state.get("tool_uses", ()):
        body = json.loads(await store.read_artifact(used["artifact_id"]))
        author = used["author_actor_id"]
        rows.append(
            [
                state["visit_id"],
                state["channel_key"],
                seat_of.get(author, author),
                used["used_at"],
                body["name"],
                json.dumps(body["args"]),
                body["result"],
            ]
        )
    return rows


__all__ = ["write_tables"]
