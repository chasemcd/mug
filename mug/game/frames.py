"""Show the frames that an environment draws itself.

An environment made with ``render_mode="rgb_array"`` returns each frame as an
array of pixels. A game with no ``render`` of its own uses the two functions
here: ``frame_scene`` changes the frame into a PNG picture, and ``paint_frame``
puts the picture on the surface. The picture is part of the scene of the frame,
so it is recorded with the frame.
"""

from __future__ import annotations

import base64
import struct
import zlib
from typing import Any

import numpy as np

from mug.game.env import StepResult
from mug.game.surface import Surface


def png_of(frame: Any) -> bytes:
    """Return an array of pixels (height, width, 3 colours) as a PNG file."""
    pixels = np.asarray(frame)[..., :3].astype(np.uint8)
    height, width = pixels.shape[0], pixels.shape[1]
    # Each row of a PNG starts with one byte that says "no filter".
    rows = b"".join(b"\x00" + pixels[y].tobytes() for y in range(height))
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    # shortcut: fastest compression, to keep a 30 frames-a-second game on time;
    # raise the level if the recorded size matters more than the speed.
    data = zlib.compress(rows, 1)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", data)
        + _chunk(b"IEND", b"")
    )


def _chunk(kind: bytes, data: bytes) -> bytes:
    """Return one PNG chunk: its length, its kind, its data, and a checksum."""
    checksum = zlib.crc32(kind + data)
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", checksum)


def frame_scene(env: Any) -> dict[str, str]:
    """Return the frame the environment draws now, as text a record can hold."""
    return {"png": base64.b64encode(png_of(env.render())).decode("ascii")}


def without_picture(info: dict[str, Any]) -> dict[str, Any]:
    """Return the metrics of a frame without the picture that ``frame_scene`` made."""
    if set(info.get("scene") or ()) != {"png"}:
        return info
    return {key: value for key, value in info.items() if key != "scene"}


def paint_frame(surface: Surface, step: StepResult) -> None:
    """Draw the frame of this step over the whole surface."""
    surface.image(
        image_name="frame",
        x=0,
        y=0,
        w=1,
        h=1,
        object_id="frame",
        persistent=True,
        extras={"png": step.info["scene"]["png"]},
    )


__all__ = ["frame_scene", "paint_frame", "png_of", "without_picture"]
