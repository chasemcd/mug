"""A recorded run can be made again from its seed and its actions."""

from __future__ import annotations

from typing import Any, cast

from fastapi.testclient import TestClient

from mug.app import build_study_app
from mug.content import Game, Page, Study
from mug.content.players import Human
from mug.game.trajectory import read_trajectory
from mug.gateway import Gateway
from mug.storage import InMemoryStore
from tests.unit.app.test_named_environment_plays import (
    _drain,  # pyright: ignore[reportPrivateUsage]
    draw_hill,
    hill,
)


async def _played(record: bool) -> tuple[dict[str, Any], bytes]:
    """Play one short round, and return the episode record and its trajectory."""
    study = Study(
        Game(
            "drive",
            hill(),
            seats={"agent": Human()},
            render=draw_hill,
            record_observations=record,
        ),
        Page("debrief", "# Thank you"),
    )
    store = InMemoryStore()
    client = TestClient(build_study_app(study=study, store=store, gateway=Gateway()))
    with client.websocket_connect("/ws") as socket:
        socket.receive_json()
        socket.receive_json()
        _drain(socket)
    (episode,) = [
        cast("dict[str, Any]", state)
        for record_id, state in store.scan_aggregates()
        if record_id.startswith("episode_")
    ]
    return episode, await store.read_artifact(episode["trajectory"]["artifact_id"])


async def test_the_seed_and_the_actions_give_the_observations_again() -> None:
    episode, body = await _played(record=True)
    frames = read_trajectory(body)

    # MountainCar starts at a random position, so only the seed can repeat it.
    env: Any = hill()()
    env.reset(seed=episode["seed"])
    again = [
        [float(value) for value in env.step(frame.actions["player"])[0]]
        for frame in frames
    ]

    recorded = [
        cast("dict[str, Any]", frame.observations)["player"] for frame in frames
    ]
    assert again == recorded


async def test_a_game_does_not_record_observations_by_default() -> None:
    episode, body = await _played(record=False)

    assert "seed" in episode
    assert all(frame.observations is None for frame in read_trajectory(body))
