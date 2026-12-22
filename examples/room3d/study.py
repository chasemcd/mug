"""A 3D game in the browser: walk around a room, aim with the mouse, hit a ball.

It is the smallest game that shows three things together:

- ``controls`` makes one action from the keys and the mouse.
- ``render`` draws a 3D world, and then the score on top of it.
- The browser of the participant runs the game, so the mouse has no delay.

Run it from the top folder of the repository::

    uv run python -m examples.room3d.study
"""

from __future__ import annotations

import math
from typing import Any, ClassVar

import gymnasium
from gymnasium import spaces

from mug import Choice, Form, Game, Human, Page, Study

INSTRUCTIONS = """
# Hit the ball

A ball bounces around the room. Hit it as many times as you can in one minute.

- Move the **mouse** to look around.
- **W**, **A**, **S** and **D** walk. **Space** jumps, also onto the blocks.
- The **left mouse button** shoots.
- **Esc** gives the mouse pointer back. Click the picture to play on.
"""

# How far one pixel of mouse movement turns the view, in radians.
SENSITIVITY = 0.002
# The room goes from -HALF to HALF on each side. One unit is about one metre.
HALF = 6.0
# The blocks in the room: x, y, width, depth, height.
BLOCKS = [
    (-3.5, 1.5, 1.5, 1.5, 1.2),
    (2.0, 2.0, 1.0, 2.5, 2.0),
    (-2.0, -3.5, 3.0, 0.8, 0.8),
    (3.0, -3.0, 1.2, 1.2, 1.6),
]
EYE = 1.6  # the height of the eyes
BODY = 0.3  # how near a person can come to a wall or a block
BALL = 0.35  # the radius of the ball
CEILING = 3.0  # the ball stays below this height
JUMP, GRAVITY = 0.09, 0.004  # a jump goes one metre up
# Where the ball starts, and starts again after each hit.
STARTS = [(0.0, 4.0, 1.8), (-4.5, -1.0, 1.2), (4.5, 0.0, 2.2), (0.0, 0.0, 1.0)]


# The server plays each run again and compares it with the browser, digit for digit.
# The two compute the last digit of a sine differently, so the game rounds it off.
def sin(angle: float) -> float:
    return round(math.sin(angle), 9)


def cos(angle: float) -> float:
    return round(math.cos(angle), 9)


class Room(gymnasium.Env[Any, Any]):
    """One person in a room with a ball that bounces."""

    metadata: ClassVar[dict[str, Any]] = {"render_modes": [], "render_fps": 60}
    max_steps = 3600  # one minute

    def __init__(self) -> None:
        one = spaces.Box(-1, 1)
        self.action_space = spaces.Dict(
            {
                "forward": one,
                "right": one,
                "turn": spaces.Box(-math.pi, math.pi),
                "aim": spaces.Box(-math.pi, math.pi),
                "jump": spaces.Discrete(2),
                "fire": spaces.Discrete(2),
            }
        )
        self.observation_space = spaces.Box(-10_000, 10_000, (10,))

    def reset(self, *, seed: int | None = None, options: Any = None) -> Any:
        super().reset(seed=seed)
        self.x, self.y, self.yaw, self.pitch = 0.0, -5.0, math.pi / 2, 0.0
        self.z = self.rise = 0.0  # the height of the feet, and their speed up
        self.time = self.score = self.wait = self.flash = 0
        self.start_ball()
        return self.seen(), {}

    def start_ball(self) -> None:
        self.ball = list(STARTS[self.score % len(STARTS)])
        self.speed = [0.045, -0.035, 0.02]

    def move_ball(self) -> None:
        """Move the ball. It bounces off the walls, the floor and the blocks."""
        for side in range(3):
            there = list(self.ball)
            there[side] += self.speed[side]
            if ball_fits(*there):
                self.ball = there
            else:
                self.speed[side] = -self.speed[side]

    def seen(self) -> list[float]:
        me = [self.x, self.y, self.z + EYE, self.yaw, self.pitch]
        return [*me, *self.ball, float(self.score), float(self.flash)]

    def free(self, x: float, y: float) -> bool:
        """Say if a person can go here: inside the walls, and not into a block
        that is higher than the feet."""
        inside = max(abs(x), abs(y)) <= HALF - BODY
        return inside and top_below(x, y, BODY) <= self.z

    def on_target(self) -> bool:
        """Say if the line of sight goes through the ball. Blocks do not stop it."""
        away = [
            self.ball[0] - self.x,
            self.ball[1] - self.y,
            self.ball[2] - self.z - EYE,
        ]
        look = direction(self.yaw, self.pitch)
        along = sum(a * b for a, b in zip(away, look, strict=True))
        return along > 0 and sum(a * a for a in away) - along**2 < BALL**2

    def step(self, action: Any) -> Any:
        self.time += 1
        self.yaw = (self.yaw + action["turn"]) % (2 * math.pi)
        self.pitch = max(-1.5, min(1.5, self.pitch + action["aim"]))
        # Walking on a diagonal is not faster than walking straight.
        length = max(1.0, math.hypot(action["forward"], action["right"]))
        ahead, right = action["forward"] / length, action["right"] / length
        east, north = cos(self.yaw), sin(self.yaw)
        x = self.x + 0.06 * (ahead * east + right * north)
        y = self.y + 0.06 * (ahead * north - right * east)
        # Each direction is tried alone, so a person slides along a wall.
        if self.free(x, self.y):
            self.x = x
        if self.free(self.x, y):
            self.y = y
        floor = top_below(self.x, self.y, BODY)
        if action["jump"] and self.z == floor:
            self.rise = JUMP
        self.z, self.rise = self.z + self.rise, self.rise - GRAVITY
        if self.z <= floor:
            self.z, self.rise = floor, 0.0
        self.wait, self.flash = max(0, self.wait - 1), max(0, self.flash - 1)
        reward = 0.0
        if action["fire"] and self.wait == 0:
            self.wait, self.flash = 20, 6
            if self.on_target():
                self.score += 1
                reward = 1.0
                self.start_ball()
        self.move_ball()
        return self.seen(), reward, False, self.time >= self.max_steps, {}


def top_below(x: float, y: float, margin: float) -> float:
    """Return the height of the highest block at a place, or 0 for the floor. A
    place that is nearer than ``margin`` to a block is at that block."""
    return max(
        [0.0]
        + [
            high
            for left, low, width, deep, high in BLOCKS
            if left - margin < x < left + width + margin
            and low - margin < y < low + deep + margin
        ]
    )


def ball_fits(x: float, y: float, z: float) -> bool:
    """Say if the ball can be here and touch nothing."""
    inside = max(abs(x), abs(y)) <= HALF - BALL and z <= CEILING - BALL
    return inside and z >= top_below(x, y, BALL) + BALL


def direction(yaw: float, pitch: float) -> tuple[float, float, float]:
    """Return the line of sight: a step of length one."""
    flat = cos(pitch)
    return flat * cos(yaw), flat * sin(yaw), sin(pitch)


def room() -> Any:
    """Make the room."""
    return Room()


def controls(keys: Any, mouse: Any) -> dict[str, Any]:
    """Make the action of one frame from the keys and the mouse."""
    return {
        "forward": ("w" in keys) - ("s" in keys),
        "right": ("d" in keys) - ("a" in keys),
        "turn": -mouse.dx * SENSITIVITY,
        "aim": -mouse.dy * SENSITIVITY,
        "jump": int(" " in keys),
        "fire": int(mouse.left),
    }


def render(surface: Any, step: Any) -> None:
    """Draw the room, and the cross and the score on top of it."""
    x, y, eye, yaw, pitch, ball_x, ball_y, ball_z, score, flash = step.observation
    surface.sky("#bcd4e6", fog=40)
    surface.daylight("day", strength=1.2)
    surface.sun("sun", toward=(0.5, 0.35, -1), strength=2.5, shadows=True)

    side = 2 * HALF
    surface.box(
        "floor", corner=(-HALF, -HALF, -0.1), size=(side, side, 0.1), color="#d9d2c3"
    )
    for name, corner, size in [
        ("north", (-HALF, HALF, 0), (side, 0.2, 2.5)),
        ("south", (-HALF, -HALF - 0.2, 0), (side, 0.2, 2.5)),
        ("east", (HALF, -HALF, 0), (0.2, side, 2.5)),
        ("west", (-HALF - 0.2, -HALF, 0), (0.2, side, 2.5)),
    ]:
        surface.box(name, corner=corner, size=size, color="#8fa3ad")
    for number, (left, low, width, deep, high) in enumerate(BLOCKS):
        surface.box(
            f"block-{number}",
            corner=(left, low, 0),
            size=(width, deep, high),
            color="#c96f4a",
        )
    surface.sphere("ball", at=(ball_x, ball_y, ball_z), radius=BALL, color="#f2c230")
    surface.eyes(at=(x, y, eye), yaw=yaw, pitch=pitch)
    if flash:
        ahead, across, up = direction(yaw, pitch)
        # The shot starts at the right hand, in front of the eyes and below them.
        hand = (
            x + 0.25 * across + 0.8 * ahead,
            y - 0.25 * ahead + 0.8 * across,
            eye - 0.25 + 0.8 * up,
        )
        end = (x + 9 * ahead, y + 9 * across, eye + 9 * up)
        surface.beam("shot", start=hand, end=end, width=0.02, color="#fff3b0")

    surface.line(points=[(0.49, 0.5), (0.51, 0.5)], color="#ffffff")
    surface.line(points=[(0.5, 0.48), (0.5, 0.52)], color="#ffffff")
    surface.text(
        text=f"Hits: {int(score)}", x=0.03, y=0.07, font_size=22, color="#20303a"
    )


def room_study() -> Study:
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
        Page("instructions", INSTRUCTIONS),
        Game(
            "room",
            room,
            client_side=True,
            seats={"agent": Human()},
            controls=controls,
            render=render,
            size=(960, 540),
            start_button=True,
        ),
        Page("debrief", "# Thank you\n\nThat is the end of the study."),
    )


if __name__ == "__main__":
    room_study().run()
