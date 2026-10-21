"""The kitchen's own rules, read off CoGrid rather than written out again.

A partner that is told the wrong rules cooks wrongly and nothing says so. The
study used to state them: ``POT_HOLDS = 3`` in the text view, ``_POT_HOLDS = 3``
in the planner, and a prompt that said "three onions" in a sentence. Three copies
of one fact, and CoGrid holds the fact itself -- a pot's capacity is on the pot,
and how long a soup takes is on the recipe that makes it.

So the rules are read from the environment package and said once. What the prompt
tells a model, what the planner counts to, and what the text view reports are then
the same number, and a CoGrid release that changed any of them would change all
three together.

**A layout this study cannot describe is refused rather than described wrongly.**
CoGrid's pot takes a tomato recipe as well as an onion one, and a study whose
prompt promises onion soup while the kitchen wants tomatoes would have a partner
that fetched the wrong thing all round, with the prompt, the picture and the score
all disagreeing and nothing naming the disagreement.

These modules use ASD-STE100 Simplified Technical English.
"""

from __future__ import annotations

import functools
from dataclasses import dataclass
from typing import Any

# What this study cooks. It is the one recipe the prompt, the sprites and the goal
# names are written for, so it is what the kitchen is checked against.
INGREDIENT = "onion"


class KitchenNotDescribed(RuntimeError):
    """The kitchen does not work the way this study tells a partner it works."""


@dataclass(frozen=True)
class Rules:
    """How much a pot holds, how long it cooks, and what it makes."""

    pot_holds: int
    cook_time: int
    makes: str
    ingredient: str

    def seconds(self, fps: int) -> float:
        """Return how long a soup takes to cook, in seconds at one frame rate."""
        return self.cook_time / float(fps)


@functools.cache
def rules() -> Rules:
    """Return this kitchen's rules, read off the environment package.

    It is cached because it reads class attributes that do not change in a process,
    and it is a function rather than a constant because ``cogrid`` is the study's
    own dependency and is imported when the study runs, not when it is imported.
    """
    from examples.cogrid.env import COGRID, CoGridMissing

    try:
        from cogrid.envs.overcooked.overcooked_grid_objects import Pot
    except ImportError as problem:  # pragma: no cover - depends on the machine
        raise CoGridMissing(
            f"this example needs the cogrid package: uv pip install {COGRID}"
        ) from problem

    # The environment package carries no type information, so what is read off it
    # is read through one deliberate ``Any`` rather than several silent ones.
    pot: Any = Pot
    recipe = _recipe_for(pot, INGREDIENT)
    return Rules(
        pot_holds=int(pot.container.capacity),
        cook_time=int(recipe.cook_time),
        makes=str(recipe.result),
        ingredient=INGREDIENT,
    )


def _recipe_for(pot: Any, ingredient: str) -> Any:
    """Return the one recipe made of this ingredient, or refuse the pot."""
    for recipe in pot.recipes:
        if all(str(one) == ingredient for one in recipe.ingredients):
            return recipe
    raise KitchenNotDescribed(
        f"no {ingredient} recipe on this pot: this study's prompt, its goals and "
        "its sprites are written for one, so it will not run against another"
    )


def check(kitchen: Any) -> None:
    """Refuse a kitchen this study's own words do not describe.

    It is called once, when a round starts, and it says what is wrong rather than
    letting a partner cook the wrong thing for a whole shift. What it looks at is
    what a participant would notice: a pot that wants an ingredient this kitchen
    has no crate for, or a crate for something the prompt never mentions.
    """
    known = {"Counter", "Wall", "Pot", "DeliveryZone", "OnionStack", "PlateStack"}
    seen = {
        type(item).__name__
        for item in kitchen.grid.grid
        if item is not None and type(item).__name__ not in ("Onion", "Plate")
    }
    strange = seen - known
    if strange:
        raise KitchenNotDescribed(
            f"this kitchen holds {sorted(strange)}, which this study has no words, "
            "no goal and no sprite for"
        )


__all__ = ["INGREDIENT", "KitchenNotDescribed", "Rules", "check", "rules"]
