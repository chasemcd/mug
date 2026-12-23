"""The rules of the arena, for Python on a server and in a browser.

The arena has two games: control points, and plant and defuse with a spike.

The rules are the arena's own C code. ``study.py`` makes a game for a person from them.
"""

from __future__ import annotations

import ctypes
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np

HERE = Path(__file__).resolve().parent
STEP_SECONDS = 0.015
# The numbers of a command, a player, a rocket, a point and the
# spike, in the order of `arena.h`.
COMMAND = ["forward", "left", "turn", "aim", "jump", "fire", "special"]
PLAYER = [
    "x",
    "y",
    "z",
    "rise",
    "push_x",
    "push_y",
    "heading",
    "pitch",
    "health",
    "respawn",
    "cooldown",
    "clip",
    "reload",
    "charge",
    "uber",
    "healing",
]
ROCKET = ["x", "y", "z", "vx", "vy", "vz", "live"]
POINT = ["owner", "capping", "progress"]
THROW = ["x", "y", "z", "vx", "vy", "vz", "stage", "seconds"]
READY, FLYING, OPEN, SPENT = range(4)  # the stages of a throw
ABILITIES = ["smoke", "grenade", "flash"]  # each player throws each of them one time
# What each player of a game with a spike has besides. ``hit`` is what the last shot of
# the rifle did.
GEAR = ["blind", "aid", "spread", "shot_x", "shot_y", "shot_z", "hit"]
MISS, BODY, HEAD = range(3)
SPIKE = ["carrier", "x", "y", "z", "planted", "user", "progress"]
CLIP = 25  # rounds in a rifle
ROCKETS, POINTS = 4, 5  # rockets of a player, and control points


class Land:
    """One map: a grid of cells, each with the height of its floor. ``zones`` are the
    places to take or to plant in: x and y low, x and y high, height low and high.
    ``middles`` has a place in each zone where a player can stand."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.map = dict(np.load(HERE / f"{name}.npz"))
        self.floor = np.ascontiguousarray(self.map["floor"], np.float32)
        self.origin = [float(one) for one in self.map["origin"]]
        self.cell = float(self.map["cell"])
        zones = self.map["sites" if "sites" in self.map else "points"]
        self.zones = [[float(one) for one in zone] for zone in zones]
        self.middles = [self._middle(zone) for zone in self.zones]

    def place(self, x: float, y: float, z: float = 0) -> tuple[float, float, float]:
        """Return a place of the arena in cells, which is what a screen uses."""
        left, low = self.origin
        return (x - left) / self.cell, (y - low) / self.cell, z / self.cell

    def height(self, x: float, y: float) -> float:
        """Return the height of the ground at a place. All is in cells. A wall is
        very high."""
        rows, columns = self.floor.shape
        row = min(max(math.floor(y), 0), rows - 1)
        column = min(max(math.floor(x), 0), columns - 1)
        return float(self.floor[row, column]) / self.cell

    def _middle(self, zone: list[float]) -> tuple[float, float, float]:
        """Return a place in a zone where a player can stand and use the zone: x, y
        and the height of the floor. A part of a zone can be above a lower street,
        which does not count."""
        rows, columns = np.indices(self.floor.shape)
        x = self.origin[0] + (columns + 0.5) * self.cell
        y = self.origin[1] + (rows + 0.5) * self.cell
        left, low, right, high, bottom, top = zone
        counts = (x >= left) & (x <= right) & (y >= low) & (y <= high)
        counts &= (self.floor >= bottom - 8) & (self.floor <= top)
        # Near the middle of the zone, with ground that counts on each side.
        around = np.pad(counts, 1).astype(int)
        near = sum(
            np.roll(around, (i, j), (0, 1)) for i in (-1, 0, 1) for j in (-1, 0, 1)
        )
        away = np.hypot(x - (left + right) / 2, y - (low + high) / 2) / self.cell
        score = np.where(counts, 5 * near[1:-1, 1:-1] - away, -np.inf)
        best = np.unravel_index(score.argmax(), score.shape)
        return float(x[best]), float(y[best]), float(self.floor[best])


class _Setup(ctypes.Structure):
    _fields_ = (
        ("floor", ctypes.c_void_p),
        ("meta", ctypes.c_void_p),
        ("flow", ctypes.c_void_p),
        ("rows", ctypes.c_int32),
        ("columns", ctypes.c_int32),
        ("players", ctypes.c_int32),
        ("soldiers", ctypes.c_int32),
        ("mode", ctypes.c_int32),
        ("max_seconds", ctypes.c_float),
    )


# The map of each game, and the parts of the map file that the C code gets, in order.
POINTS_MAP, SPIKE_MAP = "cp_sunshine", "pd_split"
POINTS_NUMBERS = ("origin", "cell", "points", "capture_seconds", "spawns")
SPIKE_NUMBERS = ("origin", "cell", "sites", "spawns", "places")


class Rules:
    """The rules for one size of team. A state is one array of numbers, and
    ``parts`` gives its players and rockets, and its points or its spike.

    With ``spike=True`` the game is plant and defuse, and ``seconds`` is the time to
    plant. All its players are the same: they have a rifle, heal and throw. Without it,
    the game has control points."""

    def __init__(
        self,
        soldiers: int = 1,
        medics: int = 1,
        seconds: float = 600,
        spike: bool = False,
    ) -> None:
        name = "arena_wasm.so" if sys.platform == "emscripten" else "arena_native.lib"
        self.c = ctypes.CDLL(str(HERE / name))
        self.players = 2 * (soldiers + medics)
        if not 1 <= soldiers + medics <= 6:
            raise ValueError("a team has 1 to 6 players")
        self.mode = int(spike)
        self.land = Land(SPIKE_MAP if spike else POINTS_MAP)
        self._kept: list[Any] = []  # the C code reads these arrays

        def setup(change: Any) -> _Setup:
            given = {name: change(name, one) for name, one in self.land.map.items()}
            numbers = SPIKE_NUMBERS if spike else POINTS_NUMBERS
            meta = np.concatenate([given[name].reshape(-1) for name in numbers])
            meta = meta.astype(np.float32)
            flow = np.ascontiguousarray(given["flow"], np.int8)
            if len(meta) != self.c.arena_meta_dim(self.mode):
                raise RuntimeError("the map and the rules are of two versions")
            self._kept += [meta, flow]
            return _Setup(
                self.land.floor.ctypes.data,
                meta.ctypes.data,
                flow.ctypes.data,
                *self.land.floor.shape,
                self.players,
                soldiers,
                self.mode,
                seconds,
            )

        self.setup = setup(lambda name, one: one)
        # Scripted players go to the first site of the map. Here the second one is
        # first, for them only.
        order = [1, 0, *range(2, len(self.land.map["flow"]))]
        self.other_setup = setup(
            lambda name, one: (
                one[order[: len(one)]] if name in ("sites", "places", "flow") else one
            )
        )

    def _call(self, name: str, *arrays: Any, setup: Any = None) -> Any:
        places = [ctypes.c_void_p(array.ctypes.data) for array in arrays]
        call = getattr(self.c, name)
        # WebAssembly checks this: only the step returns a number.
        call.restype = ctypes.c_int if name == "arena_step" else None
        return call(ctypes.byref(setup or self.setup), *places)

    def start(self) -> Any:
        """Return the state at the start of a round."""
        state = np.zeros(self.c.arena_state_dim(self.players, self.mode), np.float32)
        self._call("arena_start", state)
        return state

    def step(self, state: Any, commands: Any) -> int:
        """Play one step (``STEP_SECONDS``) and change ``state``. Return the team that
        won (0 red, 1 blue), or -1."""
        return int(self._call("arena_step", state, commands))

    def scripted(self, state: Any, other_site: bool = False) -> Any:
        """Return the commands of the scripted players: one row for each player. With
        a spike, the attackers bring it to site A, and more of the defenders wait there.
        With ``other_site=True`` it is site B."""
        commands = np.zeros((self.players, len(COMMAND)), np.float32)
        setup = self.other_setup if other_site else self.setup
        self._call("arena_script", state, commands, setup=setup)
        return commands

    def observed(self, state: Any) -> Any:
        """Return what each player sees, one row for each: the numbers that the
        arena gives to its trained players."""
        size = self.c.arena_obs_dim(self.players, self.mode)
        seen = np.zeros((self.players, size), np.float32)
        self._call("arena_observe", state, seen)
        return seen


def parts(state: Any, players: int) -> tuple[Any, Any, Any]:
    """Return the players, the rockets and the points of a state, one row for each. A
    game with a spike has no rockets, and the numbers of the spike (``SPIKE``) in the
    place of the points. A change to a row changes the state."""
    first = players * len(PLAYER)
    second = first + players * ROCKETS * len(ROCKET)
    rows = state[:first].reshape(players, len(PLAYER))
    if len(state) - 1 - second != POINTS * len(POINT):
        return rows, state[:0].reshape(0, len(ROCKET)), state[-1 - len(SPIKE) : -1]
    rockets = state[first:second].reshape(players * ROCKETS, len(ROCKET))
    return rows, rockets, state[second:-1].reshape(POINTS, len(POINT))


def abilities(state: Any, players: int) -> tuple[Any, Any]:
    """Return what the players of a game with a spike threw, one row for each player and
    each of ``ABILITIES``, and one row of ``GEAR`` for each player."""
    first = players * len(PLAYER)
    second = first + players * len(ABILITIES) * len(THROW)
    throws = state[first:second].reshape(players * len(ABILITIES), len(THROW))
    return throws, state[second : second + players * len(GEAR)].reshape(players, -1)
