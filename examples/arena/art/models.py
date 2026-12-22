"""Write 3D model files (``.glb``): shapes, textures, and animations of the parts.

A place is ``(x, y, height)``, as in MUG. A model file has its height on the y axis, so
``_turned`` changes each place when the file is written.
"""

from __future__ import annotations

import json
import struct
import zlib
from pathlib import Path
from typing import Any

import numpy as np

FLOAT, BYTE, WHOLE = 5126, 5121, 5125


def png(picture: Any) -> bytes:
    """Return a PNG file of a picture: [height, width, 3], from 0 to 1."""
    # Fewer tones make a much smaller file. The eye does not see the difference.
    tones = np.round(np.clip(picture, 0, 1) * 63) * 4
    tones = tones.astype(np.uint8)
    high, wide, _ = tones.shape

    def chunk(kind: bytes, data: bytes) -> bytes:
        check = zlib.crc32(kind + data)
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", check)

    # Each line holds the change from the line above it, which packs well.
    change = np.diff(tones, axis=0, prepend=np.zeros_like(tones[:1]))
    lines = np.c_[np.full(high, 2, np.uint8), change.reshape(high, -1)]
    head = struct.pack(">IIBBBBB", wide, high, 8, 2, 0, 0, 0)
    body = chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(lines.tobytes(), 9))
    return b"\x89PNG\r\n\x1a\n" + body + chunk(b"IEND", b"")


def rgb(color: str) -> Any:
    """Return the three parts, from 0 to 1, of a colour such as ``#b8383b``."""
    return np.array([int(color[at : at + 2], 16) / 255 for at in (1, 3, 5)])


def _turned(places: Any) -> Any:
    x, y, z = np.moveaxis(np.asarray(places, float), -1, 0)
    return np.stack([x, z, -y], -1)


class Model:
    """One model file. Add materials and parts, then faces, then ``save``."""

    def __init__(self) -> None:
        self.materials: list[dict[str, Any]] = []
        self.pictures: list[bytes] = []
        self.parts: list[dict[str, Any]] = []
        self.faces: dict[tuple[int, int], list[Any]] = {}
        self.animations: list[tuple[str, Any, dict[int, Any]]] = []

    def material(
        self, picture: Any = None, *, unlit: bool = False, shine: float = 0.0
    ) -> int:
        """Add a material and return its number. The colour of each corner is
        multiplied with the picture."""
        surface: dict[str, Any] = {"metallicFactor": 0, "roughnessFactor": 1 - shine}
        told: dict[str, Any] = {"pbrMetallicRoughness": surface, "doubleSided": True}
        if picture is not None:
            surface["baseColorTexture"] = {"index": len(self.pictures)}
            self.pictures.append(png(picture))
        if unlit:
            told["extensions"] = {"KHR_materials_unlit": {}}
        self.materials.append(told)
        return len(self.materials) - 1

    def part(self, name: str, at: Any = (0, 0, 0), inside: int | None = None) -> int:
        """Add a part that can move, and return its number. ``at`` is the place of
        its joint in the part that it is ``inside`` of."""
        self.parts.append({"name": name, "at": at, "inside": inside})
        return len(self.parts) - 1

    def add(
        self, part: int, material: int, corners: Any, across: Any, colors: Any, uv: Any
    ) -> None:
        """Add faces with four corners each: arrays of [faces, 4, numbers]."""
        shape = np.shape(corners)[:2]
        colors = np.broadcast_to(np.asarray(colors, float), (*shape, 3))
        block = [np.asarray(corners, float), np.asarray(across, float), colors, uv]
        self.faces.setdefault((part, material), []).append(block)

    def animate(self, name: str, times: Any, turns: dict[int, Any]) -> None:
        """Add an animation. For each part, ``turns`` has one angle (in radians,
        about the axis that points left) and one place for each time."""
        self.animations.append((name, times, turns))

    def save(self, path: Path) -> None:
        """Write the file."""
        blocks: list[bytes] = []
        views: list[dict[str, int]] = []
        found: list[dict[str, Any]] = []

        def view(data: bytes) -> int:
            views.append(
                {
                    "buffer": 0,
                    "byteOffset": sum(map(len, blocks)),
                    "byteLength": len(data),
                }
            )
            blocks.append(data + b"\0" * (-len(data) % 4))
            return len(views) - 1

        def numbers(values: Any, form: str, kind: int, **more: Any) -> int:
            array = np.asarray(values)
            shape = {1: "SCALAR", 2: "VEC2", 3: "VEC3", 4: "VEC4"}
            size = array.shape[1] if array.ndim == 2 else 1
            found.append(
                {
                    "bufferView": view(array.astype(form).tobytes()),
                    "componentType": kind,
                    "count": len(array),
                    "type": shape[size],
                    **more,
                }
            )
            return len(found) - 1

        def edges(values: Any) -> dict[str, Any]:
            array = np.asarray(values, "<f4")
            low, high = array.min(0), array.max(0)
            return {
                "min": np.atleast_1d(low).tolist(),
                "max": np.atleast_1d(high).tolist(),
            }

        meshes: list[dict[str, Any]] = []
        nodes: list[dict[str, Any]] = []
        for part in self.parts:
            place = _turned(np.array(part["at"], float)).tolist()
            nodes.append({"name": part["name"], "translation": place})
        for number, part in enumerate(self.parts):
            if part["inside"] is not None:
                nodes[part["inside"]].setdefault("children", []).append(number)
        for (part_number, material), given in self.faces.items():
            corners, across, colors, uv = (
                np.concatenate([np.reshape(one[n], (-1, w)) for one in given])
                for n, w in enumerate((3, 3, 3, 2))
            )
            place = _turned(corners)
            # A model file has its colours in linear light.
            tones = np.c_[np.clip(colors, 0, 1) ** 2.2, np.ones(len(colors))] * 255
            order = np.arange(0, len(place), 4)[:, None] + [0, 1, 2, 0, 2, 3]
            told = {
                "attributes": {
                    "POSITION": numbers(place, "<f4", FLOAT, **edges(place)),
                    "NORMAL": numbers(_turned(across), "<f4", FLOAT),
                    "COLOR_0": numbers(np.round(tones), "u1", BYTE, normalized=True),
                    "TEXCOORD_0": numbers(uv, "<f4", FLOAT),
                },
                "indices": numbers(order.ravel(), "<u4", WHOLE),
                "material": material,
            }
            node = nodes[part_number]
            if "mesh" not in node:
                node["mesh"] = len(meshes)
                meshes.append({"primitives": []})
            meshes[node["mesh"]]["primitives"].append(told)

        moves = []
        for name, times, turns in self.animations:
            samplers: list[Any] = []
            channels: list[Any] = []
            at_times = numbers(times, "<f4", FLOAT, **edges(times))
            for part_number, (angles, places) in turns.items():
                half = np.asarray(angles, float) / 2
                none = np.zeros_like(half)
                # The axis that points left is -z in the file. A positive angle
                # moves the front of the part up.
                turned = np.stack([none, none, np.sin(half), np.cos(half)], -1)
                for path_name, values in (
                    ("rotation", turned),
                    ("translation", _turned(places)),
                ):
                    target = {"node": part_number, "path": path_name}
                    channels.append({"sampler": len(samplers), "target": target})
                    output = numbers(values, "<f4", FLOAT)
                    samplers.append({"input": at_times, "output": output})
            moves.append({"name": name, "samplers": samplers, "channels": channels})

        pictures = [
            {"bufferView": view(one), "mimeType": "image/png"} for one in self.pictures
        ]
        roots = [n for n, part in enumerate(self.parts) if part["inside"] is None]
        file: dict[str, Any] = {
            "asset": {"version": "2.0"},
            "extensionsUsed": ["KHR_materials_unlit"],
            "scene": 0,
            "scenes": [{"nodes": roots}],
            "nodes": nodes,
            "meshes": meshes,
            "materials": self.materials,
            "accessors": found,
            "bufferViews": views,
            "buffers": [{"byteLength": sum(map(len, blocks))}],
        }
        if pictures:
            file["images"] = pictures
            file["samplers"] = [{"wrapS": 10497, "wrapT": 10497}]
            count = range(len(pictures))
            file["textures"] = [{"source": n, "sampler": 0} for n in count]
        if moves:
            file["animations"] = moves
        text = json.dumps(file).encode()
        text += b" " * (-len(text) % 4)
        data = b"".join(blocks)
        body = struct.pack("<II", len(text), 0x4E4F534A) + text
        body += struct.pack("<II", len(data), 0x004E4942) + data
        path.write_bytes(struct.pack("<III", 0x46546C67, 2, 12 + len(body)) + body)
        print(f"{path.name}: {len(body) / 1e6:.2f} MB")


def flat(corners: Any) -> Any:
    """Return the direction of each flat face, for its four corners."""
    c = np.asarray(corners, float)
    across = np.cross(c[:, 1] - c[:, 0], c[:, 3] - c[:, 0])
    # A face can be a triangle at one end. Then its other corner gives the direction.
    other = np.cross(c[:, 2] - c[:, 1], c[:, 0] - c[:, 1])
    is_thin = np.linalg.norm(across, axis=1) < 1e-9
    across[is_thin] = other[is_thin]
    across /= np.maximum(np.linalg.norm(across, axis=1, keepdims=True), 1e-12)
    return np.repeat(across[:, None], 4, 1)


def box(low: Any, high: Any) -> Any:
    """Return the six faces of a box: [6, 4, 3]. Each face looks out."""
    (a, b, c), (d, e, f) = low, high
    return np.array(
        [
            [(a, b, c), (d, b, c), (d, b, f), (a, b, f)],
            [(d, b, c), (d, e, c), (d, e, f), (d, b, f)],
            [(d, e, c), (a, e, c), (a, e, f), (d, e, f)],
            [(a, e, c), (a, b, c), (a, b, f), (a, e, f)],
            [(a, b, f), (d, b, f), (d, e, f), (a, e, f)],
            [(a, e, c), (d, e, c), (d, b, c), (a, b, c)],
        ],
        float,
    )


def tube(path: Any, wide: Any, sides: int = 18, square: float = 2.0) -> tuple[Any, Any]:
    """Return the faces of a smooth tube along ``path``, and their directions.

    ``wide`` has two numbers for each place: how far the tube goes to the side, and
    how far along the other direction (up, or to the front for a tube that stands).
    With ``square`` above 2, the tube is more like a box with round edges.
    """
    path, wide = np.asarray(path, float), np.asarray(wide, float)
    along = np.gradient(path, axis=0)
    along /= np.linalg.norm(along, axis=1, keepdims=True)
    main = path[-1] - path[0]
    is_standing = abs(main[2]) > np.hypot(main[0], main[1])
    helper = np.array([1.0, 0, 0]) if is_standing else np.array([0, 0, 1.0])
    side = np.cross(helper, along)
    side /= np.linalg.norm(side, axis=1, keepdims=True)
    other = np.cross(along, side)
    angle = np.linspace(0, 2 * np.pi, sides + 1)
    c, s = np.cos(angle), np.sin(angle)
    power = 2 / square
    c, s = np.sign(c) * np.abs(c) ** power, np.sign(s) * np.abs(s) ** power
    rings = (
        path[:, None]
        + side[:, None] * (c[None, :] * wide[:, :1])[..., None]
        + other[:, None] * (s[None, :] * wide[:, 1:])[..., None]
    )
    around = np.gradient(rings, axis=1)
    around[:, 0] = around[:, -1] = rings[:, 1] - rings[:, -2]
    across = np.cross(around, np.gradient(rings, axis=0))
    long = np.linalg.norm(across, axis=2, keepdims=True)
    across = np.where(long > 1e-12, across / np.maximum(long, 1e-12), 0)
    # At a closed end, all corners are one point, and it looks along the tube.
    for end, sign in ((0, -1), (-1, 1)):
        if wide[end].max() < 1e-6:
            across[end] = along[end] * sign

    def faces(of: Any) -> Any:
        four = [of[:-1, :-1], of[:-1, 1:], of[1:, 1:], of[1:, :-1]]
        return np.stack(four, 2).reshape(-1, 4, 3)

    return faces(rings), faces(across)
