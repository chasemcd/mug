"""Two model seats at one table hear each other, and neither hears itself.

The transport dropped a message from *any* model seat before it reached the seats,
so that a seat was not told its own words. With one model beside a person that is
exactly right. With two models it is a table where nobody hears anybody: two chefs
said "I fill the pot, you plate" past each other for a whole round and each read
"(nothing yet)" in every prompt, while the transcript beside the kitchen showed a
conversation. The author is now skipped by actor, and everybody else is told.

These modules use ASD-STE100 Simplified Technical English.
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
from tests.support.agents import warmed, warming
from tests.support.chat import written_chat


class _Talker(LLMAgent):
    """A seat that says who it is, once, and reads back what it has heard."""

    provider = Provider.OSS
    model = "fake-local"
    decides_every = 1
    on_timeout = Fallback.WAIT

    def available_actions(self, env: Any, agent_id: str) -> list[str]:
        return ["LEFT", "STAY", "RIGHT"]

    def get_prompt(
        self,
        env: Any,
        agent_id: str,
        history: History,
        chat: Transcript,
        thoughts: Thoughts,
    ) -> str:
        heard = "|".join(one.text for one in chat.last(8))
        return f"seat={agent_id} heard={heard}"

    def say(self, reply: str, env: Any, agent_id: str) -> str | None:
        for line in reply.splitlines():
            if line.startswith("SAY:"):
                return line.split(":", 1)[1].strip()
        return None


class _Adapter:
    """Answer every seat with its own name, and keep every prompt it was sent."""

    def __init__(self) -> None:
        self.prompts: list[str] = []

    async def __call__(self, call: ModelCall) -> ModelCompletion:
        if warming(call):
            return warmed()
        payload: Any = call.payload
        prompt = str(payload["messages"][0]["content"])
        self.prompts.append(prompt)
        seat = prompt.split("seat=", 1)[1].split(" ", 1)[0]
        return ModelCompletion(
            outcome="completed",
            resolved_model="fake-local",
            usage=Usage(input_tokens=1, output_tokens=1, cost_micros=0),
            output={"text": f"STAY\nSAY: I am {seat}"},
        )


class _TwoSeats:
    """The smallest two-seat environment: it ends after a few frames."""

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
            terminated=self._t >= 40,
            truncated=False,
        )


def _prompts_of(adapter: _Adapter) -> _Adapter:
    """Run one round with two model seats and a person who only watches."""
    game = MultiSeatGame(
        make_env=_TwoSeats, channel_key="two-seats", fps=0, max_steps=40
    )
    agent = _Talker()
    study = Study(
        Game(
            "play",
            game,
            seats={
                "a": Model(agent, adapter=adapter),
                "b": Model(agent, adapter=adapter),
            },
            chat=written_chat("talk"),
        ),
        Page("debrief", "# Thanks"),
    )
    app = build_study_app(study=study, store=InMemoryStore(), gateway=Gateway())
    with TestClient(app).websocket_connect("/ws") as socket:
        assert socket.receive_json()["type"] == "handshake_ack"
        for _ in range(2000):
            frame = cast("dict[str, Any]", socket.receive_json())
            if frame.get("type") == "delivery" and (
                frame["delivery"].get("kind") != "game"
            ):
                break
    return adapter


def test_each_model_seat_hears_the_other_and_not_itself() -> None:
    adapter = _prompts_of(_Adapter())
    of_a = [one for one in adapter.prompts if one.startswith("seat=a ")]
    of_b = [one for one in adapter.prompts if one.startswith("seat=b ")]
    assert of_a and of_b, "both seats must have been asked"

    assert any("I am a" in one for one in of_b), (
        "seat b never read what seat a said: two model seats at one table were "
        "talking past each other"
    )
    assert any("I am b" in one for one in of_a), "seat a never read what seat b said"
    assert not any("I am a" in one for one in of_a), "seat a was told its own words"
    assert not any("I am b" in one for one in of_b), "seat b was told its own words"
