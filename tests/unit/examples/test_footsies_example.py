"""The Footsies example: a study, a program for the browser, and a round.

FootsiesGym is not a dependency of this repository, so these tests are skipped
without it (``uv pip install 'footsies-gym>=1.2'``; it needs a C compiler).

These modules use ASD-STE100 Simplified Technical English.
"""

from __future__ import annotations

from typing import Any

import pytest

pytest.importorskip("footsiesgym", reason="uv pip install 'footsies-gym>=1.2'")

from examples.footsies.study import footsies, footsies_study, render
from mug.mounts import browser_game_for


def test_a_match_is_the_first_to_three_rounds_with_ready_fight_and_ko() -> None:
    env = footsies()
    _, infos = env.reset()
    start = infos["p1"]["p1_position_x"]
    # One round: hold forward in "READY", walk to the opponent, attack, wait,
    # attack again. The opponent does nothing.
    one_round = [2] * 180 + [2] * 75 + [3] * 3 + [0] * 6 + [3] * 3
    words: list[str] = [infos["p1"]["word"]]
    rewards: list[float] = []
    ended, at = {"p1": False}, 0
    state = infos["p1"]
    for _ in range(3000):
        action = one_round[at] if at < len(one_round) else 0
        _, reward, ended, _, infos = env.step({"p1": action, "p2": 0})
        state = infos["p1"]
        rewards.append(reward["p1"])
        at += 1
        if at == 180:
            assert state["p1_position_x"] == start, "a fighter moved in READY"
        if state["word"] != words[-1]:
            words.append(state["word"])
            if state["word"] == "ready":
                at = 1  # the next round has started
        if ended["p1"]:
            break
    assert words == ["ready", "", "fight", "", "ko"] * 3
    assert ended["p1"] and state["p1_rounds"] == 3 and state["p2_rounds"] == 0
    assert rewards.count(1.0) == 3
    assert len(rewards) - 1 - max(i for i, r in enumerate(rewards) if r) == 150


def test_the_random_opponent_does_the_same_in_the_check_on_the_server() -> None:
    """The server steps the program again; chance must give the same round."""
    spec = browser_game_for(footsies_study().game_activities["fight"])

    def round_of() -> list[int]:
        program: dict[str, Any] = {}
        exec(spec.source_bundle, program)
        env = program["make_env"]()
        env.reset(seed=0)
        return [env.step(0)[4]["p2_current_action_id"] for _ in range(300)]

    first = round_of()
    assert first == round_of()
    assert len(set(first)) > 1, "the opponent does nothing"


def test_the_browser_program_draws_the_two_fighters_from_the_sprite_sheet() -> None:
    study = footsies_study()
    spec = browser_game_for(study.game_activities["fight"])
    assert "footsies-gym" in " ".join(spec.requires)
    assert spec.fps == 60

    program: dict[str, Any] = {}
    exec(spec.source_bundle, program)
    env = program["make_env"]()
    first, _ = env.reset(seed=0)

    def fighters(commands: list[dict[str, Any]]) -> list[str]:
        return [one["frame"] for one in commands if one.get("image_name") == "fighter"]

    # The fighter on the right is drawn mirrored.
    assert fighters(program["draw"](first)) == ["m0", "m0_flip"]
    observation = first
    for _ in range(180 + 8):  # through "READY", then into the attack
        observation = env.step(3)[0]
    attacking = fighters(program["draw"](observation))
    assert attacking[0] != "m0", "the attack shows the standing picture"


def test_a_policy_that_cannot_travel_is_refused_by_name() -> None:
    from mug import Bot, Game, Human, Study
    from mug.game.controllers import HeuristicController
    from mug.mounts import MountRefused

    study = Study(
        Game(
            "fight",
            footsies,
            client_side=True,
            seats={
                "p1": Human(),
                "p2": Bot(HeuristicController(lambda observation: 0)),
            },
            keys={" ": 3},
            held_actions=True,
            default_action=0,
            render=render,
        )
    )
    with pytest.raises(MountRefused, match="Write it with def"):
        browser_game_for(study.game_activities["fight"])


def test_a_play_button_replaces_the_countdown_and_needs_one_person() -> None:
    from mug import Game, Human
    from mug.game.browser import client_manifest

    spec = browser_game_for(footsies_study().game_activities["fight"])
    assert spec.start_button and spec.countdown_seconds == 0
    sent = client_manifest(spec, episode_id="e", interaction_id="i", seat_key="s")
    assert sent["start_button"] is True

    with pytest.raises(ValueError, match="start together"):
        Game(
            "fight",
            footsies,
            client_side=True,
            seats={"p1": Human(), "p2": Human()},
            keys={" ": 3},
            held_actions=True,
            default_action=0,
            render=render,
            start_button=True,
        )


def test_a_match_goes_back_to_a_kept_state_and_plays_the_same_again() -> None:
    import copy
    import json
    import random

    from mug.game.multiagent import _jsonable  # pyright: ignore[reportPrivateUsage]

    env = footsies()
    env.reset(seed=1)
    draw = random.Random(7)
    moves = [{"p1": draw.randrange(6), "p2": draw.randrange(6)} for _ in range(2500)]

    def play(some: list[dict[str, int]]) -> list[Any]:
        return [(env.step(move)[4]["p1"], env.get_state()["counts"]) for move in some]

    play(moves[:300])
    kept = copy.deepcopy(env.get_state())
    json.dumps(_jsonable(kept))  # the mesh writes the state as JSON
    first = play(moves[300:])
    assert first[-1][1][2] > 1, "the trial must go into a second round"
    env.set_state(kept)
    assert play(moves[300:]) == first


def test_two_keys_held_together_are_one_action() -> None:
    from mug.game.keys import chords

    spec = browser_game_for(footsies_study().game_activities["fight"])
    assert chords(spec.action_bindings) == [
        {"keys": ["ArrowLeft", " "], "action": 4},
        {"keys": ["ArrowRight", " "], "action": 5},
    ]


def test_the_opponent_acts_on_each_fourth_frame_and_eight_frames_late() -> None:
    env = footsies()
    env.reset(seed=0)
    did = [env.paced({"p1": 3, "p2": into + 1}, into) for into in range(16)]
    assert [one["p1"] for one in did] == [3] * 16
    assert [one["p2"] for one in did] == [0] * 8 + [1] * 4 + [5] * 4
