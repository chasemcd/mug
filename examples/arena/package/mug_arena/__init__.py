"""The rules of the control point arena, for Python on a server and in a browser.

The rules are the arena's own C code. ``study.py`` makes a game for a person from them.
"""

from __future__ import annotations

import ctypes
import sys
from pathlib import Path
from typing import Any

import numpy as np

HERE = Path(__file__).resolve().parent
STEP_SECONDS = 0.06
# The numbers of a command, a player, a rocket and a point, in the order of `arena.h`.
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
ROCKETS, POINTS = 4, 5  # rockets of a player, and control points

MAP = dict(np.load(HERE / "map.npz"))
ORIGIN = [float(one) for one in MAP["origin"]]
CELL = float(MAP["cell"])
# The capture zone of each point: x and y low, x and y high, height low and high.
ZONES = [[float(one) for one in zone] for zone in MAP["points"]]


def _middle(zone: list[float]) -> tuple[float, float, float]:
    """Return a place in a zone where a player can stand and take the point: x, y and
    the height of the floor. A part of a zone can be above a lower street, which does
    not count."""
    floor = MAP["floor"]
    rows, columns = np.indices(floor.shape)
    x, y = ORIGIN[0] + (columns + 0.5) * CELL, ORIGIN[1] + (rows + 0.5) * CELL
    left, low, right, high, bottom, top = zone
    counts = (x >= left) & (x <= right) & (y >= low) & (y <= high)
    counts &= (floor >= bottom - 8) & (floor <= top)
    # Near the middle of the zone, with ground that counts on each side.
    around = np.pad(counts, 1).astype(int)
    near = sum(np.roll(around, (i, j), (0, 1)) for i in (-1, 0, 1) for j in (-1, 0, 1))
    away = np.hypot(x - (left + right) / 2, y - (low + high) / 2) / CELL
    score = np.where(counts, 5 * near[1:-1, 1:-1] - away, -np.inf)
    best = np.unravel_index(score.argmax(), score.shape)
    return float(x[best]), float(y[best]), float(floor[best])


MIDDLES = [_middle(zone) for zone in ZONES]


class _Setup(ctypes.Structure):
    _fields_ = (
        ("floor", ctypes.c_void_p),
        ("meta", ctypes.c_void_p),
        ("flow", ctypes.c_void_p),
        ("rows", ctypes.c_int32),
        ("columns", ctypes.c_int32),
        ("players", ctypes.c_int32),
        ("soldiers", ctypes.c_int32),
        ("max_seconds", ctypes.c_float),
    )


class Rules:
    """The rules for one size of team. A state is one array of numbers, and
    ``parts`` gives its players, rockets, points and clock."""

    def __init__(
        self, soldiers: int = 1, medics: int = 1, seconds: float = 600
    ) -> None:
        name = "arena_wasm.so" if sys.platform == "emscripten" else "arena_native.lib"
        self.c = ctypes.CDLL(str(HERE / name))
        self.players = 2 * (soldiers + medics)
        if not 1 <= soldiers + medics <= 6:
            raise ValueError("a team has 1 to 6 players")
        self.floor = np.ascontiguousarray(MAP["floor"], np.float32)
        self.flow = np.ascontiguousarray(MAP["flow"], np.int8)
        parts = ["origin", "cell", "points", "capture_seconds", "spawns"]
        self.meta = np.concatenate([MAP[part].reshape(-1) for part in parts])
        self.meta = self.meta.astype(np.float32)
        if len(self.meta) != self.c.arena_meta_dim():
            raise RuntimeError("the map and the rules are of two versions: build again")
        rows, columns = self.floor.shape
        self.setup = _Setup(
            self.floor.ctypes.data,
            self.meta.ctypes.data,
            self.flow.ctypes.data,
            rows,
            columns,
            self.players,
            soldiers,
            seconds,
        )

    def _call(self, name: str, *arrays: Any) -> Any:
        places = [ctypes.c_void_p(array.ctypes.data) for array in arrays]
        call = getattr(self.c, name)
        # WebAssembly checks this: only the step returns a number.
        call.restype = ctypes.c_int if name == "arena_step" else None
        return call(ctypes.byref(self.setup), *places)

    def start(self) -> Any:
        """Return the state at the start of a round."""
        state = np.zeros(self.c.arena_state_dim(self.players), np.float32)
        self._call("arena_start", state)
        return state

    def step(self, state: Any, commands: Any) -> int:
        """Play one step (0.06 seconds) and change ``state``. Return the team that
        won (0 red, 1 blue), or -1."""
        return int(self._call("arena_step", state, commands))

    def scripted(self, state: Any) -> Any:
        """Return the commands of the scripted players: one row for each player."""
        commands = np.zeros((self.players, len(COMMAND)), np.float32)
        self._call("arena_script", state, commands)
        return commands

    def observed(self, state: Any) -> Any:
        """Return what each player sees, one row for each: the numbers that the
        arena gives to its trained players."""
        seen = np.zeros((self.players, self.c.arena_obs_dim(self.players)), np.float32)
        self._call("arena_observe", state, seen)
        return seen


def parts(state: Any, players: int) -> tuple[Any, Any, Any]:
    """Return the players, the rockets and the points of a state, one row for each.
    A change to a row changes the state."""
    first = players * len(PLAYER)
    second = first + players * ROCKETS * len(ROCKET)
    third = second + POINTS * len(POINT)
    return (
        state[:first].reshape(players, len(PLAYER)),
        state[first:second].reshape(players * ROCKETS, len(ROCKET)),
        state[second:third].reshape(POINTS, len(POINT)),
    )
