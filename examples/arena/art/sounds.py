"""The sounds of the arena, made from noise and tones. No sound file of another game is
used.

These modules use ASD-STE100 Simplified Technical English.
"""

from __future__ import annotations

import wave
from pathlib import Path
from typing import Any

import numpy as np

RATE = 22050


def times(seconds: float) -> Any:
    return np.arange(int(seconds * RATE)) / RATE


def noise(seconds: float, low: float, high: float) -> Any:
    """Return a hiss with only the tones from ``low`` to ``high``, in hertz."""
    count = int(seconds * RATE)
    tones = np.fft.rfft(np.random.default_rng(count).normal(size=count))
    pitch = np.fft.rfftfreq(count, 1 / RATE)
    made = np.fft.irfft(tones * ((pitch > low) & (pitch < high)), count)
    return made / np.abs(made).max()


def drop(seconds: float, first: float, last: float) -> Any:
    """Return a tone that goes from the pitch ``first`` to ``last``."""
    pitch = last + (first - last) * np.exp(-times(seconds) * 5 / seconds)
    return np.sin(2 * np.pi * np.cumsum(pitch) / RATE)


def fade(sound: Any, half: float) -> Any:
    """Make a sound quieter: it halves in each ``half`` seconds."""
    return sound * 0.5 ** (np.arange(len(sound)) / RATE / half)


def tune(notes: list[float], each: float, last: float) -> Any:
    """Return some notes of a horn. The last note is longer."""
    made = np.zeros(int((each * (len(notes) - 1) + last) * RATE))
    for number, note in enumerate(notes):
        long = last if number == len(notes) - 1 else each * 1.4
        t = times(long)
        horn = sum(np.sin(2 * np.pi * note * k * t) / k**1.5 for k in range(1, 7))
        start = int(number * each * RATE)
        part = fade(horn * np.minimum(1, t / 0.015), long / 4)
        part = part[: len(made) - start]
        made[start : start + len(part)] += part
    return made


def clatter() -> Any:
    """Return a pop, and then many small bricks that fall on a floor."""
    made = np.zeros(int(1.5 * RATE))
    pop = fade(noise(0.4, 80, 1800), 0.04) + fade(drop(0.4, 260, 60), 0.05)
    made[: len(pop)] += 1.4 * pop
    chance = np.random.default_rng(7)
    for _ in range(46):
        start = int(chance.uniform(0.12, 1.3) * RATE)
        pitch, t = chance.uniform(1400, 3800), times(0.06)
        click = np.sin(2 * np.pi * pitch * t) + 0.6 * np.sin(
            2 * np.pi * 1.6 * pitch * t
        )
        loud = chance.uniform(0.15, 0.6) * (1.4 - start / RATE)
        made[start : start + len(t)] += loud * fade(click, 0.006)
    return made


def build(folder: Path) -> None:
    """Write all the sounds."""
    click = fade(noise(0.08, 900, 5000), 0.008)
    made = {
        "shot": fade(noise(0.6, 150, 2600), 0.07) + fade(drop(0.6, 190, 45), 0.09),
        "blast": fade(noise(1.4, 30, 900), 0.16) + fade(drop(1.4, 110, 28), 0.18),
        "bricks": clatter(),
        "reload": np.concatenate([click, np.zeros(1500), 0.7 * click]),
        "hit": fade(np.sin(2 * np.pi * 1320 * times(0.2)), 0.03)
        + fade(np.sin(2 * np.pi * 1980 * times(0.2)), 0.03),
        "hurt": fade(noise(0.25, 60, 500), 0.04) + fade(drop(0.25, 170, 70), 0.05),
        # The two feet are not the same, so that a run is not one sound again and again.
        "left": fade(noise(0.12, 90, 1100), 0.012),
        "right": fade(noise(0.13, 90, 850), 0.013),
        "jump": 0.5 * fade(noise(0.2, 200, 1500), 0.03)
        + fade(drop(0.2, 150, 300), 0.04),
        "land": fade(noise(0.25, 40, 700), 0.03) + fade(drop(0.25, 120, 50), 0.04),
        "heal": np.sin(np.pi * times(0.4) / 0.4)
        * (drop(0.4, 520, 660) + drop(0.4, 780, 990)),
        "back": fade(drop(0.7, 300, 900), 0.15) + fade(drop(0.7, 450, 1350), 0.12),
        "capture": tune([392, 523, 659], 0.13, 0.7),
        "win": tune([392, 392, 523, 659, 784], 0.16, 1.2),
        "lose": tune([392, 370, 349, 262], 0.24, 1.2),
    }
    for name, sound in made.items():
        sound = sound / np.abs(sound).max()
        # The last part goes to nothing, so that the end makes no click.
        end = np.minimum(1, np.arange(len(sound), 0, -1) / 400)
        with wave.open(str(folder / f"{name}.wav"), "wb") as file:
            file.setparams((1, 2, RATE, 0, "NONE", ""))
            file.writeframes((sound * end * 32000).astype("<i2").tobytes())
