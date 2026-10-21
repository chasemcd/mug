"""A real-time loop keeps its frame rate whatever its frames cost.

A loop that slept a period after each frame's work ran at "the work plus the
period": a kitchen asked for 30 frames a second ran at 19, and a 45-second round
took 70 seconds of a watcher's time. The pacer waits out what is left of the
frame instead, and a loop starved for long snaps to now rather than bursting.

These modules use ASD-STE100 Simplified Technical English.
"""

from __future__ import annotations

import asyncio
import time

from mug.game.pacing import CATCH_UP_FRAMES, Pacer


async def _frames(fps: int, work: float, count: int) -> float:
    pacer = Pacer(fps)
    started = time.monotonic()
    for _ in range(count):
        await asyncio.sleep(work)
        await pacer.wait()
    return time.monotonic() - started


async def test_the_period_is_the_period_whatever_the_work_costs() -> None:
    """Sixty frames a second with half a frame of work is still one second for
    sixty frames, not one and a half."""
    took = await _frames(fps=60, work=0.008, count=60)
    assert took < 1.35, f"sixty frames at sixty a second took {took:.2f} s"
    assert took > 0.9, f"sixty frames at sixty a second took only {took:.2f} s"


async def test_a_loop_far_behind_snaps_to_now_rather_than_bursting() -> None:
    """A starved loop does not run its backlog flat out afterwards."""
    pacer = Pacer(100)
    await asyncio.sleep((CATCH_UP_FRAMES + 4) * 0.01)
    started = time.monotonic()
    for _ in range(5):
        await pacer.wait()
    took = time.monotonic() - started
    assert took > 0.03, f"five frames after a stall took {took:.3f} s: a burst"


async def test_no_frame_rate_means_no_waiting() -> None:
    took = await _frames(fps=0, work=0.0, count=200)
    assert took < 0.1
