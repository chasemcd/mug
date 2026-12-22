"""Two people cook together in their own browsers: the whole study.

There is no game server. Both browsers run the same kitchen through Pyodide and send
each other only what the two people do. A late action takes the kitchen back to that
frame and plays the frames again.

Run it with, and open the address in two browser windows::

    uv run python -m examples.cogrid.overcooked_human_human

Install the environment first: ``uv pip install cogrid==0.3.2``.
"""

from __future__ import annotations

from examples.cogrid import pages
from examples.cogrid.env import (
    ACTION_BINDINGS,
    CHEF_ONE,
    CHEF_TWO,
    FPS,
    LAYOUTS,
    NOOP,
    kitchen_hud,
    kitchen_size,
    overcooked_kitchen,
    overcooked_scene,
    render,
)
from examples.cogrid.sprites import overcooked_assets
from mug import Choice, Form, Game, Human, Likert, Page, Study, Text
from mug.content import Screen

INSTRUCTIONS = pages.instructions(partner=pages.HUMAN_HUMAN)

# The kitchen of this deployment. Both browsers must run the same one, so a study that
# wants all five layouts runs one deployment for each and pools the exports.
LAYOUT = LAYOUTS[0][0]
ROUND_STEPS = 1350


def overcooked_human_human_study() -> Study:
    """Return the ordered activities one participant walks through."""
    return Study(
        Form(
            "consent",
            Choice(
                "agree",
                "I have read the information sheet and agree to take part.",
                ["yes", "no"],
            ),
        ),
        Page("instructions", INSTRUCTIONS),
        # One round: two browsers play one game to its end. Who gets which chef is
        # random, and each browser draws the chef of its own person with the blue hat.
        Game(
            "play",
            overcooked_kitchen(LAYOUT, ROUND_STEPS),
            client_side=True,
            seats={CHEF_ONE: Human(), CHEF_TWO: Human()},
            keys=ACTION_BINDINGS,
            held_actions=False,
            default_action=NOOP,
            fps=FPS,
            render=render,
            scene=overcooked_scene(LAYOUT),
            hud=kitchen_hud,
            size=kitchen_size(LAYOUT, scale=2),
            caption=pages.IN_GAME,
        ),
        Form(
            "post-survey",
            Likert(
                "effective",
                "How effective was your partner as a teammate?",
                scale=7,
            ),
            Likert("enjoyed", "How much did you enjoy playing with them?", scale=7),
            Likert("their-part", "How much did your partner contribute?", scale=7),
            Likert("my-part", "How much did you contribute?", scale=7),
            Likert(
                "human-or-bot",
                "How likely is it that your partner was a person rather than a bot?",
                scale=7,
            ),
            Text("comments", "Anything to add? (optional)", required=False),
        ),
        Page("debrief", pages.DEBRIEF_PEOPLE),
        assets=overcooked_assets(),
        # A pair whose connection is poor will feel every rollback, so the study
        # says what it needs and the platform measures, warns, and excludes.
        screen=Screen(max_rtt_ms=100, warn_after=2, exclude_after=4),
    )


if __name__ == "__main__":
    overcooked_human_human_study().run()
