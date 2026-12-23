"""Two people meet in a lobby in real browsers, choose a team, talk and play.

These modules use ASD-STE100 Simplified Technical English.
"""

from __future__ import annotations

import asyncio
import csv
from pathlib import Path
from typing import Any

import pytest
from browser_sim import off_thread
from example_server import serving
from playwright.sync_api import Browser, Page, expect
from test_3d_game_browser import _episode

from mug import Chat, Game, Human, Lobby, Study
from mug import Page as Words
from mug.export.tables import write_tables
from mug.game.trajectory import read_trajectory
from mug.kernel import ArtifactRef
from mug.storage import InMemoryStore

FRAMES = 240


def _study() -> Study:
    from examples.cogrid import env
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
            size=env.kitchen_size("cramped_room", scale=2),
            lobby=Lobby({"Left": [env.CHEF_ONE], "Right": [env.CHEF_TWO]}),
            chat=Chat("talk"),
        ),
        Chat("after", participants=2, max_messages=1),
        Words("end", "The end."),
        assets=overcooked_assets(),
    )


def _say(page: Page, words: str) -> None:
    page.locator("[name=message]").fill(words)
    page.locator("[name=message]").press("Enter")


def _hears(page: Page, name: str, words: str) -> None:
    """Expect one message on the screen, under the nickname of its author."""
    turn = page.locator(".turn", has_text=words)
    expect(turn).to_have_count(1)
    expect(turn).to_contain_text(name)


def test_people_choose_a_team_and_a_nickname_that_every_chat_shows(
    browser: Browser, tmp_path: Path
) -> None:
    pytest.importorskip("cogrid")
    store = InMemoryStore()
    with serving(_study(), store=store) as address:
        context = browser.new_context(viewport={"width": 1100, "height": 700})
        ann, bo = context.new_page(), context.new_page()
        for page in (ann, bo):
            page.goto(address)
            expect(page.locator("[name=message]")).to_be_disabled()  # no name yet
        for page, name in ((ann, "Ann"), (bo, "<b>Bo</b>")):
            page.get_by_label("Your nickname").fill(name)
            page.get_by_role("button", name="Save").click()
        _say(ann, "who takes the left?")
        _hears(bo, "Ann", "who takes the left?")
        _say(bo, "I do")
        _hears(ann, "<b>Bo</b>", "I do")

        # A page that loads again comes back to the lobby, with the name and the talk.
        ann.reload()
        expect(ann.get_by_label("Your nickname")).to_have_value("Ann")
        expect(ann.locator(".turn", has_text="who takes")).to_contain_text("You")
        _hears(ann, "<b>Bo</b>", "I do")

        # The person who came first takes the second chef.
        ann.get_by_role("button", name="Join Right").click()
        full = bo.get_by_role("button", name="Right is full")
        expect(full).to_be_disabled()
        expect(bo.locator("[data-team=Right]")).to_contain_text("Ann")
        bo.get_by_role("button", name="Join Left").click()
        ann.get_by_role("button", name="Ready", exact=True).click()
        expect(bo.locator("[data-team=Right]")).to_contain_text("Ready")
        assert ann.locator("canvas.canvas").count() == 0
        bo.get_by_role("button", name="Ready", exact=True).click()

        for page in (ann, bo):
            page.wait_for_function(
                "document.querySelector('#status').textContent.includes('is running')",
                timeout=110_000,
            )
            expect(page.locator(".turn")).to_have_count(2)  # the talk goes on
        for _ in range(3):
            ann.keyboard.press("ArrowLeft", delay=80)
        # While Ann writes, the letters are not keys of the game.
        ann.keyboard.press("Tab")
        ann.keyboard.type("wwa")
        ann.keyboard.press("Enter")
        _hears(bo, "Ann", "wwa")

        for page in (ann, bo):  # the next conversation of the study
            expect(page.locator("canvas.canvas")).to_have_count(0, timeout=60_000)
        _say(ann, "good game")
        _hears(bo, "Ann", "good game")
        _say(bo, "thanks")
        for page in (ann, bo):
            page.get_by_text("The end.").wait_for(timeout=30_000)
        episode: dict[str, Any] = _episode(store)
        kept = ArtifactRef.model_validate(episode["trajectory"])
        body = off_thread(lambda: asyncio.run(store.read_artifact(kept.artifact_id)))
        off_thread(lambda: asyncio.run(write_tables(store, tmp_path)))

    did = {
        chef: sum(frame.actions[chef] != 6 for frame in read_trajectory(body))
        for chef in ("0", "1")
    }
    assert did == {"0": 0, "1": 3}  # Ann plays the chef of the team she chose

    def rows(name: str) -> list[dict[str, str]]:
        with (tmp_path / f"{name}.csv").open(newline="") as file:
            return list(csv.DictReader(file))

    answers: dict[str, dict[str, str]] = {}
    for row in rows("forms"):
        answers.setdefault(row["visit_id"], {})[row["question"]] = row["answer"]
    by_name = {one["nickname"]: one for one in answers.values()}
    assert (by_name["Ann"]["team"], by_name["Ann"]["seat"]) == ("Right", "1")
    assert (by_name["<b>Bo</b>"]["team"], by_name["<b>Bo</b>"]["seat"]) == ("Left", "0")
    assert by_name["Ann"]["episode-id"] == episode["episode_id"]
    said = {row["text"] for row in rows("messages")}
    assert said == {"who takes the left?", "I do", "wwa", "good game", "thanks"}
