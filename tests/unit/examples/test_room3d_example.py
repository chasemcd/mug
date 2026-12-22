"""The room of the 3D example: the ball and the person stay out of the blocks."""

from __future__ import annotations

from typing import Any

from examples.room3d.study import BALL, BLOCKS, BODY, STARTS, Room, ball_fits

STILL: dict[str, Any] = dict.fromkeys(
    ("forward", "right", "turn", "aim", "jump", "fire"), 0
)


def _in_a_block(x: float, y: float, z: float, wide: float, down: float) -> bool:
    return any(
        left - wide < x < left + width + wide
        and low - wide < y < low + deep + wide
        and z - down < high
        for left, low, width, deep, high in BLOCKS
    )


def test_the_ball_bounces_and_is_never_in_a_block() -> None:
    assert all(ball_fits(*start) for start in STARTS)
    env = Room()
    for score in range(len(STARTS)):
        env.reset(seed=0)
        env.score = score
        env.start_ball()
        places: list[list[float]] = []
        for _ in range(env.max_steps):
            env.step(STILL)
            assert not _in_a_block(env.ball[0], env.ball[1], env.ball[2], BALL, BALL)
            places.append(list(env.ball))
        for side in range(3):
            assert max(p[side] for p in places) - min(p[side] for p in places) > 1


def test_space_jumps_one_time_and_comes_down() -> None:
    env = Room()
    env.reset(seed=0)
    heights = [env.step({**STILL, "jump": int(n == 0)})[0][2] for n in range(60)]
    assert 2.5 < max(heights) < 2.7 and heights[-1] == 1.6


def test_a_person_jumps_onto_a_low_block_and_does_not_walk_into_it() -> None:
    env = Room()
    env.reset(seed=0)
    for _ in range(60):
        env.step({**STILL, "forward": 1})
    assert env.z == 0 and env.y <= -3.5 - BODY  # the block stops the person
    for n in range(50):
        env.step({**STILL, "forward": int(n < 30), "jump": int(n == 0)})
        assert not _in_a_block(env.x, env.y, env.z, BODY, 0)
    assert env.z in (0.8, 0.0) and env.y > -3.5 - BODY
