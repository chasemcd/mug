"""The arena is played in a real browser, and the server gets the same match.

The arena's package is not in the repository, so this test runs only where
``examples/arena/build.sh`` has made it.

These modules use ASD-STE100 Simplified Technical English.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest
from example_server import serving
from playwright.sync_api import Page
from test_3d_game_browser import _colors, _episode, screen

from examples.arena.study import Arena, controls, render, scene
from mug import Game, Human, Study
from mug import Page as Words
from mug.content.assets import Asset
from mug.storage import InMemoryStore

pytest.importorskip("mug_arena")
__all__ = ["screen"]
DIST = Path(__file__).parents[2] / "examples/arena/dist"

_TURN = """([x, y, shoot]) => {
  const say = (type, more) =>
    document.dispatchEvent(new MouseEvent(type, { button: 0, ...more }));
  say('mousemove', { movementX: x, movementY: y });
  if (shoot) { say('mousedown'); say('mouseup'); }
}"""


def short_arena() -> Any:
    made = Arena()
    made.max_steps = 480
    return made


def test_a_match_is_drawn_and_verifies(screen: Page) -> None:
    store = InMemoryStore()
    study = Study(
        Game(
            "arena",
            short_arena,
            client_side=True,
            seats={"agent": Human()},
            controls=controls,
            scene=scene,
            render=render,
            assets=[Asset(one.stem, str(one)) for one in DIST.glob("*.glb")],
            packages=[str(DIST / "mug_arena-0.1.0-py3-none-any.whl")],
            size=(640, 360),
            start_button=True,
        ),
        Words("end", "The end."),
    )
    with serving(study, store=store) as address:
        screen.goto(address)
        screen.get_by_role("button", name="Play").click(timeout=120_000)
        screen.wait_for_function("document.pointerLockElement !== null")
        time.sleep(1)
        assert len(_colors(screen)) > 200
        screen.keyboard.down("w")
        for _ in range(12):
            screen.evaluate(_TURN, [35, 2, True])
            time.sleep(0.2)
        screen.keyboard.up("w")
        screen.get_by_text("The end.").wait_for(timeout=120_000)
        episode = _episode(store)
    assert episode["frame_count"] == 480
    assert episode["verification"] == "deterministic"
