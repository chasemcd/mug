"""The control point arena in the browser: one person or two, and scripted players.

Two teams play on the floor plan of a real Team Fortress 2 map. A team has a soldier,
who fires rockets, and a medic, who heals. One person is the red soldier. In a duel, a
second person is the blue soldier, and their two browsers play the match together. The
rules are the arena's own C code, compiled to WebAssembly.

The arena is not public, so its package is not here. Build it one time, then run the
study, from the top folder of the repository::

    examples/arena/build.sh path/to/experimentation/arena
    uv run python -m examples.arena.study        # one person
    uv run python -m examples.arena.study duel   # two people, in two browsers
"""

from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Any, ClassVar

import gymnasium
from gymnasium import spaces
from pettingzoo import ParallelEnv

from mug import Choice, Form, Game, Human, Page, Study
from mug.content.assets import Asset

INSTRUCTIONS = """
# Take the control points

{who} There are five points in a line, and a team wins when it has all
five.

- Move the **mouse** to look around.
- **W**, **A**, **S** and **D** walk. **Space** jumps.
- The **left mouse button** fires a rocket. You have four, and they load again.
  A rocket also hurts near its blast, so aim at the feet.
- Follow the sign **CAPTURE** or **ATTACK**, and stand on its yellow ground to
  take it.
  Protect the point with the sign **DEFEND**.
- **Esc** gives the mouse pointer back. Click the picture to play on.

The match is five minutes.
"""

ALONE = """You are the **red soldier**. Your medic follows you and heals you. Two
blue players play against you."""
TOGETHER = """You play against **another person**. One of you is the red soldier and one
is the blue soldier: the colour in the lower right corner is yours. A medic of your team
follows you and heals you. The match starts when the other person is here. Then **click
the picture**, so that the mouse belongs to the game."""

# How far one pixel of mouse movement turns the view, in radians.
SENSITIVITY = 0.002
# Players 0 and 1 are the red soldier and the red medic. 2 and 3 are the blue ones.
RED, BLUE, NOBODY = "#b8383b", "#5885a2", "#d9d2c0"
TEAMS = ("red", "blue")
WAIST = 0.8  # the height where the body of a player stands on its legs
STRIDE = 1.5  # how far a player goes in one step, in cells
HEAL_EVERY = 48  # frames between two sounds of healing. Each is on for 100 frames


def out_of_walls(
    floor: Any, x: float, y: float, z: float, room: float, step: float = 0
) -> tuple[float, float, float]:
    """Return the nearest place, in cells, that is ``room`` away from each wall. In the
    rules a player can touch a wall, and a rocket can cut the corner of one. On the
    screen the person would then look through the wall. Ground that is at most ``step``
    higher than the place is not a wall. ``floor(x, y)`` is the height of the ground."""
    row, column = math.floor(y), math.floor(x)

    def wall(up: int, right: int) -> float:
        """Return how much of a wall a cell is: 1, or less for a low step."""
        high = floor(column + right + 0.5, row + up + 0.5) - z - step
        return min(1.0, max(0.0, high / 0.6))

    sides = ((0, -1), (0, 1), (-1, 0), (1, 0))
    if wall(0, 0) == 1:  # a little inside: go to the nearest side that is open
        gaps = (x - column, column + 1 - x, y - row, row + 1 - y)
        ways = [
            (gap, *side)
            for gap, side in zip(gaps, sides, strict=True)
            if not wall(*side)
        ]
        if not ways:
            return x, y, z
        _, up, right = min(ways)
        x = column + (right + 1) / 2 + 1e-6 * right if right else x
        y = row + (up + 1) / 2 + 1e-6 * up if up else y
        row, column = row + up, column + right
    x = max(x, column + room * wall(0, -1))
    x = min(x, column + 1 - room * wall(0, 1))
    y = max(y, row + room * wall(-1, 0))
    y = min(y, row + 1 - room * wall(1, 0))
    for up in (-1, 1):
        for right in (-1, 1):
            east, north = x - column - (right + 1) / 2, y - row - (up + 1) / 2
            away = math.sqrt(east * east + north * north)
            if 0 < away < room:
                push = (room * wall(up, right) - away) / away
                x, y = x + east * max(0.0, push), y + north * max(0.0, push)
    return x, y, z


PEOPLE = ("red", "blue")  # the agents of the two people in a duel
SOLDIER = {"red": 0, "blue": 2}  # which player of the arena each of them is


class Match:
    """One match, for one person or for two. The scripted players of the arena play
    the others.

    The screen shows 60 frames in one second, and the arena counts time in steps of its
    own (``STEP_SECONDS``). The view of a person turns on every frame, and the arena
    gets the sum of the turns on its next step. ``scene`` moves everything smoothly
    from one step of the arena to the next.
    """

    length = 5 * 60 * 60  # five minutes
    teams = 2  # players of one team
    after_win = 180  # frames that show who won
    medics = True  # whether the second player of each team is a medic
    # Everything that changes in a match, so a frame can be played again.
    CHANGES = (
        "state", "before", "time", "steps", "hit", "hurt", "turn", "aim", "jump",
        "fire", "winner", "won_at", "blasts", "deaths", "noises",
        "walked", "healed",
    )  # fmt: skip

    def __init__(self, people: list[int]) -> None:
        from mug_arena import STEP_SECONDS

        self.rules = self.make_rules()
        self.people = people  # which player of the arena each person is
        self.frames = STEP_SECONDS * 60  # how many frames one step takes
        self.start()

    def make_rules(self) -> Any:
        from mug_arena import Rules

        return Rules(soldiers=1, medics=1)

    def scripted(self) -> Any:
        """Return the commands of the scripted players."""
        return self.rules.scripted(self.state)

    def start(self) -> None:
        self.state = self.rules.start()
        self.before = self.state.copy()
        self.time = self.steps = 0
        # One value for each person. Turn and aim are what the arena did not get yet.
        self.hit, self.hurt = [0 for _ in self.people], [0 for _ in self.people]
        self.turn, self.aim = [0.0 for _ in self.people], [0.0 for _ in self.people]
        self.jump, self.fire = [0 for _ in self.people], [0 for _ in self.people]
        self.winner, self.won_at = -1, 0
        self.blasts: list[list[float]] = []  # x, y, height, age in frames
        self.deaths: list[list[float]] = []  # x, y, height, player, age in frames
        # What was heard: the sound, who made it, who hears it (-1 is everybody),
        # x, y, height, and the time.
        self.noises: list[list[Any]] = []
        self.walked = [0.0] * 2 * self.teams  # how far each player walked, in cells
        self.healed = (
            [-HEAL_EVERY] * 2 * self.teams
        )  # when each player was last heard to heal

    def kept(self) -> dict[str, Any]:
        return {name: getattr(self, name) for name in self.CHANGES}

    def go_back(self, kept: dict[str, Any]) -> None:
        for name in self.CHANGES:
            setattr(self, name, kept[name])

    def play(self, actions: list[Any]) -> None:
        """Play one frame with the action of each person."""
        self.time += 1
        self.blasts = [[*at, age + 1] for *at, age in self.blasts if age < 32]
        self.deaths = [[*one, age + 1] for *one, age in self.deaths if age < 180]
        self.noises = [one for one in self.noises if self.time - one[-1] < 30]
        for who, action in enumerate(actions):
            self.hit[who] = max(0, self.hit[who] - 1)
            self.hurt[who] = max(0, self.hurt[who] - 1)
            self.turn[who] += action["turn"]
            self.aim[who] += action["aim"]
            # A click that is shorter than a step of the arena still counts.
            self.jump[who] |= int(action["jump"])
            self.fire[who] |= int(action["fire"])
        while self.winner < 0 and self.time / self.frames >= self.steps + 1:
            self.steps += 1
            self.play_step(actions)
            if self.winner >= 0:
                self.won_at = self.time

    def play_step(self, actions: list[Any]) -> None:
        """Play one step of the arena."""
        from mug_arena import PLAYER, parts

        commands = self.scripted()
        for who, action in enumerate(actions):
            commands[self.people[who]] = [
                action["forward"], action["left"], self.turn[who], self.aim[who],
                self.jump[who], self.fire[who], action.get("use", 0),
            ]  # fmt: skip
            self.turn[who] = self.aim[who] = 0.0
            self.jump[who] = self.fire[who] = 0
        self.before = self.state.copy()
        self.winner = self.rules.step(self.state, commands)
        old_players, old_rockets, old_goals = parts(self.before, 2 * self.teams)
        players, rockets, goals = parts(self.state, 2 * self.teams)
        self.stop_at_walls(old_players, players)
        self.happened(old_players.tolist(), players.tolist())
        self.goals_changed(old_goals.tolist(), goals.tolist())
        lost = (old_players - players)[:, PLAYER.index("health")].tolist()
        for who, player in enumerate(self.people):
            if lost[player] > 0:
                self.hurt[who] = 20
                self.noise("hurt", player, hears=player)
            self.show_hit(who, player, lost)
            if self.winner >= 0:
                won = self.winner == player // self.teams
                self.noise("win" if won else "lose", player, hears=player)
        for number, (old, new) in enumerate(zip(old_rockets, rockets, strict=True)):
            # The arena leaves a rocket that exploded at the place of its blast. It can
            # be where it was before. A new rocket can also explode in its first step.
            if new[6] == 0 and (old[6] > 0 or tuple(new[:3]) != tuple(old[:3])):
                self.blasts.append([*new[:3].tolist(), 0])
                self.noise("blast", number, new[:3].tolist())

    def show_hit(self, who: int, player: int, lost: list[float]) -> None:
        """Remember that a person hurt somebody. ``lost`` is the health that each
        player lost in this step."""
        other = 2 - player // 2 * 2  # the soldier of the other team
        if max(lost[other : other + 2]) > 0:  # a medic hurts nobody
            self.hit[who] = 12
            self.noise("hit", player, hears=player)

    def goals_changed(self, before: list[Any], now: list[Any]) -> None:
        """Remember what happened to the points."""
        for number, (old, new) in enumerate(zip(before, now, strict=True)):
            if new[0] != old[0]:
                self.noise("capture", number)

    def stop_at_walls(self, before: Any, now: Any) -> None:
        """Stop a player that a blast threw through a wall. The arena looks only at the
        end of a step, and a fast player can pass a thin wall in one step."""
        from mug_arena import PLAYER

        land, health = self.rules.land, PLAYER.index("health")
        for old, new in zip(before, now, strict=True):
            far = max(abs(new[0] - old[0]), abs(new[1] - old[1]))
            if far <= land.cell or old[health] <= 0 or new[health] <= 0:
                continue
            # The arena moves a player along x, and then along y.
            for axis in (0, 1):
                for part in range(1, 8):
                    at = [float(new[0]), float(old[1])] if axis else old[:2].tolist()
                    at[axis] += float(new[axis] - old[axis]) * part / 8
                    high = land.height(*land.place(*at)[:2]) * land.cell
                    if high > max(old[2], new[2]) + 36:
                        new[axis], new[4 + axis] = old[axis], 0
                        break

    def happened(self, before: list[Any], now: list[Any]) -> None:
        """Remember what the players did that makes a sound, and who died."""
        from mug_arena import PLAYER

        land = self.rules.land
        health, clip = PLAYER.index("health"), PLAYER.index("clip")
        rise, healing = PLAYER.index("rise"), PLAYER.index("healing")

        def stands(one: list[Any]) -> bool:
            x, y, z = land.place(*one[:3])
            return bool(z <= land.height(x, y))

        for number, (old, new) in enumerate(zip(before, now, strict=True)):
            if old[health] <= 0:
                if new[health] > 0:
                    self.noise("back", number, new[:3])
                continue
            if new[health] > 0:
                # A step needs the ground: in the air a player can have no rise too.
                stood, now_stands = stands(old), stands(new)
                if stood and new[rise] > 0:
                    self.noise("jump", number, new[:3])
                elif not stood and now_stands and old[rise] < -100:
                    self.noise("land", number, new[:3])
                elif stood and now_stands:
                    east, north = new[0] - old[0], new[1] - old[1]
                    far = self.walked[number]
                    far += math.sqrt(east * east + north * north) / land.cell
                    if int(far / STRIDE) > int(self.walked[number] / STRIDE):
                        self.noise(f"step{int(far / STRIDE) % 6}", number, new[:3])
                    self.walked[number] = far
                # The ray of a medic is always on. It heals only a player that is hurt.
                mate = int(new[healing])
                works = mate >= 0 and now[mate][health] > before[mate][health] > 0
                if works and self.time - self.healed[number] >= HEAL_EVERY:
                    self.healed[number] = self.time
                    part = self.time // HEAL_EVERY % 4
                    self.noise(f"heal{part}", number, now[mate][:3])
            if new[health] <= 0:
                self.deaths.append([*old[:3], number, 0])
                self.noise("bricks", number, old[:3])
            elif new[clip] < old[clip]:
                self.shot(number, old, new)
            elif new[clip] > old[clip]:
                self.noise("reload", number, hears=number)

    def shot(self, number: int, old: list[Any], new: list[Any]) -> None:
        """Remember that a player fired."""
        self.noise("shot", number, old[:3])

    def noise(
        self, name: str, source: int, at: Any = (0, 0, 0), hears: int = -1
    ) -> None:
        self.noises.append([name, source, hears, *at, self.time])

    def won_now(self) -> bool:
        return self.winner >= 0 and self.time == self.won_at

    def over(self) -> bool:
        return self.winner >= 0 and self.time >= self.won_at + self.after_win


def actions_of_a_person(**more: Any) -> Any:
    one = spaces.Box(-1, 1)
    any_angle = spaces.Box(-math.inf, math.inf)
    return spaces.Dict(
        {
            "forward": one,
            "left": one,
            "turn": any_angle,
            "aim": any_angle,
            "jump": spaces.Discrete(2),
            "fire": spaces.Discrete(2),
            **more,
        }
    )


class Arena(gymnasium.Env[Any, Any]):
    """A match for one person, who is the red soldier."""

    metadata: ClassVar[dict[str, Any]] = {"render_modes": [], "render_fps": 60}

    def __init__(self) -> None:
        self.match = self.make_match([0])
        self.max_steps = self.match.length
        self.action_space = self.make_actions()
        self.observation_space = spaces.Box(-math.inf, math.inf, self.seen().shape)

    def make_match(self, people: list[int]) -> Any:
        return Match(people)

    def make_actions(self) -> Any:
        return actions_of_a_person()

    def seen(self) -> Any:
        return self.match.rules.observed(self.match.state)[self.match.people[0]]

    def reset(self, *, seed: int | None = None, options: Any = None) -> Any:
        super().reset(seed=seed)
        self.match.start()
        return self.seen(), {"player": self.match.people[0]}

    def step(self, action: Any) -> Any:
        match = self.match
        match.play([action])
        reward = 0.0
        if match.won_now():
            reward = 1.0 if match.winner == match.people[0] // match.teams else -1.0
        late = match.time >= self.max_steps
        info = {"player": match.people[0]}
        return self.seen(), reward, match.over(), late, info


class Duel(ParallelEnv[Any, Any, Any]):
    """A match for two people, one soldier on each team. ``soldiers`` says which player
    of the arena each person is. Their browsers play the match together, so the whole
    match can be kept and taken back (``get_state``)."""

    metadata: ClassVar[dict[str, Any]] = {"name": "duel", "render_fps": 60}
    soldiers: ClassVar[dict[str, int]] = SOLDIER

    def __init__(self) -> None:
        self.match = self.make_match(list(self.soldiers.values()))
        self.max_steps = self.match.length
        self.possible_agents = list(self.soldiers)
        self.agents = list(self.soldiers)

    def make_match(self, people: list[int]) -> Any:
        return Match(people)

    def action_space(self, agent: Any) -> Any:
        return actions_of_a_person()

    def observation_space(self, agent: Any) -> Any:
        return spaces.Box(-math.inf, math.inf, self.seen()[agent].shape)

    def seen(self) -> dict[Any, Any]:
        rows = self.match.rules.observed(self.match.state)
        people = zip(self.soldiers, self.match.people, strict=True)
        return {agent: rows[player] for agent, player in people}

    def infos(self) -> dict[Any, Any]:
        people = zip(self.soldiers, self.match.people, strict=True)
        return {agent: {"player": player} for agent, player in people}

    def reset(self, seed: int | None = None, options: Any = None) -> Any:
        self.match.start()
        self.agents = list(self.soldiers)
        return self.seen(), self.infos()

    def step(self, actions: Any) -> Any:
        match = self.match
        match.play([actions[agent] for agent in self.soldiers])
        rewards = dict.fromkeys(self.soldiers, 0.0)
        if match.won_now():
            rewards = {
                agent: 1.0 if player // match.teams == match.winner else -1.0
                for agent, player in zip(self.soldiers, match.people, strict=True)
            }
        over, late = match.over(), match.time >= self.max_steps
        if over or late:
            self.agents = []
        ended = dict.fromkeys(self.soldiers, over)
        cut = dict.fromkeys(self.soldiers, late)
        return self.seen(), rewards, ended, cut, self.infos()

    def get_state(self) -> dict[str, Any]:
        return {**self.match.kept(), "agents": list(self.agents)}

    def set_state(self, state: Any) -> None:
        self.match.go_back(state)
        self.agents = list(state["agents"])


def arena() -> Any:
    """Make the match for one person."""
    return Arena()


def duel() -> Any:
    """Make the match for two people."""
    return Duel()


def fallen_bricks(
    floor: Any, death: list[float], medics: bool = True, teams: int = 2
) -> list[Any]:
    """Return the bricks of a player that died: colour, place, yaw and pitch of each.

    ``floor(x, y)`` is the height of the ground. All is in cells and seconds. The
    path of a brick follows from its number, so nothing but the death is remembered.
    """
    x, y, z, number, age = death
    second = age / 60
    team = TEAMS[int(number) // teams]
    # A medic has a light coat.
    is_medic = medics and number % 2 == 1
    body = ("skin", team, "skin") if is_medic else (team, team, "skin")
    bricks = []
    for one in range(30):
        # Boots at the bottom, then the body, then the head.
        tall = 0.1 + 1.6 * one / 30
        color = "dark" if one < 7 else "skin" if one > 25 else body[one % 3]
        way = one * 2.4 + number
        east, north = math.cos(way), math.sin(way)
        fast, up = 1.2 + 0.75 * (one * 7 % 5), 2.5 + 1.1 * (one * 3 % 4)

        def flight(ground: float, up: float = up, tall: float = tall) -> float:
            """How many seconds the brick flies before it is on the ground."""
            return (up + math.sqrt(up * up + 22 * max(0, tall - ground))) / 11

        # It goes out until a wall stops it, then falls to the ground there.
        far, end = 0.0, fast * flight(0)
        while far < end and floor(
            x + (far + 0.3) * east, y + (far + 0.3) * north
        ) < z + min(0.6, tall):
            far += 0.3
        far = min(far, end)
        ground = min(0.0, floor(x + far * east, y + far * north) - z) + 0.06
        lands = flight(ground)
        if second < lands:
            high = tall + up * second - 5.5 * second * second
        else:
            # One small jump, then it lies there. At the end it goes into the ground.
            after, jump = second - lands, 0.3 * (11 * lands - up)
            high = max(ground, ground + jump * after - 5.5 * after * after)
            high -= max(0, second - 2.5) * 0.5
        out = min(fast * second, far)
        # A number of full turns, so that the brick lies flat when it lands.
        turned = min(1, second / lands) * 2 * math.pi * (1 + one % 2)
        at = (x + out * east, y + out * north, z + high)
        bricks.append((color, at, way + turned, turned))
    return bricks


def moving_things(env: Any) -> dict[str, Any]:
    """Give the players, the shots and the sounds, with places in the units of the 3D
    model (one unit is one cell of the map)."""
    from mug_arena import PLAYER, ROCKET, STEP_SECONDS, parts

    match = env.match
    land = match.rules.land
    # How far this frame is from the step before to the last step.
    share = 1.0
    if match.winner < 0 and match.frames != 1:
        share = match.time / match.frames - match.steps

    old_players, _, _ = parts(match.before, 2 * match.teams)
    now_players, now_rockets, _ = parts(match.state, 2 * match.teams)
    uber, healing = PLAYER.index("uber"), PLAYER.index("healing")
    players = []
    for old_row, row in zip(old_players.tolist(), now_players.tolist(), strict=True):
        old = dict(zip(PLAYER, old_row, strict=True))
        now = dict(zip(PLAYER, row, strict=True))
        # A player that comes back starts at a new place. It does not move there.
        part = share if old["health"] > 0 else 1.0
        at = [old[axis] + (now[axis] - old[axis]) * part for axis in "xyz"]
        turned = (now["heading"] - old["heading"] + math.pi) % (2 * math.pi) - math.pi
        now["yaw"] = old["heading"] + turned * part
        now["aim"] = old["pitch"] + (now["pitch"] - old["pitch"]) * part
        now["at"] = out_of_walls(land.height, *land.place(*at), 0.35, step=0.72)
        # The movement on the ground: which way, and how many cells in a second.
        moved = [
            (now[axis] - old[axis]) / land.cell / STEP_SECONDS * part for axis in "xy"
        ]
        now["way"], now["speed"] = math.atan2(moved[1], moved[0]), math.hypot(*moved)
        now["view"], now["view_up"] = now["yaw"], now["aim"]
        now["hit"] = now["hurt"] = 0
        now["team"] = len(players) // match.teams
        now["medic"] = match.medics and len(players) % 2 == 1
        # What is in the hands. ``swap`` goes from 1 to 0 while they take it.
        now["gun"], now["swap"] = "medic" if now["medic"] else "launcher", 0.0
        # The charge of a medic protects the medic and the player that it heals.
        now["safe"] = now["uber"] > 0 or any(
            medic[uber] > 0 and medic[healing] == len(players)
            for medic in now_players.tolist()
        )
        players.append(now)
    # The view of a person does not wait for the arena.
    for who, player in enumerate(match.people):
        me = players[player]
        alive = me["health"] > 0
        me["view"] = me["heading"] + (match.turn[who] if alive else 0)
        up = me["pitch"] + (match.aim[who] if alive else 0)
        me["view_up"] = max(-1.2, min(1.2, up))
        me["hit"], me["hurt"] = match.hit[who], match.hurt[who]

    rockets = []
    for number, row in enumerate(now_rockets.tolist()):
        one = dict(zip(ROCKET, row, strict=True))
        if one["live"]:
            back = (1 - share) * STEP_SECONDS
            at = [one[axis] - one["v" + axis] * back for axis in "xyz"]
            fast = math.hypot(one["vx"], one["vy"], one["vz"])
            way = [one["v" + axis] / fast for axis in "xyz"]
            flown = (one["live"] - fast * back) / land.cell
            x, y, z = out_of_walls(land.height, *land.place(*at), 0.15)
            z = max(z, land.height(x, y) + 0.1)
            rockets.append((number, (x, y, z), way, flown))

    return {
        "players": players,
        "deaths": [
            (
                int(number),
                age,
                fallen_bricks(
                    land.height,
                    [*land.place(*at), number, age],
                    match.medics,
                    match.teams,
                ),
            )
            for *at, number, age in match.deaths
        ],
        "noises": [
            (f"{name}-{when}-{source}", name, hears, land.place(*at))
            for name, source, hears, *at, when in match.noises
        ],
        "rockets": rockets,
        "blasts": [(*land.place(*at), age) for *at, age in match.blasts],
        "winner": match.winner,
        "time": match.time,
    }


def scene(env: Any) -> dict[str, Any]:
    """Give what the picture needs."""
    from mug_arena import parts

    land = env.match.rules.land
    return {
        **moving_things(env),
        "plates": [land.place(*middle) for middle in land.middles],
        "points": parts(env.match.state, 4)[2].tolist(),
        "left": max(0, env.max_steps - env.match.time) // 60,
    }


def controls(keys: Any, mouse: Any) -> dict[str, Any]:
    """Make the action of one frame from the keys and the mouse."""
    return {
        "forward": ("w" in keys) - ("s" in keys),
        "left": ("a" in keys) - ("d" in keys),
        "turn": -mouse.dx * SENSITIVITY,
        "aim": -mouse.dy * SENSITIVITY,
        "jump": int(" " in keys),
        "fire": int(mouse.left),
    }


def team_color(team: float) -> str:
    """Return the colour of a team: 0 is red, 1 is blue, and -1 is nobody."""
    return NOBODY if team < 0 else (BLUE if team else RED)


def goal(points: Any, team: int) -> int | None:
    """Return the point that a team can take now, or None."""
    for number, (owner, _, _) in enumerate(points):
        before = number + 1 if team else number - 1
        if owner != team and 0 <= before < 5 and points[before][0] == team:
            return number
    return None


def draw_player(surface: Any, number: int, one: Any, mate: bool, away: float) -> None:
    """Draw a player that is not the person: the legs, and the body on them. ``away``
    is how far it is from the eyes."""
    x, y, z = one["at"]
    team = TEAMS[one["team"]]
    kind = "medic" if one["medic"] else "soldier"
    body = "soldier" if one["gun"] == "launcher" else one["gun"]
    movement, legs, speed = "idle", one["yaw"], 1.0
    if one["rise"] != 0:
        movement = "jump"
    elif one["speed"] > 0.5:
        # The legs go the way that the player moves. To go back, they run backwards.
        movement, legs, speed = "run", one["way"], one["speed"] / 4.2
        if math.cos(one["way"] - one["yaw"]) < -0.1:
            legs, speed = legs + math.pi, -speed
    surface.model(
        f"legs-{number}",
        f"{kind}-legs-{team}",
        at=(x, y, z),
        yaw=legs,
        animation=movement,
        speed=speed,
    )
    surface.model(
        f"body-{number}",
        f"{body}-body-{team}",
        at=(x, y, z + WAIST),
        yaw=one["yaw"],
        pitch=one["aim"] * 0.7,
        animation=movement,
        speed=abs(speed),
    )
    if one["safe"]:
        color = team_color(one["team"])
        surface.sphere(
            f"uber-{number}", at=(x, y, z + 0.9), radius=1.1, color=color, alpha=0.4
        )
    if mate:
        name = f"{'Medic' if one['medic'] else 'Partner'}  {one['health']:.0f}"
        at = (x, y, z + 2.05)
        # Not too large when it is near.
        size = min(0.24, round(0.03 + 0.03 * away, 2))
        surface.label(f"mate-{number}", name, at=at, size=size, color="#f3e3c3")


def draw_sign(surface: Any, name: str, word: str, at: Any, me: Any, color: str) -> None:
    """Draw a word in the world. A sign that is far away is larger, so a person can
    always read it."""
    away = math.dist(at[:2], me["at"][:2])
    size = max(0.6, round(away * 0.04, 1))
    surface.label(name, word, at=at, size=size, color=color)


def draw_points(surface: Any, seen: Any, me: Any, team: int) -> None:
    """Draw each point, and a sign on the two that matter now."""
    points = seen["points"]
    attack, defend = goal(points, team), goal(points, 1 - team)
    for number, (x, y, floor) in enumerate(seen["plates"]):
        owner, capping, progress = points[number]
        color = team_color(owner)
        surface.model(f"plate-{number}", "plate", at=(x, y, floor), scale=0.8)
        surface.disc(
            f"lamp-{number}",
            at=(x, y, floor + 0.15),
            radius=1.15,
            color=color,
            glow=True,
        )
        if progress > 0:
            surface.disc(
                f"taken-{number}",
                at=(x, y, floor + 0.15),
                radius=max(0.1, round(0.92 * progress, 2)),
                color=team_color(capping),
                glow=True,
            )
        word = "ATTACK" if number == attack else "DEFEND" if number == defend else ""
        if attack == defend and number == attack:
            word = "CAPTURE"
        if not word:
            continue
        color = "#f3e3c3" if word != "DEFEND" else "#ffc04d"
        draw_sign(surface, f"sign-{number}", word, (x, y, floor + 4), me, color)


def draw_shots(surface: Any, seen: Any, player: int) -> None:
    """Draw the rockets with their smoke, the blasts, and the rays that heal."""
    for number, (x, y, z), (dx, dy, dz), flown in seen["rockets"]:
        yaw, pitch = math.atan2(dy, dx), math.atan2(dz, math.hypot(dx, dy))
        clear = 0.0
        if number // 4 == player:
            # The arena fires from the eyes. The person sees it leave the launcher.
            if flown < 1.2:
                continue
            clear = 1.2
            aside = 0.3 * max(0, 1 - flown / 14)
            x, y, z = x + aside * math.sin(yaw), y - aside * math.cos(yaw), z - aside
        team = TEAMS[number // 8]
        surface.model(
            f"rocket-{number}", f"rocket-{team}", at=(x, y, z), yaw=yaw, pitch=pitch
        )
        fire = (x - 0.32 * dx, y - 0.32 * dy, z - 0.32 * dz)
        surface.sphere(
            f"fire-{number}", at=fire, radius=0.13, color="#ffd27a", glow=True
        )
        for puff in range(1, 8):
            back = 0.3 + 0.55 * puff
            if back > flown - clear:
                break
            surface.sphere(
                f"smoke-{number}-{puff}",
                at=(x - back * dx, y - back * dy, z - back * dz + 0.02 * puff),
                radius=0.08 + 0.028 * puff,
                color="#e9e3d6",
                alpha=round(0.5 - 0.06 * puff, 2),
            )
    for number, (x, y, z, age) in enumerate(seen["blasts"]):
        if age < 7:
            surface.sphere(
                f"flash-{number}",
                at=(x, y, z),
                radius=0.5 + 0.2 * age,
                color="#fff0b8" if age < 3 else "#ffb03b",
                alpha=round(0.9 - 0.11 * age, 2),
                glow=True,
            )
        # Balls of fire that go out, and then turn into smoke.
        grown = 1 - (1 - age / 32) ** 3
        # Hot yellow, orange and dark red together. They all get darker with time.
        fire = ("#ffe08a", "#ff9a2e", "#e8641b")
        if age >= 6:
            fire = ("#ffb347", "#e8641b", "#a8431c")
        for ball in range(8):
            turn = ball * 2.4 + number
            up = 0.25 + 0.75 * (ball % 3) / 2
            surface.sphere(
                f"ball-{number}-{ball}",
                at=(
                    x + 1.5 * grown * math.cos(turn) * (1.2 - up * 0.6),
                    y + 1.5 * grown * math.sin(turn) * (1.2 - up * 0.6),
                    z + 1.3 * grown * up,
                ),
                radius=0.22 + 0.4 * grown,
                color=fire[ball % 3] if age < 13 else "#8d8478",
                alpha=round(min(1, 1.5 * (1 - age / 33)), 2),
                glow=age < 13,
            )
    for number, one in enumerate(seen["players"]):
        if one["healing"] < 0:
            continue
        mate = seen["players"][int(one["healing"])]
        x, y, z = one["at"]
        east, north = math.cos(one["yaw"]), math.sin(one["yaw"])
        start = (
            x + 0.72 * east + 0.18 * north,
            y + 0.72 * north - 0.18 * east,
            z + 0.98,
        )
        if number == player:  # from the gun that the person sees in their hands
            tip = 0.9 * math.cos(one["view_up"])
            start = (
                x + tip * math.cos(one["view"]) + 0.32 * math.sin(one["view"]),
                y + tip * math.sin(one["view"]) - 0.32 * math.cos(one["view"]),
                z + 1.0 + 0.9 * math.sin(one["view_up"]),
            )
        end = (mate["at"][0], mate["at"][1], mate["at"][2] + 0.9)
        if one["healing"] == player:
            # Stop in front of the person, and not in the eyes.
            away = math.dist(start[:2], end[:2])
            share = max(0.1, 1 - 1.1 / max(away, 0.1))
            end = tuple(a + (b - a) * share for a, b in zip(start, end, strict=True))
        color = team_color(one["team"])
        for name, width, alpha in (("ray", 0.08, 0.4), ("core", 0.025, 0.9)):
            surface.beam(
                f"{name}-{number}", start=start, end=end, width=width, color=color,
                alpha=alpha,
            )  # fmt: skip


def draw_deaths(surface: Any, seen: Any) -> None:
    """Draw the players that died: a flash, and then their bricks."""
    for number, age, bricks in seen["deaths"]:
        if age < 8:
            x, y, z = bricks[15][1]
            surface.sphere(
                f"pop-{number}",
                at=(x, y, z),
                radius=0.5 + 0.12 * age,
                color="#fff3d0",
                alpha=round(0.8 - 0.1 * age, 2),
                glow=True,
            )
        for one, (color, at, yaw, pitch) in enumerate(bricks):
            surface.model(
                f"brick-{number}-{one}", f"brick-{color}", at=at, yaw=yaw, pitch=pitch
            )


# How loud each sound is. A sound that is not in PLACED is heard the same everywhere.
# The two feet have three sounds each, so that a run is not one sound again and again.
STEPS = tuple(f"step{number}" for number in range(6))
# Four parts of one long sound. Each starts while the one before it goes away.
HEALS = tuple(f"heal{number}" for number in range(4))
VOLUMES = {
    "shot": 0.6, "blast": 1.0, "bricks": 0.9, "reload": 0.4, "hit": 0.4,
    "head": 0.7, "rifle": 0.5,
    "hurt": 0.6, "capture": 0.6, "win": 0.6, "lose": 0.6, "jump": 0.4,
    "land": 0.6, "back": 0.4, "key": 0.5, "beep": 0.7, "boom": 1.0, "planted": 0.6,
    "defused": 0.6, "throw": 0.5, "swap": 0.35, "bounce": 0.5, "smoke": 0.7,
    "flash": 0.9,
    **dict.fromkeys(STEPS, 0.4), **dict.fromkeys(HEALS, 0.4),
}  # fmt: skip
PLACED = (
    "throw", "bounce", "swap", "smoke", "flash", "shot", "rifle", "blast",
    "bricks", "jump", "land", "back", "key", "beep", "boom",
    *STEPS, *HEALS,
)  # fmt: skip


def play_noises(surface: Any, seen: Any, player: int) -> None:
    """Play what the person hears. A sound of the world comes from its place."""
    for number, name, hears, at in seen["noises"]:
        if hears in (-1, player):
            where = at if name in PLACED else None
            volume = VOLUMES[name]
            # The steps of the others are quieter, or they sound like your own.
            if name in STEPS and not number.endswith(f"-{player}"):
                volume *= 0.1
            surface.sound(number, name, at=where, volume=volume)


CREAM, INK = "#f3e3c3", "#2b2622"


def panel(surface: Any, x: float, y: float, w: float, h: float, color: str) -> None:
    """Draw a part of the display: a flat colour in a dark frame."""
    surface.rect(x=x - 0.004, y=y - 0.007, w=w + 0.008, h=h + 0.014, color=INK)
    surface.rect(x=x, y=y, w=w, h=h, color=color)
    surface.rect(x=x, y=y, w=w, h=0.008, color="#ffffff", alpha=0.25)


def cross(x: float, y: float, size: float) -> list[tuple[float, float]]:
    """Return the corners of a cross. The picture is 16 by 9."""
    arm = size * 0.36
    turns = [
        (-arm, -size),
        (arm, -size),
        (arm, -arm),
        (size, -arm),
        (size, arm),
        (arm, arm),
    ]
    turns += [
        (arm, size),
        (-arm, size),
        (-arm, arm),
        (-size, arm),
        (-size, -arm),
        (-arm, -arm),
    ]
    return [(x + a * 9 / 16, y + b) for a, b in turns]


def draw_sight(surface: Any, me: Any) -> None:
    """Draw the cross in the middle, and red edges when the person is hurt."""
    if me["hurt"]:
        # The edges of the picture are red for a moment.
        for x, y, w, h in (
            (0, 0, 0.06, 1),
            (0.94, 0, 0.06, 1),
            (0, 0, 1, 0.1),
            (0, 0.9, 1, 0.1),
        ):
            surface.rect(x=x, y=y, w=w, h=h, color="#c1121f", alpha=0.02 * me["hurt"])
    for wide, color in (
        (0.0032, INK),
        (0.0016, "#ffd166" if me["hit"] else "#ffffff"),
    ):
        tall = wide * 16 / 9
        surface.rect(
            x=0.5 - 0.011, y=0.5 - tall / 2, w=0.022, h=tall, color=color, alpha=0.85
        )
        surface.rect(
            x=0.5 - wide / 2, y=0.5 - 0.02, w=wide, h=0.04, color=color, alpha=0.85
        )
    if me["hit"]:
        surface.text(text="HIT", x=0.515, y=0.475, font_size=18, color="#ffd166")


def draw_clock(surface: Any, left: int) -> None:
    """Draw the seconds that are left."""
    panel(surface, 0.455, 0.025, 0.09, 0.062, "#5b4a3c")
    clock = f"{left // 60}:{left % 60:02d}"
    surface.text(text=clock, x=0.476, y=0.069, font_size=25, color=CREAM)


def draw_health(surface: Any, me: Any, full: float) -> None:
    """Draw the health of the person. ``full`` is the most that they can have."""
    health = math.ceil(me["health"])
    surface.polygon(points=cross(0.075, 0.885, 0.092), color=INK)
    surface.polygon(points=cross(0.075, 0.885, 0.082), color="#8b8171")
    if health > 0:
        color = "#d8392b" if health < 70 else CREAM
        surface.polygon(
            points=cross(0.075, 0.885, 0.026 + 0.056 * health / full), color=color
        )
    shift = 0.0085 * len(str(health))
    surface.text(text=str(health), x=0.075 - shift, y=0.9, font_size=27, color=INK)


def draw_body(surface: Any, me: Any, player: int) -> None:
    """Draw the health of the person, and the rockets in the launcher."""
    draw_health(surface, me, 200)
    panel(surface, 0.83, 0.86, 0.14, 0.09, team_color(player // 2))
    surface.text(text=f"{me['clip']:.0f}", x=0.845, y=0.93, font_size=44, color=CREAM)
    for number in range(4):
        color = CREAM if number < me["clip"] else INK
        surface.rect(x=0.885 + 0.019 * number, y=0.885, w=0.011, h=0.045, color=color)


def draw_message(surface: Any, message: str, color: str) -> None:
    """Draw a large message."""
    panel(surface, 0.34, 0.3, 0.32, 0.11, color)
    at = 0.5 - 0.0078 * len(message)
    surface.text(text=message, x=at, y=0.373, font_size=32, color=CREAM)


def draw_status(surface: Any, seen: Any, player: int) -> None:
    """Draw everything that is on top of the world."""
    me = seen["players"][player]
    draw_sight(surface, me)
    draw_clock(surface, seen["left"])
    for number, (owner, capping, progress) in enumerate(seen["points"]):
        x = 0.382 + 0.049 * number
        panel(surface, x, 0.9, 0.04, 0.068, team_color(owner))
        if progress > 0:
            high = 0.068 * progress
            surface.rect(x=x, y=0.968 - high, w=0.04, h=high, color=team_color(capping))
        color = INK if owner < 0 else CREAM
        surface.text(
            text=str(number + 1), x=x + 0.0145, y=0.945, font_size=20, color=color
        )

    draw_body(surface, me, player)
    if seen["winner"] >= 0:
        message = "RED TEAM WINS" if seen["winner"] == 0 else "BLUE TEAM WINS"
        draw_message(surface, message, RED if seen["winner"] == 0 else BLUE)
    elif me["health"] <= 0:
        draw_message(surface, f"You are back in {math.ceil(me['respawn'])}", RED)


def draw_world(
    surface: Any, seen: Any, player: int, land: str, watched: int, hands: bool = True
) -> None:
    """Draw the town, the players, the shots and the sounds. The camera is in the eyes
    of the player ``watched``. ``hands=False`` leaves out the launcher."""
    me = seen["players"][watched]
    x, y, z = me["at"]
    yaw, pitch = me["view"], me["view_up"]
    # A low warm sun, and a blue light from the sky in the shadows.
    surface.sky("#dfe3dc", fog=520)
    surface.daylight("day", strength=1.7, color="#bfd0ee")
    surface.sun(
        "sun",
        toward=(0.55, 0.42, -1),
        strength=3.2,
        color="#ffe3b5",
        shadows=True,
        reach=36,
    )
    surface.model("map", f"map-{land}", at=(0, 0, 0))
    for number, one in enumerate(seen["players"]):
        # A mate that stands in the same place would hide everything.
        away = math.dist(one["at"], me["at"])
        if number != watched and one["health"] > 0 and away >= 0.6:
            draw_player(surface, number, one, one["team"] == me["team"], away)
    draw_deaths(surface, seen)
    draw_shots(surface, seen, player)
    play_noises(surface, seen, player)
    if me["health"] > 0:
        eyes = (x, y, z + 68 / 50)
        surface.eyes(at=eyes, yaw=yaw, pitch=pitch)
        if not hands or watched != player:
            return
        # The launcher moves a little when the person walks, and jumps back at a shot.
        walks = min(1, me["speed"] / 4) if me["rise"] == 0 else 0
        # It is small and near the eyes. That looks the same as large and far away, and
        # so it does not go into a wall in front of the person.
        small = 0.25
        sway = small * 0.012 * walks * math.sin(seen["time"] * 0.17)
        kick = max(0, me["cooldown"] - 0.5) / 0.3
        if me["gun"] == "rifle":
            kick = 0.25 * me["cooldown"] / 0.1
        kick *= small * 0.14
        flat, up = math.cos(pitch), math.sin(pitch)
        hands = (
            x - kick * flat * math.cos(yaw) + sway * math.sin(yaw),
            y - kick * flat * math.sin(yaw) - sway * math.cos(yaw),
            eyes[2] - kick * up - abs(sway) - small * 0.6 * me["swap"],
        )
        gun = "" if me["gun"] == "launcher" else me["gun"] + "-"
        surface.model(
            "hands",
            f"hands-{gun}{TEAMS[me['team']]}",
            at=hands,
            yaw=yaw,
            pitch=pitch + 0.25 * kick / small,
            scale=small,
        )
    else:
        surface.eyes(at=(x, y, z + 5), yaw=yaw, pitch=-1.2)


def render(surface: Any, step: Any) -> None:
    """Draw the match through the eyes of the person."""
    seen, player = step.info["scene"], step.info["player"]
    draw_world(surface, seen, player, "cp_sunshine", watched=player)
    draw_points(surface, seen, seen["players"][player], player // 2)
    draw_status(surface, seen, player)


DIST = Path(__file__).resolve().parent / "dist"
PACKAGE = DIST / "mug_arena-0.1.0-py3-none-any.whl"


def files_for(land: str) -> list[Asset]:
    """Return the models, pictures and sounds of a game on one map."""
    from examples.arena.art import people

    if not PACKAGE.exists():
        raise FileNotFoundError(f"{PACKAGE} is missing: run examples/arena/build.sh")
    # The bricks are quick to make, so they are new at each start.
    people.bricks(DIST)
    files = [*DIST.glob("*.glb"), *(DIST.parent / "sounds").glob("*.mp3")]
    files = [one for one in files if not one.stem.startswith("map-")]
    files += [DIST / f"map-{land}.glb", DIST / f"plan-{land}.png"]
    return [Asset(one.stem, str(one)) for one in sorted(files)]


def arena_study(two_people: bool = False) -> Study:
    """Return the ordered activities one participant walks through."""
    return Study(
        Form(
            "consent",
            Choice(
                "agree",
                "I have read the information sheet and agree to take part.",
                ["yes", "no"],
            ),
        ),
        Page(
            "instructions", INSTRUCTIONS.format(who=TOGETHER if two_people else ALONE)
        ),
        Game(
            "arena",
            duel if two_people else arena,
            client_side=True,
            seats={agent: Human() for agent in (PEOPLE if two_people else ["agent"])},
            controls=controls,
            scene=scene,
            render=render,
            assets=files_for("cp_sunshine"),
            packages=[str(PACKAGE)],
            size=(1120, 630),
            start_button=not two_people,  # two people start at the same time
        ),
        Page("debrief", "# Thank you\n\nThat is the end of the study."),
    )


if __name__ == "__main__":
    arena_study(two_people="duel" in sys.argv[1:]).run()
