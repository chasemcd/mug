"""A small imperative drawing target that builds surface commands.

An environment draws itself onto a ``Surface`` with a few primitive calls, and the
surface accumulates the backend-neutral ``SurfaceCommand`` list that a render
packet ships to a seat. Every coordinate is relative (0 to 1) unless the drawing
says otherwise, so the drawing does not depend on the seat canvas size. The
renderer is the most swappable layer: it is a pure downstream view of this list.

**Every primitive the logical rendering API names.** Rectangle, circle, ellipse,
line, polygon, arc, text, and image. The frozen ``SurfaceCommand`` has always
carried all eight; the drawing surface offered four, so half of them could not be
reached from an environment.

**Objects, not only pictures.** A command drawn with ``object_id`` and
``persistent`` is an object with a life: it is sent once, sent again when it
changes, kept by the renderer between frames, and dropped when ``remove`` says so.
A command with neither is ephemeral -- it belongs to the frame it was drawn in and
nothing else. That is the whole delta protocol, and it is what makes a scene of a
thousand static tiles cost one frame rather than every frame.

**Removal is a keyframe.** ``RenderPacket`` is a frozen record and it carries no
removal list, so a frame that drops an object is sent as a keyframe: the whole
scene, and the renderer keeps nothing that is not in it. A removal therefore costs
one full frame. That is the honest trade for not inventing a wire field, and it is
cheap because removals are rare where redraws are not.

``depth`` orders what covers what, and ``tween_duration`` asks the renderer to move
an object to its new position over that many milliseconds rather than jumping.
Both travel with the command, so the environment states intent and the renderer
decides how to honour it.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from mug.game.types import SurfaceCommand

_Number = int | float
_Point = tuple[_Number, _Number]
_Place = tuple[_Number, _Number, _Number]


class Surface:
    """Accumulate surface commands in relative coordinates, frame by frame.

    One surface lives for a whole episode, because that is what an object model
    needs: it remembers which persistent objects the seat already holds, so each
    frame ships what changed rather than everything.
    """

    def __init__(self) -> None:
        self._ephemeral: list[SurfaceCommand] = []
        self._objects: dict[str, SurfaceCommand] = {}
        self._order: list[str] = []
        self._sent: dict[str, SurfaceCommand] = {}
        self._removed: set[str] = set()
        self._opened = True

    def clear(self) -> None:
        """Drop the ephemeral commands before drawing the next frame.

        Persistent objects are not cleared: they are what persists. An object goes
        away when ``remove`` says it does.
        """
        self._ephemeral.clear()

    def reset(self) -> None:
        """Forget every object, so the next frame is drawn from nothing.

        An episode reset uses this: the next frame is a keyframe and the renderer
        holds nothing from the round that just ended.
        """
        self._ephemeral.clear()
        self._objects.clear()
        self._order.clear()
        self._sent.clear()
        self._removed.clear()
        self._opened = True

    def commands(self) -> list[SurfaceCommand]:
        """Return everything currently drawn, in draw order.

        Persistent objects come first, in the order they were introduced, then the
        ephemeral commands of this frame. This is the whole scene rather than the
        delta, so a caller that ships every frame in full reads this one.
        """
        return [self._objects[key] for key in self._order] + list(self._ephemeral)

    def frame(self) -> tuple[list[SurfaceCommand], bool]:
        """Return what to send this frame, and whether it is a keyframe.

        A keyframe is the whole scene: the first frame, and any frame that removed
        an object. Every other frame carries the ephemeral commands plus the
        persistent objects that are new or have changed since they were last sent.
        """
        if self._opened or self._removed:
            self._opened = False
            self._removed.clear()
            self._sent = dict(self._objects)
            return self.commands(), True
        changed = [
            self._objects[key]
            for key in self._order
            if self._sent.get(key) != self._objects[key]
        ]
        self._sent = dict(self._objects)
        return changed + list(self._ephemeral), False

    def remove(self, object_id: str) -> None:
        """Drop one persistent object. The next frame is a keyframe without it."""
        if object_id in self._objects:
            del self._objects[object_id]
            self._order.remove(object_id)
            self._removed.add(object_id)

    # -- the primitives ---------------------------------------------------------

    def rect(
        self,
        *,
        x: _Number,
        y: _Number,
        w: _Number,
        h: _Number,
        color: str,
        fill: bool = True,
        object_id: str | None = None,
        **common: Any,
    ) -> None:
        """Draw one rectangle from a relative top-left corner."""
        self._draw(
            "rect", object_id, x=x, y=y, w=w, h=h, color=color, fill=fill, **common
        )

    def circle(
        self,
        *,
        x: _Number,
        y: _Number,
        radius: _Number,
        color: str,
        fill: bool = True,
        object_id: str | None = None,
        **common: Any,
    ) -> None:
        """Draw one circle at a relative centre and radius."""
        self._draw(
            "circle",
            object_id,
            x=x,
            y=y,
            radius=radius,
            color=color,
            fill=fill,
            **common,
        )

    def ellipse(
        self,
        *,
        x: _Number,
        y: _Number,
        rx: _Number,
        ry: _Number,
        color: str,
        fill: bool = True,
        object_id: str | None = None,
        **common: Any,
    ) -> None:
        """Draw one ellipse at a relative centre with two relative radii."""
        self._draw(
            "ellipse",
            object_id,
            x=x,
            y=y,
            rx=rx,
            ry=ry,
            color=color,
            fill=fill,
            **common,
        )

    def arc(
        self,
        *,
        x: _Number,
        y: _Number,
        radius: _Number,
        start_angle: _Number,
        end_angle: _Number,
        color: str,
        fill: bool = False,
        object_id: str | None = None,
        **common: Any,
    ) -> None:
        """Draw one arc, with both angles in radians clockwise from east."""
        self._draw(
            "arc",
            object_id,
            x=x,
            y=y,
            radius=radius,
            start_angle=start_angle,
            end_angle=end_angle,
            color=color,
            fill=fill,
            **common,
        )

    def line(
        self,
        *,
        points: list[_Point],
        color: str,
        object_id: str | None = None,
        **common: Any,
    ) -> None:
        """Draw one open polyline through relative points."""
        self._draw("line", object_id, points=points, color=color, **common)

    def polygon(
        self,
        *,
        points: list[_Point],
        color: str,
        fill: bool = True,
        object_id: str | None = None,
        **common: Any,
    ) -> None:
        """Draw one closed polygon through relative points."""
        self._draw(
            "polygon", object_id, points=points, color=color, fill=fill, **common
        )

    def text(
        self,
        *,
        x: _Number,
        y: _Number,
        text: str,
        color: str,
        font_size: _Number = 16,
        object_id: str | None = None,
        **common: Any,
    ) -> None:
        """Draw one text label anchored at a relative point."""
        self._draw(
            "text",
            object_id,
            x=x,
            y=y,
            text=text,
            color=color,
            font_size=font_size,
            **common,
        )

    def image(
        self,
        *,
        image_name: str,
        x: _Number,
        y: _Number,
        w: _Number,
        h: _Number,
        frame: str | None = None,
        angle: _Number | None = None,
        object_id: str | None = None,
        **common: Any,
    ) -> None:
        """Draw one declared image, or one frame of a declared sprite atlas.

        ``image_name`` names an asset the study declared (``mug.content.assets``).
        The renderer resolves it against the collection in the client manifest, so
        the environment names a picture and never a path or a URL.

        ``frame`` names one frame of a sheet by the name it was packed under --
        ``frame="counter.png"``. It is a name and not an index for the same reason
        ``image_name`` is: an index means nothing on its own, so a re-packed sheet
        would move every index after the change and go on drawing, wrongly.
        """
        self._draw(
            "image",
            object_id,
            image_name=image_name,
            x=x,
            y=y,
            w=w,
            h=h,
            frame=frame,
            angle=angle,
            **common,
        )

    # -- drawing in three dimensions ---------------------------------------------
    #
    # A position is ``(x, y, height)`` in the units of the environment. A drawing
    # that has one of these calls is a 3D picture, and the 2D calls above are
    # drawn on top of it. The study places each light: with no light, the shapes
    # have their plain colours and no shading.

    def box(
        self,
        object_id: str,
        *,
        corner: _Place,
        size: _Place,
        color: str = "#888888",
        yaw: _Number | None = None,
        alpha: _Number | None = None,
        glow: bool = False,
    ) -> None:
        """Draw a box. ``corner`` is its lowest corner and ``size`` its three sides."""
        self._solid(
            "box", object_id, at=corner, sides=size, color=color, yaw=yaw, alpha=alpha,
            glow=glow,
        )  # fmt: skip

    def sphere(
        self,
        object_id: str,
        *,
        at: _Place,
        radius: _Number,
        color: str = "#888888",
        alpha: _Number | None = None,
        glow: bool = False,
    ) -> None:
        """Draw a ball with its centre at ``at``."""
        self._solid(
            "sphere", object_id, at=at, radius=radius, color=color, alpha=alpha,
            glow=glow,
        )  # fmt: skip

    def capsule(
        self,
        object_id: str,
        *,
        at: _Place,
        radius: _Number,
        height: _Number,
        color: str = "#888888",
        alpha: _Number | None = None,
        glow: bool = False,
    ) -> None:
        """Draw a pill that stands up. ``at`` is the middle of its bottom."""
        self._solid(
            "capsule", object_id, at=at, radius=radius, height=height, color=color,
            alpha=alpha, glow=glow,
        )  # fmt: skip

    def disc(
        self,
        object_id: str,
        *,
        at: _Place,
        radius: _Number,
        height: _Number = 0.02,
        color: str = "#888888",
        alpha: _Number | None = None,
        glow: bool = False,
    ) -> None:
        """Draw a flat round plate. ``at`` is the middle of its bottom."""
        self._solid(
            "disc", object_id, at=at, radius=radius, height=height, color=color,
            alpha=alpha, glow=glow,
        )  # fmt: skip

    def beam(
        self,
        object_id: str,
        *,
        start: _Place,
        end: _Place,
        width: _Number = 0.02,
        color: str = "#ffffff",
        alpha: _Number | None = None,
        glow: bool = True,
    ) -> None:
        """Draw a straight bar from ``start`` to ``end``."""
        self._solid(
            "beam", object_id, at=start, end=end, radius=width / 2, color=color,
            alpha=alpha, glow=glow,
        )  # fmt: skip

    def label(
        self,
        object_id: str,
        text: str,
        *,
        at: _Place,
        size: _Number = 0.2,
        color: str = "#ffffff",
    ) -> None:
        """Draw text in the world. It turns to face the camera."""
        self._solid("label", object_id, text=text, at=at, radius=size, color=color)

    def model(
        self,
        object_id: str,
        name: str,
        *,
        at: _Place,
        yaw: _Number | None = None,
        pitch: _Number | None = None,
        scale: _Number = 1,
        animation: str | None = None,
        speed: _Number | None = None,
    ) -> None:
        """Draw a 3D model file. ``name`` is the name of a declared asset (a
        ``.glb`` file). The x axis of the model is its front: ``yaw`` turns it on
        the ground and ``pitch`` turns it up. ``animation`` is the name of an
        animation in the file, which plays again and again. ``speed`` is how fast it
        plays: 1 is the speed of the file, and a number below 0 plays it backwards."""
        self._solid(
            "model", object_id, name=name, at=at, yaw=yaw, pitch=pitch, scale=scale,
            animation=animation, speed=speed,
        )  # fmt: skip

    def sun(
        self,
        object_id: str,
        *,
        toward: _Place,
        color: str = "#ffffff",
        strength: _Number = 1,
        shadows: bool = False,
        reach: _Number = 20,
    ) -> None:
        """Light all of the world from far away. ``toward`` is the direction in
        which the light goes. Shadows are drawn out to the distance ``reach`` from
        the eyes. A smaller distance gives sharper shadows."""
        self._solid(
            "sun", object_id, at=toward, color=color, strength=strength,
            shadows=shadows, reach=reach,
        )  # fmt: skip

    def lamp(
        self,
        object_id: str,
        *,
        at: _Place,
        color: str = "#ffffff",
        strength: _Number = 1,
        reach: _Number = 10,
    ) -> None:
        """Light the world from one point, out to the distance ``reach``."""
        self._solid(
            "lamp", object_id, at=at, color=color, strength=strength, radius=reach
        )

    def daylight(
        self, object_id: str, *, color: str = "#ffffff", strength: _Number = 0.5
    ) -> None:
        """Light each side of each shape equally. It makes no shadows."""
        self._solid("daylight", object_id, color=color, strength=strength)

    def sky(self, color: str, *, fog: _Number | None = None) -> None:
        """Give the colour behind the world. With ``fog``, the shapes go to this
        colour at that distance."""
        self._solid("sky", "sky", color=color, radius=fog)

    def eyes(
        self,
        *,
        at: _Place,
        yaw: _Number,
        pitch: _Number = 0,
        fov: _Number = 75,
    ) -> None:
        """Put the camera at ``at``. ``yaw`` is the direction on the ground, in
        radians from the x axis. ``pitch`` is the angle up from level. ``fov`` is
        how wide the camera sees from top to bottom, in degrees."""
        self._solid("eyes", "eyes", at=at, yaw=yaw, pitch=pitch, fov=fov)

    def sound(
        self,
        object_id: str,
        name: str,
        *,
        at: _Place | None = None,
        volume: _Number = 1,
    ) -> None:
        """Play a sound file one time. ``name`` is the name of a declared asset (a
        ``.wav``, ``.mp3`` or ``.ogg`` file). The sound starts on the first frame that
        has this ``object_id``, and it is not started again while the frames have it.
        So give each event its own id, and keep the command for some frames. With
        ``at``, the sound comes from that place in the 3D world."""
        self._solid("sound", object_id, name=name, at=at, strength=volume)

    def _solid(self, op: str, object_id: str, **fields: Any) -> None:
        """Add one 3D command or sound. It is sent again on each frame."""
        try:
            command = SurfaceCommand(
                op=op,  # pyright: ignore[reportArgumentType]
                id=object_id,
                **_present(fields),
            )
        except ValueError as why:
            # shortcut: a game on the server has no 3D commands and no sounds in its
            # frozen record; add them to the record when a server game needs them.
            raise NotImplementedError(
                "A 3D drawing or a sound works only in a game with client_side=True."
            ) from why
        self._ephemeral.append(command)

    # -- building one command ----------------------------------------------------

    def _draw(self, op: str, object_id: str | None, **fields: Any) -> None:
        """Build one command and file it as an object or as this frame's drawing."""
        persistent = bool(fields.pop("persistent", False))
        depth = fields.pop("depth", 0)
        relative = fields.pop("relative", True)
        alpha = fields.pop("alpha", None)
        tween_duration = fields.pop("tween_duration", None)
        command = SurfaceCommand(
            op=op,  # pyright: ignore[reportArgumentType]
            id=object_id,
            persistent=persistent or None,
            relative=relative,
            depth=depth,
            alpha=alpha,
            tween_duration=tween_duration,
            **_present(fields),
        )
        if persistent and object_id is not None:
            if object_id not in self._objects:
                self._order.append(object_id)
            self._objects[object_id] = command
            return
        self._ephemeral.append(command)


def _present(fields: Mapping[str, Any]) -> dict[str, Any]:
    """Drop the optional fields a caller left unset, so the record stays sparse."""
    return {key: value for key, value in fields.items() if value is not None}
