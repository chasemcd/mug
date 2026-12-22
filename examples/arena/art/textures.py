"""Painted textures, made with numbers. Each one repeats without an edge.

The look is a hand-painted one: a few flat tones, wide soft strokes, and light edges,
and no small photo details.
"""

from __future__ import annotations

from typing import Any

import numpy as np

SIZE = 512


def noise(seed: int, x: float, y: float) -> Any:
    """Return soft noise from about -1 to 1. ``x`` and ``y`` say how long the spots
    are in each direction, in pixels."""
    plain = np.random.default_rng(seed).normal(size=(SIZE, SIZE))
    wave_y = np.fft.fftfreq(SIZE)[:, None]
    wave_x = np.fft.rfftfreq(SIZE)[None]
    keep = np.exp(-2 * (np.pi**2) * ((wave_x * x) ** 2 + (wave_y * y) ** 2) / 4)
    soft = np.fft.irfft2(np.fft.rfft2(plain) * keep, (SIZE, SIZE))
    return np.clip(soft / soft.std() / 2, -1.2, 1.2)


def paint(tone: Any, color: Any, seed: int, amount: float = 0.05) -> Any:
    """Return a picture: a colour, light and dark as ``tone`` says, with strokes."""
    strokes = noise(seed, 40, 6) * 0.5 + noise(seed + 1, 90, 90)
    # Steps in the strokes look like a brush and not like fog.
    strokes = np.round(strokes * 3) / 3 * 0.6 + strokes * 0.4
    light = tone + amount * strokes
    warm = np.array([1.02, 1.0, 0.97])
    shown = np.asarray(color)[None, None] * light[..., None]
    return shown * np.where(light[..., None] > 1, warm, 1)


def grid() -> tuple[Any, Any]:
    down, right = np.mgrid[0:SIZE, 0:SIZE]
    return right / SIZE, down / SIZE


def plaster() -> Any:
    """A wall with old paint: large soft spots, and some darker marks."""
    tone = 0.93 + 0.05 * noise(1, 120, 160)
    old = np.clip(noise(4, 60, 90) - 0.55, 0, 0.12) / 0.12
    return paint(tone - 0.07 * old, (1, 1, 1), 2, 0.035)


def blocks(rows: int, columns: int, gap: float, seed: int, color: Any) -> Any:
    """A wall of cut stones in rows. Each stone has its own tone."""
    x, y = grid()
    bend = noise(seed + 9, 30, 30) * 0.004
    y = (y + bend) % 1
    row = np.floor(y * rows).astype(int)
    x = (x + bend + (row % 2) * 0.5 / columns) % 1
    column = np.floor(x * columns).astype(int)
    tones = np.random.default_rng(seed).uniform(-0.1, 0.1, (rows, columns))
    in_x = np.minimum(x * columns % 1, 1 - x * columns % 1) / columns
    in_y = np.minimum(y * rows % 1, 1 - y * rows % 1) / rows
    edge = np.minimum(in_x, in_y)
    tone = 0.92 + tones[row % rows, column % columns]
    # A light edge at the top of a stone, a dark one at its bottom.
    tone = tone + 0.1 * ((y * rows % 1) < 0.12) - 0.1 * ((y * rows % 1) > 0.88)
    tone = np.where(edge < gap, 0.55, tone)
    return paint(tone, color, seed + 1)


def paving(seed: int, count: int, color: Any) -> Any:
    """Flat stones of many shapes on the ground."""
    dice = np.random.default_rng(seed)
    side = int(count**0.5)
    # One stone near each place of a grid, so that the stones have a like size.
    middle = np.stack(np.mgrid[0:side, 0:side], -1).reshape(-1, 2) + 0.5
    middle = (middle + dice.uniform(-0.32, 0.32, middle.shape)) / side
    x, y = grid()
    near = np.full((SIZE, SIZE), 9.0)
    second = near.copy()
    which = np.zeros((SIZE, SIZE), int)
    for number, (a, b) in enumerate(middle):
        far_x, far_y = np.abs(x - a), np.abs(y - b)
        far_x, far_y = np.minimum(far_x, 1 - far_x), np.minimum(far_y, 1 - far_y)
        # Between a round distance and a square one: stones with cut sides.
        away = 0.5 * np.hypot(far_x, far_y) + 0.5 * np.maximum(far_x, far_y)
        is_nearer = away < near
        second = np.where(is_nearer, near, np.minimum(second, away))
        which = np.where(is_nearer, number, which)
        near = np.minimum(near, away)
    edge = (second - near) * side
    tone = 0.93 + dice.uniform(-0.08, 0.08, len(middle))[which]
    tone = np.where(edge < 0.16, tone + 0.05, tone)
    tone = np.where(edge < 0.07, 0.68, tone)
    return paint(tone, color, seed + 1, 0.045)


def roof() -> Any:
    """Rows of round clay tiles."""
    x, y = grid()
    columns, rows = 10, 6
    row = np.floor(y * rows).astype(int)
    column = np.floor(x * columns).astype(int)
    tones = np.random.default_rng(5).uniform(-0.09, 0.09, (rows, columns))
    curve = np.sin((x * columns % 1) * np.pi)
    down = y * rows % 1
    tone = 0.62 + 0.38 * curve**0.7 + tones[row, column]
    tone = tone * (1 - 0.35 * np.clip((0.2 - down) / 0.2, 0, 1)) + 0.07 * (down > 0.9)
    return paint(tone, (1, 1, 1), 6, 0.04)


def wood() -> Any:
    """Standing boards with long strokes."""
    x, _ = grid()
    boards = 6
    board = np.floor(x * boards).astype(int)
    tones = np.random.default_rng(7).uniform(-0.09, 0.09, boards)
    edge = np.minimum(x * boards % 1, 1 - x * boards % 1)
    lines = noise(8, 4, 160)
    tone = 0.9 + tones[board] + 0.07 * np.round(lines * 2) / 2
    tone = np.where(edge < 0.035, 0.5, tone) + 0.06 * ((edge > 0.035) & (edge < 0.07))
    return paint(tone, (1, 1, 1), 9, 0.02)


def crate() -> Any:
    """One side of a wood box: a frame, boards, and a bar from corner to corner."""
    x, y = grid()
    board = np.floor(y * 5).astype(int)
    tones = np.array([0.0, 0.07, -0.05, 0.04, -0.03])
    tone = 0.74 + tones[board] + 0.05 * noise(11, 120, 4)
    tone = np.where(np.abs(y * 5 % 1 - 0.5) > 0.46, 0.45, tone)

    def bar(away: Any, wide: float, light: float) -> None:
        nonlocal tone
        tone = np.where(away < wide + 0.018, 0.42, tone)
        tone = np.where(away < wide, light + 0.05 * noise(12, 60, 5), tone)

    bar(np.abs(x - y) / 2**0.5, 0.055, 0.9)
    bar(np.minimum(np.minimum(x, 1 - x), np.minimum(y, 1 - y)), 0.11, 0.98)
    return paint(tone, (1, 1, 1), 13, 0.02)
