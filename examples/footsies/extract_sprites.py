"""Make the sprite sheet and the animation table of the Footsies example.

This is a tool, and the example does not need it to run: its results are in
``assets/sprites`` and ``sprite_data.py``. Run it again only when the art of
the game changes::

    uv run python -m examples.footsies.extract_sprites /path/to/FootsiesV2

It reads a checkout of the Unity project (``chasemcd/FootsiesV2``): which
picture each animation frame shows, and where that picture is in its file. It
writes one sheet that holds each picture two times, as drawn and mirrored
(the fighter on the right looks to the left).
"""

from __future__ import annotations

import pprint
import re
import shutil
import sys
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
WIDTH, HEIGHT = 60, 50  # one fighter picture, in pixels


def _numbers(pattern: str, text: str) -> list[tuple[int, ...]]:
    return [tuple(int(one) for one in found) for found in re.findall(pattern, text)]


def _pictures(art: Path) -> dict[tuple[str, int], np.ndarray]:
    """Return each fighter picture, by the Unity id of its file and of itself."""
    found: dict[tuple[str, int], np.ndarray] = {}
    for meta in sorted(art.glob("*.png.meta")):
        text = meta.read_text()
        guid = re.search(r"^guid: (\w+)", text, re.M).group(1)  # type: ignore[union-attr]
        image = cv2.imread(str(meta.with_suffix("")), cv2.IMREAD_UNCHANGED)
        cut = re.findall(
            r"rect:\s+serializedVersion: 2\s+x: (\d+)\s+y: (\d+)\s+width: (\d+)"
            r"\s+height: (\d+).*?internalID: (\d+)",
            text,
            re.S,
        )
        if not cut:  # one picture in the file
            found[guid, 21300000] = image
        for x, y, width, height, inner in cut:
            # Unity counts y from the bottom of the file.
            top = image.shape[0] - int(y) - int(height)
            found[guid, int(inner)] = image[
                top : top + int(height), int(x) : int(x) + int(width)
            ]
    return found


def main(project: Path) -> None:
    assets = project / "Assets"
    pictures = _pictures(assets / "Art/Fighters/F00")
    motions = {
        motion: pictures[guid, inner]
        for motion, inner, guid in (
            (int(m), int(i), g)
            for m, i, g in re.findall(
                r"motionID: (\d+)\s+sprite: \{fileID: (\d+), guid: (\w+)",
                (assets / "Fighter/F00/F00_MotionDataCotainer.asset").read_text(),
            )
        )
    }
    animation: dict[int, list[tuple[int, int, str]]] = {}
    for action in sorted((assets / "Fighter/F00/Actions").glob("*.asset")):
        text = action.read_text()
        action_id = int(re.search(r"actionID: (\d+)", text).group(1))  # type: ignore[union-attr]
        shown = text.split("motions:")[1].split("status:")[0]
        animation[action_id] = [
            (first, last, f"m{motion}")
            for first, last, motion in _numbers(
                r"startEndFrame: \{x: (\d+), y: (\d+)\}\s+motionID: (\d+)", shown
            )
        ]
    used = sorted({int(name[1:]) for rows in animation.values() for *_, name in rows})
    sheet = np.zeros((2 * HEIGHT, len(used) * WIDTH, 4), np.uint8)
    frames: dict[str, tuple[int, int, int, int]] = {}
    for column, motion in enumerate(used):
        picture = motions[motion]
        assert picture.shape[:2] == (HEIGHT, WIDTH), (motion, picture.shape)
        left = column * WIDTH
        sheet[:HEIGHT, left : left + WIDTH] = picture
        sheet[HEIGHT:, left : left + WIDTH] = picture[:, ::-1]
        frames[f"m{motion}"] = (left, 0, WIDTH, HEIGHT)
        frames[f"m{motion}_flip"] = (left, HEIGHT, WIDTH, HEIGHT)
    out = HERE / "assets/sprites"
    cv2.imwrite(str(out / "fighter.png"), sheet)
    shutil.copy(assets / "Art/Battle_Window.png", out / "window.png")
    shutil.copy(assets / "Art/Guard.png", out / "guard.png")
    # The words and marks of the game, on one sheet: READY, FIGHT, K.O. (UI.png),
    # the two round marks (Round.png), and the labels under the window, which the
    # Unity project keeps only as a part of its background picture.
    words = cv2.imread(str(assets / "Art/UI.png"), cv2.IMREAD_UNCHANGED)
    marks = cv2.imread(str(assets / "Art/Round.png"), cv2.IMREAD_UNCHANGED)
    stage = cv2.imread(str(assets / "Art/Battle_BG.png"), cv2.IMREAD_UNCHANGED)
    hud = np.zeros((50, 70, 4), np.uint8)
    hud[:40, :50] = words
    hud[:10, 50:70] = marks
    hud[10:17, 50:60] = stage[70:77, 10:20]  # P1
    hud[10:17, 60:70] = stage[70:77, 140:150]  # P2
    hud[40:48, :45] = stage[76:84, 58:103]  # FOOTSIES
    cv2.imwrite(str(out / "hud.png"), hud)
    hud_frames = {
        "ready": (0, 0, 50, 10),
        "fight": (0, 10, 50, 10),
        "ko": (0, 20, 50, 10),
        "round_empty": (51, 1, 8, 8),
        "round_won": (61, 1, 8, 8),
        "p1": (50, 10, 10, 7),
        "p2": (60, 10, 10, 7),
        "title": (0, 40, 45, 8),
    }
    (HERE / "sprite_data.py").write_text(
        '"""The sprite frames and the animation table. `extract_sprites` wrote '
        'this file."""\n\n'
        "# The place of each picture in assets/sprites/fighter.png: x, y, w, h.\n"
        f"FRAMES = {pprint.pformat(frames, width=88)}\n\n"
        "# For each action of the game: (first frame, last frame, picture).\n"
        f"ANIMATION = {pprint.pformat(animation, width=88)}\n\n"
        "# The place of each word and mark in assets/sprites/hud.png: x, y, w, h.\n"
        f"HUD = {pprint.pformat(hud_frames, width=88)}\n"
    )
    print(f"{len(used)} pictures, {len(animation)} actions -> {out}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
