"""End to end: a game and a conversation on one screen, in both clients (NS-06).

The server side of a composed activity is held by the unit tests: one interaction,
two channels, one reader, and an anchor per message. None of that says the
participant can actually use it. Two panes on one screen have a problem no server
test can see -- **the arrow keys both steer and move a caret** -- and a client that
let the game read the keyboard while somebody was typing would pass everything on
the server and be unusable in the hand.

So this drives a real browser: the participant plays, moves the keyboard to the
message box with Tab, writes while the game is running, and moves back. What is
checked is the part that can only be wrong here -- that both panes are mounted,
that the keyboard belongs to one of them at a time and says which, and that typing
an arrow key does not drive the car.

Both clients claim the same thing, so both are asked.

It is not part of the fast unit gate; run it with ``pytest tests/e2e_native``
(Chromium required).
"""

from __future__ import annotations

import shutil
import socket as socketlib
import subprocess
import threading
import time
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from playwright.sync_api import Page, expect

from examples.mountain_car.native_env import mountain_car_spec
from mug.agents import AgentIds
from mug.app import build_study_app
from mug.authoring import Fallback, History, LLMAgent, Provider, Thoughts, Transcript
from mug.content import Choice, Form, Game, Study
from mug.content import Page as StudyPage
from mug.gateway import Gateway
from mug.participant_chat import ChatSeatSpec, ChatSpec
from mug.providers import ModelCall, ModelCompletion, Usage
from mug.storage import InMemoryStore
from tests.support.chat import written_chat

pytestmark = pytest.mark.e2e

_REPO_ROOT = Path(__file__).resolve().parents[2]

_TS_ROOT = _REPO_ROOT / "ts"
_SHELL = _TS_ROOT / "src" / "client" / "index.html"
_DIST_WEB = _TS_ROOT / "dist-web"
_BOOTSTRAP = _DIST_WEB / "client" / "bootstrap.js"

_UUID = "019b6000-0000-7000-8000-{:012x}"
_PARTNER_ACTOR = "actor_" + _UUID.format(0x700)

# The size the study draws its picture at. It is small on purpose: the layout this
# file checks is what a **small** picture does to the pane it is in, and the
# shipped kitchen is 225 by 180.
_PICTURE = (225, 180)

# A picture on the other side of the floor, so "held to the picture" and "held to
# the floor" are two claims and not one.
_WIDE_PICTURE = (840, 520)

# A picture taller than the pane it is in, so the fit has to make it smaller and
# the **down** measurement is the one under test.
_TALL_PICTURE = (300, 1400)

# The floor the game's pane is never made narrower than, and the floor and ceiling
# of the conversation's rail. `app.css` and both clients carry the same three
# numbers.
_GAME_FLOOR = 44 * 16
_RAIL = 21 * 16
_RAIL_MAX = 28 * 16

# What the study writes beside its picture. It is here because a caption is what
# a pane held to its content gets wrong: the words are wider than a small picture,
# so a pane left to size itself is the width of the sentence and not of the game.
_CAPTION = (
    "Drive the car up the hill. Talk to your partner about how to do it, and "
    "keep playing while you write."
)

# A window wide enough for the two panes to be side by side.
_WINDOW = {"width": 1440, "height": 900}

# What the pane may carry beside the picture: its own border, the body's padding,
# and a scrollbar. Past this the pane is not held to the picture any more.
_TRIM = 48

# What the conversation was given before, and the most it is given now. The old
# ceiling was 25rem; the new one is a reading column, because a transcript twice
# that wide is two bubbles a long way apart rather than an easier read.
_WAS = 25 * 16


class _Model(LLMAgent):
    """A study's chat seat: a keyless local runner."""

    provider = Provider.OSS
    model = "fake-local"
    decides_every = 1
    on_timeout = Fallback.REPEAT_LAST

    def get_prompt(
        self,
        env: object,
        agent_id: str,
        history: History,
        chat: Transcript,
        thoughts: Thoughts,
    ) -> str:
        # The shape the shipped example writes. A double whose prompt says nothing
        # would let the mount drop the author's words and still pass.
        return "\n".join(f"{one.sender}: {one.text}" for one in chat.last(50))


async def _adapter(call: ModelCall) -> ModelCompletion:
    """Answer with what was said, so the reply is recognisable on the screen."""
    payload: Any = call.payload
    # ``content`` is where every provider reads the words of a message. A
    # double that reads them anywhere else passes while the real model is
    # sent nothing at all.
    spoken = str(payload["messages"][-1]["content"]).splitlines()
    lines = [one for one in spoken if one.startswith("user: ")]
    said = lines[-1][len("user: ") :] if lines else spoken[-1]
    return ModelCompletion(
        outcome="completed",
        resolved_model="fake-local",
        usage=Usage(input_tokens=1, output_tokens=1, cost_micros=0),
        output={"text": f"partner heard: {said}"},
    )


def _spec() -> ChatSpec:
    """One partner seat, in the conversation that sits beside the game."""
    return written_chat(
        seat=ChatSeatSpec(
            agent=_Model(),
            adapter=_adapter,
            ids=AgentIds(
                agent_version_id="agentver_" + _UUID.format(0x730),
                agent_definition_id="agentdef_" + _UUID.format(0x731),
                agent_key="partner",
                version_number=1,
                prompt_version_id="promptver_" + _UUID.format(0x740),
                fallback_policy_key="chat-fallback",
            ),
            actor_id=_PARTNER_ACTOR,
        ),
        channel_key="talk",
    )


def _study(size: tuple[int, int] = _PICTURE) -> Study:
    """A study whose one game activity also carries a conversation.

    The run is long and slow on purpose: the participant has to still be playing
    while they write, because a conversation beside a finished game would prove
    nothing about the two sharing a keyboard.
    """
    game = replace(mountain_car_spec(), fps=20, max_steps=600, countdown_seconds=0)
    return Study(
        Form("consent", Choice("agree", "Do you consent to take part?", ["yes", "no"])),
        Game("play", game, chat=_spec(), size=size, caption=_CAPTION),
        StudyPage("debrief", "# Thank you\n\nYou have finished the study."),
    )


def _free_port() -> int:
    sock = socketlib.socket()
    sock.bind(("127.0.0.1", 0))
    port = int(sock.getsockname()[1])
    sock.close()
    return port


def _serve(web_root: Path | None, size: tuple[int, int] = _PICTURE) -> Iterator[str]:
    """Run the composed study on a background server and yield its base url."""
    app = build_study_app(
        study=_study(size),
        store=InMemoryStore(),
        gateway=Gateway(),
        web_root=web_root,
    )
    port = _free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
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
def composed_url() -> Iterator[str]:
    """Serve the composed study through the bundled JavaScript client."""
    yield from _serve(None)


def _ts_client(tmp_path: Path) -> Path:
    """Lay out the built TypeScript client so a server can serve it."""
    if subprocess.run(["which", "node"], capture_output=True).returncode != 0:
        pytest.skip("node is not on the path")
    if not _BOOTSTRAP.exists():
        pytest.skip("ts/dist-web is not built; run `npm run build:web` in ts/")
    shutil.copy(_SHELL, tmp_path / "index.html")
    shutil.copy(
        _SHELL.parents[3] / "mug" / "webclient" / "app.css",
        tmp_path / "app.css",
    )
    shutil.copytree(_DIST_WEB / "client", tmp_path / "client")
    shutil.copytree(_DIST_WEB / "kernel", tmp_path / "kernel")
    return tmp_path


@pytest.fixture
def ts_composed_url(tmp_path: Path) -> Iterator[str]:
    """Serve the same study through the TypeScript client instead."""
    yield from _serve(_ts_client(tmp_path))


@pytest.fixture
def wide_composed_url() -> Iterator[str]:
    """Serve a study whose picture is **wider than the game pane's floor**.

    The shipped kitchen is 225 across, under the floor, so with it alone "the
    pane is held to the picture" and "the pane is at its floor" cannot be told
    apart -- both say 20rem. This study is the other side of that line.
    """
    yield from _serve(None, _WIDE_PICTURE)


@pytest.fixture
def ts_wide_composed_url(tmp_path: Path) -> Iterator[str]:
    """The same wide-picture study, through the TypeScript client."""
    yield from _serve(_ts_client(tmp_path), _WIDE_PICTURE)


@pytest.fixture
def tall_composed_url() -> Iterator[str]:
    """Serve a study whose picture is taller than the pane it is drawn in."""
    yield from _serve(None, _TALL_PICTURE)


@pytest.fixture
def ts_tall_composed_url(tmp_path: Path) -> Iterator[str]:
    """The same tall-picture study, through the TypeScript client."""
    yield from _serve(_ts_client(tmp_path), _TALL_PICTURE)


def _plays_and_talks(page: Page, url: str) -> None:
    """Play and write at the same time, and keep the keyboard where it is put."""
    page.goto(url)
    page.wait_for_selector("input[name='agree']", timeout=10_000)
    page.locator("label:has(input[name='agree'][value='yes'])").click()
    page.get_by_role("button", name="Continue").click()

    # Two panes, both mounted, with the conversation beside the canvas.
    frame = page.locator("[data-testid='composed']")
    expect(frame).to_be_visible(timeout=10_000)
    expect(frame).to_have_attribute("data-placement", "beside")
    expect(page.locator("[data-testid='game-pane'] canvas")).to_be_visible()
    expect(page.locator("[data-testid='chat-pane'] [role='log']")).to_be_visible()

    # The game has the keyboard to begin with, and the screen says so.
    hint = page.locator("[data-testid='focus-hint']")
    expect(hint).to_contain_text("The game has the keyboard", timeout=10_000)

    # Tab moves it to the message box, and the screen says that too. This is the
    # whole point of the composed screen: a participant whose arrow keys stopped
    # working can see why rather than guess.
    page.keyboard.press("Tab")
    expect(hint).to_contain_text("The conversation has the keyboard")
    box = page.get_by_label("Your message")
    expect(box).to_be_focused()

    # **The arrow key moves the caret and does not steer.** This is the assertion
    # the whole test exists for, and it has to be made on the caret: if the game
    # were still reading the keyboard it would call `preventDefault` on the arrow,
    # the caret would not move, and the inserted character would land at the end.
    page.keyboard.type("go left")
    page.keyboard.press("ArrowLeft")
    page.keyboard.press("ArrowLeft")
    page.keyboard.type("X")
    expect(box).to_have_value("go leXft")

    # Tab **cycles** rather than toggling: this conversation has one channel, so
    # the stops are the canvas and the box, and one more Tab is back at the game.
    # A screen that let the browser's own Tab order take over would land on the
    # Send button instead, and the channel tabs of a two-channel room would be
    # reachable by mouse alone.
    page.keyboard.press("Tab")
    expect(hint).to_contain_text("The game has the keyboard")
    page.keyboard.press("Tab")
    expect(box).to_be_focused()

    # The message goes through while the run is still playing, and is answered.
    box.fill("go left")
    page.keyboard.press("Enter")
    expect(
        page.locator("[data-author=them] .bubble", has_text="partner heard: go left")
    ).to_be_visible(timeout=10_000)
    # The run did not end while they typed: the game pane is still the game.
    expect(page.locator("[data-testid='game-pane'] canvas")).to_be_visible()

    # Escape is the fast way back, and the keyboard is the game's again.
    page.keyboard.press("Escape")
    expect(hint).to_contain_text("The game has the keyboard")


def test_the_bundled_client_plays_and_talks_on_one_screen(
    page: Page, composed_url: str
) -> None:
    """The shipped JavaScript client mounts both panes and shares the keyboard."""
    _plays_and_talks(page, composed_url)


def test_the_typescript_client_plays_and_talks_on_one_screen(
    page: Page, ts_composed_url: str
) -> None:
    """The TypeScript client claims the same thing, so it is asked the same thing."""
    _plays_and_talks(page, ts_composed_url)


# The width of each pane, of the picture, and of the frame the two are laid out
# in. A layout is a fact about a real browser, so it is read off the real boxes.
_WIDTHS = """
() => {
  const box = (what) => document.querySelector(what).getBoundingClientRect();
  const pane = box("[data-testid='game-pane']");
  const body = box("[data-pane=game] .pane__body");
  const shown = box("[data-testid='game-pane'] canvas");
  const words = document.querySelector("[data-testid='game-caption']");
  const top = words ? words.getBoundingClientRect().top : shown.top;
  return {
    frame: box("[data-testid='composed']").width,
    game: pane.width,
    chat: box("[data-testid='chat-pane']").width,
    picture: shown.width,
    left: shown.left - pane.left,
    right: pane.right - shown.right,
    game_left: pane.left,
    game_right: pane.right,
    page: window.innerWidth / 2,
    above: top - body.top,
    below: body.bottom - shown.bottom,
  };
}
"""


def _widths(page: Page) -> dict[str, float]:
    return {str(k): float(v) for k, v in dict(page.evaluate(_WIDTHS)).items()}


def _to_the_panes(page: Page, url: str) -> None:
    """Consent, and wait until both panes and the picture are on the screen."""
    page.set_viewport_size(_WINDOW)
    page.goto(url)
    page.wait_for_selector("input[name='agree']", timeout=10_000)
    page.locator("label:has(input[name='agree'][value='yes'])").click()
    page.get_by_role("button", name="Continue").click()
    expect(page.locator("[data-testid='composed']")).to_be_visible(timeout=10_000)
    expect(page.locator("[data-testid='game-pane'] canvas")).to_be_visible()
    page.wait_for_timeout(400)


def _pane_hugs_the_picture(page: Page, url: str) -> None:
    """The game's pane is the width of the picture, and the rest is the talking.

    A picture is drawn at the size the study said and never larger, so a pane that
    took half a wide screen held the drawing in a box twice its width, and the
    transcript beside it was squeezed to its floor. The width the picture does not
    want belongs to the conversation: in a study whose whole subject is what the
    partner says, the words are not the part to make small.

    The picture here is **wider than the pane's floor**, which is what makes this a
    claim about hugging. With a picture under the floor the pane would be at its
    floor whether the client held it to the drawing or not.
    """
    _to_the_panes(page, url)
    read = _widths(page)

    assert read["picture"] == _WIDE_PICTURE[0], (
        f"the picture came out {read['picture']:.0f} across where the study drew "
        f"it at {_WIDE_PICTURE[0]}"
    )
    assert read["picture"] > _GAME_FLOOR, (
        "this study's picture is under the pane's floor, so it cannot say whether "
        "the pane was held to the picture or only to the floor"
    )
    assert read["game"] <= read["picture"] + _TRIM, (
        f"the game's pane is {read['game']:.0f} across around a picture of "
        f"{read['picture']:.0f}, so it is not held to what is in it"
    )
    assert read["chat"] > _WAS, (
        f"the conversation was given {read['chat']:.0f}, no more than the "
        f"{_WAS} it had before, so the width the picture did not want went nowhere"
    )
    assert read["chat"] <= _RAIL_MAX + 2, (
        f"the conversation was made {read['chat']:.0f} across, past the rail's "
        f"{_RAIL_MAX}, so the transcript is bubbles a long way apart"
    )


def _the_game_is_the_middle_of_the_page(page: Page, url: str) -> None:
    """The game is across the middle and the conversation is the rail beside it.

    The game is what the participant is here to do. Held to the drawing and to
    nothing else, the shipped kitchen -- 225 across -- made a strip of its pane
    and the conversation became the biggest thing on the page. The pane carries a
    floor of a reading column, because the study's caption is in it as well, and
    the rail carries a ceiling, because past that a transcript is two bubbles a
    long way apart rather than an easier read.

    The picture is **not** made larger to fill the pane: a drawing is drawn at the
    size the study said, and the sprites in a kitchen are painted at one size. It
    is put in the middle of what the pane has, across and down.
    """
    _to_the_panes(page, url)
    read = _widths(page)

    assert read["picture"] == _PICTURE[0], (
        f"the picture was made {read['picture']:.0f} across to fill its pane, "
        f"where the study drew it at {_PICTURE[0]}"
    )
    assert read["game"] >= _GAME_FLOOR, (
        f"the game's pane is {read['game']:.0f} across, under the floor of "
        f"{_GAME_FLOOR}, so a small picture makes a strip of its pane"
    )
    assert _RAIL <= read["chat"] <= _RAIL_MAX + 2, (
        f"the conversation is {read['chat']:.0f} across, outside the rail's "
        f"{_RAIL} to {_RAIL_MAX}"
    )
    # The claim the whole shape is for: the middle of the page is **in** the game.
    assert read["game_left"] < read["page"] < read["game_right"], (
        f"the middle of the page is at {read['page']:.0f} and the game's pane runs "
        f"{read['game_left']:.0f} to {read['game_right']:.0f}, so the participant "
        "is playing off to one side of what they are looking at"
    )
    # The slack is shared, not left on one side: a picture against the left edge
    # of a pane wider than it reads as a drawing that failed to fill its box.
    assert abs(read["left"] - read["right"]) <= 2, (
        f"the picture sits {read['left']:.0f} from one edge of its pane and "
        f"{read['right']:.0f} from the other, so it is not in the middle across"
    )
    assert abs(read["above"] - read["below"]) <= 2, (
        f"there is {read['above']:.0f} above what is in the pane and "
        f"{read['below']:.0f} under it, so it is not in the middle down"
    )


def _the_picture_grows_back(page: Page, url: str) -> None:
    """A picture made smaller by a narrow window returns when the room does.

    This is the trap the pane is measured from the frame to avoid. The pane is
    held to the picture, so a pane asked how much room there is answers with the
    size the picture already had -- and a picture that had to shrink once would
    stay small for the rest of the study, on a screen with room for it.
    """
    _to_the_panes(page, url)
    assert _widths(page)["picture"] == _PICTURE[0]

    page.set_viewport_size({"width": 620, "height": 900})
    page.wait_for_timeout(500)
    narrow = _widths(page)["picture"]
    page.set_viewport_size(_WINDOW)
    page.wait_for_timeout(500)
    again = _widths(page)["picture"]

    assert narrow < _PICTURE[0], (
        f"the picture stayed {narrow:.0f} across in a window with no room for it"
    )
    assert again == _PICTURE[0], (
        f"the picture came back to {again:.0f} of {_PICTURE[0]} when the window "
        "was made wide again, so it kept the size it was squeezed to"
    )


def test_the_bundled_client_holds_the_pane_to_the_picture(
    page: Page, wide_composed_url: str
) -> None:
    """The shipped JavaScript client gives the spare width to the conversation."""
    _pane_hugs_the_picture(page, wide_composed_url)


def test_the_typescript_client_holds_the_pane_to_the_picture(
    page: Page, ts_wide_composed_url: str
) -> None:
    """The TypeScript client claims the same thing, so it is asked the same thing."""
    _pane_hugs_the_picture(page, ts_wide_composed_url)


def test_the_bundled_client_puts_the_game_across_the_middle(
    page: Page, composed_url: str
) -> None:
    """A picture under the floor still gets the pane across the page."""
    _the_game_is_the_middle_of_the_page(page, composed_url)


def test_the_typescript_client_puts_the_game_across_the_middle(
    page: Page, ts_composed_url: str
) -> None:
    """The TypeScript client claims the same thing, so it is asked the same thing."""
    _the_game_is_the_middle_of_the_page(page, ts_composed_url)


def test_the_bundled_client_gives_the_picture_its_size_back(
    page: Page, composed_url: str
) -> None:
    """A window made narrow and wide again leaves the picture where it started."""
    _the_picture_grows_back(page, composed_url)


def test_the_typescript_client_gives_the_picture_its_size_back(
    page: Page, ts_composed_url: str
) -> None:
    """The TypeScript client claims the same thing, so it is asked the same thing."""
    _the_picture_grows_back(page, ts_composed_url)


def _a_tall_picture_settles(page: Page, url: str) -> None:
    """A picture taller than its pane is fitted once and stays where it is put.

    What is in the game's pane is centred down as well as across, so a picture
    that is made smaller **moves down**. Measured from its own top, the room under
    it is then smaller than it was a moment ago, and it is made smaller again: the
    picture walks down its pane and shrinks on every pass. The room is measured
    from the pane instead -- its height, less its padding, less everything in it
    that is not the picture -- and none of that moves when the picture does.

    So: it is drawn smaller (there is not room for it), it keeps its shape, and
    the second reading is the same as the first.
    """
    _to_the_panes(page, url)
    first = _widths(page)
    page.wait_for_timeout(600)
    page.evaluate("() => window.dispatchEvent(new Event('resize'))")
    page.wait_for_timeout(400)
    again = _widths(page)

    assert first["picture"] < _TALL_PICTURE[0], (
        f"the picture kept its {_TALL_PICTURE[0]} by {_TALL_PICTURE[1]} in a pane "
        "with no room for it, so it is taller than what it is in"
    )
    shape = _shape(page)
    assert abs(shape - _TALL_PICTURE[0] / _TALL_PICTURE[1]) < 0.01, (
        f"the picture came out {shape:.3f} to one where the study drew it at "
        f"{_TALL_PICTURE[0] / _TALL_PICTURE[1]:.3f}, so one side was fitted and "
        "the other was not"
    )
    assert again["picture"] == first["picture"], (
        f"the picture was {first['picture']:.0f} across and then "
        f"{again['picture']:.0f}: it is being fitted to where it moved to, so it "
        "walks down its pane and shrinks on every pass"
    )


def _shape(page: Page) -> float:
    read = page.evaluate(
        "() => {"
        "  const b = document"
        "    .querySelector(\"[data-testid='game-pane'] canvas\")"
        "    .getBoundingClientRect();"
        "  return b.width / b.height;"
        "}"
    )
    return float(read)


def test_the_bundled_client_settles_a_picture_taller_than_its_pane(
    page: Page, tall_composed_url: str
) -> None:
    """The shipped JavaScript client fits it once and leaves it alone."""
    _a_tall_picture_settles(page, tall_composed_url)


def test_the_typescript_client_settles_a_picture_taller_than_its_pane(
    page: Page, ts_tall_composed_url: str
) -> None:
    """The TypeScript client claims the same thing, so it is asked the same thing."""
    _a_tall_picture_settles(page, ts_tall_composed_url)
