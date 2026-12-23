"""Make the town of an arena map from its grid of floor heights.

What a person sees is what the rules use: a wall stands on the edge of a wall cell, and
a floor has the height of its cell. Only near floors are joined, so stairs look like
ramps. The rest is paint and things that nobody can touch: roofs, windows, signs.

One unit is one cell. A place is (x, y, height), and y goes from the red side to the
blue side.
"""

from __future__ import annotations

import sys
from itertools import pairwise
from pathlib import Path
from typing import Any

import numpy as np

from examples.arena.art import textures
from examples.arena.art.models import Model, box, flat, png, rgb

STEP = 36.0  # a person walks up this much, so a floor that is this near is joined
NEAR = 8  # cells: a wall that is farther from each floor is not drawn
SOLID = 1e8  # the floor height of a wall cell is above this

RED_WALLS = ["#e3c08a", "#d99a63", "#cf8259", "#e8d3a4", "#c9745a", "#dcae74"]
BLUE_WALLS = ["#c9d3d6", "#9fb4bf", "#b9c4bd", "#dcdccf", "#8ea7b5", "#aebfc4"]
RED_ROOF, BLUE_ROOF = "#c4623c", "#6d8494"
RED_TRIM, BLUE_TRIM = "#8f3b2e", "#3f6580"
RED_GROUND, BLUE_GROUND = "#d9bd90", "#bfc3bb"
RED_STONE, BLUE_STONE = "#b99a74", "#9aa3a3"
CLOTH = {"red": "#b8383b", "blue": "#4f7fa5"}

# The four sides of a cell: the next cell (row, column), and the two corners of the
# side, in the order that a person in front of the wall sees them, from left to right.
AROUND = [(0, 0), (0, 1), (1, 1), (1, 0)]
SIDES = [((-1, 0), 1, 0), ((0, 1), 2, 1), ((1, 0), 3, 2), ((0, -1), 0, 3)]


def split(
    area: tuple[int, int, int, int], dice: Any
) -> list[tuple[int, int, int, int]]:
    """Cut an area (row, column, rows, columns) into the grounds of houses."""
    row, column, rows, columns = area
    longest = max(rows, columns)
    if longest <= 9 or (longest <= 14 and dice.random() < 0.35):
        return [area]
    cut = int(longest * dice.uniform(0.38, 0.62))
    if rows >= columns:
        parts = [(row, column, cut, columns), (row + cut, column, rows - cut, columns)]
    else:
        parts = [(row, column, rows, cut), (row, column + cut, rows, columns - cut)]
    return [one for part in parts for one in split(part, dice)]


def spread(mask: Any, times: int) -> Any:
    """Return a mask that is larger by ``times`` cells on each side."""
    for _ in range(times):
        wide = np.pad(mask, 1)
        mask = np.any(
            [np.roll(wide, (i, j), (0, 1)) for i in (-1, 0, 1) for j in (-1, 0, 1)], 0
        )[1:-1, 1:-1]
    return mask


def groups(mask: Any) -> Any:
    """Give each group of cells that touch a number, from 1. Other cells have 0."""
    found, count = np.zeros(mask.shape, int), 0
    for start in np.argwhere(mask).tolist():
        if found[tuple(start)]:
            continue
        count += 1
        found[tuple(start)] = count
        todo = [start]
        while todo:
            r, c = todo.pop()
            for near in ((r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1)):
                inside = 0 <= near[0] < mask.shape[0] and 0 <= near[1] < mask.shape[1]
                if inside and mask[near] and not found[near]:
                    found[near] = count
                    todo.append(near)
    return found


class Town(Model):
    """The model of one map."""

    def __init__(self, floor: Any, cell: float, zones: Any) -> None:
        super().__init__()
        self.rows, self.columns = floor.shape
        self.is_floor = floor < SOLID
        self.floor = np.where(self.is_floor, floor, 0) / cell
        self.step = STEP / cell
        self.zones = zones  # of each point: x, y, x, y, low height, high height
        self.dice = np.random.default_rng(3)
        self.root = self.part("town")
        white = (1, 1, 1)
        self.plaster = self.material(textures.plaster())
        self.stone = self.material(textures.blocks(4, 3, 0.006, 20, white))
        self.paving = self.material(textures.paving(30, 25, white))
        self.bricks = self.material(textures.blocks(8, 4, 0.004, 40, white))
        self.tiles = self.material(textures.roof())
        self.wood = self.material(textures.wood())
        self.crate = self.material(textures.crate())
        self.paint = self.material()
        self.glass = self.material(shine=0.75)
        self.light = self.material(unlit=True)

        self.plan()
        self.find_crates()
        self.draw_floors()
        self.draw_walls()
        self.draw_roofs()
        self.draw_far_away()

    # -- the plan ---------------------------------------------------------------

    def plan(self) -> None:
        """Decide which house each wall cell is a part of, and how high it is."""
        # The lowest and highest floor near each cell.
        self.high = np.full((self.rows, self.columns), -np.inf)
        for r, c in np.argwhere(self.is_floor):
            view = self.high[max(0, r - 3) : r + 4, max(0, c - 3) : c + 4]
            np.maximum(view, self.floor[r, c], out=view)
        is_wall = ~self.is_floor
        near = spread(self.is_floor, NEAR)
        self.house = np.zeros((self.rows, self.columns), int) - 1
        self.top = np.zeros((self.rows, self.columns))
        self.walls: list[Any] = []
        self.roofs: list[Any] = []
        self.trims: list[Any] = []
        self.is_blue: list[bool] = []
        for r, c, rows, columns in split((0, 0, self.rows, self.columns), self.dice):
            part = np.s_[r : r + rows, c : c + columns]
            mine = is_wall[part] & near[part]
            if not mine.any():
                continue
            around = self.high[part][mine]
            base = around.max() if np.isfinite(around).any() else 0.0
            self.house[part][mine] = len(self.walls)
            self.top[part][mine] = base + self.dice.uniform(4.6, 8.2)
            blue = (r + rows / 2) / self.rows + self.dice.uniform(-0.03, 0.03) > 0.5
            self.is_blue.append(blue)
            self.walls.append(rgb(self.dice.choice(BLUE_WALLS if blue else RED_WALLS)))
            tone = self.dice.uniform(0.88, 1.08)
            self.roofs.append(rgb(BLUE_ROOF if blue else RED_ROOF) * tone)
            self.trims.append(rgb(BLUE_TRIM if blue else RED_TRIM) * tone)
        # A small thing that stands alone is not a house. It is a pile of boxes, or a
        # stone post when it is only one or two cells.
        self.is_pile = np.zeros_like(is_wall)
        self.is_post = np.zeros_like(is_wall)
        self.tint = self.dice.uniform(0.82, 1.1, self.house.shape)
        number = groups(is_wall)
        for one in range(1, number.max() + 1):
            cells = number == one
            if cells.sum() <= 7:
                self.is_pile |= cells
                self.tint[cells] = self.dice.uniform(0.75, 1.08)
                self.top[cells] = self.high[cells].max() + 2.7
                if cells.sum() <= 2:
                    self.is_post |= cells
            elif cells.sum() <= 40:
                self.top[cells] = self.high[cells].max() + self.dice.uniform(3.6, 4.4)

    def find_crates(self) -> None:
        """Find the small floors that are higher than all the ground around them. A
        person sees each as a pile of boxes to stand behind."""
        self.is_crate = np.zeros_like(self.is_floor)
        seen = np.zeros_like(self.is_floor)
        for start in np.argwhere(self.is_floor).tolist():
            if seen[tuple(start)]:
                continue
            seen[tuple(start)] = True
            cells, todo, is_high = [], [start], True
            while todo:
                r, c = todo.pop()
                cells.append((r, c))
                for near in ((r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1)):
                    if not (
                        0 <= near[0] < self.rows
                        and 0 <= near[1] < self.columns
                        and self.is_floor[near]
                    ):
                        continue
                    up = self.floor[near] - self.floor[r, c]
                    if abs(up) > self.step:
                        is_high &= bool(up < 0)
                    elif not seen[near]:
                        seen[near] = True
                        todo.append(near)
            if is_high and len(cells) <= 16:
                self.is_crate[tuple(np.transpose(cells))] = True

    def corner(self, r: int, c: int, up: int, right: int) -> float:
        """Return the height of one corner of a floor cell: the mean of the floors
        that meet there."""
        near = []
        for i in (r + up - 1, r + up):
            for j in (c + right - 1, c + right):
                inside = 0 <= i < self.rows and 0 <= j < self.columns
                if inside and self.is_floor[i, j]:
                    height = self.floor[i, j]
                    if abs(height - self.floor[r, c]) <= self.step:
                        near.append(height)
        return float(np.mean(near))

    def blue_part(self, r: float) -> float:
        """Return 0 on the red side, 1 on the blue side, and between in the middle."""
        return float(np.clip((r / self.rows - 0.42) / 0.16, 0, 1))

    def mixed(self, r: float, red: str, blue: str) -> Any:
        part = self.blue_part(r)
        return rgb(red) * (1 - part) + rgb(blue) * part

    # -- faces ------------------------------------------------------------------

    def face(self, material: int, corners: Any, colors: Any, uv: Any) -> None:
        corners = np.asarray(corners, float)[None]
        colors = np.broadcast_to(np.asarray(colors, float), (4, 3))[None]
        self.add(self.root, material, corners, flat(corners), colors, uv)

    def upright(
        self, material: int, a: Any, b: Any, low: Any, high: Any,
        color: Any, repeat: float, dark: tuple[float, float] = (1, 1),
    ) -> None:  # fmt: skip
        """Draw a wall from ``a`` to ``b`` (places on the ground). ``low`` and
        ``high`` have a height for each end. ``dark`` is how much light is at the
        bottom and at the top."""
        long = a[0] + a[1], b[0] + b[1]
        if long[1] < long[0]:  # so that writing and boards do not turn around
            long = -long[0], -long[1]
        places = [(*a, low[0]), (*b, low[1]), (*b, high[1]), (*a, high[0])]
        uv = [
            (long[0] / repeat, -low[0] / repeat),
            (long[1] / repeat, -low[1] / repeat),
            (long[1] / repeat, -high[1] / repeat),
            (long[0] / repeat, -high[0] / repeat),
        ]
        light = np.array([dark[0], dark[0], dark[1], dark[1]])[:, None]
        self.face(material, places, np.asarray(color) * light, uv)

    def block(
        self, material: int, low: Any, high: Any, color: Any, repeat: float = 3
    ) -> None:
        """Draw a box."""
        faces = box(np.minimum(low, high), np.maximum(low, high))
        uv = np.stack(
            [faces[..., 0] + faces[..., 1], -faces[..., 2] + 0.5 * faces[..., 1]], -1
        )
        shades = np.array([0.95, 1, 0.95, 1, 1.05, 0.7])[:, None, None]
        colors = np.asarray(color) * shades
        self.add(self.root, material, faces, flat(faces), colors, uv / repeat)

    # -- the ground -------------------------------------------------------------

    def draw_floors(self) -> None:
        wall = np.pad(~self.is_floor, 1, constant_values=True).astype(float)
        self.corners = {}
        for r, c in np.argwhere(self.is_floor).tolist():
            heights = [self.corner(r, c, *one) for one in AROUND]
            self.corners[r, c] = heights
            shade = []
            for up, right in AROUND:
                # A corner with walls beside it gets less light from the sky.
                closed = wall[r + up : r + up + 2, c + right : c + right + 2].sum()
                shade.append(1 - 0.13 * closed)
            tone = 1 + 0.05 * np.sin(r * 0.31) * np.sin(c * 0.37)
            color = self.mixed(r, RED_GROUND, BLUE_GROUND) * tone
            # A person takes a point from its yellow ground.
            if any(
                left <= c + 0.5 <= right
                and low <= r + 0.5 <= high
                and floor - 0.16 <= self.floor[r, c] <= roof
                for left, low, right, high, floor, roof in self.zones
            ):
                color = rgb("#f0b429") * tone
            if self.is_crate[r, c]:
                places = [
                    (c + right, r + up, heights[n])
                    for n, (up, right) in enumerate(AROUND)
                ]
                self.face(self.crate, places, rgb("#d0a469") * tone, AROUND)
                continue
            is_square = np.sin(r * 0.11 + 1) * np.sin(c * 0.13 + 2) > 0.35
            material = self.bricks if is_square else self.paving
            repeat = 3.2 if is_square else 4.0
            places = [
                (c + right, r + up, heights[n]) for n, (up, right) in enumerate(AROUND)
            ]
            uv = [((c + right) / repeat, (r + up) / repeat) for up, right in AROUND]
            self.face(material, places, color * np.array(shade)[:, None], uv)

    # -- the walls --------------------------------------------------------------

    def draw_walls(self) -> None:
        for (r, c), heights in self.corners.items():
            for (up, right), first, second in SIDES:
                other = r + up, c + right
                places = [(c + AROUND[n][1], r + AROUND[n][0]) for n in (first, second)]
                low = heights[first], heights[second]
                inside = 0 <= other[0] < self.rows and 0 <= other[1] < self.columns
                if not inside or not self.is_floor[other]:
                    if inside:
                        self.draw_wall(other, places, low, (r, c))
                    continue
                # A higher floor: a stone edge with a light stone on top.
                theirs = self.corners[other]
                pair = {0: 3, 1: 2, 2: 1, 3: 0} if up else {0: 1, 1: 0, 2: 3, 3: 2}
                high = theirs[pair[first]], theirs[pair[second]]
                if max(high[0] - low[0], high[1] - low[1]) < 0.02:
                    continue
                high = max(low[0], high[0]), max(low[1], high[1])
                if self.is_crate[other]:
                    tall = max(1, round(high[0] - low[0]))
                    uv = [(0, tall), (1, tall), (1, 0), (0, 0)]
                    corners = [
                        (*places[0], low[0]), (*places[1], low[1]),
                        (*places[1], high[1]), (*places[0], high[0]),
                    ]  # fmt: skip
                    self.face(self.crate, corners, rgb("#c99a5e"), uv)
                    continue
                color = self.mixed(r, RED_STONE, BLUE_STONE)
                lip = tuple(max(low[n], high[n] - 0.14) for n in (0, 1))
                self.upright(self.stone, *places, low, lip, color, 3, (0.62, 0.95))
                self.upright(self.paint, *places, lip, high, color * 1.25, 3)
        self.draw_details()

    def draw_wall(self, cell: Any, places: Any, low: Any, front: Any) -> None:
        """Draw one side of a wall cell, from the floor to its top."""
        top = self.top[cell]
        if self.is_pile[cell]:
            if self.is_post[cell]:
                color = self.mixed(cell[0], RED_STONE, BLUE_STONE) * 1.12
                under = low[0] + 0.5, low[1] + 0.5
                self.upright(self.stone, *places, low, under, color * 0.85, 3, (0.6, 1))
                self.upright(self.plaster, *places, under, (top - 0.3,) * 2, color, 6)
                self.upright(
                    self.paint, *places, (top - 0.3,) * 2, (top,) * 2, color * 1.15, 3
                )
                return
            color = self.mixed(cell[0], "#c99a5e", "#b59a78") * self.tint[cell]
            # The boxes are one unit high, and the pile ends with a whole box.
            level = top
            while level > min(low):
                under = level - 1
                bottom = max(under, low[0]), max(under, low[1])
                a, b = places
                uv = [(0, level - bottom[0]), (1, level - bottom[1]), (1, 0), (0, 0)]
                corners = [(*a, bottom[0]), (*b, bottom[1]), (*b, level), (*a, level)]
                self.face(self.crate, corners, color, uv)
                level = under
            return
        house = self.house[cell]
        color = self.walls[house]
        stone = self.mixed(front[0], RED_STONE, BLUE_STONE)
        base = low[0] + 1.0, low[1] + 1.0
        band = low[0] + 1.12, low[1] + 1.12
        eaves = top - 0.35
        self.upright(self.stone, *places, low, base, stone, 3, (0.55, 0.9))
        self.upright(self.paint, *places, base, band, stone * 1.2, 3)
        # The paint is darker near the ground, as in the shade of a street.
        middle = low[0] + 3.0, low[1] + 3.0
        self.upright(self.plaster, *places, band, middle, color, 6, (0.8, 1))
        self.upright(self.plaster, *places, middle, (eaves,) * 2, color, 6)
        self.upright(self.wood, *places, (eaves,) * 2, (top,) * 2, self.trims[house], 3)

    def runs(self) -> list[Any]:
        """Return each straight piece of a house wall with a floor in front of it: its
        start, the direction along it, the direction to its front, its length, its
        house, and the floor heights along it."""
        found = []
        seen = set()
        for r, c in self.corners:
            for number, ((up, right), _, _) in enumerate(SIDES):
                along = (0, 1) if up else (1, 0)

                def house_at(n: int, base: Any = (r, c), way: Any = along,
                             to: Any = (up, right)) -> int:  # fmt: skip
                    front = base[0] + n * way[0], base[1] + n * way[1]
                    back = front[0] + to[0], front[1] + to[1]
                    inside = 0 <= back[0] < self.rows and 0 <= back[1] < self.columns
                    if front not in self.corners or not inside or self.is_floor[back]:
                        return -1
                    return -1 if self.is_pile[back] else int(self.house[back])

                house = house_at(0)
                if house < 0 or (r, c, number) in seen:
                    continue
                n = 0
                while house_at(n) == house:
                    seen.add((r + n * along[0], c + n * along[1], number))
                    n += 1
                if house_at(-1) == house:
                    continue  # it is the middle of a longer piece
                fronts = [(r + i * along[0], c + i * along[1]) for i in range(n)]
                floors = [max(self.corners[one]) for one in fronts]
                start = np.array([c + max(right, 0), r + max(up, 0)], float)
                step = np.array([along[1], along[0]], float)
                out = -np.array([right, up], float)
                found.append((start, step, out, n, house, floors))
        return found

    def draw_details(self) -> None:
        """Put windows, doors, flags and roof edges on the walls."""
        for start, along, out, count, house, floors in self.runs():
            back = start - out * 0.5 + along * 0.5
            top = self.top[int(back[1]), int(back[0])]
            trim, wall = self.trims[house], self.walls[house]
            team = "blue" if self.is_blue[house] else "red"

            def board(
                material: int, at: float, wide: float, low: float, high: float,
                deep: float,
                color: Any, repeat: float = 3, start: Any = start, along: Any = along,
                out: Any = out,
            ) -> None:  # fmt: skip
                a = start + along * (at - wide / 2) - out * 0.02
                b = start + along * (at + wide / 2) + out * deep
                self.block(material, (*a, low), (*b, high), color, repeat)

            # The edge of the roof, high above the street.
            board(self.tiles, count / 2, count + 0.3, top - 0.08, top + 0.1, 0.38,
                  self.roofs[house], 4)  # fmt: skip
            # A stone corner at each end of a long wall.
            if count >= 3:
                for at in (0.16, count - 0.16):
                    board(
                        self.stone, at, 0.32, min(floors), top - 0.35, 0.05, wall * 1.08
                    )
            spots = max(1, count // 3) if count >= 2 else 0
            for spot in range(spots):
                at = (spot + 0.5) * count / spots
                here = floors[max(0, int(at) - 1) : int(at) + 2]
                floor = max(here)
                is_flat = max(here) - min(here) < 0.15
                kind = self.dice.random()
                if is_flat and kind < 0.22:
                    self.door(board, at, floor, trim)
                elif count >= 4 and kind < 0.36 and top - floor > 4.4:
                    self.flag(board, at, floor, team)
                else:
                    self.window(board, at, floor + 1.95, trim, lit=kind > 0.9)
                if top - floor > 6.2:
                    self.window(board, at, floor + 4.35, trim, lit=kind > 0.8)

    def window(self, board: Any, at: float, low: float, trim: Any, lit: bool) -> None:
        frame = np.array([0.93, 0.9, 0.82])
        board(self.paint, at, 0.92, low - 0.08, low + 1.33, 0.05, frame)
        glass = np.array([1.0, 0.82, 0.45]) if lit else np.array([0.2, 0.29, 0.36])
        board(self.light if lit else self.glass, at, 0.74, low, low + 1.24, 0.06, glass)
        board(self.paint, at, 0.05, low, low + 1.24, 0.075, frame)
        board(self.paint, at, 0.74, low + 0.78, low + 0.83, 0.075, frame)
        board(self.stone, at, 1.15, low - 0.2, low - 0.08, 0.14, frame * 0.85)
        for side in (-1, 1):
            board(
                self.wood,
                at + side * 0.68,
                0.42,
                low - 0.03,
                low + 1.28,
                0.08,
                trim * 1.15,
            )
        if self.dice.random() < 0.3:  # a box with plants
            board(
                self.wood,
                at,
                0.9,
                low - 0.08,
                low + 0.12,
                0.26,
                np.array([0.5, 0.33, 0.2]),
            )
            for n in np.linspace(-0.35, 0.35, 6):
                green = np.array([0.3, 0.45, 0.2]) * self.dice.uniform(0.8, 1.25)
                tall = low + self.dice.uniform(0.2, 0.36)
                board(self.paint, at + n, 0.15, low + 0.08, tall, 0.24, green)

    def door(self, board: Any, at: float, floor: float, trim: Any) -> None:
        stone = np.array([0.82, 0.77, 0.68])
        board(self.stone, at, 1.6, floor, floor + 2.35, 0.05, stone)
        board(self.wood, at, 1.24, floor, floor + 2.12, 0.07, trim * 1.1)
        for level in (0.35, 1.65):
            iron = np.array([0.2, 0.2, 0.21])
            board(self.paint, at, 1.2, floor + level, floor + level + 0.09, 0.085, iron)
        board(
            self.glass, at + 0.45, 0.09, floor + 1.0, floor + 1.09, 0.12, rgb("#d9b24a")
        )
        board(self.tiles, at, 1.9, floor + 2.45, floor + 2.56, 0.45, rgb("#b0583a"), 4)

    def flag(self, board: Any, at: float, floor: float, team: str) -> None:
        cloth, light = rgb(CLOTH[team]), np.array([0.94, 0.89, 0.77])
        low, high = floor + 1.75, floor + 4.1
        board(self.wood, at, 1.5, high, high + 0.09, 0.12, np.array([0.45, 0.3, 0.2]))
        board(self.paint, at, 1.2, low, high, 0.05, cloth)
        for edge in (-0.52, 0.52):
            board(self.paint, at + edge, 0.06, low, high, 0.056, light)
        # The sign of the team: red has a square on its corner, blue has bars.
        middle = (low + high) / 2 + 0.15
        if team == "red":
            for n in range(6):
                wide = 0.72 * (1 - abs(n - 2.5) / 3)
                bottom = middle + (n - 3) * 0.12
                board(self.paint, at, wide, bottom, bottom + 0.12, 0.056, light)
        else:
            for n in (-1, 0, 1):
                bottom = middle + n * 0.27 - 0.07
                board(self.paint, at, 0.68, bottom, bottom + 0.14, 0.056, light)

    # -- the roofs --------------------------------------------------------------

    def draw_roofs(self) -> None:
        # How far each corner is from the edge of its house, so the roofs go up.
        house = np.pad(np.where(self.is_pile, -2, self.house), 1, constant_values=-1)
        inner = np.ones((self.rows + 1, self.columns + 1), bool)
        for i, j in AROUND:
            inner &= (
                house[i : i + self.rows + 1, j : j + self.columns + 1]
                == house[: self.rows + 1, : self.columns + 1]
            )
        rise = np.zeros(inner.shape)
        for _ in range(5):
            rise += inner
            inner = ~spread(~inner, 1)
        for r, c in np.argwhere(self.house >= 0).tolist():
            one = self.house[r, c]
            top = self.top[r, c]
            if self.is_pile[r, c]:
                places = [(c + right, r + up, top) for up, right in AROUND]
                if self.is_post[r, c]:
                    self.face(
                        self.stone, places, self.mixed(r, RED_STONE, BLUE_STONE), AROUND
                    )
                else:
                    self.face(
                        self.crate, places, rgb("#d0a469") * self.tint[r, c], AROUND
                    )
                continue
            heights = [
                top + 0.1 + 0.42 * rise[r + up, c + right] for up, right in AROUND
            ]
            places = [
                (c + right, r + up, heights[n]) for n, (up, right) in enumerate(AROUND)
            ]
            # The tiles go down to the edge that is lower.
            slope_y = abs(heights[3] - heights[0]) + abs(heights[2] - heights[1])
            slope_x = abs(heights[1] - heights[0]) + abs(heights[2] - heights[3])
            uv = [
                ((c + right) / 4, (r + up) / 4) if slope_y >= slope_x
                else ((r + up) / 4, (c + right) / 4)
                for up, right in AROUND
            ]  # fmt: skip
            self.face(self.tiles, places, self.roofs[one], uv)
            # The side of a house that stands above the next house.
            for (up, right), first, second in SIDES:
                other = r + up, c + right
                inside = 0 <= other[0] < self.rows and 0 <= other[1] < self.columns
                if not inside or self.is_floor[other] or self.house[other] == one:
                    continue
                low = self.top[other] if self.house[other] >= 0 else top - 6
                if low < top:
                    ends = [
                        (c + AROUND[n][1], r + AROUND[n][0]) for n in (first, second)
                    ]
                    self.upright(
                        self.plaster,
                        *ends,
                        (low,) * 2,
                        (top + 0.1,) * 2,
                        self.walls[one],
                        6,
                    )

    # -- far away ---------------------------------------------------------------

    def draw_far_away(self) -> None:
        """Draw what is around the town: two towers, the hills, and the sky."""
        depth = np.zeros((self.rows, self.columns))
        inner = ~self.is_floor
        while inner.any():
            depth += inner
            inner = ~spread(~inner, 1)
        third = self.rows // 3
        for begin, team in ((0, "red"), (2 * third, "blue")):
            part = depth[begin : begin + third].copy()
            part[:, :6] = part[:, -6:] = 0
            # Near the streets, and not in the middle of nothing.
            part[part > 6] = 0
            r, c = np.unravel_index(part.argmax(), part.shape)
            self.tower(float(c), float(r + begin), team)

        middle = np.array([self.columns / 2, self.rows / 2])
        turn = np.linspace(0, 2 * np.pi, 97)
        way = np.stack([np.cos(turn), np.sin(turn)], -1)
        hills = [
            (190, 30, "#8d9a74", 5),
            (225, 48, "#93a59a", 3),
            (262, 72, "#a5b7c4", 2),
        ]
        for away, high, color, bends in hills:
            shape = (
                0.55
                + 0.25 * np.sin(turn * bends + away)
                + 0.2 * np.sin(turn * (2 * bends + 3))
            )
            for n in range(96):
                a, b = middle + way[n] * away, middle + way[n + 1] * away
                tops = high * shape[n], high * shape[n + 1]
                self.upright(
                    self.light, a, b, (-30, -30), tops, rgb(color), 9, (1.12, 1)
                )
        # The sky: light near the ground, and a deeper blue above.
        levels = np.linspace(-0.12, 1, 13) * np.pi / 2
        far = 330
        for low, high in pairwise(levels):
            for n in range(0, 96, 4):
                corners = [
                    (*(middle + way[m] * far * np.cos(level)), far * np.sin(level))
                    for m, level in ((n, low), (n + 4, low), (n + 4, high), (n, high))
                ]
                share = (
                    np.clip(np.array([low, low, high, high]) / 1.1, 0, 1)[:, None]
                    ** 0.6
                )
                colors = rgb("#e9dfc6") * (1 - share) + rgb("#5b9bd0") * share
                self.face(self.light, corners, colors, AROUND)
        self.draw_clouds(middle)

    def draw_clouds(self, middle: Any) -> None:
        """Draw flat painted clouds: many wide soft shapes in front of the sky."""
        for _ in range(16):
            turn = self.dice.uniform(0, 2 * np.pi)
            up = self.dice.uniform(0.2, 0.62)
            size = self.dice.uniform(18, 42)
            for n in range(7):
                puff = turn + (n - 3) * size * 0.0011 * self.dice.uniform(0.8, 1.2)
                wide = size * (1 - abs(n - 3) / 4.5) * 0.42
                high = up + 0.02 * self.dice.uniform(0, 1)
                away = 312 - n
                center = np.array(
                    [
                        np.cos(puff) * np.cos(high),
                        np.sin(puff) * np.cos(high),
                        np.sin(high),
                    ]
                )
                side = np.array([-np.sin(puff), np.cos(puff), 0])
                over = np.cross(center, side)
                place = np.array([*middle, 0]) + center * away
                angle = np.linspace(0, np.pi, 9)
                rim = [
                    place + side * np.cos(a) * wide + over * np.sin(a) * wide * 0.62
                    for a in angle
                ]
                flat_side = place - over * wide * 0.12
                for a, b in pairwise(rim):
                    white, gray = rgb("#fbf6e8"), rgb("#d6dde0")
                    self.face(
                        self.light,
                        [flat_side, a, b, flat_side],
                        [gray, white, white, gray],
                        AROUND,
                    )

    def tower(self, x: float, y: float, team: str) -> None:
        """Draw a high tower, so that a person knows which way to go."""
        blue = team == "blue"
        wall = rgb("#c3ced2" if blue else "#dfb27c")
        base = float(self.high[np.isfinite(self.high)].mean())
        self.block(
            self.plaster, (x - 2, y - 2, base), (x + 2, y + 2, base + 17), wall, 6
        )
        for level in (9, 13, 17):
            low, high = (
                (x - 2.2, y - 2.2, base + level),
                (x + 2.2, y + 2.2, base + level + 0.4),
            )
            self.block(self.stone, low, high, wall * 1.1)
        for i in (-1, 1):
            for j in (-1, 1):
                post = x + i * 1.6, y + j * 1.6
                low = (post[0] - 0.35, post[1] - 0.35, base + 17.4)
                self.block(
                    self.stone, low, (post[0] + 0.35, post[1] + 0.35, base + 20.4), wall
                )
        self.block(
            self.glass,
            (x - 0.7, y - 0.7, base + 18.4),
            (x + 0.7, y + 0.7, base + 19.8),
            rgb("#b08a3e"),
        )
        self.block(
            self.stone,
            (x - 2.2, y - 2.2, base + 20.4),
            (x + 2.2, y + 2.2, base + 20.8),
            wall,
        )
        tip, color = (x, y, base + 24), rgb(BLUE_ROOF if blue else RED_ROOF)
        ends = [
            (x + 2.4 * (2 * right - 1), y + 2.4 * (2 * up - 1), base + 20.8)
            for up, right in AROUND
        ]
        for n in range(4):
            corners = [ends[n], ends[(n + 1) % 4], tip, tip]
            self.face(
                self.tiles, corners, color, [(0, 1), (1.2, 1), (0.6, 0), (0.6, 0)]
            )
        # A flag of the team on each side.
        for out in (-1, 1):
            low, high = (
                (x - 0.9, y + out * 2.02, base + 9.6),
                (x + 0.9, y + out * 2.1, base + 12.9),
            )
            self.block(self.paint, low, high, rgb(CLOTH[team]))
            low, high = (
                (x + out * 2.02, y - 0.9, base + 9.6),
                (x + out * 2.1, y + 0.9, base + 12.9),
            )
            self.block(self.paint, low, high, rgb(CLOTH[team]))


def plan(floor: Any, zones: Any) -> Any:
    """Return the map from above, as a picture: a higher floor is lighter, and the
    zones are yellow. It has 6 pixels for each cell, and the blue side is at the top."""
    is_floor = floor < SOLID
    low, high = floor[is_floor].min(), floor[is_floor].max()
    light = 0.42 + 0.4 * (np.where(is_floor, floor, low) - low) / (high - low)
    shown = light[..., None] * rgb("#e8dcc4")
    y, x = np.indices(floor.shape) + 0.5
    for left, down, right, up, *_ in zones:
        inside = (x > left) & (x < right) & (y > down) & (y < up)
        shown[inside] = light[inside][:, None] * rgb("#ffb629") * 1.25
    shown[~is_floor] = rgb("#2b2622")
    return np.repeat(np.repeat(shown[::-1], 6, 0), 6, 1)


if __name__ == "__main__":
    # python -m examples.arena.art.town name-of-the-map.npz folder
    given = np.load(sys.argv[1])
    cell = float(given["cell"])
    zones = given["sites" if "sites" in given else "points"]
    zones = (zones - [*given["origin"], *given["origin"], 0, 0]) / cell
    name, folder = Path(sys.argv[1]).stem, Path(sys.argv[2])
    Town(given["floor"], cell, zones).save(folder / f"map-{name}.glb")
    (folder / f"plan-{name}.png").write_bytes(png(plan(given["floor"], zones)))
