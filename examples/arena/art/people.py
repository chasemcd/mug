"""The soldier, the medic, and the things that they use.

A player is two models: the legs, which run, and the body, which looks up and down.
The body has its joint at the waist. Everything looks along the x axis, and one unit is
one cell of the map (a player is about 1.7 units high).
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import numpy as np

from examples.arena.art.models import Model, box, flat, rgb, tube

TEAMS = {"red": "#b8383b", "blue": "#4f7fa5"}
DARK = {"red": "#7c2529", "blue": "#33566f"}
SKIN, LEATHER, STEEL = "#e0a886", "#4a3528", "#5d6266"
WAIST = 0.8  # the height of the joint between the legs and the body
HIP, KNEE = 0.12, 0.4  # from the middle to a leg, and from the hip to the knee


class Figure(Model):
    """A model that is made from smooth, painted pieces."""

    def __init__(self) -> None:
        super().__init__()
        self.cloth = self.material(shine=0.1)
        self.metal = self.material(shine=0.55)

    def piece(
        self,
        part: int,
        color: str,
        path: Any,
        wide: Any,
        *,
        square: float = 2.3,
        metal: bool = False,
        shade: float = 0.25,
    ) -> None:
        """Add a closed tube along ``path``. Its low side is painted darker."""
        path = np.asarray(path, float)
        wide = np.array([(w, w) if np.isscalar(w) else w for w in wide], float)
        # Two more rings at each end make the ends round.
        first, last = path[0] - path[1], path[-1] - path[-2]
        first, last = first / np.linalg.norm(first), last / np.linalg.norm(last)
        a, b = wide[0].min() * 0.45, wide[-1].min() * 0.45
        ends = [path[0] + first * a, path[0] + first * a * 0.7]
        tops = [path[-1] + last * b * 0.7, path[-1] + last * b]
        path = np.concatenate([ends, path, tops])
        wide = np.concatenate(
            [wide[:1] * 0, wide[:1] * 0.72, wide, wide[-1:] * 0.72, wide[-1:] * 0]
        )
        corners, across = tube(path, wide, square=square)
        # Painted light: a side that looks down is darker and a little colder.
        up = across[..., 2:]
        light = 1 - shade * np.clip(0.35 - up, 0, 1.35) / 1.35
        tint = 1 + np.array([-0.04, 0, 0.05]) * np.clip(-up, 0, 1)
        colors = rgb(color) * light * tint
        material = self.metal if metal else self.cloth
        self.add(
            part, material, corners, across, colors, np.zeros((*corners.shape[:2], 2))
        )

    def block(self, part: int, color: str, low: Any, high: Any) -> None:
        """Add a box with sharp edges."""
        faces = box(low, high)
        light = np.array([0.9, 1, 0.9, 0.85, 1.05, 0.7])[:, None, None]
        self.add(
            part,
            self.cloth,
            faces,
            flat(faces),
            rgb(color) * light,
            np.zeros((6, 4, 2)),
        )


def legs(team: str, is_medic: bool) -> Figure:
    """Make the legs, with the animations ``idle``, ``run`` and ``jump``."""
    made = Figure()
    root = made.part("legs")
    trousers = "#5b5a55" if is_medic else "#8a7a5c"
    boots = "#2f2b29" if is_medic else LEATHER
    joints = {}
    for name, side in (("left", HIP), ("right", -HIP)):
        hip = made.part(f"{name}-hip", (0, side, WAIST), root)
        knee = made.part(f"{name}-knee", (0, 0, -KNEE), hip)
        joints[name] = hip, knee, side
        wide = 0.92 if is_medic else 1.1
        made.piece(
            hip, trousers, [(0, 0, 0.03), (0.01, 0, -0.2), (0.01, 0, -KNEE)],
            [0.125 * wide, 0.115 * wide, 0.085 * wide],
        )  # fmt: skip
        made.piece(
            knee, trousers, [(0.01, 0, 0.02), (-0.01, 0, -0.12), (0, 0, -0.2)],
            [0.085 * wide, 0.09 * wide, 0.08 * wide],
        )  # fmt: skip
        made.piece(
            knee, boots, [(0, 0, -0.14), (-0.01, 0, -0.24), (0, 0, -0.32)],
            [0.1, 0.085, 0.085],
        )  # fmt: skip
        made.piece(
            knee, boots, [(-0.07, 0, -0.345), (0.05, 0, -0.34), (0.19, 0, -0.355)],
            [(0.075, 0.05), (0.085, 0.055), (0.07, 0.035)], square=3,
        )  # fmt: skip
        made.block(knee, "#1f1c1b", (-0.12, -0.08, -0.4), (0.23, 0.08, -0.375))
    made.piece(
        root, trousers, [(0, -0.12, WAIST), (0, 0.12, WAIST)], [(0.13, 0.12)] * 2
    )

    def pose(name: str, seconds: float, hip_of: Any, knee_of: Any, lift: Any) -> None:
        share = np.linspace(0, 1, 17)
        turns = {}
        for side, begin in (("left", 0.0), ("right", 0.5)):
            hip, knee, y = joints[side]
            phase = 2 * np.pi * (share + begin)
            still = np.ones_like(share)
            high = WAIST + lift(phase)
            hips = np.stack([0 * share, y * still, high * still], -1)
            turns[hip] = hip_of(phase) * still, hips
            knees = np.array([(0, 0, -KNEE)] * len(share))
            turns[knee] = knee_of(phase) * still, knees
        made.animate(name, share * seconds, turns)

    pose(
        "idle", 2, lambda p: 0.1 * np.sign(np.pi - p), lambda p: -0.12, lambda p: -0.01
    )
    pose(
        "run", 0.62,
        lambda p: 0.18 + 0.72 * np.sin(p),
        lambda p: -0.35 - 0.75 * np.clip(np.cos(p + 0.3), -0.3, 1),
        lambda p: -0.03 + 0.03 * np.cos(2 * p),
    )  # fmt: skip
    pose(
        "jump",
        1,
        lambda p: 0.75 - 0.25 * np.sign(np.pi - p),
        lambda p: -1.1,
        lambda p: 0,
    )
    return made


def launcher(made: Figure, part: int, team: str, at: Any) -> None:
    """Add a rocket launcher whose middle is at ``at``."""
    x, y, z = at

    def ring(places: Any) -> Any:
        return [(x + one, y, z) for one in places]

    green = "#5e6b47"
    made.piece(
        part, green, ring([-0.5, -0.46, -0.3, 0.4, 0.56, 0.6]),
        [0.12, 0.095, 0.075, 0.075, 0.1, 0.12], square=2, metal=True,
    )  # fmt: skip
    for place in (-0.28, 0.02, 0.36):
        made.piece(part, STEEL, ring([place, place + 0.05]), [0.088, 0.088], metal=True)
    made.piece(part, TEAMS[team], ring([0.12, 0.27]), [0.081, 0.081], square=2)
    made.piece(part, "#17191a", ring([0.6, 0.625]), [0.095, 0.095], square=2)
    grip = [(x + 0.05, y, z - 0.07), (x + 0.02, y, z - 0.2)]
    made.piece(part, LEATHER, grip, [(0.025, 0.035)] * 2)
    made.block(
        part, STEEL, (x + 0.26, y + 0.07, z + 0.05), (x + 0.34, y + 0.1, z + 0.16)
    )


def healer(made: Figure, part: int, team: str, at: Any) -> None:
    """Add a gun that heals, whose middle is at ``at``."""
    x, y, z = at
    made.piece(
        part, "#a9a596", [(x - 0.2, y, z - 0.01), (x, y, z), (x + 0.2, y, z)],
        [0.085, 0.075, 0.05], metal=True,
    )  # fmt: skip
    ring = [(x + 0.04, y, z), (x + 0.12, y, z)]
    made.piece(part, TEAMS[team], ring, [0.08, 0.075])
    muzzle = [(x + 0.22, y, z), (x + 0.32, y, z)]
    made.piece(part, STEEL, muzzle, [0.04, 0.085], metal=True)


def rifle(made: Figure, part: int, team: str, at: Any) -> None:
    """Add a rifle whose middle is at ``at``."""
    x, y, z = at
    metal, wood = "#3d4247", "#8a5a33"
    made.block(
        part, metal, (x - 0.16, y - 0.03, z - 0.045), (x + 0.2, y + 0.03, z + 0.05)
    )
    made.block(
        part, wood, (x + 0.2, y - 0.036, z - 0.035), (x + 0.42, y + 0.036, z + 0.035)
    )
    made.piece(
        part, metal, [(x + 0.42, y, z + 0.01), (x + 0.66, y, z + 0.01)],
        [0.02, 0.02], metal=True,
    )  # fmt: skip
    made.piece(
        part, metal, [(x + 0.62, y, z + 0.01), (x + 0.7, y, z + 0.01)],
        [0.03, 0.03], metal=True,
    )  # fmt: skip
    # The stock, the magazine and the grip.
    stock = [(x - 0.16, y, z), (x - 0.42, y, z - 0.05)]
    made.piece(part, wood, stock, [(0.03, 0.05), (0.03, 0.08)], square=4)
    magazine = [
        (x + 0.1, y, z - 0.04),
        (x + 0.13, y, z - 0.15),
        (x + 0.19, y, z - 0.24),
    ]
    made.piece(part, metal, magazine, [(0.022, 0.045)] * 3, square=4)
    grip = [(x - 0.08, y, z - 0.04), (x - 0.13, y, z - 0.17)]
    made.piece(part, wood, grip, [(0.024, 0.034)] * 2)
    # The sights, and a band in the colour of the team.
    made.block(part, metal, (x + 0.56, y - 0.008, z), (x + 0.58, y + 0.008, z + 0.08))
    made.block(
        part, metal, (x - 0.02, y - 0.02, z + 0.05), (x + 0.02, y + 0.02, z + 0.075)
    )
    made.block(
        part,
        TEAMS[team],
        (x + 0.28, y - 0.04, z - 0.039),
        (x + 0.33, y + 0.04, z + 0.039),
    )


def head(made: Figure, part: int) -> None:
    """Add a neck and a face with a strong chin."""
    made.piece(part, SKIN, [(0, 0, 0.5), (0.01, 0, 0.62)], [0.075, 0.07])
    made.piece(
        part, SKIN, [(0.045, 0, 0.6), (0.035, 0, 0.67), (0.02, 0, 0.76), (0, 0, 0.84)],
        [(0.075, 0.085), (0.1, 0.12), (0.105, 0.125), (0.09, 0.1)], square=2.6,
    )  # fmt: skip
    made.piece(part, SKIN, [(0.14, 0, 0.705), (0.165, 0, 0.7)], [0.022, 0.02])
    for side in (-1, 1):
        ear = [(0.01, side * 0.1, 0.71), (0.01, side * 0.115, 0.73)]
        made.piece(part, SKIN, ear, [0.03, 0.025])


def soldier_body(team: str, gun: str = "launcher") -> Figure:
    """Make the body of the soldier: a coat, a round helmet, and a gun:
    "launcher", "healer" or "rifle"."""
    made, color, dark = Figure(), TEAMS[team], DARK[team]
    body = made.part("body")
    made.piece(
        body, color,
        [(0, 0, -0.14), (0, 0, 0), (0.01, 0, 0.14), (0.02, 0, 0.32), (0, 0, 0.47)],
        [(0.23, 0.185), (0.205, 0.165), (0.225, 0.175), (0.265, 0.19), (0.17, 0.13)],
        square=2.8,
    )  # fmt: skip
    made.piece(
        body, LEATHER, [(0, 0, -0.02), (0, 0, 0.04)], [(0.22, 0.18)] * 2, square=2.8
    )
    made.block(body, "#c9a24b", (0.17, -0.035, -0.015), (0.2, 0.035, 0.04))
    # A belt over the shoulder, with round grenades on it.
    strap = [
        (0.185, 0.15, 0.06),
        (0.215, 0.04, 0.2),
        (0.2, -0.1, 0.35),
        (0.1, -0.17, 0.46),
    ]
    made.piece(body, LEATHER, strap, [0.03, 0.03, 0.03, 0.03])
    for x, y, z in ((0.215, 0.1, 0.13), (0.235, 0.0, 0.24)):
        made.piece(body, "#4d5a3c", [(x, y, z - 0.03), (x, y, z + 0.03)], [0.04, 0.04])
    collar = [(0, 0, 0.45), (0.01, 0, 0.53)]
    made.piece(body, dark, collar, [(0.13, 0.12), (0.105, 0.1)])
    head(made, body)
    # The helmet goes down over the eyes.
    made.piece(
        body, "#6d6f55",
        [(0.03, 0, 0.75), (0.02, 0, 0.77), (0.01, 0, 0.82), (0, 0, 0.9), (0, 0, 0.94)],
        [(0.172, 0.195), (0.158, 0.18), (0.152, 0.17), (0.115, 0.13), (0.06, 0.07)],
        square=2.1, metal=True, shade=0.4,
    )  # fmt: skip
    if gun == "healer":
        healer(made, body, team, (0.42, -0.18, 0.18))
        holds = ((-1, (0.3, -0.2, 0.09)), (1, (0.48, -0.12, 0.14)))
    elif gun == "rifle":
        rifle(made, body, team, (0.36, -0.13, 0.42))
        holds = ((-1, (0.24, -0.14, 0.29)), (1, (0.64, -0.1, 0.38)))
    else:
        launcher(made, body, team, (0.12, -0.27, 0.56))
        holds = ((-1, (0.16, -0.27, 0.38)), (1, (0.42, -0.2, 0.47)))
    for side, hand in holds:
        shoulder = np.array([0, side * 0.27, 0.39])
        elbow = (
            np.array([0.1, side * 0.36, 0.2])
            if side < 0
            else np.array([0.2, 0.27, 0.24])
        )
        made.piece(body, color, [shoulder, elbow], [0.1, 0.08])
        wrist = elbow + 0.75 * (np.array(hand) - elbow)
        made.piece(body, color, [elbow, wrist], [0.082, 0.07])
        made.piece(body, dark, [wrist, wrist + 0.1 * (hand - elbow)], [0.078, 0.078])
        made.piece(body, SKIN, [wrist, hand], [0.05, 0.06])
        made.piece(
            body,
            dark,
            [shoulder + np.array([0, 0, 0.07]), shoulder + np.array([0, 0, 0.1])],
            [0.09, 0.07],
        )
    breathe(made, body)
    return made


def medic_body(team: str) -> Figure:
    """Make the body of the medic: a long light coat, a pack, and a healing gun."""
    made, color, dark = Figure(), TEAMS[team], DARK[team]
    coat = "#e6dfce"
    body = made.part("body")
    # The coat goes down to the knees. It is open at the front.
    made.piece(
        body, coat,
        [(-0.05, 0, -0.42), (-0.03, 0, -0.2), (0, 0, 0), (0, 0, 0.3), (0, 0, 0.47)],
        [(0.26, 0.235), (0.245, 0.225), (0.18, 0.15), (0.215, 0.155), (0.14, 0.11)],
        square=2.6,
    )  # fmt: skip
    made.piece(
        body, LEATHER, [(0, 0, 0.0), (0, 0, 0.05)], [(0.18, 0.15)] * 2, square=2.6
    )
    vest = [(0.135, 0, 0.3), (0.115, 0, 0.44)]
    made.piece(body, dark, vest, [(0.05, 0.03), (0.075, 0.03)])
    made.piece(body, color, [(0.165, 0, 0.26), (0.13, 0, 0.45)], [0.018, 0.028])
    made.piece(
        body, coat, [(-0.02, 0, 0.45), (-0.01, 0, 0.53)], [(0.12, 0.11), (0.1, 0.1)]
    )
    head(made, body)
    hair = "#3a2a20"
    made.piece(
        body, hair, [(-0.05, 0, 0.68), (-0.035, 0, 0.78), (-0.01, 0, 0.875)],
        [(0.095, 0.075), (0.115, 0.115), (0.075, 0.09)],
    )  # fmt: skip
    for side in (-1, 1):
        lens = [(0.135, side * 0.05, 0.745), (0.15, side * 0.05, 0.745)]
        made.piece(body, "#cfe3ea", lens, [0.034, 0.03], metal=True)
    made.piece(
        body, hair, [(0.148, -0.03, 0.673), (0.148, 0.03, 0.673)], [0.013, 0.013]
    )
    # The pack: a box with two tanks, and a hose to the gun.
    made.piece(
        body, "#b9b4a6", [(-0.25, 0, 0.08), (-0.25, 0, 0.45)], [(0.17, 0.09)] * 2,
        square=5, metal=True,
    )  # fmt: skip
    for side in (-1, 1):
        tank = [(-0.33, side * 0.1, 0.1), (-0.33, side * 0.1, 0.5)]
        made.piece(body, color, tank, [0.065, 0.065], metal=True)
    hose = [
        (-0.25, -0.18, 0.12),
        (-0.05, -0.34, -0.05),
        (0.2, -0.3, 0.0),
        (0.3, -0.2, 0.12),
    ]
    made.piece(body, "#3b3b3b", hose, [0.022] * 4)
    healer(made, body, team, (0.4, -0.18, 0.18))
    for side, hand in ((-1, (0.28, -0.2, 0.09)), (1, (0.46, -0.12, 0.14))):
        shoulder = np.array([0, side * 0.225, 0.38])
        elbow = np.array([0.06, side * 0.32, 0.12])
        made.piece(body, coat, [shoulder, elbow], [0.085, 0.07])
        wrist = elbow + 0.72 * (np.array(hand) - elbow)
        made.piece(body, coat, [elbow, wrist], [0.072, 0.066])
        # Gloves in the colour of the team, and a band around the arm.
        made.piece(body, color, [wrist, hand], [0.06, 0.06])
        band = shoulder + 0.4 * (elbow - shoulder)
        made.piece(body, color, [band, band + 0.16 * (elbow - shoulder)], [0.09, 0.087])
    breathe(made, body)
    return made


def breathe(made: Figure, body: int) -> None:
    """Add the small movements of the body: ``idle``, ``run`` and ``jump``."""
    share = np.linspace(0, 1, 17)
    wave = 2 * np.pi * share
    none = 0 * share

    def places(high: Any) -> Any:
        return np.stack([none, none, high], -1)

    made.animate(
        "idle", share * 2, {body: (0.015 * np.sin(wave), places(0.006 * np.sin(wave)))}
    )
    bob = -0.03 + 0.03 * np.cos(2 * wave)
    made.animate(
        "run", share * 0.62, {body: (-0.1 + 0.02 * np.sin(2 * wave), places(bob))}
    )
    made.animate("jump", share, {body: (none + 0.05, places(none))})


def hands(team: str, gun: str = "launcher") -> Figure:
    """Make what a soldier sees of itself: its gun and an arm. The eyes are at
    the zero point."""
    made = Figure()
    root = made.part("hands")
    if gun == "healer":
        healer(made, root, team, (0.72, -0.32, -0.36))
    elif gun == "rifle":
        rifle(made, root, team, (0.66, -0.26, -0.27))
    else:
        launcher(made, root, team, (0.62, -0.34, -0.36))
    arm = [(0.1, -0.5, -0.8), (0.5, -0.38, -0.62)]
    made.piece(root, TEAMS[team], arm, [0.1, 0.075])
    cuff = [(0.48, -0.385, -0.63), (0.55, -0.37, -0.6)]
    made.piece(root, DARK[team], cuff, [0.082, 0.082])
    made.piece(root, SKIN, [(0.55, -0.37, -0.6), (0.66, -0.34, -0.52)], [0.05, 0.055])
    return made


def rocket(team: str) -> Figure:
    """Make a rocket with four fins and a hot tail."""
    made = Figure()
    root = made.part("rocket")
    body = [(-0.25, 0, 0), (0.1, 0, 0), (0.16, 0, 0), (0.3, 0, 0)]
    made.piece(root, "#6b6f5a", body[:2], [0.05, 0.05], metal=True)
    made.piece(root, TEAMS[team], body[2:], [0.075, 0.025], metal=True)
    for y, z in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        low = np.array([-0.27, min(0, y) * 0.13 - 0.008, min(0, z) * 0.13 - 0.008])
        high = np.array([-0.12, max(0, y) * 0.13 + 0.008, max(0, z) * 0.13 + 0.008])
        made.block(root, "#4a4d43", low, high)
    return made


def plate() -> Figure:
    """Make the round metal plate of a control point."""
    made = Figure()
    root = made.part("plate")
    for color, wide, high in (
        ("#4c4f52", 1.75, 0.1),
        ("#7a7d7f", 1.6, 0.14),
        ("#3a3d40", 1.2, 0.15),
    ):
        faces, across = tube([(0, 0, 0), (0, 0, high)], [(wide, wide)] * 2, sides=40)
        made.add(
            root,
            made.metal,
            faces,
            across,
            rgb(color) * 0.8,
            np.zeros((len(faces), 4, 2)),
        )
        faces, across = tube(
            [(0, 0, high), (0, 0, high + 1e-4)], [(wide, wide), (0, 0)], sides=40
        )
        across[:] = (0, 0, 1)
        made.add(
            root, made.metal, faces, across, rgb(color), np.zeros((len(faces), 4, 2))
        )
    for turn in np.arange(8) * np.pi / 4:
        x, y = 1.4 * np.cos(turn), 1.4 * np.sin(turn)
        made.block(root, "#d9a520", (x - 0.1, y - 0.1, 0), (x + 0.1, y + 0.1, 0.16))
    return made


def spike() -> Figure:
    """Make the spike: a round foot, three posts and a pointed cap. The game draws the
    light between the posts, because it blinks."""
    made = Figure()
    root = made.part("spike")
    for color, low, high, wide in (
        ("#3a3f45", 0.0, 0.08, (0.24, 0.21)),
        ("#d9a520", 0.08, 0.12, (0.19, 0.19)),
        ("#3a3f45", 0.6, 0.66, (0.17, 0.19)),
        ("#d9a520", 0.66, 0.7, (0.17, 0.17)),
        ("#3a3f45", 0.7, 0.9, (0.15, 0.03)),
    ):
        faces, across = tube([(0, 0, low), (0, 0, high)], [(w, w) for w in wide])
        blank = np.zeros((len(faces), 4, 2))
        made.add(root, made.metal, faces, across, rgb(color), blank)
    for turn in np.arange(3) * 2 * np.pi / 3:
        x, y = 0.15 * np.cos(turn), 0.15 * np.sin(turn)
        made.piece(
            root, "#6b7075", [(x, y, 0.1), (x, y, 0.62)], [0.028, 0.028], metal=True
        )
    return made


def brick(color: str) -> Figure:
    """Make a toy brick with six studs. A player who dies falls apart into these."""
    made = Figure()
    root = made.part("brick")
    made.block(root, color, (-0.15, -0.1, -0.06), (0.15, 0.1, 0.06))
    for x in (-0.1, 0.0, 0.1):
        for y in (-0.05, 0.05):
            made.block(
                root, color, (x - 0.03, y - 0.03, 0.06), (x + 0.03, y + 0.03, 0.09)
            )
    return made


def bricks(folder: Path) -> None:
    """Write the bricks: the colours of the teams, the skin and the boots."""
    for name, color in {**TEAMS, "skin": SKIN, "dark": LEATHER}.items():
        brick(color).save(folder / f"brick-{name}.glb")


def build(folder: Path) -> None:
    """Write all the models of this file."""
    for team in TEAMS:
        legs(team, False).save(folder / f"soldier-legs-{team}.glb")
        legs(team, True).save(folder / f"medic-legs-{team}.glb")
        soldier_body(team).save(folder / f"soldier-body-{team}.glb")
        medic_body(team).save(folder / f"medic-body-{team}.glb")
        rocket(team).save(folder / f"rocket-{team}.glb")
    for team in ("red", "blue"):
        hands(team).save(folder / f"hands-{team}.glb")
        for gun in ("healer", "rifle"):
            hands(team, gun).save(folder / f"hands-{gun}-{team}.glb")
            soldier_body(team, gun).save(folder / f"{gun}-body-{team}.glb")
    plate().save(folder / "plate.glb")
    spike().save(folder / "spike.glb")


if __name__ == "__main__":
    # python -m examples.arena.art.people folder
    build(Path(sys.argv[1]))
