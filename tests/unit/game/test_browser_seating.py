"""A partner in a browser program acts as the same partner does on the server."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from mug.game.browser_program import BrowserRefused, carried, seating_for
from mug.game.controllers import HeuristicController

_TOLD: list[Any] = []
_NO_NAME: Callable[[Any], int] = lambda seen: 0  # noqa: E731


class Counting:
    """Two agents. The observation of each one is the number of the frame."""

    def __init__(self) -> None:
        self.frame = 0

    def reset(self, seed: Any = None) -> Any:
        self.frame = 0
        return {"me": 0, "it": 0}, {}

    def step(self, actions: dict[str, int]) -> Any:
        _TOLD.append(actions["it"])
        self.frame += 1
        seen = {"me": self.frame, "it": self.frame}
        no = {"me": False, "it": False}
        return seen, {"me": 0.0, "it": 0.0}, no, no, {}


def frame_plus_ten(seen: Any) -> int:
    return int(seen) + 10


def what_it_sees(env: Any, agent: str) -> int:
    return env.frame * 2


@pytest.mark.parametrize("between", [None, 7])
def test_a_function_partner_keeps_the_pace_of_the_server_controller(
    between: int | None,
) -> None:
    def partner() -> HeuristicController:
        return HeuristicController(
            frame_plus_ten, decide_every=3, between=between, sees=what_it_sees
        )

    program: dict[str, Any] = {"make_env": Counting, "_TOLD": _TOLD}
    exec(seating_for("me", {"it": partner()}), program)
    _TOLD.clear()
    seat = program["make_env"]()
    seat.reset(seed=0)
    for _ in range(7):
        seat.step(0)

    server, env = partner(), Counting()
    expected: list[int] = []
    for _ in range(7):
        expected.append(server.decide(what_it_sees(env, "it")))
        env.frame += 1
    assert expected == _TOLD


def test_a_lambda_is_refused_and_the_message_says_what_to_write() -> None:
    with pytest.raises(BrowserRefused, match="Write it with def"):
        carried(_NO_NAME)
