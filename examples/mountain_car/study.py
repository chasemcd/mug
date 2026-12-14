"""The MountainCar study: the smallest whole study a researcher can copy.

One person, one classic control task, and the activities around it that make a
run a study rather than a demo: consent, instructions, the game, a short survey,
and a debrief with a completion code.

The same study runs in two ways. ``native_demo`` steps the environment on the
server. ``browser_demo`` passes ``runs="browser"``, and then the browser of the
participant steps it (through Pyodide). No other part of the study changes.
"""

from __future__ import annotations

from examples.mountain_car.native_env import render
from mug import Choice, Form, Game, Human, Likert, Page, Study, Text

INSTRUCTIONS = """
# Drive the car

The car is in a valley and its engine is too weak to climb straight out. Rock it
backwards and forwards to build up enough speed to reach the flag.

- **Left arrow** pushes left.
- **Right arrow** pushes right.

You will have one attempt.
"""

DEBRIEF = """
# Thank you

That is the end of the study. MountainCar is a classic control task: the car
cannot reach the flag by driving at it, so the only way out is to go the wrong way
first.
"""


def mountain_car_study(runs: str = "server") -> Study:
    """Return the ordered activities one participant walks through.

    ``runs`` says where the environment steps: ``"server"`` or ``"browser"``.
    """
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
        # The game: the environment, who plays it, and how it is drawn. MUG reads
        # the actions, the keys, the frame rate, and the episode length from the
        # environment.
        Game(
            "play",
            "MountainCar-v0",
            runs=runs,  # pyright: ignore[reportArgumentType]
            seats={"agent": Human()},
            render=render,
        ),
        Form(
            "post-survey",
            Likert("difficulty", "How hard did you find the task?", scale=7),
            Likert("control", "How well did the controls respond?", scale=7),
            Text("strategy", "What did you try? (optional)", required=False),
        ),
        Page("debrief", DEBRIEF),
    )


__all__ = ["mountain_car_study"]
