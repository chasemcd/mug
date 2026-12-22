"""The kitchen of CoGrid, as an ordinary game that two browsers share.

These modules use ASD-STE100 Simplified Technical English.
"""

from __future__ import annotations

from typing import Any

import pytest

from mug.mounts import peer_game_for


def test_a_late_action_at_the_end_plays_the_last_frame_again() -> None:
    """CoGrid takes the agents away at the end, and its state does not hold them."""
    pytest.importorskip("cogrid")
    from examples.cogrid.overcooked_human_human import overcooked_human_human_study

    plays = overcooked_human_human_study().game_activities["play"]
    spec = peer_game_for(plays)
    assert spec.input_mode == "single_keystroke"
    program: dict[str, Any] = {}
    exec(spec.source_bundle, program)
    table = program["make_replica"](("a", "b"), 3)
    stay, turn = {"a": 6, "b": 6}, {"a": 3, "b": 6}
    # Each person sees the blue hat on their own chef.
    marks: list[Any] = []
    for table.local_actor_id in ("a", "b"):
        drawn = program["draw"](table)
        marks.append(
            next(one["id"] for one in drawn if "bluehat" in str(one.get("frame")))
        )
    assert marks == ["chef-0-hat", "chef-1-hat"]
    before, frames, over = table.snapshot(), 0, False
    while not over:
        before = table.snapshot()
        *_, terminated, truncated, _ = table.step(stay)
        frames, over = frames + 1, terminated or truncated
    assert frames == plays.found.max_steps
    table.restore(before)
    late = table.step(turn)
    table.restore(before)
    assert table.step(stay)[0] != late[0], "the action of the last frame had no effect"
