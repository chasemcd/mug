"""A participant with no seat is told that they watch.

A study may seat a model or a bot in every agent of an environment and give the
person none. The self-play kitchen does exactly that, so that an author can watch
two language models cook. That person's keys reach nothing, and the screen used to
tell them "Your keys play" and "The game has the keyboard" all the same. The client
cannot know on its own: it is sent the game and draws what it is sent.

So the delivery says it. ``plays`` is false when the seating map holds no
``Human``, and absent otherwise, the way a size or a caption is absent when the
study said none.

These modules use ASD-STE100 Simplified Technical English.
"""

from __future__ import annotations

from typing import Any, cast

from fastapi.testclient import TestClient

from mug.app import build_study_app
from mug.content import Bot, Game, Human, Page, Study
from mug.content.seats import MultiSeatGame
from mug.game.multiseat import MultiStepResult
from mug.gateway import Gateway
from mug.storage import InMemoryStore


class _Idle:
    """A seat that stands still."""

    def decide(self, observation: object) -> int:
        return 1


class _TwoSeats:
    """The smallest two-seat environment: it ends after four frames."""

    AGENTS = ("one", "two")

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
            terminated=self._t >= 4,
            truncated=False,
            info={},
        )


def _delivered(seats: dict[str, Any]) -> dict[str, Any]:
    """Run a study with one seating map and return the game delivery."""
    game = MultiSeatGame(
        make_env=_TwoSeats, channel_key="two-seats", fps=0, max_steps=4
    )
    study = Study(Game("play", game, seats=seats), Page("debrief", "# Thanks"))
    app = build_study_app(study=study, store=InMemoryStore(), gateway=Gateway())
    with TestClient(app).websocket_connect("/ws") as socket:
        assert socket.receive_json()["type"] == "handshake_ack"
        for _ in range(400):
            frame = cast("dict[str, Any]", socket.receive_json())
            if frame.get("type") == "delivery":
                return cast("dict[str, Any]", frame["delivery"])
    raise AssertionError("no delivery arrived")


def test_a_person_with_no_seat_is_told_they_watch() -> None:
    delivery = _delivered({"one": Bot(_Idle()), "two": Bot(_Idle())})
    assert delivery["kind"] == "game"
    assert delivery.get("plays") is False, (
        f"the delivery was {delivery!r}: a person seated nowhere was left to read "
        "'Your keys play' over a game their keys do not reach"
    )


def test_a_person_with_a_seat_is_told_nothing_extra() -> None:
    delivery = _delivered({"one": Human(), "two": Bot(_Idle())})
    assert delivery["kind"] == "game"
    assert "plays" not in delivery, (
        f"the delivery was {delivery!r}: a seated participant plays, and that is "
        "the default the client already holds"
    )
