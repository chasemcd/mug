"""MUG: write a study as a list of activities, then run it.

All the names a study needs are here::

    from mug import Game, Human, Page, Study

Each name is loaded when it is first used. Thus ``import mug`` stays small, and
the part of MUG that runs in a browser does not load the web server.
"""

from __future__ import annotations

import importlib
from importlib.metadata import version
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from mug.authoring import LLMAgent, Provider
    from mug.content import (
        Bot,
        Chat,
        Choice,
        Comparison,
        Form,
        Game,
        Human,
        Likert,
        Lobby,
        Model,
        Page,
        Study,
        Text,
        Workspace,
    )
    from mug.content.order import Sequence, Shuffle
    from mug.game.surface import Surface
    from mug.login import Google

__version__ = version("multi-user-gymnasium")

# Where each name lives.
_HOME = {
    "Google": "mug.login",
    "LLMAgent": "mug.authoring",
    "Provider": "mug.authoring",
    "Sequence": "mug.content.order",
    "Shuffle": "mug.content.order",
    "Surface": "mug.game.surface",
    **dict.fromkeys(
        (
            "Bot",
            "Chat",
            "Choice",
            "Comparison",
            "Form",
            "Game",
            "Human",
            "Likert",
            "Lobby",
            "Model",
            "Page",
            "Study",
            "Text",
            "Workspace",
        ),
        "mug.content",
    ),
}


def __getattr__(name: str) -> Any:
    """Load one of the names above the first time a study asks for it."""
    if name not in _HOME:
        raise AttributeError(f"module 'mug' has no attribute {name!r}")
    return getattr(importlib.import_module(_HOME[name]), name)


__all__ = [
    "Bot",
    "Chat",
    "Choice",
    "Comparison",
    "Form",
    "Game",
    "Google",
    "Human",
    "LLMAgent",
    "Likert",
    "Lobby",
    "Model",
    "Page",
    "Provider",
    "Sequence",
    "Shuffle",
    "Study",
    "Surface",
    "Text",
    "Workspace",
    "__version__",
]
