"""A game with no ``render`` shows the frames its environment draws."""

from __future__ import annotations

import base64
import struct
import zlib
from typing import Any, cast

import gymnasium
import numpy as np

from mug.content import Game, Human, Study
from mug.game.env import StepResult
from mug.game.frames import frame_scene, paint_frame, png_of
from mug.game.surface import Surface


class Dot(gymnasium.Env[Any, Any]):
    """A red square that moves right, drawn with numpy alone."""

    metadata = {"render_modes": ["rgb_array"], "render_fps": 10}  # noqa: RUF012

    def __init__(self) -> None:
        self.action_space = cast("Any", gymnasium.spaces.Discrete(2))
        self.observation_space = cast("Any", gymnasium.spaces.Discrete(40))
        self.at = 0

    def reset(self, *, seed: int | None = None, options: Any = None) -> Any:
        self.at = 0
        return self.at, {}

    def step(self, action: Any) -> Any:
        self.at = min(self.at + 1, 30)
        return self.at, 0.0, False, False, {}

    def render(self) -> Any:
        frame = np.full((30, 40, 3), 255, dtype=np.uint8)
        frame[10:20, self.at : self.at + 10] = (255, 0, 0)
        return frame


KEYS: dict[str, Any] = {
    "keys": {"ArrowLeft": 0, "ArrowRight": 1},
    "held_actions": True,
    "default_action": 0,
}


def test_a_png_holds_the_pixels_it_was_made_from() -> None:
    frame = Dot().render()
    png = png_of(frame)

    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    assert struct.unpack(">II", png[16:24]) == (40, 30)
    length = struct.unpack(">I", png[33:37])[0]
    rows = zlib.decompress(png[41 : 41 + length])
    assert rows[1 : 1 + 40 * 3] == frame[0].tobytes()


def test_a_game_with_no_render_shows_the_frames_of_its_environment() -> None:
    plays = Study(Game("dot", Dot, seats={"agent": Human()}, **KEYS)).game_activities[
        "dot"
    ]
    assert plays.render is paint_frame
    assert plays.scene is frame_scene

    env = Dot()
    surface = Surface()
    paint_frame(surface, StepResult(0, 0.0, False, False, {"scene": frame_scene(env)}))
    (command,) = surface.commands()

    assert command.op == "image"
    assert command.extras is not None
    assert base64.b64decode(command.extras["png"]) == png_of(env.render())
