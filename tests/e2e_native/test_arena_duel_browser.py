"""Two people play the arena in two real browsers, and nobody sends the match state.

Each browser plays the whole match and sends only the actions of its person, over a
real WebRTC connection that is slow and loses messages. A processor is too slow to draw
two 3D worlds, so these browsers do everything but the last call that draws. The two
must still have one match, and the server must record it, also when one person leaves
before the end.

The arena's package is not in the repository, so these tests run only where
``examples/arena/build.sh`` has made it.

These modules use ASD-STE100 Simplified Technical English.
"""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from browser_mesh_bench import Impairment, impairment_counts, install_impairment
from browser_sim import off_thread
from example_server import serving
from playwright.sync_api import Browser, BrowserType, Page, Route
from test_3d_game_browser import _episode
from test_arena_browser import _TURN

from examples.arena.spike import (
    SpikeDuel,
    spike_controls,
    spike_render,
    spike_scene,
)
from examples.arena.study import (
    PACKAGE,
    PEOPLE,
    Duel,
    controls,
    files_for,
    render,
    scene,
)
from mug import Game, Human, Study
from mug import Page as Words
from mug.game.trajectory import read_trajectory
from mug.kernel import ArtifactRef
from mug.storage import InMemoryStore

pytest.importorskip("mug_arena")
FRAMES = 480


@pytest.fixture
def two_browsers(browser_type: BrowserType) -> Iterator[list[Browser]]:
    # Two browsers and not two pages of one: only one page of a browser has the mouse.
    made = [
        browser_type.launch(
            args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
        )
        for _ in PEOPLE
    ]
    yield made
    for one in made:
        one.close()


def short_duel() -> Any:
    made = Duel()
    made.max_steps = 480
    return made


def short_spike_duel() -> Any:
    made = SpikeDuel()
    made.max_steps = 480
    return made


GAMES = {
    "duel": ("cp_sunshine", short_duel, controls, scene, render),
    "spike": ("pd_split", short_spike_duel, spike_controls, spike_scene, spike_render),
}


def _study(name: str) -> Study:
    land, make, act, see, draw = GAMES[name]
    return Study(
        Game(
            name,
            make,
            client_side=True,
            seats={agent: Human() for agent in PEOPLE},
            controls=act,
            scene=see,
            render=draw,
            assets=files_for(land),
            packages=[str(PACKAGE)],
            size=(480, 270),
        ),
        Words("end", "The end."),
    )


def _without_the_last_call(route: Route) -> None:
    code, call = (answer := route.fetch()).text(), "this.gl.render("
    assert call in code
    route.fulfill(response=answer, body=code.replace(call, "void ("))


@contextmanager
def _playing(
    browsers: list[Browser], store: InMemoryStore, link: Impairment, name: str = "duel"
) -> Iterator[tuple[list[Page], list[str]]]:
    """Serve the study and bring the two people into one running match. Give their
    pages, and the parts of the match that were sent to the server."""
    parts: list[str] = []

    def sent(text: Any) -> None:
        if isinstance(text, str) and "p2p_capture_submission" in text:
            parts.append(text)

    with serving(_study(name), store=store) as address:
        pages: list[Page] = []
        for one in browsers:
            context = one.new_context(viewport={"width": 700, "height": 500})
            install_impairment(context, link, late_ms=50)
            pages.append(context.new_page())
            pages[-1].route("**/scene3d.js*", _without_the_last_call)
            pages[-1].on("websocket", lambda ws: ws.on("framesent", sent))
            pages[-1].goto(address)
            if len(pages) == 1:  # the first person is told why nothing plays
                waiting = pages[0].get_by_text(
                    "Waiting for another player...", exact=True
                )
                waiting.wait_for(timeout=60_000)
                # The countdown is for two: it starts when the other person is here.
                time.sleep(1)
                shown = pages[0].locator("canvas.canvas").locator("..").inner_text()
                assert "Waiting for another player..." in shown
                assert not re.search(r"^[123]$", shown, re.MULTILINE)
        for page in pages:
            page.wait_for_function(
                "document.querySelector('#status').textContent.includes('is running')",
                timeout=110_000,
            )
            assert page.locator(".game-loading").count() == 0
            page.locator("canvas.canvas").click()
            page.wait_for_function("document.pointerLockElement !== null")
        yield pages, parts


def _values(store: InMemoryStore, episode: dict[str, Any]) -> list[Any]:
    kept = ArtifactRef.model_validate(episode["trajectory"])
    return read_trajectory(
        off_thread(lambda: asyncio.run(store.read_artifact(kept.artifact_id)))
    )


@pytest.mark.parametrize("name", GAMES)
def test_two_people_have_one_match_over_a_bad_connection(
    two_browsers: list[Browser],
    name: str,
) -> None:
    store = InMemoryStore()
    link = Impairment(latency_ms=80, jitter_ms=30, loss=0.05)
    with _playing(two_browsers, store, link, name) as (pages, parts):
        for page in pages:
            page.keyboard.down("w")
        for turn in range(10):
            for number, page in enumerate(pages):
                page.evaluate(_TURN, [30 - 60 * number, 2, turn % 2 == 0])
            time.sleep(0.15)
        for page in pages:
            page.keyboard.up("w")
        said = [_finished(page) for page in pages]
        hurt = [impairment_counts(page) for page in pages]
        for page in pages:
            page.get_by_text("The end.").wait_for(timeout=30_000)
        episode = _episode(store)
        frames = _values(store, episode)
    assert len(parts) == 2  # one while they played, and one at the end
    # The room finishes only when the two digests of the whole match are the same.
    assert episode["authority"] == "peer" and episode["activity_key"] == name
    assert episode["frame_count"] == len(frames) == FRAMES
    assert all(count["dropped"] > 0 and count["late"] > 0 for count in hurt)
    assert max(said) > 5, "nothing was corrected, so nothing was late"
    # The values of each person are recorded under the name of the agent.
    for agent in PEOPLE:
        did = [frame.actions[agent] for frame in frames]
        assert sum(one["forward"] for one in did) > 10
        assert sum(one["fire"] for one in did) >= 3
        # Chromium with no window adds false movement when it locks the mouse, so the
        # sum of the turns says nothing. Each turn of the test is in one frame.
        turned = [one for one in did if abs(one["turn"]) == pytest.approx(0.06)]
        assert len(turned) >= 6


def _finished(page: Page) -> int:
    """Wait for the end of the match, and return how often it was corrected."""
    page.wait_for_function(
        "/peer game (finished|stopped|failed)/.test("
        "document.querySelector('#status').textContent)",
        timeout=110_000,
    )
    said = page.locator("#status").inner_text()
    found = re.search(r"finished \((\d+) frames, (\d+) corrections\)", said)
    assert found is not None and int(found[1]) == FRAMES, said
    return int(found[2])


def test_a_match_that_one_person_leaves_is_recorded(
    two_browsers: list[Browser],
) -> None:
    store = InMemoryStore()
    with _playing(two_browsers, store, Impairment(latency_ms=30)) as (pages, parts):
        # Five seconds of the match make one part for the server.
        for _ in range(120):
            if parts:
                break
            pages[0].wait_for_timeout(500)
        assert parts, "no part of the match was sent while it was played"
        pages[1].close()
        pages[0].get_by_text("The end.").wait_for(timeout=30_000)
        episode = _episode(store)
        frames = _values(store, episode)
    assert 300 <= episode["frame_count"] < FRAMES
    assert len(frames) == episode["frame_count"]
