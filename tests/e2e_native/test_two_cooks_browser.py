"""Two people cook in two real browsers, and one press of a key is one action.

These modules use ASD-STE100 Simplified Technical English.
"""

from __future__ import annotations

import asyncio
import re
from typing import Any

import pytest
from browser_mesh_bench import Impairment, impairment_counts, install_impairment
from browser_sim import off_thread
from example_server import serving
from playwright.sync_api import Browser, Page
from test_3d_game_browser import _episode

from mug import Game, Human, Study
from mug import Page as Words
from mug.game.trajectory import read_trajectory
from mug.kernel import ArtifactRef
from mug.storage import InMemoryStore

FRAMES = 450


def _study() -> Study:
    from examples.cogrid import env, pages
    from examples.cogrid.sprites import overcooked_assets

    return Study(
        Game(
            "play",
            env.overcooked_kitchen("cramped_room", FRAMES),
            client_side=True,
            seats={env.CHEF_ONE: Human(), env.CHEF_TWO: Human()},
            keys=env.ACTION_BINDINGS,
            held_actions=False,
            default_action=env.NOOP,
            fps=env.FPS,
            render=env.render,
            scene=env.overcooked_scene("cramped_room"),
            hud=env.kitchen_hud,
            size=env.kitchen_size("cramped_room", scale=2),
            caption=pages.IN_GAME,
        ),
        Words("end", "The end."),
        assets=overcooked_assets(),
    )


def test_two_cooks_share_a_kitchen_and_a_press_is_one_action(browser: Browser) -> None:
    pytest.importorskip("cogrid")
    store = InMemoryStore()
    presses = {0: ["ArrowLeft", "w", "ArrowUp"] * 3, 1: ["ArrowRight", "w"] * 4}
    pages: list[Page] = []
    with serving(_study(), store=store) as address:
        # Two windows of one browser are two people.
        context = browser.new_context(viewport={"width": 900, "height": 700})
        link = Impairment(latency_ms=120, jitter_ms=30, loss=0.05)
        install_impairment(context, link, late_ms=60)
        for _ in presses:
            pages.append(context.new_page())
            pages[-1].goto(address)
        for page in pages:
            page.wait_for_function(
                "document.querySelector('#status').textContent.includes('is running')",
                timeout=110_000,
            )
        for turn in range(9):
            for number, page in enumerate(pages):
                if turn < len(presses[number]):
                    # The key stays down for many frames.
                    page.keyboard.press(presses[number][turn], delay=150)
        corrections = [_corrections(page) for page in pages]
        assert all(impairment_counts(page)["dropped"] > 0 for page in pages)
        for page in pages:
            page.get_by_text("The end.").wait_for(timeout=30_000)
        episode: dict[str, Any] = _episode(store)
        kept = ArtifactRef.model_validate(episode["trajectory"])
        body = off_thread(lambda: asyncio.run(store.read_artifact(kept.artifact_id)))
    assert max(corrections) > 0
    frames = read_trajectory(body)
    assert len(frames) == FRAMES
    # 6 is a chef that stands still. Who got which chef is random.
    did = [
        [frame.actions[chef] for frame in frames if frame.actions[chef] != 6]
        for chef in ("0", "1")
    ]
    assert sorted(len(one) for one in did) == [8, 9]


def _corrections(page: Page) -> int:
    page.wait_for_function(
        "/peer game (finished|stopped|failed)/.test("
        "document.querySelector('#status').textContent)",
        timeout=60_000,
    )
    said = page.locator("#status").inner_text()
    found = re.search(r"finished \((\d+) frames, (\d+) corrections\)", said)
    assert found is not None, said
    return int(found[2])
