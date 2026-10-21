"""What a language model chooses between in this kitchen, and when it is done.

**A goal must outlive the decision that chose it.** That is not a style preference,
it is arithmetic. A round is 600 frames at 30 frames a second, so twenty seconds; a
language model answers a kitchen prompt in about two, so a round affords about nine
decisions. The jobs this study used to offer were one interaction each -- fetch an
onion, put it in the pot -- and a dish is nine of them: three onions fetched, three
put in, a plate fetched, the soup collected, the soup delivered. So the whole
round's decisions bought one dish, and no model, however good, could do better
inside that vocabulary.

Measured, one chef alone in ``cramped_room``, with a **perfect** chooser -- it is
handed the right answer every time, so none of this is model quality:

===========================  ==============  ==============
vocabulary                   at 2.2 s        at 3.0 s
===========================  ==============  ==============
one interaction a goal       2 dishes        0 dishes
the goals in this module     6 dishes        4 dishes
scripted chef, every frame   6 dishes        --
===========================  ==============  ==============

Goals that last reach the scripted chef's own throughput on eight model calls.

**And a goal that lasts is a goal you would say out loud.** "I will fill the pot,
you plate and deliver" is a sentence; "I will now press pickup at the onion crate"
is not. The study is about what a pair works out by talking, so the things the
model chooses between are the things the pair would agree on.

**The goals are the game's own activities, not a summary of them.** A dish is three
things in Overcooked: onions go into the pot, a plate collects the cooked soup, and
the soup is carried to the hatch. An earlier vocabulary called the last two
"serving", and a model told to split "cooking and serving" was splitting words the
kitchen does not have. The three activities are the three goals, and a strategy is
which of the three each chef does.

**A goal ends, and the seat must be told.** Each goal answers one question -- where
does it send the chef next, given what the chef is holding -- and a goal with
nowhere to send it is finished or is blocked. Those are the same answer to the seat:
ask the model again. This is what ``LLMAgent.still_doing`` is for, and without it the
chef went on carrying out a job it had already done, standing at the crate pressing
a dead button until its cadence came round.

Nothing here is platform code. What a goal means in Overcooked is the study's own
business, exactly as the picture and the text view are.

These modules use ASD-STE100 Simplified Technical English.
"""

from __future__ import annotations

from typing import Any

from examples.cogrid.partners import routes
from examples.cogrid.rules import rules

# What the model chooses between: a **role**, a behaviour the planner runs until the
# model changes it. A goal that ended left the chef with nothing to do until the
# model answered again, and at two to five seconds an answer that was most of a
# round spent standing. A role never ends: the filler fetches the next onion during
# the cook and stands clear; the plater waits out of the way and moves in the
# moment the soup is ready; the model is asked again when the partner speaks, on a
# slow review, and never because the behaviour ran out.
GOALS = (
    "FILLER",
    "PLATER",
    "SOLO",
    "PASS_ONION",
    "PASS_PLATE",
    "CLEAR",
)

# What each role is for, in the words the model is given them in. It is beside the
# names because the two must not drift: a role the prompt describes differently
# from the way it behaves is worse than a role the prompt leaves out.
MEANS = {
    "FILLER": "keep the pot supplied with onions, and stand clear while it cooks",
    "PLATER": "get every soup out: plate it the moment it is ready and deliver it",
    "SOLO": "do the whole dish yourself: fill, plate, deliver, again",
    "PASS_ONION": "keep an onion on a counter your partner can reach",
    "PASS_PLATE": "keep a clean plate on a counter your partner can reach",
    "CLEAR": "stand out of the way and do nothing until you are told otherwise",
}

# What each role makes the hands do, given what they hold -- in the words the model
# reads, one case a line, because that is the shape a model checks against a
# kitchen. Every line is a fact about ``squares`` and ``waits_at`` below, and the
# tests hold them together. A role has no "over" line: it runs until changed.
DOES = {
    "FILLER": (
        "holding nothing: fetch an onion from the crate, even while the pot is full",
        "holding an onion: put it in a pot with room, else wait out of the way with it "
        "and put it in the moment the soup is out",
        "holding nothing while a soup is ready and your partner has no plate: fetch "
        "a plate and get that soup out, so it is not left standing; holding an "
        "onion while your partner holds one too and a soup is ready: put yours down "
        "and get the soup out",
        "holding a plate: use it on a ready pot, else put it down on a counter; "
        "holding soup: deliver it",
    ),
    "PLATER": (
        "holding nothing, and a pot has onions in it: fetch a plate from the rack",
        "holding nothing while the pot wants onions and your partner has no onion: "
        "fetch an onion and put it in, so the pot is not left short",
        "holding a plate: wait out of the way until the soup is ready, then collect "
        "it; if your partner holds a plate too and the pot is short, put yours down "
        "and fill",
        "holding soup: carry it to the serving hatch",
        "holding an onion: put it in a pot with room, else on a counter",
    ),
    "SOLO": (
        "holding nothing: fetch a plate if a pot is cooking or ready, else an onion",
        "holding an onion: put it in a pot with room, else wait with it",
        "holding a plate: wait until the soup is ready, then collect it",
        "holding soup: carry it to the serving hatch",
    ),
    "PASS_ONION": (
        "holding nothing: fetch an onion from the crate",
        "holding an onion: put it on a counter your partner can reach",
        "one is already there: wait out of the way until it is taken",
    ),
    "PASS_PLATE": (
        "holding nothing: fetch a plate from the rack",
        "holding a plate: put it on a counter your partner can reach",
        "one is already there: wait out of the way until it is taken",
    ),
    "CLEAR": ("walk to a square beside no station and stand there",),
}

# What a chef can be carrying, by the environment's own class name.
ONION, PLATE, SOUP = "Onion", "Plate", "OnionSoup"


def holding(chef: Any) -> str:
    """Return what one chef carries, by the environment's name for it, or ""."""
    return type(chef.inventory[0]).__name__ if chef.inventory else ""


def squares(kitchen: Any, chef: Any, goal: str | None) -> list[tuple[int, int]]:
    """Return where a role sends this chef next, given what it is holding.

    This is the whole of what a role means and every line of it is a fact about
    Overcooked: carry what you hold to where it goes, and with empty hands fetch
    what the role needs next. An empty answer means the role has nothing to use
    right now; ``waits_at`` says where it stands meanwhile.
    """
    if goal is None or goal not in MEANS:
        return []
    held = holding(chef)
    if held == SOUP and goal != "CLEAR":
        # Soup in hand goes to the hatch whatever the role: it is a dish.
        return _places(kitchen, "DeliveryZone")
    theirs = holding(_partner(kitchen, chef)) if _partner(kitchen, chef) else ""
    if goal == "FILLER":
        return _filler(kitchen, held, theirs)
    if goal == "PLATER":
        return _plater(kitchen, held, theirs)
    if goal == "SOLO":
        return _solo(kitchen, held)
    if goal == "PASS_ONION":
        return _passer(kitchen, held, ONION, "OnionStack")
    if goal == "PASS_PLATE":
        return _passer(kitchen, held, PLATE, "PlateStack")
    return []


def finished(kitchen: Any, chef: Any, goal: str | None) -> bool:
    """Return whether a role has run out: it never does.

    A goal that ended left the chef standing until the model answered again. A
    role waits instead (``waits_at``), out of the way, and the model is asked
    again when the partner speaks or on the slow review -- not because the
    behaviour stopped.
    """
    return goal is None or goal not in MEANS


def waits_at(kitchen: Any, chef: Any, goal: str | None) -> list[tuple[int, int]]:
    """Return where the role has the chef stand while it has nothing to use.

    Out of the way, always: the pot in ``cramped_room`` has one square beside it,
    and a plater that waited there blocked the filler for the whole cook. The
    neutral square is a free floor square beside no station, away from the
    partner, and never one the partner needs: an idle chef that stood on the one
    square beside the pot while the plater waited on the neutral square below it
    locked the two of them for the rest of the round.
    """
    if goal is None or goal not in MEANS:
        return []
    if squares(kitchen, chef, goal):
        return []
    return neutral(kitchen, chef)


def in_the_way(kitchen: Any, chef: Any) -> bool:
    """Say whether this chef stands between its partner and the partner's next job.

    The partner's next job is read off its hands, as ``squares`` reads any chef's:
    a plate goes to a ready pot, an onion to a pot with room, soup to the hatch.
    This chef is in the way when the partner could walk up to that job with this
    chef gone and cannot with this chef where it is.
    """
    partner = _partner(kitchen, chef)
    if partner is None:
        return False
    wanted = plausible(kitchen, partner)
    if not wanted:
        return False
    return _reaches(kitchen, partner, wanted, past_chefs=True) and not _reaches(
        kitchen, partner, wanted, past_chefs=False
    )


def plausible(kitchen: Any, chef: Any) -> set[tuple[int, int]]:
    """Return every floor square beside a station this chef may need next.

    It is read off the chef's hands and nothing else, because the role it holds
    is its own: soup goes to the hatch, an onion to a pot with room, a plate to
    a pot with onions in it, and empty hands to the crate **or** the rack -- both,
    since which one is the role's to say. Guessing one of the two (a solo cook
    would fetch an onion) called a plater beside the rack unblocked while it stood
    on the square the filler needed, and the two stood for forty seconds.
    """
    held = holding(chef)
    if held == SOUP:
        jobs = _places(kitchen, "DeliveryZone")
    elif held == ONION:
        jobs = [_at(pot) for pot in pots(kitchen) if _has_room(pot)]
    elif held == PLATE:
        jobs = [_at(pot) for pot in pots(kitchen) if _has_onions(pot)]
    else:
        jobs = _onions(kitchen) + _plates(kitchen)
    return _approaches(kitchen, jobs)


def blocked_by_partner(kitchen: Any, chef: Any, jobs: list[tuple[int, int]]) -> bool:
    """Say whether this chef cannot walk up to its job only because of its partner."""
    wanted = _approaches(kitchen, jobs)
    if not wanted:
        return False
    return _reaches(kitchen, chef, wanted, past_chefs=True) and not _reaches(
        kitchen, chef, wanted, past_chefs=False
    )


def step_aside(
    kitchen: Any, chef: Any, jobs: list[tuple[int, int]]
) -> list[tuple[int, int]]:
    """Return where to step when the partner is between this chef and its job.

    The pot in ``cramped_room`` has one square beside it and so has the hatch.
    A chef on the pot square holding soup and a chef on the hatch square holding
    an onion each need the square under the other; neither is idle, so neither
    waits, and the two stood for twenty-six seconds. Somebody has to step off,
    and it is decided by number so that both do not: the chef with the higher
    number steps to a free square beside it that its partner may not need. It
    yields whether or not the partner is stuck too -- a partner walking through
    costs it one step, a partner that is stuck cost the round. Empty when this
    chef is not the one to yield, or there is nowhere to go.
    """
    partner = _partner(kitchen, chef)
    if partner is None or not blocked_by_partner(kitchen, chef, jobs):
        return []
    if _number(kitchen, chef) < _number(kitchen, partner):
        return []
    here = _at(chef)
    wanted = plausible(kitchen, partner)
    return [
        square
        for square in _approaches(kitchen, [here])
        if square not in wanted and square != _at(partner)
    ]


def _number(kitchen: Any, chef: Any) -> int:
    """Return the number the environment counts one chef by."""
    for number, one in kitchen.grid.grid_agents.items():
        if one is chef:
            return int(number)
    return 0


def neutral(kitchen: Any, chef: Any) -> list[tuple[int, int]]:
    """Return the square to wait on: free, beside no pot, away from the partner.

    Only squares the chef can walk to now are in it, so the partner's own square
    and anything behind the partner are out; a square beside the partner's next
    job is out too, and a square beside a pot is taken only when nothing else is
    left. When the chef already stands on a square that will do and is not in
    the partner's way, it stays: a waiting chef that shuffled after every step
    its partner took was in the way as often as not.
    """
    here = (int(chef.pos[0]), int(chef.pos[1]))
    found = {here: (0, 0), **routes(kitchen, here, past_chefs=False)}
    partner = _partner(kitchen, chef)
    wanted: set[tuple[int, int]] = (
        set() if partner is None else plausible(kitchen, partner)
    )
    beside_pot = _approaches(kitchen, _places(kitchen, "Pot"))
    busy: set[tuple[int, int]] = set()
    for kind in ("Pot", "OnionStack", "PlateStack", "DeliveryZone"):
        busy.update(_approaches(kitchen, _places(kitchen, kind)))
    others = [] if partner is None else [_at(partner)]

    def score(square: tuple[int, int]) -> tuple[int, int, int, int]:
        away = min(
            (abs(square[0] - b[0]) + abs(square[1] - b[1]) for b in busy), default=1
        )
        apart = min(
            (abs(square[0] - o[0]) + abs(square[1] - o[1]) for o in others), default=0
        )
        return (square not in beside_pot, min(away, 1), apart, -found[square][1])

    open_squares = [square for square in found if square not in wanted]
    if not open_squares:
        return []
    best = max(open_squares, key=score)
    if (
        here in open_squares
        and score(here)[:2] == score(best)[:2]
        and not in_the_way(kitchen, chef)
    ):
        return [here]
    return [best]


def _partner(kitchen: Any, chef: Any) -> Any:
    """Return the other chef, or nothing when this chef cooks alone."""
    others = [one for one in kitchen.grid.grid_agents.values() if one is not chef]
    return others[0] if others else None


def _approaches(kitchen: Any, places: list[tuple[int, int]]) -> set[tuple[int, int]]:
    """Return every floor square beside one of some squares."""
    near: set[tuple[int, int]] = set()
    for row, column in places:
        for square in (
            (row - 1, column),
            (row + 1, column),
            (row, column - 1),
            (row, column + 1),
        ):
            if _is_floor(kitchen, square):
                near.add(square)
    return near


def _is_floor(kitchen: Any, square: tuple[int, int]) -> bool:
    """Return whether a square is floor a chef can stand on, whoever is on it."""
    row, column = square
    if not (0 <= row < kitchen.grid.height and 0 <= column < kitchen.grid.width):
        return False
    return kitchen.grid.get(row, column) is None


def _reaches(
    kitchen: Any, chef: Any, squares_: set[tuple[int, int]], *, past_chefs: bool
) -> bool:
    """Return whether a chef stands on or can walk to any of some squares."""
    here = _at(chef)
    if here in squares_:
        return True
    found = routes(kitchen, here, past_chefs=past_chefs)
    return any(square in found for square in squares_)


def next_step(kitchen: Any, chef: Any, goal: str | None) -> str | None:
    """Say what a role would have this chef do next, or nothing when it would wait.

    It is read off where the role sends the chef, so it is true of the kitchen
    as it is: the same role says "fetch an onion" with empty hands and "put the
    onion in the pot" with one in hand.
    """
    where = squares(kitchen, chef, goal)
    if not where:
        return None
    held = holding(chef)
    kind = _kind_at(kitchen, where[0])
    if kind == "DeliveryZone":
        return "deliver the soup you hold"
    if kind == "Pot":
        return (
            "collect the soup" if held == PLATE else "put the onion you hold in the pot"
        )
    if kind == "OnionStack":
        return "fetch an onion"
    if kind == "PlateStack":
        return "fetch a plate"
    if kind == "Counter":
        thing = _NAMED.get(held) or _NAMED.get(on_counter_at(kitchen, where[0]))
        if held:
            return f"put the {thing} you hold on a counter for your partner"
        return f"take the {thing} from the counter"
    return "walk"


def doing(kitchen: Any, chef: Any) -> str:
    """Say what one chef's partner is evidently doing, from its hands.

    It is what the partner's hands say and nothing more: a chef holding an onion
    is filling, one holding a plate is plating, one holding soup is delivering. A
    chef holding nothing is not read as anything, because it is between two
    things and either is possible.
    """
    others = [one for one in kitchen.grid.grid_agents.values() if one is not chef]
    if not others:
        return "You have no partner in this kitchen."
    held = holding(others[0])
    if held == ONION:
        return "Your partner holds an onion: they are filling the pot."
    if held == PLATE:
        return "Your partner holds a plate: they are plating."
    if held == SOUP:
        return "Your partner holds a bowl of soup: they are delivering it."
    return "Your partner holds nothing."


def _kind_at(kitchen: Any, square: tuple[int, int]) -> str:
    """Return the kind of thing on one square, by the environment's name, or ""."""
    for one in kitchen.grid.grid:
        if (
            one is not None
            and getattr(one, "pos", None) is not None
            and _at(one) == square
        ):
            return type(one).__name__
    return ""


def on_counter_at(kitchen: Any, square: tuple[int, int]) -> str:
    """Return what sits on the counter at one square, or ""."""
    for one in counters(kitchen):
        if _at(one) == square:
            return on_counter(one)
    return ""


# The plain word for each thing a chef can hold.
_NAMED = {ONION: "onion", PLATE: "plate", SOUP: "soup"}


def why_over(kitchen: Any, chef: Any, goal: str | None) -> str | None:
    """Say what a role does while it has nothing to use, or nothing when it has.

    A role is never over, but a role with nothing to use is a chef standing out of
    the way, and the list says so before it is chosen. It says what the role is
    doing meanwhile and not that it "would wait": told a role would wait, a chef
    left it for the one its partner was on, at every look.
    """
    if goal is None or goal not in MEANS or goal == "CLEAR":
        return None
    if squares(kitchen, chef, goal):
        return None
    held = holding(chef)
    if goal == "FILLER":
        return (
            "the pot is full; you keep the next onion ready and put it in the "
            "moment the soup is out"
        )
    if goal == "PLATER":
        if held == PLATE:
            return "the soup is cooking; you stand ready with the plate and collect it"
        return (
            "the pot is empty and your partner is bringing an onion; you fetch a "
            "plate once it is in"
        )
    if goal == "SOLO":
        return "nothing to fetch or use yet"
    if goal == "PASS_ONION":
        return "an onion is on the counter for your partner; you replace it when taken"
    return "a plate is on the counter for your partner; you replace it when taken"


def _filler(kitchen: Any, held: str, theirs: str) -> list[tuple[int, int]]:
    """Keep a pot supplied: the next onion is fetched during the cook and held.

    A role covers the gap its partner is not covering. A soup that is ready while
    the partner holds no plate is a soup left standing, so a filler with empty
    hands gets it out rather than fetching an onion it cannot use yet. Measured:
    two chefs both filling stood by a ready pot until the clock asked them again.
    """
    ready = [_at(pot) for pot in pots(kitchen) if _is_ready(pot)]
    if held == ONION:
        room = [_at(pot) for pot in pots(kitchen) if _has_room(pot)]
        if room:
            return room
        # Two onions in hand and a soup standing: nobody is plating. Put the
        # onion down and get the soup out.
        return _shared(kitchen) if ready and theirs == ONION else []
    if held == PLATE:
        return ready or _shared(kitchen)
    if ready and theirs != PLATE and not _has_room_anywhere(kitchen):
        return _plates(kitchen)
    return _onions(kitchen)


def _plater(kitchen: Any, held: str, theirs: str) -> list[tuple[int, int]]:
    """Get the soup out: plate for it as the pot fills, collect it, deliver it.

    A role covers the gap its partner is not covering. An empty pot while the
    partner holds no onion is a pot nobody is filling, so a plater with empty
    hands starts it rather than waiting for an onion that is not coming.
    Measured: after each dish both chefs held PLATER over an empty pot and stood
    three to five seconds until the clock asked them again.
    """
    if held == PLATE:
        ready = [_at(pot) for pot in pots(kitchen) if _is_ready(pot)]
        if ready:
            return ready
        # Two plates in hand and a pot short of onions: nobody is filling. Put
        # the plate down and fill it. Measured: both chefs stood with plates for
        # seven seconds over a pot with two onions in it.
        short = _has_room_anywhere(kitchen)
        return _shared(kitchen) if theirs == PLATE and short else []
    if held == ONION:
        return [_at(pot) for pot in pots(kitchen) if _has_room(pot)] or _shared(kitchen)
    filling = any(_has_onions(pot) for pot in pots(kitchen))
    if filling and theirs != PLATE:
        return _plates(kitchen)
    if _has_room_anywhere(kitchen) and theirs != ONION:
        return _onions(kitchen)
    return _plates(kitchen) if filling else []


def _has_room_anywhere(kitchen: Any) -> bool:
    """Return whether any pot can take another onion."""
    return any(_has_room(pot) for pot in pots(kitchen))


def _solo(kitchen: Any, held: str) -> list[tuple[int, int]]:
    """The whole dish alone: fill until full, plate for it, collect, deliver."""
    if held == PLATE:
        return [_at(pot) for pot in pots(kitchen) if _is_ready(pot)]
    if held == ONION:
        return [_at(pot) for pot in pots(kitchen) if _has_room(pot)]
    if any(not _has_room(pot) for pot in pots(kitchen)):
        return _plates(kitchen)
    return _onions(kitchen)


def _passer(kitchen: Any, held: str, carries: str, crate: str) -> list[tuple[int, int]]:
    """Keep one thing where the partner can take it, fetching the next when taken."""
    if held == carries:
        return _shared(kitchen)
    if held:
        return _shared(kitchen)
    if _on_counters(kitchen, carries):
        return []
    return _places(kitchen, crate)


# -- reading the kitchen ---------------------------------------------------------


def pots(kitchen: Any) -> list[Any]:
    """Return every pot in the kitchen."""
    return [one for one in kitchen.grid.grid if type(one).__name__ == "Pot"]


def counters(kitchen: Any) -> list[Any]:
    """Return every counter in the kitchen, whether or not it holds anything."""
    return [one for one in kitchen.grid.grid if type(one).__name__ == "Counter"]


def on_counter(counter: Any) -> str:
    """Return what sits on one counter, by the environment's name, or "".

    CoGrid puts the item on the **counter**, not the other way round: a counter
    holding an onion is the counter with ``obj_placed_on`` set to the onion. The
    attribute reads as though it says the opposite, which is why it is read here
    once and nowhere else.
    """
    item = getattr(counter, "obj_placed_on", None)
    return "" if item is None else type(item).__name__


def _on_counters(kitchen: Any, kind: str) -> list[tuple[int, int]]:
    """Return every counter holding one kind of thing."""
    return [_at(one) for one in counters(kitchen) if on_counter(one) == kind]


def _shared(kitchen: Any) -> list[tuple[int, int]]:
    """Return the empty counters **both** chefs can reach.

    A counter only the chef putting the thing down can reach is not a hand-over; in
    ``forced_coordination`` the shared counters are the only way the two halves of
    the kitchen meet at all, so passing to any free counter would be a partner that
    said it was helping and put the onion where nobody could take it.

    With one chef in the kitchen, or a partner who can reach nothing, every free
    counter is offered: there is nobody the choice could be wrong for.
    """
    free = [one for one in counters(kitchen) if not on_counter(one)]
    beside = [_beside(kitchen, chef) for chef in kitchen.grid.grid_agents.values()]
    reachable = [one for one in beside if one]
    if len(reachable) < 2:
        return [_at(one) for one in free]
    both = reachable[0]
    for one in reachable[1:]:
        both = both & one
    shared = [_at(one) for one in free if _at(one) in both]
    return shared or [_at(one) for one in free]


def _beside(kitchen: Any, chef: Any) -> set[tuple[int, int]]:
    """Return every counter square this chef can walk up to and touch.

    The walk goes **through** the other chef. Not because a chef may walk through
    people -- the move that carries a goal out must not -- but because this answers
    "which counters are on my side of the kitchen", and that is a fact about the
    walls. Measured around the other chef it changes as they move: the set of
    shared counters flickered between two answers on alternate frames, the nearest
    one flipped with it, and the chef walked one step up and one step down for the
    whole round without ever putting the onion anywhere.
    """
    here = (int(chef.pos[0]), int(chef.pos[1]))
    standing = set(routes(kitchen, here, past_chefs=True)) | {here}
    touched: set[tuple[int, int]] = set()
    for row, column in standing:
        touched |= {
            (row - 1, column),
            (row + 1, column),
            (row, column - 1),
            (row, column + 1),
        }
    return touched


def _places(kitchen: Any, kind: str) -> list[tuple[int, int]]:
    """Return every square holding a thing of one kind."""
    return [
        _at(one)
        for one in kitchen.grid.grid
        if one is not None
        and getattr(one, "pos", None) is not None
        and type(one).__name__ == kind
    ]


def _onions(kitchen: Any) -> list[tuple[int, int]]:
    """Return where to get an onion: a counter holding one first, then a crate.

    A counter holding an onion is usually the partner's hand-over, and taking it is
    both nearer and the answer to what they were doing.
    """
    return _on_counters(kitchen, ONION) or _places(kitchen, "OnionStack")


def _plates(kitchen: Any) -> list[tuple[int, int]]:
    """Return where to get a plate: a counter holding one first, then the rack."""
    return _on_counters(kitchen, PLATE) or _places(kitchen, "PlateStack")


def _at(item: Any) -> tuple[int, int]:
    """Return one thing's square."""
    return (int(item.pos[0]), int(item.pos[1]))


def not_worth(kitchen: Any, chef: Any, goal: str | None) -> str | None:
    """Say why a role is not worth taking, given what the partner is doing.

    The kitchen allows both chefs to plate the same pot, and both did: each saw
    plating as open, each fetched a plate, and nobody filled the pot. This is what
    the partner's hands say: a chef holding a plate is plating, one holding an
    onion is filling. Passing is pointless where the partner can reach the
    station; standing clear is pointless while there is work to take, unless
    somebody outside the kitchen has said to stop.
    """
    if goal is None or goal not in MEANS:
        return None
    others = [one for one in kitchen.grid.grid_agents.values() if one is not chef]
    partner = others[0] if others else None
    theirs = holding(partner) if partner is not None else ""
    if goal == "PLATER" and theirs == PLATE:
        return "your partner is already plating"
    if goal == "FILLER" and theirs == ONION:
        return "your partner is already filling"
    if goal == "PASS_PLATE" and theirs == PLATE:
        return "your partner already has a plate"
    if goal == "PASS_ONION" and theirs == ONION:
        return "your partner already has an onion"
    if partner is not None:
        if goal == "PASS_ONION" and _can_reach(kitchen, partner, "OnionStack"):
            return "your partner can reach the onion crate themselves"
        if goal == "PASS_PLATE" and _can_reach(kitchen, partner, "PlateStack"):
            return "your partner can reach the plate rack themselves"
    if goal == "CLEAR":
        for work in ("FILLER", "PLATER", "SOLO"):
            if (
                why_over(kitchen, chef, work) is None
                and not_worth(kitchen, chef, work) is None
            ):
                return f"only when told to; the work left is {work}"
    return None


def _can_reach(kitchen: Any, chef: Any, kind: str) -> bool:
    """Return whether one chef can walk to stand beside a thing of one kind."""
    here = (int(chef.pos[0]), int(chef.pos[1]))
    found = {here: (0, 0), **routes(kitchen, here, past_chefs=True)}
    for place in _places(kitchen, kind):
        row, column = place
        for near in (
            (row - 1, column),
            (row + 1, column),
            (row, column - 1),
            (row, column + 1),
        ):
            if near in found:
                return True
    return False


def _has_onions(pot: Any) -> bool:
    """Return whether a pot holds at least one onion: filling, cooking, or ready."""
    return len(pot.objects_in_pot) > 0


def _has_room(pot: Any) -> bool:
    """Return whether a pot can take another onion."""
    return len(pot.objects_in_pot) < rules().pot_holds


def _is_ready(pot: Any) -> bool:
    """Return whether a pot holds soup that has finished cooking."""
    return len(pot.objects_in_pot) >= rules().pot_holds and int(pot.cooking_timer) == 0


__all__ = [
    "DOES",
    "GOALS",
    "MEANS",
    "counters",
    "finished",
    "holding",
    "neutral",
    "not_worth",
    "on_counter",
    "pots",
    "squares",
    "waits_at",
    "why_over",
]
