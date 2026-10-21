"""A participant who only watches the game reads the conversation, unless named.

By default a watcher has no message box and a chat frame they send anyway is
refused by the server. A study that names its watchers -- ``Chat(...,
watchers="supervisor")`` -- lets them write, and what they write reaches every
model seat marked as coming from outside the game, under that name, so a model
can weigh it as the study means it to.
"""

from __future__ import annotations

from typing import Any, cast

from fastapi.testclient import TestClient

from mug.app import build_study_app
from mug.authoring import Fallback, History, LLMAgent, Provider, Thoughts, Transcript
from mug.content import Game, Model, Page, Study
from mug.content.seats import MultiSeatGame
from mug.game.multiseat import MultiStepResult
from mug.gateway import Gateway
from mug.providers import ModelCall, ModelCompletion, Usage
from mug.storage import InMemoryStore
from tests.support.chat import written_chat

_SAID = "swap roles now"


class _Listener(LLMAgent):
    """A seat whose prompt writes down who each heard message came from."""

    provider = Provider.OSS
    model = "fake-local"
    decides_every = 1
    on_timeout = Fallback.WAIT

    def available_actions(self, env: Any, agent_id: str) -> list[str]:
        return ["STAY", "GO"]

    def get_prompt(
        self,
        env: Any,
        agent_id: str,
        history: History,
        chat: Transcript,
        thoughts: Thoughts,
    ) -> str:
        heard = "|".join(f"{one.label or 'partner'}:{one.text}" for one in chat.last(8))
        return f"seat={agent_id} heard={heard}"


class _Adapter:
    """A keyless adapter that keeps every prompt and answers STAY."""

    def __init__(self) -> None:
        self.prompts: list[str] = []

    async def __call__(self, call: ModelCall) -> ModelCompletion:
        payload: Any = call.payload
        self.prompts.append(str(payload["messages"][0]["content"]))
        return ModelCompletion(
            outcome="completed",
            resolved_model="fake-local",
            usage=Usage(input_tokens=1, output_tokens=1, cost_micros=0),
            output={"text": "STAY"},
        )


class _TwoSeats:
    """The smallest two-seat environment."""

    AGENTS = ("a", "b")

    def __init__(self) -> None:
        self._t = 0

    def reset(self) -> MultiStepResult:
        self._t = 0
        return self._at()

    def step(self, actions: Any) -> MultiStepResult:
        self._t += 1
        return self._at()

    def _at(self) -> MultiStepResult:
        return MultiStepResult(
            observations={one: [float(self._t)] for one in self.AGENTS},
            rewards=dict.fromkeys(self.AGENTS, 0.0),
            terminated=self._t >= 60,
            truncated=False,
        )


def _watch_and_type(**chat: Any) -> tuple[dict[str, Any], _Adapter]:
    """Watch one round with two model seats, type one line, return what happened."""
    adapter = _Adapter()
    agent = _Listener()
    study = Study(
        Game(
            "play",
            MultiSeatGame(
                make_env=_TwoSeats, channel_key="two-seats", fps=30, max_steps=60
            ),
            seats={
                "a": Model(agent, adapter=adapter),
                "b": Model(agent, adapter=adapter),
            },
            chat=written_chat("talk", **chat),
        ),
        Page("debrief", "# Thanks"),
    )
    app = build_study_app(study=study, store=InMemoryStore(), gateway=Gateway())
    delivery: dict[str, Any] = {}
    with TestClient(app).websocket_connect("/ws") as socket:
        assert socket.receive_json()["type"] == "handshake_ack"
        typed = False
        for _ in range(4000):
            frame = cast("dict[str, Any]", socket.receive_json())
            if frame.get("type") == "delivery":
                if frame["delivery"].get("kind") != "game":
                    break
                delivery = cast("dict[str, Any]", frame["delivery"])
            if frame.get("type") == "frame" and not typed and len(adapter.prompts) >= 4:
                typed = True
                socket.send_json({"type": "chat", "text": _SAID})
    return delivery, adapter


def test_a_watcher_reads_only_by_default() -> None:
    delivery, adapter = _watch_and_type()
    assert delivery.get("plays") is False
    assert delivery.get("writes") is False, (
        f"the delivery was {delivery!r}: a watcher the study did not name must be "
        "told there is nothing to write into"
    )
    assert not any(_SAID in one for one in adapter.prompts), (
        "a watcher's line reached the seats although the study never let watchers "
        "write: the screen hides the box, and the server must refuse the frame"
    )


def test_a_named_watcher_writes_and_the_seats_are_told_who_spoke() -> None:
    delivery, adapter = _watch_and_type(watchers="supervisor")
    assert delivery.get("plays") is False and delivery.get("writes") is True, (
        f"the delivery was {delivery!r}: a named watcher may write"
    )
    for seat in ("a", "b"):
        heard = [
            one
            for one in adapter.prompts
            if one.startswith(f"seat={seat}") and _SAID in one
        ]
        assert heard, f"seat {seat} never read what the watcher wrote"
        assert f"supervisor:{_SAID}" in heard[-1], (
            f"seat {seat} read {heard[-1]!r}: the watcher's words must carry the "
            "study's name for a watcher, not read as a partner's"
        )
