"""Two language models cook together while you watch.

This is the same kitchen as ``overcooked_llm_chat.py`` with the person taken out of
it: **both** chefs are the study's ``TalkingChef``, and whoever opens the page is a
spectator. They press nothing. The point is to see what the pair actually does --
where they walk, what they say to each other, and whether a dish reaches the hatch.

Run it::

    ollama serve
    ollama signin   # the chef runs on gpt-oss:120b-cloud
    uv run uvicorn examples.cogrid.overcooked_llm_selfplay:app

and open http://127.0.0.1:8000. The backtick key opens the drawer that says what
each chef was asked, what came back, and what it did about it -- this study runs
in debug mode always, because watching the two of them is what it is for. Press a
chef's name in the drawer's head to follow that chef alone.

**Why this is worth having beside the study it comes from.** A partner is hard to
judge from one seat: a participant is busy cooking and reads the kitchen through
what they are doing in it. Watching two of them, from outside, is how the goal
vocabulary was found to be the thing that bounded the pair -- and how the debug
drawer was found to be labelling goals with the environment's move names.

It is **not** a study. Nobody is enrolled, nothing is asked of the watcher, and
there is nothing here to analyse; ``overcooked_llm_chat.py`` is the study.

``MUG_OLLAMA_MODEL`` names another pulled model, and ``MUG_OLLAMA_URL`` another
runner.

These modules use ASD-STE100 Simplified Technical English.
"""

from __future__ import annotations

from typing import Any

from examples.cogrid import pages
from examples.cogrid.chef_agent import TalkingChef
from examples.cogrid.env import (
    ACTION_BINDINGS,
    CHEF_ONE,
    CHEF_TWO,
    FPS,
    NOOP,
    kitchen_size,
    overcooked_kitchen,
    overcooked_scene,
    render,
)
from examples.cogrid.env import kitchen_hud as _hud
from examples.cogrid.kitchen_text import kitchen_as_text
from examples.cogrid.overcooked_llm_chat import (
    _DEFAULT_URL,
    OLLAMA_MODEL,
    OLLAMA_URL,
)
from examples.cogrid.sprites import CHEF_ICONS, overcooked_assets
from mug.agents.adapters import adapter_for
from mug.app import build_app_from_env
from mug.authoring import LLMAgent
from mug.content import Chat, Game, Model, Page, Study
from mug.providers import ProviderAdapter

# The kitchen the pair cooks in, and how long a round lasts. One round: nobody is
# being asked anything between rounds, so there is nothing for a rest to be for.
LAYOUT = "cramped_room"
ROUND_STEPS = 1350 * 5

WATCHING = """
# Watch: Two LLM Agents Cook Together

Both chefs are language models: they choose what to do
and they talk to each other while they cook, and you are watching.

Press continue to watch them play.
"""

WATCHED = """
# Episode complete!

All done.
"""


class LocalChef(TalkingChef):
    """The chef both seats play, pinned to a model you have pulled."""

    model = OLLAMA_MODEL


def overcooked_llm_selfplay_study(
    agent: LLMAgent | None = None,
    *,
    adapter: ProviderAdapter | None = None,
    steps: int = ROUND_STEPS,
) -> Study:
    """Return the one activity a watcher walks through: a kitchen with no seat in it.

    ``agent`` is the chef **both** seats play. One instance drives both, which is
    what an agent definition is for: it holds no seat and no state, so a second seat
    costs nothing and cannot pick up the first one's business.
    """
    chef = agent or LocalChef()
    watched = Model(chef, text_view=kitchen_as_text, adapter=adapter)
    return Study(
        Page("watching", WATCHING),
        Game(
            "cook",
            overcooked_kitchen(LAYOUT, steps),
            seats={CHEF_ONE: watched, CHEF_TWO: watched},
            keys=ACTION_BINDINGS,
            held_actions=False,
            default_action=NOOP,
            fps=FPS,
            render=render,
            scene=overcooked_scene(LAYOUT),
            hud=_hud,
            caption=pages.WATCHING_THE_KITCHEN,
            # Twice the sprite size: at one sprite pixel a screen pixel the
            # kitchen was 225 across, a stamp in a pane forty rem wide.
            size=kitchen_size(LAYOUT, scale=2),
            # The two chefs talk to each other, and the watcher reads it. It is the
            # half of what they are doing that a picture cannot show.
            # The watcher may write, and the chefs are told the words come from a
            # supervisor outside the kitchen: "swap roles" from there outranks the
            # split the two of them agreed.
            chat=Chat(
                "kitchen-talk",
                max_messages=200,
                watchers="supervisor",
                icons=CHEF_ICONS,
            ),
        ),
        Page("watched", WATCHED),
        assets=overcooked_assets(),
    )


def local_study() -> Study:
    """Return the study, with both chefs on the local model runner."""
    elsewhere = OLLAMA_URL != _DEFAULT_URL
    return overcooked_llm_selfplay_study(
        adapter=adapter_for("oss", base_url=OLLAMA_URL) if elsewhere else None
    )


def build() -> Any:
    """Build the application that runs this."""
    # Always in debug mode: the drawer is the point of watching two models cook.
    return build_app_from_env(study=local_study(), debug=True)


app = build()

__all__ = [
    "LAYOUT",
    "ROUND_STEPS",
    "LocalChef",
    "app",
    "build",
    "local_study",
    "overcooked_llm_selfplay_study",
]
