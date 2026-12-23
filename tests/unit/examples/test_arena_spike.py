"""Plant and defuse in the arena example, when the arena's package is built.

These modules use ASD-STE100 Simplified Technical English.
"""

from __future__ import annotations

from typing import Any

import pytest

pytest.importorskip("mug_arena")

from mug_arena import PLAYER, SPIKE, parts

from examples.arena.spike import SpikeArena, SpikeDuel, spike_render, spike_scene
from mug.game.surface import Surface

STILL = {
    "forward": 0, "left": 0, "turn": 0.0, "aim": 0.0, "jump": 0, "fire": 0, "use": 0,
}  # fmt: skip
HEALTH = PLAYER.index("health")


class Shown:
    """What ``render`` reads."""

    def __init__(self, env: Any, info: Any) -> None:
        self.info = {**info, "scene": spike_scene(env)}


def words(env: Any, info: Any) -> list[str]:
    """Draw a frame, and return all the text in it."""
    surface = Surface()
    drawn: list[str] = []
    text, label = surface.text, surface.label
    surface.text = lambda **more: (drawn.append(more["text"]), text(**more))[1]  # type: ignore[method-assign]
    surface.label = lambda name, word, **more: (  # type: ignore[method-assign]
        drawn.append(word), label(name, word, **more)
    )[1]  # fmt: skip
    client_only(surface)
    spike_render(surface, Shown(env, info))
    return drawn


def client_only(surface: Any) -> None:
    """A 3D command works only in a browser. Here it is not kept."""
    surface._solid = lambda *_, **__: None


@pytest.fixture
def game() -> SpikeArena:
    made = SpikeArena()
    made.reset()
    return made


def put(env: Any, player: int, at: Any) -> None:
    parts(env.match.state, 4)[0][player, :3] = at


def kill(env: Any, *players: int) -> None:
    parts(env.match.state, 4)[0][list(players), HEALTH] = 0


def test_a_person_plants_with_e_and_wins_when_the_spike_goes_off(game: Any) -> None:
    info = {"player": 0}
    assert "YOU ATTACK" in words(game, info)
    put(game, 0, game.match.rules.land.middles[1])
    kill(game, 1, 3)
    # The blue soldier is far away, and has a wall in front of it.
    use = STILL | {"use": 1}
    heard: set[str] = set()
    for _ in range(3):
        game.step(STILL)
    assert "Hold E to plant" in words(game, info)
    for frame in range(250):
        put(game, 2, game.match.rules.land.map["spawns"][1])
        game.step(use)
        heard |= {one[0] for one in game.match.noises}
        if frame == 100:
            assert "PLANTING" in words(game, info)
    spike = game.match.spike()
    assert spike["planted"] == 1 and {"key", "planted", "beep"} <= heard
    assert "A" not in words(game, info) or "PROTECT" in words(game, info)
    rewards, beeps = 0.0, []
    for _ in range(45 * 60):
        put(game, 2, game.match.rules.land.map["spawns"][1])
        _, reward, over, _, _ = game.step(STILL)
        assert not over
        rewards += reward
        beeps += [one[-1] for one in game.match.noises if one[0] == "beep"]
        if reward:
            break
    assert rewards == 1 and game.match.score == [1, 0]
    assert any(one[0] == "boom" for one in game.match.noises)
    assert "The spike went off" in words(game, info)
    # It beeps faster at the end.
    beeps = sorted(set(beeps))
    assert beeps[1] - beeps[0] >= 60 and beeps[-1] - beeps[-2] < 10


def test_a_match_has_four_rounds_and_the_sides_change_after_two() -> None:
    env = SpikeDuel()
    _, infos = env.reset()
    sides, rewards, frames = [], {"red": 0.0, "blue": 0.0}, 0
    actions = {agent: STILL for agent in env.possible_agents}
    while env.agents:
        if not sides or sides[-1][0] != env.match.round:
            sides.append((env.match.round, infos["red"]["player"]))
            # The person "blue" loses each round.
            loser = infos["blue"]["player"]
            env.step(actions)
            kill(env, loser, loser + 1)
        _, paid, _, cut, infos = env.step(actions)
        rewards = {agent: rewards[agent] + paid[agent] for agent in rewards}
        assert not any(cut.values())
        words(env, infos["blue"])
        frames += 1
    assert sides == [(0, 0), (1, 0), (2, 2), (3, 2)]
    assert rewards == {"red": 4, "blue": -4} and env.match.score == [4, 0]
    assert frames < 4 * 300
    assert "YOU LOSE  0 : 4" in words(env, infos["blue"])


def test_a_round_can_be_taken_back_into_the_round_before() -> None:
    """A late action can arrive after the next round began."""
    env = SpikeDuel()
    env.reset()
    actions = {agent: STILL for agent in env.possible_agents}
    env.match.round = 1
    env.step(actions)
    kill(env, 2, 3)
    for _ in range(200):
        env.step(actions)
    kept = env.get_state()
    kept = {**kept, "state": kept["state"].copy(), "score": list(kept["score"])}
    for _ in range(100):
        env.step(actions)
    assert env.match.round == 2 and env.match.people == [2, 0]
    late = env.match.state.copy()
    env.set_state(kept)
    assert env.match.round == 1 and env.match.people == [0, 2]
    for _ in range(100):
        env.step(actions)
    assert env.match.round == 2 and (env.match.state == late).all()


def test_the_scripted_players_go_to_both_sites() -> None:
    """The person does nothing while defending, and the red players plant."""
    planted = {}
    for number in (0, 1):
        env = SpikeArena()
        env.reset()
        env.match.first_people = [2]
        env.match.round = number
        env.match.take_sides()
        for _ in range(60 * 60):
            env.step(STILL)
            players = parts(env.match.state, 4)[0]
            players[2:, HEALTH] = 1e6  # nobody wins by a fight
            players[:2, HEALTH] = 1e6
            spike = env.match.spike()
            if spike["planted"]:
                sites = env.match.rules.land.middles
                away = [
                    (x - spike["x"]) ** 2 + (y - spike["y"]) ** 2 for x, y, _ in sites
                ]
                planted[number] = away.index(min(away))
                break
    assert planted == {0: 0, 1: 1}


def test_a_defender_is_not_told_where_the_spike_is(game: Any) -> None:
    game.step(STILL)
    parts(game.match.state, 4)[2][SPIKE.index("carrier")] = -1  # it lies far away
    put(game, 0, game.match.rules.land.middles[0])
    put(game, 1, game.match.rules.land.middles[0])
    game.step(STILL)
    assert "SPIKE" in words(game, {"player": 0})
    assert "SPIKE" not in words(game, {"player": 2})


def test_a_person_who_is_down_sees_the_medic_defuse(game: Any) -> None:
    site = game.match.rules.land.middles[0]
    put(game, 3, site)
    kill(game, 0, 2)
    parts(game.match.state, 4)[2][:] = [-1, *site, 1, -1, 0]
    game.match.state[-1] = 40
    for _ in range(60):
        game.step(STILL)
    assert game.match.spike()["user"] == 3
    drawn = words(game, {"player": 2})
    assert "DEFUSING" in drawn and "Hold E to defuse" not in drawn
    # The other team is not told.
    assert "DEFUSING" not in words(game, {"player": 0})


def test_a_soldier_that_a_charged_medic_protects_has_a_bubble(game: Any) -> None:
    site = game.match.rules.land.middles[0]
    put(game, 0, site)
    put(game, 1, (site[0] + 60, site[1], site[2]))
    medic = parts(game.match.state, 4)[0][1]
    medic[PLAYER.index("heading")] = 3.14  # it looks at the soldier
    medic[PLAYER.index("uber")] = 8
    game.step(STILL)
    game.step(STILL)
    assert [one["safe"] for one in spike_scene(game)["players"]] == [
        True, True, False, False,
    ]  # fmt: skip
