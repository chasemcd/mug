"""Two model seats in one conversation read as two, not as one.

A participant's screen never says whether the other party is a person or a model:
only the study knows that, and only the study may say it. So every message that is
not the participant's own is labelled "Them".

With **one** partner that is exactly right. With two it is a transcript nobody can
read: two language models cooking together said sixty things between them and every
one of them was "Them", so a watcher could not tell which chef had asked for an
onion. The server has always sent the author's actor id beside each message; the
clients threw it away.

What is on the screen is the **study's name for the seat**, which is the agent id
unless the author gave one (``Model(chef, name=...)``). An ordinal -- "Them 1" and
"Them 2" -- was tried first and rejected: it says there are two and nothing about
which is which in the game. The name still never says what a speaker *is*.

The same study is where a person has **no seat**: both chefs are models and the
person watches. The game pane used to tell that person "Your keys play", and the
line under the panes that the game had the keyboard. The client cannot know on its
own, so the server says it and both clients read it.

These tests need Chromium. Run them with ``pytest tests/e2e_native``.

These modules use ASD-STE100 Simplified Technical English.
"""

from __future__ import annotations

import shutil
import socket as socketlib
import subprocess
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from playwright.sync_api import Page, expect

from mug.app import build_study_app
from mug.gateway import Gateway
from mug.providers import ModelCall, ModelCompletion, Usage
from mug.storage import InMemoryStore

pytestmark = pytest.mark.e2e

_REPO_ROOT = Path(__file__).resolve().parents[2]
_TS_ROOT = _REPO_ROOT / "ts"
_SHELL = _TS_ROOT / "src" / "client" / "index.html"
_DIST_WEB = _TS_ROOT / "dist-web"
_BOOTSTRAP = _DIST_WEB / "client" / "bootstrap.js"

# What each chef says, so a reader can check which bubble came from which seat.
_SAYS = {"0": "I have the onions", "1": "I will take the plates"}

# Tails that make each call a different sentence to the runtime's repeat filter.
_MORE = (
    "so start on the plates whenever you like",
    "the pot is nearly full already",
    "watch the door while I walk round",
    "we should have soup out in a moment",
)


class _Chatty:
    """A keyless adapter that answers with the seat's own sentence.

    Each seat's prompt names the chef it is, so the reply can be told apart by
    what it says as well as by who it is labelled as -- which is what stops this
    test passing on a client that numbers two bubbles at random.
    """

    def __init__(self) -> None:
        self._calls = 0

    async def __call__(self, call: ModelCall) -> ModelCompletion:
        payload: Any = call.payload
        prompt = str(payload["messages"][0]["content"])
        chef_one = "You are chef 1" in prompt
        said = _SAYS["1"] if chef_one else _SAYS["0"]
        # What a chef says it will do must be in its plan, or it is not sent: the
        # plate-taker plans to plate.
        plan = "PLATER" if chef_one else "FILLER"
        # A new sentence every call: the runtime publishes nothing a seat has just
        # said, and this test needs each seat to be heard more than once.
        # A different sentence every call: the runtime publishes nothing that reads
        # as something a seat said recently, and a number changed is not different.
        self._calls += 1
        more = _MORE[self._calls % len(_MORE)]
        return ModelCompletion(
            outcome="completed",
            resolved_model="scripted",
            usage=Usage(input_tokens=1, output_tokens=1, cost_micros=0),
            output={"text": f"ANALYSIS: on it\nROLE: {plan}\nSAY: {said}, {more}"},
        )


def _free_port() -> int:
    sock = socketlib.socket()
    sock.bind(("127.0.0.1", 0))
    port = int(sock.getsockname()[1])
    sock.close()
    return port


def _serve(web_root: Path | None) -> Iterator[str]:
    """Run the self-play study, where both seats are models, and yield its url."""
    pytest.importorskip("cogrid", reason="uv pip install cogrid==0.3.2")
    from examples.cogrid.overcooked_llm_selfplay import overcooked_llm_selfplay_study

    app = build_study_app(
        study=overcooked_llm_selfplay_study(adapter=_Chatty(), steps=120),
        store=InMemoryStore(),
        gateway=Gateway(),
        web_root=web_root,
    )
    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=5)


@pytest.fixture
def watched_url() -> Iterator[str]:
    """Serve the two-model kitchen through the bundled JavaScript client."""
    yield from _serve(None)


@pytest.fixture
def ts_watched_url(tmp_path: Path) -> Iterator[str]:
    """Serve the same through the TypeScript client."""
    if subprocess.run(["which", "node"], capture_output=True).returncode != 0:
        pytest.skip("node is not on the path")
    if not _BOOTSTRAP.exists():
        pytest.skip("ts/dist-web is not built; run `npm run build:web` in ts/")
    shutil.copy(_SHELL, tmp_path / "index.html")
    shutil.copy(_REPO_ROOT / "mug" / "webclient" / "app.css", tmp_path / "app.css")
    shutil.copytree(_DIST_WEB / "client", tmp_path / "client")
    shutil.copytree(_DIST_WEB / "kernel", tmp_path / "kernel")
    yield from _serve(tmp_path)


def _two_speakers_read_as_two(page: Page, url: str) -> None:
    """Both chefs speak, and the transcript says which of them said what."""
    page.set_viewport_size({"width": 1440, "height": 900})
    page.goto(url)
    page.get_by_role("button", name="Continue").click()
    expect(page.locator("[data-testid='game-pane'] canvas")).to_be_visible(
        timeout=20_000
    )
    # Wait until both seats have said their own sentence.
    for words in _SAYS.values():
        expect(
            page.locator("[data-author=them] .bubble", has_text=words).first
        ).to_be_visible(timeout=20_000)
    # The second seat is asked once the first has answered, so its sentence
    # arrives after the first seat's bubble is already on the page. The moment a
    # second speaker arrives is the moment every earlier bubble has to be read
    # again: a client that renamed the old ones and went on labelling the new
    # ones "Them" is caught by the label checks below. A seat speaks once here --
    # a role runs until changed and a chef that is cooking is not woken by what
    # the other says -- so how many times each speaks is the model's, not the
    # test's, and one each is what the split of work takes.
    for words in _SAYS.values():
        _at_least(page, words, 1)

    named = page.evaluate(
        "() => [...document.querySelectorAll('[data-author=them]')]"
        ".map((one) => ({name: one.dataset.name,"
        " text: one.querySelector('.bubble').textContent}))"
    )
    labels = {str(one["name"]) for one in named}
    assert labels == {"0", "1"}, (
        f"two speakers were labelled {sorted(labels)}: it should be the "
        "environment's own word for each seat, which is what says who is who in "
        "the game -- an ordinal tells them apart and identifies neither"
    )

    # And the label follows the speaker rather than the order of arrival: every
    # bubble with one chef's sentence carries one name.
    for words in _SAYS.values():
        under = {str(one["name"]) for one in named if words in str(one["text"])}
        assert len(under) == 1, (
            f"the sentence {words!r} was labelled {sorted(under)}, so a name is "
            "being given out by arrival rather than by who spoke"
        )

    # Each chef's face is beside their lines: the study maps the seat's word to
    # a declared picture, and the picture is served by its digest and loads.
    faces = page.evaluate(
        "() => [...document.querySelectorAll('[data-author=them]')]"
        ".map((one) => {const img = one.querySelector('img.turn__icon');"
        " return {name: one.dataset.name, src: img ? img.src : null,"
        " loaded: img ? img.naturalWidth > 0 : false};})"
    )
    by_name = {str(one["name"]): one for one in faces}
    assert all(one["src"] for one in faces), f"a line has no face: {faces}"
    assert all(one["loaded"] for one in faces), f"a face did not load: {faces}"
    assert "/assets/" in str(by_name["0"]["src"]), by_name
    assert by_name["0"]["src"] != by_name["1"]["src"], (
        "both chefs show one face: the mapping must follow the seat's word"
    )


def _at_least(page: Page, words: str, count: int, *, timeout: float = 20.0) -> None:
    """Wait until one sentence has been said at least ``count`` times."""
    bubbles = page.locator("[data-author=them] .bubble", has_text=words)
    deadline = time.monotonic() + timeout
    while bubbles.count() < count:
        assert time.monotonic() < deadline, (
            f"{words!r} was said {bubbles.count()} times, and {count} were expected"
        )
        time.sleep(0.2)


def test_the_bundled_client_tells_two_speakers_apart(
    page: Page, watched_url: str
) -> None:
    """The shipped JavaScript client numbers the speakers it is sent."""
    _two_speakers_read_as_two(page, watched_url)


def test_the_typescript_client_tells_two_speakers_apart(
    page: Page, ts_watched_url: str
) -> None:
    """The TypeScript client claims the same thing, so it is asked the same thing."""
    _two_speakers_read_as_two(page, ts_watched_url)


def _a_watcher_is_told_so(page: Page, url: str) -> None:
    """A person with no seat reads that they watch, in the badge and under the panes."""
    page.set_viewport_size({"width": 1440, "height": 900})
    page.goto(url)
    page.get_by_role("button", name="Continue").click()
    canvas = page.locator("[data-testid='game-pane'] canvas")
    expect(canvas).to_be_visible(timeout=20_000)
    badge = page.locator("[data-testid='game-pane'] .pane__badge")
    expect(badge).to_have_text("You are watching")
    # The badge does not change when the keyboard moves: a watcher's keys play
    # nothing in either pane.
    canvas.focus()
    expect(badge).to_have_text("You are watching")
    expect(page.locator("[data-testid='focus-hint']")).to_have_text(
        "You are watching the game. Press Tab to write a message."
    )
    page.locator("[name=message]").focus()
    expect(badge).to_have_text("You are watching")
    expect(page.locator("[data-testid='focus-hint']")).to_contain_text(
        "go back to the game"
    )


def test_the_bundled_client_tells_a_watcher_they_watch(
    page: Page, watched_url: str
) -> None:
    _a_watcher_is_told_so(page, watched_url)


def test_the_typescript_client_tells_a_watcher_they_watch(
    page: Page, ts_watched_url: str
) -> None:
    _a_watcher_is_told_so(page, ts_watched_url)


@pytest.fixture
def reading_url() -> Iterator[str]:
    """Serve the two-model kitchen with a conversation its watchers may not write."""
    pytest.importorskip("cogrid", reason="uv pip install cogrid==0.3.2")
    from dataclasses import replace

    from examples.cogrid.overcooked_llm_selfplay import overcooked_llm_selfplay_study

    study = overcooked_llm_selfplay_study(adapter=_Chatty(), steps=120)
    # The same study, its conversation written without ``watchers``.
    object.__setattr__(
        study,
        "chats",
        {key: replace(talk, watchers=None) for key, talk in study.chats.items()},
    )
    app = build_study_app(
        study=study, store=InMemoryStore(), gateway=Gateway(), web_root=None
    )
    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=5)


def test_a_watcher_the_study_did_not_name_has_no_message_box(
    page: Page, reading_url: str
) -> None:
    """By default a watcher reads the conversation and is shown nothing to write in."""
    page.set_viewport_size({"width": 1440, "height": 900})
    page.goto(reading_url)
    page.get_by_role("button", name="Continue").click()
    expect(page.locator("[data-testid='game-pane'] canvas")).to_be_visible(
        timeout=20_000
    )
    expect(page.locator("[name=message]")).to_have_count(0)
    expect(page.locator("[data-testid='chat-pane'] .pane__badge")).to_have_text(
        "Reading only"
    )
    expect(page.locator("[data-testid='focus-hint']")).to_have_text(
        "You are watching the game and reading the conversation."
    )
    # The chefs still talk, and the watcher still reads it.
    expect(
        page.locator("[data-author=them] .bubble", has_text=_SAYS["0"]).first
    ).to_be_visible(timeout=20_000)


def test_a_named_watcher_writes_and_is_read_as_a_supervisor(
    page: Page, watched_url: str
) -> None:
    """The self-play study names its watchers: the box is there and the line lands."""
    page.set_viewport_size({"width": 1440, "height": 900})
    page.goto(watched_url)
    page.get_by_role("button", name="Continue").click()
    expect(page.locator("[data-testid='game-pane'] canvas")).to_be_visible(
        timeout=20_000
    )
    box = page.locator("[name=message]")
    expect(box).to_have_count(1)
    box.fill("Swap roles, both of you")
    box.press("Enter")
    expect(
        page.locator("[data-author=you] .bubble", has_text="Swap roles, both of you")
    ).to_be_visible(timeout=10_000)
