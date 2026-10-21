"""Frame pacing against a schedule, shared by every loop that steps in real time.

A loop that sleeps a period after each frame's work runs at "the work plus the
period": with two model seats, their drawing and their bookkeeping, a kitchen asked
for 30 frames a second ran at 19, and a 45-second round took 70 seconds of a
watcher's time. The pacer keeps a schedule instead, and each wait is what is left
of the current frame.

A loop that falls a long way behind -- the process was starved -- snaps to now
rather than running the backlog flat out, which would move everything on the
screen faster than anybody could follow.

These modules use ASD-STE100 Simplified Technical English.
"""

from __future__ import annotations

import asyncio

# How far behind its schedule a loop will run before it stops trying to catch up.
# Eight frames is a quarter of a second at thirty a second.
CATCH_UP_FRAMES = 8


class Pacer:
    """Wait out what is left of each frame, on a schedule that started at reset."""

    def __init__(self, fps: int) -> None:
        self._period = 1 / fps if fps > 0 else 0.0
        self._due = asyncio.get_running_loop().time()

    async def wait(self) -> None:
        """Sleep until the next frame is due; a loop far behind starts over now."""
        if self._period <= 0.0:
            return
        loop = asyncio.get_running_loop()
        self._due += self._period
        wait = self._due - loop.time()
        if wait < -CATCH_UP_FRAMES * self._period:
            self._due = loop.time()
            wait = 0.0
        await asyncio.sleep(max(wait, 0.0))


__all__ = ["CATCH_UP_FRAMES", "Pacer"]
