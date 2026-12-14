# Multi-User Gymnasium (MUG)

![PyPI - Version](https://img.shields.io/pypi/v/multi-user-gymnasium)
![PyPI - Downloads](https://img.shields.io/pypi/dm/multi-user-gymnasium)
![GitHub Repo stars](https://img.shields.io/github/stars/chasemcd/mug)

<div align="center">
  <img src="assets/images/mug_logo.png" alt="MUG logo" width="300"/>
</div>

Multi-User Gymnasium (MUG) converts [Gymnasium](https://gymnasium.farama.org/) and [PettingZoo](https://pettingzoo.farama.org/) environments into browser-based, multi-user experiments. It enables Python simulation environments to be accessed online and run directly in the browser, allowing humans to interact with them individually or alongside AI agents and other participants.

## Installation

```bash
pip install multi-user-gymnasium
```

The PyPI release is the earlier runtime; see [Installation](getting-started/installation.md) to install this version from source.

## A study is a list of activities

Take any [Gymnasium](https://gymnasium.farama.org/) or [PettingZoo](https://pettingzoo.farama.org/) environment and put it in a participant's browser, with the forms, pages, and conversations a study needs around it.

<div align="center">
  <video src="assets/images/overcooked_human_ai_experiment.webm" autoplay loop muted playsinline width="600">
    Your browser does not support the video tag.
  </video>
</div>

```python
from mug import Choice, Form, Game, Human, Page, Study


def render(surface, state):
    """Draw one frame from what the step returned. Coordinates are 0.0 to 1.0."""
    x = (float(state.observation[0]) + 1.2) / 1.8
    surface.line(points=[(0.0, 0.8), (1.0, 0.8)], color="#964b00", object_id="ground")
    surface.circle(x=x, y=0.77, radius=0.03, color="#101010", object_id="car")


study = Study(
    Form("consent", Choice("agree", "I agree to take part.", ["yes", "no"])),
    Page("instructions", "# Drive the car\n\nUse the left and right arrows."),
    Game(
        "play",
        "MountainCar-v0",
        seats={"agent": Human()},
        render=render,
    ),
    Page("debrief", "# Thank you"),
)

study.run()
```

```bash
python study.py
```

`seats` says who plays each of the environment's agents: a person (`Human()`), a policy you wrote or trained (`Bot(...)`), or a language model (`Model(...)`). The environment steps on the server or in the participant's browser, and two participants can play one game peer-to-peer.

## Getting Started

- [Installation](getting-started/installation.md) — Complete installation guide including prerequisites and verification steps.
- [Quick Start](getting-started/quick-start.md) — Write and run a whole MountainCar study.
- [Examples](examples/index.md) — Studies you can copy: two participants, a trained partner, a language model that plays and talks.
