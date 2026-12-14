"""The Overcooked partner that cooks and talks: what its reply means.

The agent reads one model reply three ways -- the goal it takes, the words the
participant reads, and the plan it carries. What is checked here is the reading,
because it is where a study of this shape goes wrong in a way that looks like a bad
model rather than a bug:

**What the partner says must not decide what it does.** ``LLMAgent.parse_reply``
defaults to "the last name anywhere in the reply", which is right for an agent that
only plays. Give that agent a sentence to say and the sentence is read for the move.

The rest is the coarser grain in this kitchen: a goal is a place to go next, an
unknown goal is nowhere, the chef walks a whole route from one decision, and a goal
that is over says so rather than being carried out until the cadence comes round.

The kitchen needs ``cogrid``: ``uv pip install cogrid==0.3.2``.

These modules use ASD-STE100 Simplified Technical English.
"""

from __future__ import annotations

from typing import Any

import pytest

pytest.importorskip("cogrid", reason="uv pip install cogrid==0.3.2")

from examples.cogrid.chef_agent import MOVES, TalkingChef
from examples.cogrid.env import (
    NOOP,
    caught_up,
    chef_at,
    overcooked_kitchen,
)
from examples.cogrid.goals import DOES, GOALS
from examples.cogrid.kitchen_text import LOADED, kitchen_as_text
from mug.authoring import History, Step, Thoughts, Transcript

CHEF = "1"


@pytest.fixture
def kitchen() -> Any:
    """Return one built Overcooked kitchen, reset and ready to read."""
    built = overcooked_kitchen("cramped_room", 400)()
    built.reset(seed=7)
    return built


def _goal(chef: TalkingChef, reply: str, env: Any) -> str | None:
    """Return the name of the goal one reply chooses, or nothing."""
    found = chef.parse_reply(reply, env, CHEF)
    return None if found is None else GOALS[found]


def test_a_reply_that_names_no_goal_is_a_fallback(kitchen: Any) -> None:
    """An unreadable goal is answered ``None``, and the seat then falls back.

    This is the shape of a small model breaking format, which is expected rather
    than exceptional. It must be a fallback and never a goal read out of prose.
    """
    chef = TalkingChef()

    assert _goal(chef, "I think I will go and get an onion, probably.", kitchen) is None
    assert _goal(chef, "", kitchen) is None


def test_only_speech_is_said(kitchen: Any) -> None:
    """A SAY line made of goal names or capitals is not a message to a person.

    "PASS_ONION, I WILL PASS PLATE" is what the owner read in the transcript: the
    model's goal written twice in the vocabulary it was given. Discourse is in
    ordinary words, and anything else is silence.
    """
    chef = TalkingChef()
    for line in (
        "PASS_ONION",
        "PLATE, DELIVER",
        "PASS_ONION, I WILL PASS PLATE",
        "I FILL_POT and you PLATE",
        "I WILL KEEP THE POT FULL, YOU PLATE",
        "PICK_UP_ONION, PUT_IN_POT",
    ):
        reply = f"ANALYSIS: x\nGOAL: FILL_POT\nSAY: {line}"
        assert chef.say(reply, kitchen, CHEF) is None, f"{line!r} was published"
    for line, plan in (
        ("I'll keep the pot full, you take the soup out", "FILL_POT"),
        ("Can you pass me a plate? I'm at the pot.", "FILL_POT"),
        (
            "Pot's nearly ready and nobody is plating -- I'll grab a plate.",
            "PLATE, FILL_POT",
        ),
    ):
        reply = f"ANALYSIS: x\nGOAL: {plan}\nSAY: {line}"
        assert chef.say(reply, kitchen, CHEF) == line, f"{line!r} was not said"


def test_the_model_decides_goals_and_the_run_is_recorded_in_moves(
    kitchen: Any,
) -> None:
    """Two vocabularies, and each is used where it belongs.

    ``decides_among`` is what the model chooses between; ``available_actions`` is
    what the **runtime** names every seat's move with when it writes this agent's
    history. If they were one list, the person cooking beside the model would have
    their grid moves recorded under goal names.
    """
    chef = TalkingChef()

    assert chef.decides_among(kitchen, CHEF) == list(GOALS)
    assert chef.available_actions(kitchen, CHEF) == list(MOVES)
    assert set(GOALS).isdisjoint(MOVES)


def test_the_kitchen_reads_as_something_a_model_can_act_on(kitchen: Any) -> None:
    """The text view says the four things a cook acts on, and names the reader.

    The platform hands this seat 892 numbers. What the study has to supply is the
    same kitchen in words, and it has to be true: a partner told it is chef 1 when
    it is chef 0 walks the other cook's route all round.
    """
    said = kitchen_as_text(kitchen, CHEF)

    assert "You are chef 1" in said, "the model is not told which chef it is"
    assert "Your partner is chef 0" in said
    assert "The kitchen has" in said and "row 0:" in said, "there is no floor plan"
    assert "The pot at" in said, "the pots are not described"
    assert "Time left in the shift:" in said, "the model cannot tell the time"

    # And it is about **this** kitchen: the chef it names is where it says.
    at = chef_at(caught_up(kitchen), CHEF)
    assert f"at row {int(at.pos[0])} column {int(at.pos[1])}" in said


def test_the_other_chef_reads_the_same_kitchen_from_the_other_side(
    kitchen: Any,
) -> None:
    """The view is from one seat, so the two seats are not told the same thing."""
    assert "You are chef 0" in kitchen_as_text(kitchen, "0")
    assert "You are chef 1" in kitchen_as_text(kitchen, "1")


def test_nobody_has_chosen_is_not_a_goal_that_is_running(kitchen: Any) -> None:
    """No choice is nothing to finish, so the seat is free to be asked."""
    chef = TalkingChef()

    assert not chef.still_doing(kitchen, CHEF, None)
    assert not chef.still_doing(kitchen, CHEF, len(GOALS))


def test_the_kitchen_shows_what_is_left_on_a_counter(kitchen: Any) -> None:
    """Passing over a counter is how two chefs cooperate, and it was invisible.

    Every counter was drawn as a bare ``#``, so an onion a participant put down for
    their partner did not appear in the partner's prompt at all. In
    ``forced_coordination`` the counter is the only way the two halves of the
    kitchen meet, so the study's whole subject was happening where the model could
    not see it.
    """
    before = kitchen_as_text(kitchen, CHEF)
    assert "holds an onion" not in before

    # Chef 0 is driven by the study's own goal, so the test does not depend on
    # where the kitchen happened to put it.
    partner = TalkingChef()
    passing = GOALS.index("PASS_ONION")
    for _frame in range(40):
        move = partner.carry_out(kitchen, "0", passing)
        kitchen.step({0: NOOP if move is None else move, 1: NOOP})
        if not partner.still_doing(kitchen, "0", passing):
            break
    chef = chef_at(caught_up(kitchen), "0")
    assert not chef.inventory, "the onion was never put down, so this proves nothing"

    said = kitchen_as_text(kitchen, CHEF)

    assert "holds an onion" in said, "an onion left on a counter is invisible"
    assert LOADED in said, "the floor plan does not mark the loaded counter"


def test_the_kitchen_says_how_far_away_each_station_is(kitchen: Any) -> None:
    """A model cannot walk a map, so it is told the walks.

    Given an ASCII floor plan and two crates, a model picks the one that looks
    nearer on the page; a kitchen full of counters is a room where the way round is
    often not the way across. The planner already walks the whole floor to carry a
    goal out, so the same walk is reported.
    """
    said = kitchen_as_text(kitchen, CHEF)

    for name in ("the onion crate", "the pot", "the serving hatch"):
        assert f"from {name}" in said or f"standing at {name}" in said, (
            f"the kitchen never says how far {name} is:\n{said}"
        )


def test_each_chef_is_told_where_its_partner_is_and_not_what_to_do(
    kitchen: Any,
) -> None:
    """What tells two model chefs apart, and it is only where they stand.

    Both read the same kitchen through the same words, so in self-play they chose
    the same goal: two rounds in six ended with a pot cooked and nobody collecting
    it, or its mirror. Their positions are a real difference between them.

    The two must be told the **same** two numbers the opposite way round -- what
    each walks, and what the other walks -- or it divides nothing. And it stops
    there: the kitchen says where they are and never whose job a thing is. A
    description that decides is a description that can decide wrongly, and it did:
    naming an owner for each station took the median round from twelve dishes to
    six, because a chef told "the onion crate is yours" passes an onion as readily
    as it cooks with one.
    """
    mine = kitchen_as_text(kitchen, "1")
    theirs = kitchen_as_text(kitchen, "0")

    assert "To start putting onions in the pot you walk" in mine, f"no walk:\n{mine}"
    assert "To start plating you walk" in mine, f"no walk to plating:\n{mine}"
    assert _walk(mine, "putting onions in the pot") == tuple(
        reversed(_walk(theirs, "putting onions in the pot"))
    ), (
        "the two chefs were told the same walk for the same job, so where they are "
        "standing divides nothing between them"
    )
    for word in ("is yours", "is theirs", "better placed"):
        assert word not in mine, (
            f"the kitchen tells the chef what to do ({word!r}); it says where "
            f"things are and the choosing is the model's:\n{mine}"
        )


def _walk(said: str, doing: str) -> tuple[int, int]:
    """Return the two walks one chef was told for a job: its own, then its partner's."""
    for line in said.splitlines():
        head = f"To start {doing} you walk "
        if line.startswith(head):
            words = line[len(head) :].replace(".", "").split()
            return int(words[0]), int(words[-1])
    raise AssertionError(f"nothing said how far {doing} was:\n{said}")


def test_a_partner_in_the_doorway_does_not_make_a_station_unreachable(
    kitchen: Any,
) -> None:
    """They move. Reporting otherwise stops a partner serving while they stand there.

    The route a chef walks **this frame** must not go through the other chef, and
    whether a station can be reached at all must, and the two questions were being
    answered by one search.
    """
    said = kitchen_as_text(kitchen, CHEF)

    assert "You cannot reach" not in said, (
        f"a station was reported out of reach in an open kitchen:\n{said}"
    )


def test_the_prompt_describes_the_game_as_three_activities(kitchen: Any) -> None:
    """The prompt says what a dish is in Overcooked, not in a summary of it."""
    chef = TalkingChef()
    prompt = chef.get_prompt(kitchen, CHEF, History(), Transcript(), Thoughts())
    for activity in ("Putting onions in the pot", "Plating", "Delivering"):
        assert activity in prompt, f"the prompt does not name {activity!r}"
    assert "who cooks and who serves" not in prompt
    # No example strategy: a small model copies a sentence it is shown, and two
    # chefs that both say "I put in the onions" have agreed on nothing.
    assert '"I put in the onions' not in prompt
    assert "I'll keep the pot full" not in prompt, (
        "an example sentence is a sentence both chefs will say: gemma3 said it "
        "verbatim in every round"
    )


# -- roles: a behaviour that runs until it is changed --------------------------------


def _hold(chef: Any, kind: str | None) -> None:
    """Put one thing of one environment kind in a chef's hands, or empty them."""
    if kind is None:
        chef.inventory = []
        return
    made = type(kind, (), {})()
    chef.inventory = [made]


def _pot(live: Any) -> Any:
    return next(one for one in live.grid.grid if type(one).__name__ == "Pot")


def test_the_role_is_read_off_the_role_line_and_nothing_else(kitchen: Any) -> None:
    """What the chef says must not decide what it does.

    The reply names PLATER as its role and mentions FILLER **later**, in the words
    it says out loud. A parser that took the last name anywhere in the reply would
    answer FILLER, and the study would blame the model.
    """
    chef = TalkingChef()
    reply = "ANALYSIS: x\nROLE: PLATER\nSAY: you be the FILLER and I plate"
    assert reply.rfind("FILLER") > reply.rfind("PLATER")
    assert _goal(chef, reply, kitchen) == "PLATER"
    assert _goal(chef, "SAY: onions\nROLE: SOLO\nANALYSIS: x", kitchen) == "SOLO"
    # A model that keeps the older word is still read.
    assert _goal(chef, "GOAL: FILLER\nSAY: NOTHING", kitchen) == "FILLER"
    assert chef.parse_plan("ROLE: FILLER, PLATER", kitchen, CHEF) == [
        GOALS.index("FILLER")
    ], "a role is one; a second name is not a plan"
    assert _goal(chef, "ANALYSIS: hmm\nSAY: hi", kitchen) is None


def test_a_role_runs_until_it_is_changed(kitchen: Any) -> None:
    """No role is ever over: the seat is never left waiting on the model.

    A goal that ended left the chef standing until the model answered again, and
    at two to five seconds an answer that was most of a round. A role with nothing
    to use waits out of the way instead.
    """
    from examples.cogrid.goals import finished

    chef = TalkingChef()
    live = caught_up(kitchen)
    me = chef_at(live, CHEF)
    for role in GOALS:
        assert not finished(live, me, role), f"{role} was over"
        assert chef.still_doing(kitchen, CHEF, GOALS.index(role)), f"{role} ended"
    assert finished(live, me, None)


def test_a_role_with_nothing_to_use_waits_on_the_neutral_square(kitchen: Any) -> None:
    """Out of the way: the square beside no station, away from the partner.

    The pot in ``cramped_room`` has one square beside it, and a plater that waited
    there blocked the filler for the whole cook.
    """
    from examples.cogrid.goals import neutral, squares, waits_at

    chef = TalkingChef()
    live = caught_up(kitchen)
    me = chef_at(live, CHEF)
    # An empty kitchen, the partner bringing the onion: nothing to plate yet, so
    # the plater waits.
    _hold(chef_at(live, "0"), "Onion")
    assert squares(live, me, "PLATER") == []
    where = waits_at(live, me, "PLATER")
    assert where == neutral(live, me) and len(where) == 1
    row, column = where[0]
    for kind in ("Pot", "OnionStack", "PlateStack", "DeliveryZone"):
        for at in [
            (int(one.pos[0]), int(one.pos[1]))
            for one in live.grid.grid
            if one is not None and type(one).__name__ == kind
        ]:
            assert abs(at[0] - row) + abs(at[1] - column) > 1, (
                f"the neutral square {where[0]} is beside {kind} at {at}"
            )
    # The chef walks towards it and, once there, stands.
    move = chef.carry_out(kitchen, CHEF, GOALS.index("PLATER"))
    assert move is None or move in range(7)


def test_the_filler_fetches_the_next_onion_during_the_cook(kitchen: Any) -> None:
    """A filler with empty hands goes to the crate even while no pot has room, and
    holds the onion out of the way until the soup is out."""
    from examples.cogrid.goals import squares, waits_at

    live = caught_up(kitchen)
    me = chef_at(live, CHEF)
    pot = _pot(live)
    pot.objects_in_pot = [object(), object(), object()]
    pot.cooking_timer = 20
    try:
        crate = [
            (int(one.pos[0]), int(one.pos[1]))
            for one in live.grid.grid
            if one is not None and type(one).__name__ == "OnionStack"
        ]
        assert squares(live, me, "FILLER") == crate, "the filler did not pre-fetch"
        _hold(me, "Onion")
        assert squares(live, me, "FILLER") == [], "a full pot took an onion"
        assert waits_at(live, me, "FILLER"), "the filler had nowhere to wait"
        pot.objects_in_pot = []
        assert squares(live, me, "FILLER") == [(int(pot.pos[0]), int(pot.pos[1]))]
    finally:
        _hold(me, None)
        pot.objects_in_pot = []
        pot.cooking_timer = 0


def test_the_plater_waits_with_the_plate_and_moves_in_when_ready(kitchen: Any) -> None:
    from examples.cogrid.goals import squares, waits_at

    live = caught_up(kitchen)
    me = chef_at(live, CHEF)
    pot = _pot(live)
    pot.objects_in_pot = [object()]
    pot.cooking_timer = 0
    try:
        rack = [
            (int(one.pos[0]), int(one.pos[1]))
            for one in live.grid.grid
            if one is not None and type(one).__name__ == "PlateStack"
        ]
        assert squares(live, me, "PLATER") == rack, "one onion in: fetch the plate"
        _hold(me, "Plate")
        pot.objects_in_pot = [object(), object(), object()]
        pot.cooking_timer = 20
        assert squares(live, me, "PLATER") == [] and waits_at(live, me, "PLATER")
        pot.cooking_timer = 0
        assert squares(live, me, "PLATER") == [(int(pot.pos[0]), int(pot.pos[1]))]
        _hold(me, "OnionSoup")
        hatch = [
            (int(one.pos[0]), int(one.pos[1]))
            for one in live.grid.grid
            if one is not None and type(one).__name__ == "DeliveryZone"
        ]
        assert squares(live, me, "PLATER") == hatch
        assert squares(live, me, "FILLER") == hatch, (
            "soup in hand is a dish, whatever the role"
        )
    finally:
        _hold(me, None)
        pot.objects_in_pot = []
        pot.cooking_timer = 0


def test_the_prompt_asks_for_a_role_and_reads_back_its_own(kitchen: Any) -> None:
    chef = TalkingChef()
    thoughts = Thoughts()
    thoughts.append("FILLER | I'll keep the pot full, you plate")
    thoughts.append("PLATER")
    history = History()
    history.chose("PLATER")
    prompt = chef.get_prompt(kitchen, CHEF, history, Transcript(), thoughts)
    for line in ("ANALYSIS:", "ROLE: one of", "SAY:"):
        assert line in prompt, f"the reply shape does not ask for {line!r}"
    assert "GOAL:" not in prompt and "STRATEGY" not in prompt
    for name in GOALS:
        for case in DOES[name]:
            assert case in prompt, f"the prompt does not say {case!r}"
    assert "chef 1 (you): I'll keep the pot full, you plate" in prompt
    assert "chose" not in prompt.split("The chat so far", 1)[1], (
        "a silent ask must not write a line into the chat"
    )
    assert "The chat so far, oldest first:" in prompt
    assert "You hold PLATER: next you would fetch an onion" in prompt
    assert (
        '"I put in the onions' not in prompt
        and "I'll keep the pot full, you take" not in prompt
    )
    # The list says what the partner is doing, then one line a role in one shape:
    # what it would do next, why it would wait, or whose it is. It ranks nothing.
    offered = prompt.split("what each role would have you do:", 1)[1]
    assert "Your partner holds nothing." in offered
    assert "FILLER: next you would fetch an onion" in offered
    assert "SOLO: next you would fetch an onion" in offered
    assert "PLATER: next you would fetch an onion" in offered
    assert "wait" not in offered.split("What your partner has said")[0].lower()
    assert "PASS_ONION: your partner can reach the onion crate themselves" in offered
    assert "CLEAR: only when told to; the work left is FILLER" in offered
    assert "With work right now" not in prompt and "work right now" not in prompt
    # The rules say what to do when both claim one role, and that a wait is not a
    # reason to leave a role.
    assert "KEEPING A SPLIT" in prompt and "chef 0 keeps it" in prompt
    assert "the role working, not a reason to leave it" in prompt


def test_the_list_reads_the_partner_off_their_hands(kitchen: Any) -> None:
    """A partner holding a plate is plating; holding an onion, filling."""
    from examples.cogrid.goals import doing, next_step

    live = caught_up(kitchen)
    me = chef_at(live, CHEF)
    partner = chef_at(live, "0")
    _hold(partner, "Plate")
    try:
        assert doing(live, me) == "Your partner holds a plate: they are plating."
        _hold(partner, "Onion")
        assert (
            doing(live, me) == "Your partner holds an onion: they are filling the pot."
        )
        _hold(partner, "OnionSoup")
        assert (
            doing(live, me)
            == "Your partner holds a bowl of soup: they are delivering it."
        )
    finally:
        _hold(partner, None)
    assert doing(live, me) == "Your partner holds nothing."
    # The next step of a role is read off the kitchen, given what is held.
    assert next_step(live, me, "FILLER") == "fetch an onion"
    _hold(me, "Onion")
    try:
        assert next_step(live, me, "FILLER") == "put the onion you hold in the pot"
        assert next_step(live, me, "PLATER") == "put the onion you hold in the pot"
    finally:
        _hold(me, None)
    # With the pot empty and nobody bringing an onion, the plater starts it.
    assert next_step(live, me, "PLATER") == "fetch an onion"
    _hold(chef_at(live, "0"), "Onion")
    try:
        assert next_step(live, me, "PLATER") is None, "the partner is bringing one"
    finally:
        _hold(chef_at(live, "0"), None)


def test_the_list_says_what_the_partner_is_already_doing(kitchen: Any) -> None:
    from examples.cogrid.goals import not_worth

    live = caught_up(kitchen)
    me = chef_at(live, CHEF)
    partner = chef_at(live, "0")
    _hold(partner, "Plate")
    try:
        assert not_worth(live, me, "PLATER") == "your partner is already plating"
        assert not_worth(live, me, "FILLER") is None
    finally:
        _hold(partner, "Onion")
        assert not_worth(live, me, "FILLER") == "your partner is already filling"
        _hold(partner, None)


def test_only_speech_about_its_own_role_is_said(kitchen: Any) -> None:
    chef = TalkingChef()
    said = (
        "ANALYSIS: x\nROLE: FILLER\nSAY: I'll keep the pot full, you plate and deliver"
    )
    assert (
        chef.say(said, kitchen, CHEF) == "I'll keep the pot full, you plate and deliver"
    )
    asks = "ANALYSIS: x\nROLE: FILLER\nSAY: Can you plate this one?"
    assert chef.say(asks, kitchen, CHEF) == "Can you plate this one?"
    clear = "ANALYSIS: x\nROLE: CLEAR\nSAY: I'll pass onions for you"
    assert chef.say(clear, kitchen, CHEF) is None, (
        "a chef standing clear said it would pass"
    )
    for quiet in ("NOTHING", "[NOTHING]", "-", ""):
        assert chef.say(f"ANALYSIS: x\nROLE: SOLO\nSAY: {quiet}", kitchen, CHEF) is None
    assert chef.reflect(said, kitchen, CHEF) == (
        "FILLER | I'll keep the pot full, you plate and deliver"
    )
    assert chef.reflect("ROLE: SOLO\nSAY: NOTHING", kitchen, CHEF) == "SOLO"


def test_a_role_does_not_change_its_mind_as_the_chef_walks(kitchen: Any) -> None:
    """The filler walks to the crate and back to the pot without a decision."""
    chef = TalkingChef()
    filler = GOALS.index("FILLER")
    where: list[tuple[int, int, int]] = []
    for _frame in range(40):
        move = chef.carry_out(kitchen, CHEF, filler)
        kitchen.step({0: NOOP, 1: NOOP if move is None else move})
        at = chef_at(caught_up(kitchen), CHEF)
        where.append((int(at.pos[0]), int(at.pos[1]), int(at.dir)))
    assert len(set(where)) > 1, "the filler never moved"
    assert chef.still_doing(kitchen, CHEF, filler)


def test_a_chef_fills_the_pot_before_the_model_has_answered(kitchen: Any) -> None:
    """Nobody stands through the first answer: until a role is chosen, fill.

    Watched under uvicorn, the first answer of a round took fifteen seconds on a
    cold cloud line and both chefs stood through it.
    """
    chef = TalkingChef()
    moves: set[Any] = set()
    for _frame in range(12):
        move = chef.carry_out(kitchen, CHEF, None)
        moves.add(move)
        kitchen.step({0: NOOP, 1: NOOP if move is None else move})
    assert moves - {None}, "a chef with no role yet did nothing"
    prompt = chef.get_prompt(kitchen, CHEF, History(), Transcript(), Thoughts())
    assert "until you do, you are filling the pot" in prompt


def test_two_idle_chefs_do_not_lock_each_other_in_a_column(kitchen: Any) -> None:
    """The filler steps off the pot square; the plater gets to the pot.

    The scene from the owner's screen: the pot full and cooking, the filler
    holding its next onion on the one square beside the pot, the plater holding a
    plate on the neutral square below it. Both were idle, each waited on a square
    the other needed, and neither moved for the rest of the round.
    """
    import numpy as np

    from examples.cogrid.goals import in_the_way, neutral
    from examples.cogrid.partners import routes

    live = caught_up(kitchen)
    live._sync_objects_from_state = lambda: None  # keep the arranged scene
    filler, plater = chef_at(live, "0"), chef_at(live, "1")
    pot = _pot(live)
    pot.objects_in_pot = [object(), object(), object()]
    pot.cooking_timer = 20
    filler.pos = np.array([1, 2])
    filler.dir = 3
    _hold(filler, "Onion")
    plater.pos = np.array([2, 2])
    plater.dir = 3
    _hold(plater, "Plate")
    chef = TalkingChef()
    roles = {"0": GOALS.index("FILLER"), "1": GOALS.index("PLATER")}

    def frame() -> dict[str, int | None]:
        """Carry each role out for one frame, moving the chefs by hand."""
        moved: dict[str, int | None] = {}
        for seat, who in (("0", filler), ("1", plater)):
            move = chef.carry_out(kitchen, seat, roles[seat])
            moved[seat] = move
            step = {0: (-1, 0), 1: (1, 0), 2: (0, -1), 3: (0, 1)}.get(
                9 if move is None else int(move)
            )
            if step is None or move is None:
                continue
            there = (int(who.pos[0]) + step[0], int(who.pos[1]) + step[1])
            if there in routes(live, (int(who.pos[0]), int(who.pos[1]))):
                who.pos = np.array(there)
                who.dir = {0: 3, 1: 1, 2: 2, 3: 0}[int(move)]
        return moved

    # While the pot cooks the filler waits somewhere that is not the pot square,
    # and the plater, already out of the way, stays put.
    assert neutral(live, filler) != [(1, 2)]
    for _ in range(4):
        frame()
    assert tuple(int(one) for one in filler.pos) != (1, 2), (
        "the filler stayed on the pot square"
    )
    assert tuple(int(one) for one in plater.pos) == (2, 2), "the plater shuffled about"
    assert not in_the_way(live, filler) and not in_the_way(live, plater)

    # The soup is ready: the plater reaches the pot square and uses the pot.
    pot.cooking_timer = 0
    used = False
    for _ in range(8):
        moved = frame()
        if moved["1"] == 4 and tuple(int(one) for one in plater.pos) == (1, 2):
            used = True
            break
    assert used, f"the plater never got to the pot: it stands at {plater.pos}"


def test_an_idle_chef_on_its_partner_s_only_route_steps_aside(kitchen: Any) -> None:
    """A chef with nothing to use is in the way when its partner cannot pass."""
    import numpy as np

    from examples.cogrid.goals import in_the_way

    live = caught_up(kitchen)
    live._sync_objects_from_state = lambda: None
    me, partner = chef_at(live, "0"), chef_at(live, "1")
    pot = _pot(live)
    pot.objects_in_pot = [object(), object(), object()]
    pot.cooking_timer = 0
    _hold(partner, "Plate")
    partner.pos = np.array([2, 2])
    me.pos = np.array([1, 2])
    _hold(me, "Onion")
    assert in_the_way(live, me), "standing on the one square beside a ready pot"
    me.pos = np.array([1, 1])
    assert not in_the_way(live, me), "beside the crate is not in anybody's way"


def test_a_watcher_s_words_are_named_for_what_they_are(kitchen: Any) -> None:
    """A message from outside the kitchen is not read as the partner's."""
    from mug.authoring import Message

    chef = TalkingChef()
    heard = Transcript(
        [
            Message(sender="actor_partner", text="I'll fill the pot"),
            Message(
                sender="actor_watcher",
                text="Swap roles, both of you",
                label="supervisor",
            ),
        ]
    )
    prompt = chef.get_prompt(kitchen, CHEF, History(), heard, Thoughts())
    assert "chef 0: I'll fill the pot" in prompt
    assert "supervisor (outside the kitchen): Swap roles, both of you" in prompt
    assert "outranks the split" in prompt


def test_the_record_puts_each_message_before_the_choice_that_followed_it(
    kitchen: Any,
) -> None:
    """What was said reads as one chat stream, the chef's own lines in place.

    A chef that read separate lists could not tell what it had done about an
    instruction: "swap roles" read as new at every ask made it swap at every
    ask. In the stream the order sits before what the chef said after it, so
    the answer is implicit and the model can see for itself.
    """
    from mug.authoring import Message

    chef = TalkingChef()
    heard = Transcript(
        [
            Message(sender="actor_partner", text="I'll fill the pot"),
            Message(sender="actor_watcher", text="Swap roles now", label="supervisor"),
            Message(sender="actor_partner", text="Okay, I'll plate"),
        ]
    )
    thoughts = Thoughts()
    thoughts.append("PLATER | I'll plate and deliver", heard=1)
    thoughts.append("FILLER | Okay, swapping: I'll fill", heard=2)
    prompt = chef.get_prompt(kitchen, CHEF, History(), heard, thoughts)
    record = prompt.split("The chat so far, oldest first:", 1)[1]
    lines = [line for line in record.splitlines() if line]
    assert lines[:5] == [
        "chef 0: I'll fill the pot",
        "chef 1 (you): I'll plate and deliver",
        "supervisor (outside the kitchen): Swap roles now",
        "chef 1 (you): Okay, swapping: I'll fill",
        "chef 0: Okay, I'll plate",
    ], lines
    assert (
        "The last word from outside the kitchen, from a supervisor: "
        '"Swap roles now". You answered it: "Okay, swapping: I\'ll fill".'
    ) in prompt, prompt[-400:]


def test_a_role_covers_the_gap_its_partner_is_not_covering(kitchen: Any) -> None:
    """A plater starts an empty pot; a filler gets a ready soup out.

    Measured: after each dish both chefs held PLATER over an empty pot and stood
    three to five seconds until the clock asked them again, because the plater
    waited for an onion nobody was bringing. A role that waits while its partner
    plainly is not doing the other half is a chef standing still on purpose.
    """
    from examples.cogrid.goals import squares

    live = caught_up(kitchen)
    me, partner = chef_at(live, CHEF), chef_at(live, "0")
    pot = _pot(live)
    crate = [
        (int(one.pos[0]), int(one.pos[1]))
        for one in live.grid.grid
        if one is not None and type(one).__name__ == "OnionStack"
    ]
    rack = [
        (int(one.pos[0]), int(one.pos[1]))
        for one in live.grid.grid
        if one is not None and type(one).__name__ == "PlateStack"
    ]
    # An empty pot, the partner empty-handed: the plater fetches the first onion.
    pot.objects_in_pot = []
    assert squares(live, me, "PLATER") == crate
    _hold(me, "Onion")
    try:
        assert squares(live, me, "PLATER") == [(int(pot.pos[0]), int(pot.pos[1]))], (
            "the plater's onion goes in the pot, not on a counter"
        )
    finally:
        _hold(me, None)
    # The partner is bringing one: the plater waits after all.
    _hold(partner, "Onion")
    try:
        assert squares(live, me, "PLATER") == []
    finally:
        _hold(partner, None)
    # Two plates and a pot short of onions: nobody is filling, so the plater with
    # the second plate puts it down to fill.
    pot.objects_in_pot = [object(), object()]
    pot.cooking_timer = 0
    _hold(me, "Plate")
    _hold(partner, "Plate")
    try:
        assert squares(live, me, "PLATER") and squares(live, me, "PLATER") != rack, (
            "two plates over a short pot: the plate goes down on a counter"
        )
        _hold(partner, None)
        assert squares(live, me, "PLATER") == [], "the partner may be fetching one"
    finally:
        _hold(me, None)
        _hold(partner, None)
    # A ready soup, the partner without a plate: the filler gets it out.
    pot.objects_in_pot = [object(), object(), object()]
    pot.cooking_timer = 0
    try:
        assert squares(live, me, "FILLER") == rack
        _hold(me, "Plate")
        assert squares(live, me, "FILLER") == [(int(pot.pos[0]), int(pot.pos[1]))]
        _hold(me, None)
        _hold(partner, "Plate")
        assert squares(live, me, "FILLER") == crate, "the partner is plating it"
    finally:
        _hold(me, None)
        _hold(partner, None)
        pot.objects_in_pot = []


def test_two_chefs_that_block_each_other_do_not_stand_for_the_round(
    kitchen: Any,
) -> None:
    """The pot square and the hatch square: one steps aside, both get through.

    Traced on a real round: a chef on the pot's one approach square holding soup,
    the other on the hatch's one approach square holding an onion for the pot.
    Each needed the square under the other, neither was idle, and they stood for
    twenty-six seconds. The higher-numbered chef steps off, and both jobs run.
    """
    import numpy as np

    from examples.cogrid.partners import routes

    live = caught_up(kitchen)
    live._sync_objects_from_state = lambda: None  # keep the arranged scene
    zero, one = chef_at(live, "0"), chef_at(live, "1")
    pot = _pot(live)
    pot.objects_in_pot = []
    pot.cooking_timer = 0
    one.pos = np.array([1, 2])
    one.dir = 3
    _hold(one, "OnionSoup")
    zero.pos = np.array([2, 3])
    zero.dir = 1
    _hold(zero, "Onion")
    chef = TalkingChef()
    roles = {"0": GOALS.index("FILLER"), "1": GOALS.index("PLATER")}
    delivered = False
    filled = False
    for _ in range(30):
        for seat, who in (("0", zero), ("1", one)):
            move = chef.carry_out(kitchen, seat, roles[seat])
            if move == 4 and tuple(int(x) for x in who.pos) == (2, 3) and who is one:
                delivered = True
                _hold(one, None)
            if move == 4 and tuple(int(x) for x in who.pos) == (1, 2) and who is zero:
                filled = True
                _hold(zero, None)
            step = {0: (-1, 0), 1: (1, 0), 2: (0, -1), 3: (0, 1)}.get(
                9 if move is None else int(move)
            )
            if step is None or move is None:
                continue
            there = (int(who.pos[0]) + step[0], int(who.pos[1]) + step[1])
            if there in routes(live, (int(who.pos[0]), int(who.pos[1]))):
                who.pos = np.array(there)
            who.dir = {0: 3, 1: 1, 2: 2, 3: 0}[int(move)]
        if delivered and filled:
            break
    assert delivered, f"the soup was never delivered: chef 1 stands at {one.pos}"
    assert filled, f"the onion never went in: chef 0 stands at {zero.pos}"


def test_a_chef_beside_the_crate_yields_to_a_plater_that_needs_the_rack(
    kitchen: Any,
) -> None:
    """Empty hands may need the crate or the rack: the yield does not guess which.

    Traced on a real round: chef 0 beside the crate wanted the rack, chef 1
    beside the rack wanted the crate, and the square each needed was under the
    other. Read as "a solo cook would fetch an onion", chef 0 looked unblocked
    beside the crate, nobody yielded, and both stood for forty seconds.
    """
    import numpy as np

    from examples.cogrid.goals import step_aside

    live = caught_up(kitchen)
    live._sync_objects_from_state = lambda: None
    zero, one = chef_at(live, "0"), chef_at(live, "1")
    pot = _pot(live)
    pot.objects_in_pot = [object()]
    pot.cooking_timer = 0
    zero.pos = np.array([1, 1])
    zero.dir = 2
    _hold(zero, None)
    one.pos = np.array([2, 1])
    one.dir = 2
    _hold(one, None)
    chef = TalkingChef()
    plater, filler = GOALS.index("PLATER"), GOALS.index("FILLER")
    # Chef 1 fills and needs the crate square under chef 0; chef 1 is the one
    # that yields, off to a square its partner may not need.
    assert step_aside(live, one, [(1, 0)]) and (1, 1) not in step_aside(
        live, one, [(1, 0)]
    )
    assert chef.carry_out(kitchen, "1", filler) not in (None, 6), "chef 1 stood"
    # Chef 0 plates and needs the rack square under chef 1: it does not yield
    # by number, and it stands as idle so the clock asks the model again.
    assert chef.carry_out(kitchen, "0", plater) is None


def test_the_last_word_from_outside_closes_the_prompt(kitchen: Any) -> None:
    """A standing order is the last line the model reads, with its age.

    The order stands in the record too, eight lines up in eight thousand
    characters; a chef went back to work under it in two windows of three. The
    last line says what was last said from outside and that nothing from outside
    has been said since, as a fact, and the model decides what that means.
    """
    from mug.authoring import Message

    chef = TalkingChef()
    heard = Transcript(
        [
            Message(sender="actor_partner", text="I'll fill the pot", tick=30),
            Message(
                sender="actor_watcher", text="Stop moving", tick=60, label="supervisor"
            ),
            Message(sender="actor_partner", text="Stopping.", tick=90),
        ]
    )
    history = History([Step(tick=240, actions={}, rewards={})])
    prompt = chef.get_prompt(kitchen, CHEF, history, heard, Thoughts())
    assert prompt.rstrip().endswith(
        "The last word from outside the kitchen, from a supervisor, 6 seconds ago: "
        '"Stop moving". You have not answered it yet.'
    ), prompt[-300:]
    quiet = chef.get_prompt(kitchen, CHEF, history, Transcript(), Thoughts())
    assert "from outside the kitchen, from" not in quiet
