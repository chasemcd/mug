"""The arena example: its model files, and its game when the package is built.

These modules use ASD-STE100 Simplified Technical English.
"""

from __future__ import annotations

import itertools
import json
import math
import struct
from pathlib import Path
from typing import Any

import pytest

from examples.arena.art import people
from mug.game.browser_mesh import (
    browser_mesh_manifest,
    joined_capture,
    mesh_run_config,
)
from mug.game.browser_mesh_driver import boot_mesh_driver
from mug.mounts import peer_game_for

STILL = {"forward": 0, "left": 0, "turn": 0.0, "aim": 0.0, "jump": 0, "fire": 0}


def test_a_player_model_has_its_animations_and_whole_numbers(tmp_path: Path) -> None:
    path = tmp_path / "legs.glb"
    people.legs("red", False).save(path)
    data = path.read_bytes()
    magic, version, size, long = struct.unpack("<4I", data[:16])
    assert (magic, version, size) == (0x46546C67, 2, len(data))
    told = json.loads(data[20 : 20 + long])
    assert {one["name"] for one in told["animations"]} == {"idle", "run", "jump"}
    # Each block of numbers is inside the file, and starts where a reader needs it.
    room = told["buffers"][0]["byteLength"]
    for view in told["bufferViews"]:
        assert view["byteOffset"] % 4 == 0
        assert view["byteOffset"] + view["byteLength"] <= room


@pytest.fixture
def match() -> Any:
    pytest.importorskip("mug_arena")
    from examples.arena.study import Arena

    made = Arena()
    made.reset()
    return made


def test_the_arena_gets_each_turn_and_each_short_click(match: Any) -> None:
    from examples.arena.study import scene

    start = scene(match)["players"][0]["view"]
    for frame in range(18):  # 18 frames are 20 steps of the arena
        match.step({**STILL, "turn": 0.01, "fire": int(frame == 1)})
        yaw = scene(match)["players"][0]["view"]
        assert yaw == pytest.approx(start + 0.01 * (frame + 1), abs=1e-5)
    assert match.match.steps == 20
    assert scene(match)["players"][0]["clip"] == 3


def test_a_team_that_takes_all_the_points_wins(match: Any) -> None:
    over = False
    # The person does nothing, so the blue players win. The match shows it, then ends.
    for _ in range(match.max_steps):
        _, reward, over, cut, _ = match.step(STILL)
        if reward:
            assert reward == -1 and not over
        if over or cut:
            break
    assert over and match.match.winner == 1


def test_a_person_on_the_plate_of_a_point_takes_it(match: Any) -> None:
    from mug_arena import parts

    for number, before in ((2, 1), (3, 2), (4, 3)):
        match.reset()
        players, _, points = parts(match.match.state, 4)
        points[:, 0] = [0 if one <= before else 1 for one in range(5)]
        players[1:, 8], players[1:, 9] = 0, 1000  # the others are dead
        players[0, :3] = match.match.rules.land.middles[number]
        match.step(STILL)
        for _ in range(8):
            match.step(STILL)
        assert points[number, 1] == 0 and points[number, 2] > 0


@pytest.mark.parametrize(
    ("game", "people"), [("arena", 2), ("spike", 2), ("spike", 10)]
)
def test_people_play_one_match_with_late_messages(game: str, people: int) -> None:
    """The program that the browsers get, played by peers whose messages need 5
    frames. All turn, walk and shoot, and all must have the same match."""
    pytest.importorskip("mug_arena")
    from examples.arena.spike import spike_study
    from examples.arena.study import arena_study

    study = arena_study(two_people=True) if game == "arena" else spike_study(people)
    plays = study.game_activities[game]
    spec = peer_game_for(plays)
    manifest = browser_mesh_manifest(spec)
    handles = [f"handle_{letter}" for letter in "abcdefghij"[:people]]
    peers: dict[str, Any] = {}
    for me in handles:
        others = tuple(one for one in handles if one != me)
        program: dict[str, Any] = {}
        exec(manifest["source_bundle"], program)
        config = mesh_run_config(
            manifest,
            local_peer_handle=me,
            peer_handles=others,
            room_handle="room",
            negotiation_generation=1,
            seed=0,
        )
        config["max_steps"] = 400
        made = boot_mesh_driver(
            json.dumps(config), program["make_replica"], program["draw"], program["act"]
        )
        peers[me] = (made, program["act"], others)
    late: list[tuple[int, str, str, str]] = []
    parts: list[str] = []
    for frame in range(1000):
        for due, sender, to, text in [one for one in late if one[0] <= frame]:
            peers[to][0].receive(sender, text)
            late.remove((due, sender, to, text))
        for number, (me, (driver, act, others)) in enumerate(peers.items()):
            keys = ["w"] if (frame // (40 + 9 * number)) % 2 else ["d", " "]
            if driver.waits():
                texts = driver.linger()
            else:
                turn, shoots = (frame * 7 + number) % 23 - 11, frame % 50 < 5
                texts = driver.tick(
                    act(keys, turn, 1, shoots, False), act(keys, 0, 0, shoots, False)
                )
            late += [(frame + 5, me, to, text) for to in others for text in texts]
        part = peers["handle_a"][0].next_part()
        parts += [part] if part else []
        if all(driver.ready_to_finalize() for driver, _, _ in peers.values()):
            break
    drivers = [peers[handle][0] for handle in handles]
    first, second = drivers[:2]
    for driver in drivers:
        driver.finalize()
        assert driver.rollback_count() > 10 and driver.disputed_frames() == []
        assert driver.max_rollback_depth() <= 15
        # Each person sees the match from their own eyes.
        assert any(one["op"] == "eyes" for one in driver.commands())
    assert all(one.frame_hashes() == first.frame_hashes() for one in drivers)
    assert first.frame_count() == 400
    assert first.commands() != second.commands()
    # The parts that the server got while the match went on, and the rest.
    while (part := first.next_part(final=True)) is not None:
        parts.append(part)
    assert len(parts) == 2
    whole = json.loads(joined_capture(parts))
    assert whole["frames"] == first.capture_payload()["frames"]
    turns = [frame["actions"]["handle_a"]["turn"] for frame in whole["frames"]]
    assert len(set(turns)) > 10


def test_a_player_who_dies_falls_apart_into_bricks_that_stay_on_the_ground() -> None:
    from examples.arena.study import fallen_bricks

    def floor(x: float, y: float) -> float:
        return 1e6 if x > 11 else 2.0  # a wall one step to the east

    bricks: list[Any] = []
    for age in range(0, 151, 10):
        bricks = fallen_bricks(floor, [10.0, 10.0, 2.0, 2, age])
        for _, (x, _, z), _, _ in bricks:
            assert x <= 11 and 2.0 <= z < 8
    # At the end each brick lies flat, and they are not all in one place.
    turns = [pitch % math.pi for _, _, _, pitch in bricks]
    assert turns == pytest.approx([0] * len(bricks), abs=1e-6)
    assert min(at[0] for _, at, _, _ in bricks) < 8
    assert {color for color, _, _, _ in bricks} == {"blue", "skin", "dark"}


def test_a_shot_and_a_death_are_heard_one_time_each(match: Any) -> None:
    from mug_arena import parts

    from examples.arena.study import scene

    heard: dict[str, str] = {}
    for frame in range(60):
        match.step({**STILL, "fire": int(frame == 1)})
        heard |= {number: name for number, name, _, _ in scene(match)["noises"]}
    assert list(heard.values()).count("shot") == 1
    walked = {number: name for number, name in heard.items() if number.endswith("-0")}
    assert not [one for one in walked.values() if one.startswith(("step", "jump"))]
    # Three seconds of walking with one jump.
    walked.clear()
    for frame in range(180):
        match.step({**STILL, "forward": 1, "jump": int(frame == 60)})
        noises = scene(match)["noises"]
        walked |= {one: name for one, name, _, _ in noises if one.endswith("-0")}
    names = list(walked.values())
    assert names.count("jump") == names.count("land") == 1
    steps = [int(name[4:]) for name in names if name.startswith("step")]
    assert len(steps) >= 4
    assert all(b == (a + 1) % 6 for a, b in itertools.pairwise(steps))
    # Between the jump and the landing there is no step.
    assert names[names.index("jump") + 1] == "land"
    # The person stands in a rocket of the other team, with little health left.
    players, rockets, _ = parts(match.match.state, 4)
    players[0, 8] = 1
    rockets[8] = [*players[0, :3], 1, 0, 0, 1]
    seen: dict[str, Any] = {}
    for _ in range(20):
        match.step(STILL)
        seen = scene(match)
        heard |= {number: name for number, name, _, _ in seen["noises"]}
    assert list(heard.values()).count("bricks") == 1
    assert [number for number, _, _ in seen["deaths"]] == [0]


def test_healing_is_heard_only_when_it_gives_health(match: Any) -> None:
    from mug_arena import PLAYER, parts

    healing, health = PLAYER.index("healing"), PLAYER.index("health")

    def heard_in(frames: int) -> int:
        names: set[Any] = set()
        held = False
        for _ in range(frames):
            match.step(STILL)
            players = parts(match.match.state, 4)[0]
            held |= players[1, healing] == 0
            names |= {
                (name, when)
                for name, who, *_, when in match.match.noises
                if name.startswith("heal") and who == 1
            }
        assert held  # the ray of the medic is on the person in both cases
        return len(names)

    assert heard_in(60) == 0
    parts(match.match.state, 4)[0][0, health] = 100
    # It is heard all the time that the health goes up, and then it stops.
    assert heard_in(240) >= 4
    heard_in(60)
    assert parts(match.match.state, 4)[0][0, health] == 200
    assert heard_in(60) == 0


def test_nobody_goes_through_a_wall(match: Any) -> None:
    from mug_arena import parts

    from examples.arena.study import out_of_walls, scene

    land = match.match.rules.land

    # A thin wall: one wall cell with floor of nearly the same height on both sides.
    ground = land.floor
    row, column = next(
        (r, c)
        for r in range(ground.shape[0])
        for c in range(1, ground.shape[1] - 1)
        if ground[r, c] > 1e8 > ground[r, c - 1]
        and abs(ground[r, c - 1] - ground[r, c + 1]) < 30
    )
    players = parts(match.match.state, 4)[0]
    before = players.copy()
    before[0, :3] = [
        land.origin[0] + (column - 0.2) * land.cell,
        land.origin[1] + (row + 0.5) * land.cell,
        ground[row, column - 1],
    ]
    now = before.copy()
    now[0, 0] += 1.4 * land.cell  # a blast threw the player to the other side
    match.match.stop_at_walls(before, now)
    assert now[0, 0] == before[0, 0]

    # Nobody looks from inside a wall or from a place that touches it, also when they
    # run along a wall and into a corner.
    for frame in range(600):
        match.step(STILL | {"forward": 1, "left": 1, "turn": 0.01 * (frame % 90 < 30)})
        if parts(match.match.state, 4)[0][0, 8] <= 0:
            continue
        x, y, z = scene(match)["players"][0]["at"]
        for turn in range(8):
            east, north = 0.1 * math.cos(turn), 0.1 * math.sin(turn)
            assert land.height(x + east, y + north) < z + 1.36
    # A place that is a little inside a wall comes out of it.
    x, y, z = float(column) + 0.1, row + 0.5, ground[row, column - 1] / land.cell
    assert out_of_walls(land.height, x, y, z, 0.2)[0] == pytest.approx(
        column - 0.2, abs=1e-5
    )


def test_each_rocket_ends_in_a_blast(match: Any) -> None:
    from mug_arena import parts

    ends = blasts = 0
    flew: set[int] = set()
    for frame in range(1200):
        # Look down, and fire at the ground from many heights.
        aim = {5: -0.5, 400: 0.2, 800: 0.15}.get(frame, 0.0)
        match.step({**STILL, "fire": 1, "aim": aim, "jump": int(frame % 70 == 0)})
        rockets = parts(match.match.state, 4)[1][:4]
        flies = {n for n in range(4) if rockets[n, 6] > 0}
        ends += len(flew - flies)
        flew = flies
        blasts += sum(
            name == "blast" and who < 4 and when == match.match.time
            for name, who, *_, when in match.match.noises
        )
    assert blasts >= ends > 5


def test_a_soldier_that_a_charged_medic_protects_has_a_bubble(match: Any) -> None:
    from mug_arena import PLAYER, parts

    from examples.arena.study import scene

    players = parts(match.match.state, 4)[0]
    site = match.match.rules.land.middles[0]
    players[0, :3] = site
    players[1, :3] = (site[0] + 60, site[1], site[2])
    players[1, PLAYER.index("heading")] = 3.14  # the medic looks at the soldier
    players[1, PLAYER.index("uber")] = 8
    match.step(STILL)
    match.step(STILL)
    assert [one["safe"] for one in scene(match)["players"]] == [
        True, True, False, False,
    ]  # fmt: skip
