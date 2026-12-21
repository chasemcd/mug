"""A game that the study names is played in a real browser, and it verifies.

The study writes ``Game("play", "MountainCar-v0", client_side=True, render=...)``
and no browser program. MUG writes the program. A real Chromium plays the round,
and the server plays it again from the reported actions and gets the same states.

These modules use ASD-STE100 Simplified Technical English.
"""

from __future__ import annotations

import time

from example_server import serving
from playwright.sync_api import Page

from examples.mountain_car.study import mountain_car_study
from mug.storage import InMemoryStore


def test_a_named_game_runs_in_the_browser_and_the_server_verifies_it(
    page: Page,
) -> None:
    store = InMemoryStore()
    with serving(mountain_car_study(client_side=True), store=store) as address:
        page.goto(address)
        page.get_by_text("yes", exact=True).click()
        page.get_by_role("button", name="Continue").click()
        page.get_by_role("button", name="Continue").click()
        page.locator("canvas").wait_for(timeout=120_000)
        page.keyboard.down("ArrowRight")
        # The round is 200 frames. The post-survey comes when it ends.
        page.get_by_text("How hard did you find the task?").wait_for(timeout=120_000)
        runs: list[dict[str, object]] = []
        for _ in range(40):
            runs = [
                state
                for key, state in store.scan_aggregates()
                if key.startswith("episode_") and isinstance(state, dict)
            ]
            if runs:
                break
            time.sleep(0.25)

    assert runs, "the browser played the round and nothing was recorded"
    assert runs[0]["frame_count"] == 200
    assert runs[0]["verification"] == "deterministic"
