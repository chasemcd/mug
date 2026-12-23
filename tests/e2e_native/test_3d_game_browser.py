"""A 3D game is played with the mouse in a real browser, and it verifies.

Chromium draws with its software renderer, so these tests do not use a GPU.

These modules use ASD-STE100 Simplified Technical English.
"""

from __future__ import annotations

import base64
import json
import struct
import sys
import time
import wave
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any, ClassVar

import gymnasium
import pytest
from example_server import serving
from gymnasium import spaces
from playwright.sync_api import BrowserType, Page

from examples.room3d.study import Room, controls, render
from mug import Game, Human, Study
from mug import Page as Words
from mug.content.assets import Asset
from mug.storage import InMemoryStore


@pytest.fixture
def screen(browser_type: BrowserType) -> Iterator[Page]:
    browser = browser_type.launch(
        args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
    )
    yield browser.new_page(viewport={"width": 1200, "height": 850})
    browser.close()


def short_room() -> Any:
    made = Room()
    made.max_steps = 360
    return made


# Decode a screenshot in the page, and count the pixels of each colour.
_COUNT = """async (png) => {
  const file = await (await fetch('data:image/png;base64,' + png)).blob();
  const picture = await createImageBitmap(file);
  const pen = new OffscreenCanvas(picture.width, picture.height).getContext('2d');
  pen.drawImage(picture, 0, 0);
  const data = pen.getImageData(0, 0, picture.width, picture.height).data;
  const counts = {};
  for (let i = 0; i < data.length; i += 4) {
    const color = data[i] + ',' + data[i + 1] + ',' + data[i + 2];
    counts[color] = (counts[color] ?? 0) + 1;
  }
  return counts;
}"""


def _colors(page: Page) -> dict[tuple[int, ...], int]:
    """Count the pixels of each colour in the picture of the game."""
    shot = base64.b64encode(page.locator("canvas.canvas").screenshot()).decode()
    counts = page.evaluate(_COUNT, shot)
    return {tuple(map(int, color.split(","))): n for color, n in counts.items()}


def _episode(store: InMemoryStore) -> dict[str, Any]:
    for _ in range(80):
        for key, state in store.scan_aggregates():
            if key.startswith("episode_") and isinstance(state, dict):
                return state
        time.sleep(0.25)
    raise AssertionError("the browser played the round and nothing was recorded")


def _reported_actions(sent: list[str]) -> list[Any]:
    """Return the actions in the messages that the browser sent, in order."""
    found: list[Any] = []

    def look(value: Any) -> None:
        if isinstance(value, dict):
            if isinstance(value.get("actions"), list):
                found.extend(value["actions"])
            for one in value.values():
                look(one)

    for text in sent:
        look(json.loads(text))
    return found


def test_the_mouse_turns_shoots_and_the_run_verifies(screen: Page) -> None:
    store = InMemoryStore()
    sent: list[str] = []
    screen.on(
        "websocket", lambda ws: ws.on("framesent", lambda text: sent.append(text))
    )
    study = Study(
        Game(
            "room",
            short_room,
            client_side=True,
            seats={"agent": Human()},
            controls=controls,
            render=render,
            size=(960, 540),
            start_button=True,
        ),
        Words("end", "The end."),
    )
    with serving(study, store=store) as address:
        screen.goto(address)
        screen.get_by_role("button", name="Play").click(timeout=120_000)
        # The click on "Play" gives the game the mouse. No second click is needed.
        screen.wait_for_function("document.pointerLockElement !== null")
        time.sleep(1)
        # A lit and shadowed world has many colours. A blank picture has few.
        assert len(_colors(screen)) > 200
        screen.keyboard.press("Shift+W", delay=200)
        time.sleep(0.3)
        # Chromium with no window reports false movement for a locked mouse, so
        # the events are made here. The button goes down and up inside one frame.
        screen.evaluate(
            """() => {
              const say = (type, more) =>
                document.dispatchEvent(new MouseEvent(type, { button: 0, ...more }));
              say('mousemove', { movementX: 90, movementY: 0 });
              say('mousedown');
              say('mouseup');
            }"""
        )
        screen.get_by_text("The end.").wait_for(timeout=60_000)
        episode = _episode(store)
    actions = _reported_actions(sent)
    assert len(actions) == episode["frame_count"] == 360
    assert [one["fire"] for one in actions].count(1) == 1
    shot = next(one for one in actions if one["fire"])
    assert shot["turn"] == pytest.approx(-0.18) and shot["aim"] == 0
    # Shift does not hide the key, and the key does not stay down.
    assert 5 < sum(one["forward"] for one in actions) < 60
    assert episode["verification"] == "deterministic"


# An environment that is only in a package file, not on PyPI.
_TINY = """
import gymnasium
from gymnasium import spaces


class Look(gymnasium.Env):
    metadata = {"render_modes": [], "render_fps": 30}
    max_steps = 240

    def __init__(self):
        self.action_space = spaces.Box(-1, 1, (1,))
        self.observation_space = spaces.Box(-1000, 1000, (1,))

    def reset(self, *, seed=None, options=None):
        self.t = 0
        return [0.0], {}

    def step(self, action):
        self.t += 1
        return [float(self.t)], 0.0, False, self.t >= self.max_steps, {}
"""


def _wheel(folder: Path) -> str:
    path = folder / "mug_tinylook-0.1-py3-none-any.whl"
    info = "mug_tinylook-0.1.dist-info"
    files = {
        "mug_tinylook.py": _TINY,
        f"{info}/METADATA": "Metadata-Version: 2.1\nName: mug-tinylook\nVersion: 0.1\n"
        "Requires-Dist: gymnasium\n",
        f"{info}/WHEEL": "Wheel-Version: 1.0\nRoot-Is-Purelib: true\n"
        "Tag: py3-none-any\n",
        f"{info}/top_level.txt": "mug_tinylook\n",
    }
    record = "".join(f"{name},,\n" for name in [*files, f"{info}/RECORD"])
    with zipfile.ZipFile(path, "w") as packed:
        for name, text in {**files, f"{info}/RECORD": record}.items():
            packed.writestr(name, text)
    return str(path)


def _triangle(folder: Path) -> str:
    """Write the smallest model file: one triangle that is all red."""
    corners = struct.pack("<9f", -1, 0, 0, 1, 0, 0, 0, 2, 0)
    # The animation "hide" puts the triangle far below the ground and leaves it there.
    moves = struct.pack("<2f6f", 0, 1, *(0, -50, 0) * 2)
    data = corners + moves
    number = {"componentType": 5126, "bufferView": 1}
    red = {
        "pbrMetallicRoughness": {"baseColorFactor": [1, 0, 0, 1], "metallicFactor": 0}
    }
    told = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "materials": [{**red, "doubleSided": True}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "material": 0}]}],
        "animations": [
            {
                "name": "hide",
                "samplers": [{"input": 1, "output": 2}],
                "channels": [
                    {"sampler": 0, "target": {"node": 0, "path": "translation"}}
                ],
            }
        ],
        "buffers": [{"byteLength": len(data)}],
        "bufferViews": [
            {"buffer": 0, "byteLength": len(corners)},
            {"buffer": 0, "byteOffset": len(corners), "byteLength": len(moves)},
        ],
        "accessors": [
            {
                "bufferView": 0,
                "componentType": 5126,
                "count": 3,
                "type": "VEC3",
                "min": [-1, 0, 0],
                "max": [1, 2, 0],
            },
            {**number, "count": 2, "type": "SCALAR", "min": [0], "max": [1]},
            {**number, "byteOffset": 8, "count": 2, "type": "VEC3"},
        ],
    }
    text = json.dumps(told).encode()
    text += b" " * (-len(text) % 4)
    body = struct.pack("<II", len(text), 0x4E4F534A) + text
    body += struct.pack("<II", len(data), 0x004E4942) + data
    path = folder / "triangle.glb"
    path.write_bytes(struct.pack("<III", 0x46546C67, 2, 12 + len(body)) + body)
    return str(path)


def look_controls(keys: Any, mouse: Any) -> list[float]:
    return [mouse.dx * 0.01]


def look_render(surface: Any, step: Any) -> None:
    surface.sky("#0000ff")
    surface.daylight("day", strength=3)
    # At first it is a new object in each frame, so it is seen only if a model that is
    # loaded shows in the same frame. After 1.5 seconds it plays its animation.
    surface.model(
        f"shape-{min(int(step.observation[0]), 80)}",
        "triangle",
        at=(3, 0, 0),
        yaw=1.5707963,
        animation="hide" if step.observation[0] > 90 else None,
    )
    surface.eyes(at=(0, 0, 1), yaw=0)


def test_a_package_file_and_a_model_file_of_the_study_reach_the_browser(
    screen: Page, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    package = _wheel(tmp_path)
    monkeypatch.syspath_prepend(package)
    import mug_tinylook  # type: ignore[import-not-found]

    store = InMemoryStore()
    study = Study(
        Game(
            "look",
            mug_tinylook.Look,
            client_side=True,
            seats={"agent": Human()},
            controls=look_controls,
            render=look_render,
            assets=[Asset("triangle", _triangle(tmp_path))],
            packages=[package],
            start_button=True,
        ),
        Words("end", "The end."),
    )
    with serving(study, store=store) as address:
        screen.goto(address)
        screen.get_by_role("button", name="Play").click(timeout=120_000)
        time.sleep(0.7)
        colors = _colors(screen)
        time.sleep(4)
        later = _colors(screen)
        screen.get_by_text("The end.").wait_for(timeout=60_000)
        episode = _episode(store)
    sys.modules.pop("mug_tinylook", None)

    def reds(seen: dict[tuple[int, ...], int]) -> int:
        return sum(n for (r, g, b), n in seen.items() if r > 150 and g < 60 and b < 60)

    red = reds(colors)
    blue = sum(n for (r, g, b), n in colors.items() if b > 200 and r < 60)
    assert red > 2_000 and blue > 2_000
    assert reds(later) == 0  # the animation took the model out of the picture
    assert episode["verification"] == "deterministic"


class Bell(gymnasium.Env[Any, Any]):
    """Three events, each of them on the screen for 30 frames."""

    metadata: ClassVar[dict[str, Any]] = {"render_fps": 60}
    observation_space = spaces.Box(0, 1000, (1,))
    action_space = spaces.Discrete(2)

    def reset(self, *, seed: int | None = None, options: Any = None) -> Any:
        self.time = 0
        return [0.0], {}

    def step(self, action: Any) -> Any:
        self.time += 1
        return [float(self.time)], 0.0, self.time >= 120, False, {}


def bell() -> Any:
    return Bell()


def nothing(keys: Any, mouse: Any) -> int:
    return 0


def ring(surface: Any, step: Any) -> None:
    surface.rect(x=0, y=0, w=1, h=1, color="#ffffff")
    surface.sound(f"bell-{int(step.observation[0]) // 40}", "bell", at=(1, 0, 0))


def test_a_sound_plays_one_time_for_each_event(screen: Page, tmp_path: Path) -> None:
    file = tmp_path / "bell.wav"
    with wave.open(str(file), "wb") as sound:
        sound.setparams((1, 2, 8000, 0, "NONE", ""))
        sound.writeframes(b"\x00\x10" * 800)
    screen.add_init_script(
        """window.played = [];
        const start = AudioBufferSourceNode.prototype.start;
        AudioBufferSourceNode.prototype.start = function () {
          window.played.push([this.buffer.duration, this.context.state]);
          return start.call(this);
        };"""
    )
    study = Study(
        Game(
            "bell",
            bell,
            client_side=True,
            seats={"agent": Human()},
            controls=nothing,
            render=ring,
            assets=[Asset("bell", str(file))],
            size=(400, 300),
            start_button=True,
        ),
        Words("end", "The end."),
    )
    with serving(study) as address:
        screen.goto(address)
        screen.get_by_role("button", name="Play").click(timeout=120_000)
        screen.get_by_text("The end.").wait_for(timeout=60_000)
        played = screen.evaluate("window.played")
    # Frames 0-39, 40-79 and 80-119, and the last frame.
    assert played == [[pytest.approx(0.1), "running"]] * 4
