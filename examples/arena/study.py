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


def place(x: float, y: float, z: float = 0) -> tuple[float, float, float]:
    """Return a place of the arena in cells, which is what the screen uses."""
    from mug_arena import CELL, ORIGIN

    return (x - ORIGIN[0]) / CELL, (y - ORIGIN[1]) / CELL, z / CELL


def floor_at(x: float, y: float) -> float:
    """Return the height of the ground at a place, in cells. A wall is very high."""
    from mug_arena import CELL, MAP

    ground = MAP["floor"]
    rows, columns = ground.shape
    row = min(max(math.floor(y), 0), rows - 1)
    column = min(max(math.floor(x), 0), columns - 1)
    return float(ground[row, column]) / CELL


def out_of_walls(
    x: float, y: float, z: float, room: float, step: float = 0
) -> tuple[float, float, float]:
    """Return the nearest place, in cells, that is ``room`` away from each wall. In the
    rules a player can touch a wall, and a rocket can cut the corner of one. On the
    screen the person would then look through the wall. Ground that is at most ``step``
    higher than the place is not a wall."""
    row, column = math.floor(y), math.floor(x)

    def wall(up: int, right: int) -> float:
        """Return how much of a wall a cell is: 1, or less for a low step."""
        high = floor_at(column + right + 0.5, row + up + 0.5) - z - step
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
    after_win = 180  # frames that show who won
    # Everything that changes in a match, so a frame can be played again.
    CHANGES = (
        "state", "before", "time", "steps", "hit", "hurt", "turn", "aim", "jump",
        "fire", "winner", "won_at", "blasts", "deaths", "noises",
        "walked", "healed",
    )  # fmt: skip

    def __init__(self, people: list[int]) -> None:
        from mug_arena import STEP_SECONDS, Rules

        self.rules = Rules(soldiers=1, medics=1)
        self.people = people
        self.frames = STEP_SECONDS * 60  # how many frames one step takes
        self.start()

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
        self.walked = [0.0] * 4  # how far each player walked, in cells
        self.healed = [-HEAL_EVERY] * 4  # when each player was last heard to heal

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

        commands = self.rules.scripted(self.state)
        for who, action in enumerate(actions):
            commands[self.people[who]] = [
                action["forward"], action["left"], self.turn[who], self.aim[who],
                self.jump[who], self.fire[who], 0,
            ]  # fmt: skip
            self.turn[who] = self.aim[who] = 0.0
            self.jump[who] = self.fire[who] = 0
        self.before = self.state.copy()
        self.winner = self.rules.step(self.state, commands)
        old_players, old_rockets, _ = parts(self.before, 4)
        players, rockets, _ = parts(self.state, 4)
        self.stop_at_walls(old_players, players)
        self.happened(old_players.tolist(), players.tolist())
        points_before, points = parts(self.before, 4)[2], parts(self.state, 4)[2]
        for number, (old, new) in enumerate(zip(points_before, points, strict=True)):
            if new[0] != old[0]:
                self.noise("capture", number)
        lost = (old_players - players)[:, PLAYER.index("health")].tolist()
        for who, player in enumerate(self.people):
            if lost[player] > 0:
                self.hurt[who] = 20
                self.noise("hurt", player, hears=player)
            other = 2 - player // 2 * 2  # the soldier of the other team
            if max(lost[other : other + 2]) > 0:  # a medic hurts nobody
                self.hit[who] = 12
                self.noise("hit", player, hears=player)
            if self.winner >= 0:
                won = self.winner == player // 2
                self.noise("win" if won else "lose", player, hears=player)
        for number, (old, new) in enumerate(zip(old_rockets, rockets, strict=True)):
            # The arena leaves a rocket that exploded at the place of its blast. It can
            # be where it was before. A new rocket can also explode in its first step.
            if new[6] == 0 and (old[6] > 0 or tuple(new[:3]) != tuple(old[:3])):
                self.blasts.append([*new[:3].tolist(), 0])
                self.noise("blast", number, new[:3].tolist())

    def stop_at_walls(self, before: Any, now: Any) -> None:
        """Stop a player that a blast threw through a wall. The arena looks only at the
        end of a step, and a fast player can pass a thin wall in one step."""
        from mug_arena import CELL, PLAYER

        health = PLAYER.index("health")
        for old, new in zip(before, now, strict=True):
            far = max(abs(new[0] - old[0]), abs(new[1] - old[1]))
            if far <= CELL or old[health] <= 0 or new[health] <= 0:
                continue
            # The arena moves a player along x, and then along y.
            for axis in (0, 1):
                for part in range(1, 8):
                    at = [float(new[0]), float(old[1])] if axis else old[:2].tolist()
                    at[axis] += float(new[axis] - old[axis]) * part / 8
                    if floor_at(*place(*at)[:2]) * CELL > max(old[2], new[2]) + 36:
                        new[axis], new[4 + axis] = old[axis], 0
                        break

    def happened(self, before: list[Any], now: list[Any]) -> None:
        """Remember what the players did that makes a sound, and who died."""
        from mug_arena import CELL, PLAYER

        health, clip = PLAYER.index("health"), PLAYER.index("clip")
        rise, healing = PLAYER.index("rise"), PLAYER.index("healing")

        def stands(one: list[Any]) -> bool:
            return bool(one[2] / CELL <= floor_at(*place(one[0], one[1])[:2]))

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
                    far += math.sqrt(east * east + north * north) / CELL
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
                self.noise("shot", number, old[:3])
            elif new[clip] > old[clip]:
                self.noise("reload", number, hears=number)

    def noise(
        self, name: str, source: int, at: Any = (0, 0, 0), hears: int = -1
    ) -> None:
        self.noises.append([name, source, hears, *at, self.time])

    def won_now(self) -> bool:
        return self.winner >= 0 and self.time == self.won_at

    def over(self) -> bool:
        return self.winner >= 0 and self.time >= self.won_at + self.after_win


def actions_of_a_person() -> Any:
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
        }
    )


class Arena(gymnasium.Env[Any, Any]):
    """A match for one person, who is the red soldier."""

    metadata: ClassVar[dict[str, Any]] = {"render_modes": [], "render_fps": 60}

    def __init__(self) -> None:
        self.match = Match([0])
        self.max_steps = self.match.length
        self.action_space = actions_of_a_person()
        self.observation_space = spaces.Box(-math.inf, math.inf, self.seen().shape)

    def seen(self) -> Any:
        return self.match.rules.observed(self.match.state)[0]

    def reset(self, *, seed: int | None = None, options: Any = None) -> Any:
        super().reset(seed=seed)
        self.match.start()
        return self.seen(), {"player": 0}

    def step(self, action: Any) -> Any:
        match = self.match
        match.play([action])
        reward = (1.0 if match.winner == 0 else -1.0) if match.won_now() else 0.0
        late = match.time >= self.max_steps
        return self.seen(), reward, match.over(), late, {"player": 0}


class Duel(ParallelEnv[Any, Any, Any]):
    """A match for two people, one soldier on each team. Their browsers play it
    together, so the whole match can be kept and taken back (``get_state``)."""

    metadata: ClassVar[dict[str, Any]] = {"name": "duel", "render_fps": 60}

    def __init__(self) -> None:
        self.match = Match([SOLDIER[agent] for agent in PEOPLE])
        self.max_steps = self.match.length
        self.possible_agents = list(PEOPLE)
        self.agents = list(PEOPLE)

    def action_space(self, agent: Any) -> Any:
        return actions_of_a_person()

    def observation_space(self, agent: Any) -> Any:
        return spaces.Box(-math.inf, math.inf, self.seen()[agent].shape)

    def seen(self) -> dict[Any, Any]:
        rows = self.match.rules.observed(self.match.state)
        return {agent: rows[SOLDIER[agent]] for agent in PEOPLE}

    def infos(self) -> dict[Any, Any]:
        return {agent: {"player": SOLDIER[agent]} for agent in PEOPLE}

    def reset(self, seed: int | None = None, options: Any = None) -> Any:
        self.match.start()
        self.agents = list(PEOPLE)
        return self.seen(), self.infos()

    def step(self, actions: Any) -> Any:
        match = self.match
        match.play([actions[agent] for agent in PEOPLE])
        rewards = dict.fromkeys(PEOPLE, 0.0)
        if match.won_now():
            rewards = {
                agent: 1.0 if team == match.winner else -1.0
                for team, agent in enumerate(PEOPLE)
            }
        over, late = match.over(), match.time >= self.max_steps
        if over or late:
            self.agents = []
        ended, cut = dict.fromkeys(PEOPLE, over), dict.fromkeys(PEOPLE, late)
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


def fallen_bricks(floor: Any, death: list[float]) -> list[Any]:
    """Return the bricks of a player that died: colour, place, yaw and pitch of each.

    ``floor(x, y)`` is the height of the ground. All is in cells and seconds. The
    path of a brick follows from its number, so nothing but the death is remembered.
    """
    x, y, z, number, age = death
    second = age / 60
    team = TEAMS[int(number) // 2]
    # A medic has a light coat.
    body = ("skin", team, "skin") if number % 2 else (team, team, "skin")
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


def scene(env: Any) -> dict[str, Any]:
    """Give what the picture needs, with places in the units of the 3D model (one
    unit is one cell of the map)."""
    from mug_arena import CELL, PLAYER, ROCKET, STEP_SECONDS, parts

    match = env.match
    # How far this frame is from the step before to the last step.
    share = 1.0
    if match.winner < 0 and match.frames > 1:
        share = match.time / match.frames - match.steps

    old_players, _, _ = parts(match.before, 4)
    now_players, now_rockets, now_points = parts(match.state, 4)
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
        now["at"] = out_of_walls(*place(*at), 0.35, step=0.72)
        # The movement on the ground: which way, and how many cells in a second.
        moved = [(now[axis] - old[axis]) / CELL / STEP_SECONDS * part for axis in "xy"]
        now["way"], now["speed"] = math.atan2(moved[1], moved[0]), math.hypot(*moved)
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
            flown = (one["live"] - fast * back) / CELL
            rockets.append((number, place(*at), way, flown))

    return {
        "players": players,
        "deaths": [
            (int(number), age, fallen_bricks(floor_at, [*place(*at), number, age]))
            for *at, number, age in match.deaths
        ],
        "noises": [
            (f"{name}-{when}-{source}", name, hears, place(*at))
            for name, source, hears, *at, when in match.noises
        ],
        "rockets": rockets,
        "blasts": [(*place(*at), age) for *at, age in match.blasts],
        "points": now_points.tolist(),
        "left": max(0, env.max_steps - match.time) // 60,
        "winner": match.winner,
        "time": match.time,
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


def draw_player(surface: Any, number: int, one: Any, mate: bool) -> None:
    """Draw a player that is not the person: the legs, and the body on them."""
    x, y, z = one["at"]
    team = TEAMS[number // 2]
    kind = "medic" if number % 2 else "soldier"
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
        f"{kind}-body-{team}",
        at=(x, y, z + WAIST),
        yaw=one["yaw"],
        pitch=one["aim"] * 0.7,
        animation=movement,
        speed=abs(speed),
    )
    if one["uber"] > 0:
        color = team_color(number // 2)
        surface.sphere(
            f"uber-{number}", at=(x, y, z + 0.9), radius=1.1, color=color, alpha=0.4
        )
    if mate:
        name = f"Medic  {one['health']:.0f}"
        surface.label("mate", name, at=(x, y, z + 2.05), size=0.24, color="#f3e3c3")


def draw_points(surface: Any, points: Any, me: Any, team: int) -> None:
    """Draw each point, and a sign on the two that matter now."""
    from mug_arena import CELL, MIDDLES, ORIGIN

    attack, defend = goal(points, team), goal(points, 1 - team)
    for number, (x, y, floor) in enumerate(MIDDLES):
        owner, capping, progress = points[number]
        x, y, floor = (x - ORIGIN[0]) / CELL, (y - ORIGIN[1]) / CELL, floor / CELL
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
        away = math.dist((x, y), me["at"][:2])
        # A sign that is far away is larger, so a person can always read it.
        surface.label(
            f"sign-{number}",
            word,
            at=(x, y, floor + 4),
            size=max(0.6, round(away * 0.04, 1)),
            color="#f3e3c3" if word != "DEFEND" else "#ffc04d",
        )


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
        x, y, z = out_of_walls(x, y, z, 0.15)
        z = max(z, floor_at(x, y) + 0.1)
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
        end = (mate["at"][0], mate["at"][1], mate["at"][2] + 0.9)
        if one["healing"] == player:
            # Stop in front of the person, and not in the eyes.
            away = math.dist(start[:2], end[:2])
            share = max(0.1, 1 - 1.1 / max(away, 0.1))
            end = tuple(a + (b - a) * share for a, b in zip(start, end, strict=True))
        color = team_color(number // 2)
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
    "hurt": 0.6, "capture": 0.6, "win": 0.6, "lose": 0.6, "jump": 0.4,
    "land": 0.6, "back": 0.4, **dict.fromkeys(STEPS, 0.4), **dict.fromkeys(HEALS, 0.4),
}  # fmt: skip
PLACED = ("shot", "blast", "bricks", "jump", "land", "back", *STEPS, *HEALS)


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


def draw_status(surface: Any, seen: Any, player: int) -> None:
    """Draw the cross, the points, the health and the rockets on top of the world."""
    me, left = seen["players"][player], seen["left"]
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

    # The clock.
    panel(surface, 0.455, 0.025, 0.09, 0.062, "#5b4a3c")
    clock = f"{left // 60}:{left % 60:02d}"
    surface.text(text=clock, x=0.476, y=0.069, font_size=25, color=CREAM)

    # The five points.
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

    # The health.
    health = math.ceil(me["health"])
    surface.polygon(points=cross(0.075, 0.885, 0.092), color=INK)
    surface.polygon(points=cross(0.075, 0.885, 0.082), color="#8b8171")
    if health > 0:
        color = "#d8392b" if health < 70 else CREAM
        surface.polygon(
            points=cross(0.075, 0.885, 0.026 + 0.056 * health / 200), color=color
        )
    shift = 0.0085 * len(str(health))
    surface.text(text=str(health), x=0.075 - shift, y=0.9, font_size=27, color=INK)

    # The launcher: the rockets in it.
    panel(surface, 0.83, 0.86, 0.14, 0.09, team_color(player // 2))
    surface.text(text=f"{me['clip']:.0f}", x=0.845, y=0.93, font_size=44, color=CREAM)
    for number in range(4):
        color = CREAM if number < me["clip"] else INK
        surface.rect(x=0.885 + 0.019 * number, y=0.885, w=0.011, h=0.045, color=color)

    message = ""
    if seen["winner"] >= 0:
        message = "RED TEAM WINS" if seen["winner"] == 0 else "BLUE TEAM WINS"
    elif health <= 0:
        message = f"You are back in {math.ceil(me['respawn'])}"
    if message:
        color = RED if seen["winner"] < 1 else BLUE
        panel(surface, 0.34, 0.3, 0.32, 0.11, color)
        surface.text(
            text=message,
            x=0.5 - 0.0078 * len(message),
            y=0.373,
            font_size=32,
            color=CREAM,
        )


def render(surface: Any, step: Any) -> None:
    """Draw the match through the eyes of the person."""
    seen = step.info["scene"]
    player = step.info["player"]
    me = seen["players"][player]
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
    surface.model("map", "map", at=(0, 0, 0))
    draw_points(surface, seen["points"], me, player // 2)
    for number, one in enumerate(seen["players"]):
        # A mate that stands in the same place would hide everything.
        near = math.dist(one["at"], me["at"]) < 0.6
        if number != player and one["health"] > 0 and not near:
            draw_player(surface, number, one, number // 2 == player // 2)
    draw_deaths(surface, seen)
    draw_shots(surface, seen, player)
    play_noises(surface, seen, player)
    if me["health"] > 0:
        eyes = (x, y, z + 68 / 50)
        surface.eyes(at=eyes, yaw=yaw, pitch=pitch)
        # The launcher moves a little when the person walks, and jumps back at a shot.
        walks = min(1, me["speed"] / 4) if me["rise"] == 0 else 0
        # It is small and near the eyes. That looks the same as large and far away, and
        # so it does not go into a wall in front of the person.
        small = 0.25
        sway = small * 0.012 * walks * math.sin(seen["time"] * 0.17)
        kick = small * 0.14 * max(0, me["cooldown"] - 0.5) / 0.3
        flat, up = math.cos(pitch), math.sin(pitch)
        hands = (
            x - kick * flat * math.cos(yaw) + sway * math.sin(yaw),
            y - kick * flat * math.sin(yaw) - sway * math.cos(yaw),
            eyes[2] - kick * up - abs(sway),
        )
        surface.model(
            "hands",
            f"hands-{TEAMS[player // 2]}",
            at=hands,
            yaw=yaw,
            pitch=pitch + 0.25 * kick / small,
            scale=small,
        )
    else:
        surface.eyes(at=(x, y, z + 5), yaw=yaw, pitch=-1.2)
    draw_status(surface, seen, player)


def arena_study(two_people: bool = False) -> Study:
    """Return the ordered activities one participant walks through."""
    from examples.arena.art import people

    built = Path(__file__).resolve().parent / "dist"
    package = built / "mug_arena-0.1.0-py3-none-any.whl"
    if not package.exists():
        raise FileNotFoundError(f"{package} is missing: run examples/arena/build.sh")
    # The bricks are quick to make, so they are new at each start.
    people.bricks(built)
    files = sorted([*built.glob("*.glb"), *(built.parent / "sounds").glob("*.mp3")])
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
            assets=[Asset(one.stem, str(one)) for one in files],
            packages=[str(package)],
            size=(1120, 630),
            start_button=not two_people,  # two people start at the same time
        ),
        Page("debrief", "# Thank you\n\nThat is the end of the study."),
    )


if __name__ == "__main__":
    arena_study(two_people="duel" in sys.argv[1:]).run()
