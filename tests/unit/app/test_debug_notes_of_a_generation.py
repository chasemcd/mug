"""What the notes say about the generations a study records before anyone arrives.

``record_generations`` is the one model path that ran with no sink at all: a study
that records its candidates at build time contacted a provider, wrote four
artifacts, and said nothing a person could watch. When one option came back empty,
the comparison offered a choice with nothing behind it and the only evidence was in
the ledger, after the fact.

These tests check the three things a researcher asks of that job: was the model
asked or was the answer already on disk, what was it asked, and did anything fail.
They also check that the two rules the rest of the notes follow hold here as well --
a note names a credential and never values it, and a process that is not in debug
mode keeps nothing.

These modules use ASD-STE100 Simplified Technical English.
"""

from __future__ import annotations

from typing import Any, cast

import httpx
from fastapi.testclient import TestClient

from mug.agents.generation import GenerationSet, ModelUnderTest
from mug.app import build_study_app
from mug.authoring import (
    Comparison,
    Fallback,
    History,
    LLMAgent,
    Provider,
    Thoughts,
    Transcript,
)
from mug.content import Page, Study
from mug.gateway import Gateway
from mug.providers import ModelCall, ModelCompletion, Usage
from mug.storage import InMemoryStore

_INPUT = {"messages": [{"role": "user", "content": "Explain gravity to a child."}]}
_SECRET_VALUE = "sk-live-do-not-write-this-down"


class _Writer(LLMAgent):
    """The author's model under test. It asks one fixed question."""

    provider = Provider.OSS
    model = "fake-local"
    decides_every = 1
    on_timeout = Fallback.REPEAT_LAST

    def get_prompt(
        self,
        env: object,
        agent_id: str,
        history: History,
        chat: Transcript,
        thoughts: Thoughts,
    ) -> str:
        return ""


class _Answers:
    """A provider that answers one text and counts the calls it was given."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.calls = 0

    async def __call__(self, call: ModelCall) -> ModelCompletion:
        self.calls += 1
        return ModelCompletion(
            outcome="completed",
            resolved_model="fake-local-v3",
            usage=Usage(input_tokens=7, output_tokens=11, cost_micros=0),
            output={"text": self.text},
        )


class _Refuses:
    """A provider that answers nothing, so its option has no candidate."""

    async def __call__(self, call: ModelCall) -> ModelCompletion:
        return ModelCompletion(
            outcome="error",
            resolved_model="fake-local-v3",
            usage=Usage(input_tokens=0, output_tokens=0, cost_micros=0),
            error_class="provider-error",
            retryable=True,
        )


def _study() -> Study:
    return Study(
        Page("intro", "# Read two answers"),
        Comparison(
            key="which-answer",
            ask="Which answer is better?",
            of="model_output",
            options={"Warm": "warm-answer", "Dry": "dry-answer"},
        ),
    )


def _generation_set(adapters: dict[str, Any]) -> GenerationSet:
    return GenerationSet(
        input=_INPUT,
        models={
            key: ModelUnderTest(
                agent=_Writer(),
                adapter=adapter,
                resolve_secret=lambda _name: _SECRET_VALUE,
            )
            for key, adapter in adapters.items()
        },
    )


def _serving(
    adapters: dict[str, Any],
    *,
    store: InMemoryStore | None = None,
    gateway: Gateway | None = None,
    debug: bool = True,
) -> httpx.Client:
    """Build the study and run its generation job, as a real start does."""
    return TestClient(
        build_study_app(
            study=_study(),
            store=store or InMemoryStore(),
            gateway=gateway or Gateway(),
            generate=_generation_set(adapters),
            debug=debug,
        )
    )


def _notes(client: httpx.Client) -> list[dict[str, Any]]:
    answer = client.get("/_debug/notes?since=0")
    assert answer.status_code == 200
    return cast("list[dict[str, Any]]", answer.json()["notes"])


def _of_kind(notes: list[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
    return [one for one in notes if one["kind"] == kind]


def test_every_candidate_the_job_records_is_written_down() -> None:
    """One ask and one record per option, each naming the option's own key.

    The key is the name the author wrote in ``options``, so a researcher reading
    the notes matches what was recorded against what the comparison offers without
    resolving an identifier first.
    """
    client = _serving(
        {"warm-answer": _Answers("It pulls you down."), "dry-answer": _Answers("F=ma")}
    )

    notes = _notes(client)

    asked = {one["subject"] for one in _of_kind(notes, "generation.asks")}
    recorded = {one["subject"] for one in _of_kind(notes, "generation.recorded")}
    assert asked == {"warm-answer", "dry-answer"}
    assert recorded == {"warm-answer", "dry-answer"}
    assert _of_kind(notes, "generation.missing") == []


def test_the_note_carries_the_input_the_models_were_given() -> None:
    """What was asked is the first thing a bad candidate makes you want to see."""
    client = _serving({"warm-answer": _Answers("It pulls you down.")})

    asks = _of_kind(_notes(client), "generation.asks")

    assert len(asks) == 1
    assert asks[0]["fields"]["input"] == _INPUT
    assert asks[0]["fields"]["input_digest"]


def test_a_candidate_already_on_disk_is_found_and_not_asked_for() -> None:
    """A restart contacts no provider, and the notes say which is which.

    Without this the second start looks identical to a job that never ran, and the
    silence is the same silence a broken generation set gives.
    """
    store, gateway = InMemoryStore(), Gateway()
    first = {"warm-answer": _Answers("It pulls you down.")}
    _serving(first, store=store, gateway=gateway)
    assert first["warm-answer"].calls == 1

    again = {"warm-answer": _Answers("It pulls you down.")}
    client = _serving(again, store=store, gateway=gateway)

    notes = _notes(client)
    assert again["warm-answer"].calls == 0
    assert [one["subject"] for one in _of_kind(notes, "generation.found")] == [
        "warm-answer"
    ]
    assert _of_kind(notes, "generation.asks") == []


def test_an_option_with_no_candidate_behind_it_is_reported() -> None:
    """A refused call leaves the comparison offering a choice with nothing in it.

    The record is simply absent, so nothing downstream can say what went wrong. The
    note is the only place the empty option and the provider error meet.
    """
    client = _serving(
        {"warm-answer": _Answers("It pulls you down."), "dry-answer": _Refuses()}
    )

    notes = _notes(client)

    assert [one["subject"] for one in _of_kind(notes, "generation.missing")] == [
        "dry-answer"
    ]
    assert [one["subject"] for one in _of_kind(notes, "generation.recorded")] == [
        "warm-answer"
    ]
    errors = _of_kind(notes, "model.error")
    assert [one["fields"]["error_class"] for one in errors] == ["provider-error"]


def test_the_generation_job_reaches_the_provider_notes_as_well() -> None:
    """The call itself is watched, because the provider is the one seam.

    A generation is not a special path: it goes through ``ModelProvider.invoke``
    like a game seat and a chat turn, so wiring the sink in gives the whole chain.
    """
    client = _serving({"warm-answer": _Answers("It pulls you down.")})

    notes = _notes(client)

    assert len(_of_kind(notes, "model.call")) == 1
    replies = _of_kind(notes, "model.reply")
    assert len(replies) == 1
    assert replies[0]["fields"]["model"] == "fake-local-v3"


def test_no_generation_note_carries_the_resolved_credential() -> None:
    """The rule the whole platform follows holds on this path too."""
    client = _serving({"warm-answer": _Answers("It pulls you down.")})

    served = client.get("/_debug/notes?since=0").text

    assert _SECRET_VALUE not in served


def test_a_generation_job_outside_debug_mode_keeps_nothing() -> None:
    """The default sink discards, and there is no route to ask it for anything."""
    adapters = {"warm-answer": _Answers("It pulls you down.")}

    client = _serving(adapters, debug=False)

    assert adapters["warm-answer"].calls == 1
    assert client.get("/_debug/notes?since=0").status_code == 404
