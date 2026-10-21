"""What a language model is shown of the kitchen it is cooking in.

The platform hands a seat its own observation, which for this kitchen is 892
numbers. That is exactly right for the trained partner in
``overcooked_human_ai.py`` and it is nothing a language model can act on. So the
study says what the kitchen looks like, in words.

It is one function used twice, and that is why it is one function:

- ``Model(chef, text_view=kitchen_as_text)`` -- the runtime records it into the
  agent's own history, so the model reads what the kitchen looked like three
  decisions ago as well as now;
- ``TalkingChef.get_prompt`` calls it on the live environment for the decision
  being made.

Nothing here is platform code. What a kitchen looks like is the study's own
business, exactly as ``overcooked_scene`` is for the picture.

These modules use ASD-STE100 Simplified Technical English.
"""

from __future__ import annotations

from typing import Any

from examples.cogrid.env import FPS, caught_up
from examples.cogrid.goals import counters, holding, on_counter, pots
from examples.cogrid.partners import routes
from examples.cogrid.rules import rules

# What a chef can be holding, in the words the model reads. The environment's own
# class names are read into this once, here, the same way the sprite map does it.
CARRIED = {
    "Onion": "an onion",
    "Plate": "a clean plate",
    "OnionSoup": "a bowl of soup",
}

# One letter a square, so the map is short enough to read and short enough to send.
# A model reading a room needs the shape of it more than it needs the words.
LETTER = {
    "Counter": "#",
    "Wall": "#",
    "Pot": "P",
    "DeliveryZone": "D",
    "OnionStack": "O",
    "PlateStack": "L",
}

LEGEND = "# counter, P pot, D serving hatch, O onion crate, L plate rack, . floor"

FACING = {0: "east", 1: "south", 2: "west", 3: "north"}

# What sits on a counter, in the words the model reads. A counter with something on
# it is the whole of how two chefs hand things to each other, and this view used to
# draw every counter as a bare "#" -- so an onion a participant put down for their
# partner was invisible to it, and in ``forced_coordination``, where the counter is
# the only way the two halves of the kitchen meet, the partner could not see the
# study's own subject happening.
ON_COUNTER = {"Onion": "an onion", "Plate": "a clean plate", "OnionSoup": "a soup"}

# The letter a counter gets when something is on it, so the map itself says where
# to look. The line under the map says what each one holds.
LOADED = "x"


def kitchen_as_text(env: Any, agent_id: Any) -> str:
    """Return the kitchen in words, from one chef's point of view.

    Six things, because these are what a cook acts on: where everything is, what is
    on the counters, where the two chefs are and what each carries, what the pots
    hold, how far this chef is from each station, and how much of the shift is left.

    **The two that were missing were the two that made it a kitchen.** A counter
    with something on it was drawn as a bare wall, so a partner could not see an
    onion put down for it -- and passing over a counter is the whole of how two
    chefs cooperate. And a model cannot walk a map: reading "row 3 column 1" and an
    ASCII floor plan, it cannot tell which of two crates is nearer, so it is told.
    """
    kitchen = caught_up(getattr(env, "env", env))
    me = str(agent_id)
    return "\n".join(
        [
            _floor(kitchen),
            *_counters(kitchen),
            "",
            *_chefs(kitchen, me),
            *_pots(kitchen),
            *_walks(kitchen, me),
            _shift(kitchen),
        ]
    )


def _floor(kitchen: Any) -> str:
    """Return the floor plan, one letter a square, with the rows and columns named.

    Both are numbered, because every other line of the description names a square
    by its row and its column and a map nobody can index into is a picture rather
    than a statement.
    """
    height, width = int(kitchen.grid.height), int(kitchen.grid.width)
    rows: list[str] = []
    for row in range(height):
        squares = [_square(kitchen.grid.get(row, column)) for column in range(width)]
        rows.append(f"row {row}:  " + " ".join(squares))
    columns = "        " + " ".join(str(one) for one in range(width))
    return "\n".join(
        [f"The kitchen has {height} rows and {width} columns.", columns, *rows, LEGEND]
    )


def _square(item: Any) -> str:
    """Return the one letter that stands for what is on a square."""
    if item is None:
        return "."
    if type(item).__name__ == "Counter" and on_counter(item):
        return LOADED
    return LETTER.get(type(item).__name__, "?")


def _counters(kitchen: Any) -> list[str]:
    """Return what sits on each counter, or nothing at all when none holds a thing.

    The line is left out of an empty kitchen rather than written as "nothing",
    because a prompt that says the same thing every decision teaches a model to
    skip the place it is written.
    """
    said = [
        f"A counter at row {int(one.pos[0])} column {int(one.pos[1])} holds "
        f"{ON_COUNTER.get(on_counter(one), 'something')}."
        for one in counters(kitchen)
        if on_counter(one)
    ]
    return said if not said else [LOADED + " a counter with something on it", *said]


def _chefs(kitchen: Any, me: str) -> list[str]:
    """Return where each chef is, which one the model is, and what each holds."""
    said: list[str] = []
    for number, chef in kitchen.grid.grid_agents.items():
        carrying = holding(chef)
        who = "You are" if str(number) == me else "Your partner is"
        said.append(
            f"{who} chef {number}, at row {int(chef.pos[0])} column "
            f"{int(chef.pos[1])}, facing {FACING[int(chef.dir)]}, holding "
            f"{CARRIED.get(carrying, 'nothing')}."
        )
    return said


def _pots(kitchen: Any) -> list[str]:
    """Return what each pot holds, and whether its soup can be collected."""
    said: list[str] = []
    holds = rules().pot_holds
    for item in pots(kitchen):
        where = f"row {int(item.pos[0])} column {int(item.pos[1])}"
        count = len(item.objects_in_pot)
        timer = int(item.cooking_timer)
        if count == 0:
            said.append(f"The pot at {where} is empty. It needs {holds} onions.")
        elif count < holds:
            said.append(f"The pot at {where} holds {count} of {holds} onions.")
        elif timer:
            # In seconds, because the model is asked to choose what is worth the
            # next few seconds. "27 steps" is a number it has no scale for, and it
            # decides once every sixty or so of them.
            said.append(
                f"The pot at {where} is cooking, {timer / FPS:.1f} seconds left."
            )
        else:
            said.append(f"The pot at {where} is READY. Bring a plate to it.")
    return said


# The stations a chef walks to, and what to call each one in a sentence.
_STATIONS = (
    ("OnionStack", "the onion crate"),
    ("PlateStack", "the plate rack"),
    ("Pot", "the pot"),
    ("DeliveryZone", "the serving hatch"),
)


def _walks(kitchen: Any, me: str) -> list[str]:
    """Return how far this chef is from each station, and from starting each goal.

    A model cannot path-find. Given an ASCII floor plan and two crates it will pick
    the one that looks nearer on the page, and a kitchen full of counters is a room
    where the way round is often not the way across. The planner already walks the
    whole floor once a frame to carry a goal out, so the same walk is reported.

    **The partner's walk is here because it is what tells the two chefs apart.**
    Both read the same kitchen through the same words, so in self-play they chose
    the same goal and got in each other's way: two rounds in six ended with a pot
    cooked and nobody collecting it, or its mirror. Where the two of them are
    standing is a real difference between them and it costs nothing to say.

    **It says where they are and not what to do about it.** The walk to each goal is
    reported for both chefs and the division is left to them. An earlier version
    named an owner for each **station** -- "the onion crate is yours" -- and a model
    reading that passes an onion as readily as it cooks with one: the median round
    fell from twelve dishes to six while ``PASS_ONION`` rose by half. A description
    that decides is a description that can decide wrongly.

    A station with no way to it is said so rather than left out: "you cannot reach
    the pot" is a fact a partner should act on, and in ``forced_coordination`` it is
    true of half the kitchen for each chef.
    """
    mine = steps_from(kitchen, me)
    if mine is None:
        return []
    said: list[str] = []
    for kind, name in _STATIONS:
        ours = mine.get(kind)
        if ours is None:
            continue
        if ours < 0:
            said.append(f"You cannot reach {name}.")
        elif ours == 0:
            said.append(f"You are standing at {name}.")
        else:
            said.append(f"You are {ours} step{'' if ours == 1 else 's'} from {name}.")
    return said + _whose_work(kitchen, me)


def steps_from(kitchen: Any, who: str) -> dict[str, int | None] | None:
    """Return how many steps one chef is from each station, by station kind."""
    chef = kitchen.grid.grid_agents.get(int(who))
    if chef is None:
        return None
    here = (int(chef.pos[0]), int(chef.pos[1]))
    # The square the chef stands on, at no cost. A route search answers "where can
    # I walk to" and leaves out where you already are, so a chef standing on the
    # one square beside the plate rack was told it could not reach the plate rack.
    found = {here: (0, 0), **routes(kitchen, here, past_chefs=True)}
    return {kind: _nearest(kitchen, found, kind) for kind, _name in _STATIONS}


# The two activities that start at a station, the words for taking one on, and the
# place a chef goes to **start** it. Delivering starts wherever the soup was plated,
# so it is not here. The passing goals are left out: which of two chefs
# should hand something over is not a thing their positions answer, and offering an
# answer to it is what made a chef pass an onion rather than cook with one.
#
# It is the goal that is named and the **station** that is measured. Named the other
# way round -- "the onion crate is yours" -- a model passes an onion as readily as it
# cooks with one, and the median round fell from twelve dishes to six.
_SHARED = (
    ("putting onions in the pot", "OnionStack"),
    ("plating", "PlateStack"),
)


def _whose_work(kitchen: Any, me: str) -> list[str]:
    """Say which of the two chefs is better placed to start each goal.

    The place a goal **starts** at is used rather than wherever it would send the
    chef next, because at the opening of a round plating has nothing to do yet --
    no pot is cooked -- and a chef told only that the onions are its partner's is a
    chef that has been given nothing.
    """
    mine = steps_from(kitchen, me)
    others = [
        str(number) for number in kitchen.grid.grid_agents if str(number) != str(me)
    ]
    if mine is None or not others:
        return []
    theirs = steps_from(kitchen, others[0])
    if theirs is None:
        return []
    said: list[str] = []
    for doing, station in _SHARED:
        ours, them = mine.get(station), theirs.get(station)
        if ours is None or them is None or ours < 0 or them < 0:
            continue
        said.append(f"To start {doing} you walk {ours} and your partner walks {them}.")
    return said


def _nearest(kitchen: Any, found: dict[Any, Any], kind: str) -> int | None:
    """Return the fewest steps to stand beside a thing of one kind.

    Nothing at all when the kitchen holds none of them; ``-1`` when it holds one
    and no walk reaches it.
    """
    places = [
        (int(one.pos[0]), int(one.pos[1]))
        for one in kitchen.grid.grid
        if one is not None
        and getattr(one, "pos", None) is not None
        and type(one).__name__ == kind
    ]
    if not places:
        return None
    best: int | None = None
    for row, column in places:
        beside_it = (
            (row - 1, column),
            (row + 1, column),
            (row, column - 1),
            (row, column + 1),
        )
        for beside in beside_it:
            reached = found.get(beside)
            if reached is not None and (best is None or reached[1] < best):
                best = reached[1]
    return -1 if best is None else best


def _shift(kitchen: Any) -> str:
    """Return the score and how much of the shift is left, in seconds.

    Seconds and not steps: the model is asked to choose what is worth the next few
    seconds, and it cannot weigh "260 steps left" against a soup that takes one
    second to cook unless the two are in the same unit.
    """
    left = max(0, int(kitchen.max_steps) - int(kitchen.t))
    return (
        f"Dishes delivered so far: {int(kitchen.cumulative_score)}. "
        f"Time left in the shift: {left / FPS:.0f} seconds."
    )


__all__ = [
    "CARRIED",
    "FACING",
    "LEGEND",
    "LETTER",
    "LOADED",
    "ON_COUNTER",
    "kitchen_as_text",
    "steps_from",
]
