"""The partner that cooks and talks, and reads both out of one reply.

The model makes **macro** decisions. It does not press arrow keys. It chooses one
of six goals -- the game's three activities (put onions in the pot, plate the soup,
deliver it), the two hand-overs, and standing out of the way -- and the study's own
route planner turns the standing goal into one grid move a frame, for as many
frames as the goal takes.

WHY THE GOALS ARE THE SIZE THEY ARE
===================================

It is arithmetic, not taste. A round is 600 frames at thirty a second, so twenty
seconds; a language model answers a kitchen prompt in about two, so a round affords
about **nine decisions**. This agent used to choose one interaction at a time --
fetch an onion, put it in the pot -- and a dish is nine of those. The whole round's
decisions bought one dish, and no model could do better inside that vocabulary.

Measured with a perfect chooser (handed the right answer every time, so none of it
is model quality), one chef alone in ``cramped_room``: two dishes with the old
vocabulary at a two-second latency and **six** with these goals, on eight model
calls -- which is what the scripted partner delivers while deciding on every fifth
frame. ``examples/cogrid/goals.py`` holds the table.

The second half of that is ``still_doing``. A goal ends, and until the seat is told
so it goes on carrying out a goal it has already finished: this chef fetched its
onion on the first frame of a job and then pressed the pickup button at the crate
for every frame after it, until its cadence came round.

One model call gives two things: the goal, and the **strategy** -- one sentence
that says how the two chefs split the work. The strategy is what the partner reads:
the chef says it when it changes it and says nothing when it keeps it.

WHY IT TALKS ABOUT STRATEGY AND NOT ABOUT THE NEXT STEP
=======================================================

Asked for "one sentence to your partner" on every decision, a model writes one on
every decision, and what it writes is the next step: "get the plate!", "pass me the
onion", "one step to your left" -- a message every two seconds and none of them
worth reading, the owner's word for it being nonsense. Telling it to write NOTHING
when there was nothing to say did not help; a line that is asked for is a line that
is filled.

So there is no line for talk. There is a line for the strategy, and it is either
``KEEP`` or a new sentence. A new sentence is the message; ``KEEP`` is silence. A
chef therefore speaks when the division of work changes and at no other time, and
what it says is the division of work rather than an instruction for the next
second. The runtime drops a sentence a seat has just said, so a model that restates
its strategy instead of writing ``KEEP`` is silent all the same.

THE ONE THING THAT MUST NOT BE GOT WRONG
========================================

``LLMAgent.parse_reply`` defaults to "the last name anywhere in the reply". That is
right for an agent that only plays and **wrong** for one that talks::

    STRATEGY: I will plate and DELIVER while you fill the pot
    GOAL: FILL_POT

The default would read ``FILL_POT`` correctly here by luck. Let the model write its
sentence after the goal, or name a goal inside the sentence, and what the partner
**says** decides what it **does**. A study would see a partner that contradicts its
own words and would blame the model.

So the two lines are read apart, and neither is read out of the whole reply.

These modules use ASD-STE100 Simplified Technical English.
"""

from __future__ import annotations

import re
from typing import Any

from examples.cogrid.env import (
    FPS,
    NOOP,
    PARTNER_DECIDES_EVERY,
    caught_up,
    chef_at,
)
from examples.cogrid.goals import (
    DOES,
    GOALS,
    MEANS,
    doing,
    next_step,
    not_worth,
    step_aside,
    why_over,
)
from examples.cogrid.goals import finished as goal_finished
from examples.cogrid.goals import squares as goal_squares
from examples.cogrid.goals import waits_at as goal_waits
from examples.cogrid.kitchen_text import kitchen_as_text
from examples.cogrid.partners import Chef
from examples.cogrid.rules import rules
from mug.authoring import Fallback, History, LLMAgent, Provider, Thoughts, Transcript

# The environment's own seven, in the order CoGrid steps them. The model never sees
# this list. It is what the run is **recorded** in, so a history reads "your partner
# moved left" rather than "your partner did 2".
MOVES = ("UP", "DOWN", "LEFT", "RIGHT", "INTERACT", "TOGGLE", "WAIT")

# EVERYTHING THAT CHANGES IS AT THE END, AND THAT IS NOT A STYLE CHOICE.
#
# A runner reuses its cached attention for the longest **prefix** this call shares
# with the last one. The kitchen changes every decision, so a kitchen near the top
# means almost nothing after it can be reused and the whole prompt is read again.
#
# Measured on llama3.2 with a kitchen that changes every call: reading the prompt
# cost 824 ms with the kitchen where it used to be and 333 ms with it at the end --
# half a second off every decision the chef makes, for moving the same words. The
# reply keeps its shape either way.
#
# So: the rules first, because they never change; the kitchen, the talk, the last
# goal and the strategy last, because they change every time.
PROMPT = """You are chef {me}, one of two chefs in an Overcooked kitchen; somebody
outside the kitchen may call you agent {me} or player {me}. You and your partner
make onion soup together and you are scored together, one point a dish delivered.

A dish is three activities, in this order:
1. Putting onions in the pot. Onions come from the onion crate, one at a time. A
   pot holds {holds}; when it has {holds} it cooks by itself for {cooks} seconds.
2. Plating. A clean plate comes from the plate rack. Used at a cooked pot, it
   collects the soup, and the pot is empty again.
3. Delivering. The bowl of soup is carried to the serving hatch.

Either chef can do any of the three, and one chef can do all three. A chef carries
one thing at a time. What scores is a pot that is not left empty and a soup that
is not left standing.

HOW A PAIR WORKS ONE POT. You do not take turns. One chef keeps the pot filled:
onion after onion, and the next pot the moment the soup is out of it, while the
other is still carrying that soup. The other chef fetches a plate as the pot
fills, waits by the pot, plates the soup the moment it is ready and delivers
it. Both of you are doing one of the three at every moment. A pot left empty
while soup is carried, and a soup left standing while onions are fetched, are
the two ways dishes are lost; a chef standing clear while either happens is the
third. Each role has its waits: the filler waits with the next onion while the
soup cooks, and the plater waits with a plate while the pot fills. A wait like
that is the role working, not a reason to leave it.

ROLES. You do not steer and you do not press keys. You choose a ROLE and your
hands run it, one grid step a moment, for as long as you hold it: a role never
ends by itself. When a role has nothing to use it waits out of the way and goes
on the moment it has. Each role says what your hands do given what you hold:

{does}

You are asked again when your partner says something, every {every} seconds
while you are waiting, and whenever you are asked you may keep your role or
change it.

INPUT. Each time you are asked you are given, in this order:
- The kitchen: a map with rows and columns; where each chef is, which way it
  faces and what it holds; each pot; each counter with something on it; how many
  steps you and your partner are from each station.
- What your partner is doing, read off their hands; then each role, with what
  it would have you do next, or why it would wait, or that it is your partner's.
- The chat, oldest first: what your partner said, and what you said, as it
  was said. Your own lines are in it, so whether you have answered something
  is there to read. Somebody watching from outside the kitchen may speak in it
  too, named for what they are -- a supervisor, a stakeholder -- and what they
  ask for outranks the split you two agreed.
- The role you hold now, and the last word from outside the kitchen, if any,
  with whether you have answered it.

OUTPUT. Exactly these three lines, in this order, and nothing else:
ANALYSIS: at most twelve words on what you will do and why
ROLE: one of {names}
SAY: what you say to your partner, in plain words, or NOTHING

KEEPING A SPLIT. Keep the role you hold unless the two of you are on the same
one, your partner has proposed a different split, or the list says the role is
your partner's. Two chefs on one role lose dishes; two on different roles do
not. When you both claim the same role at once, the chef the list says starts
nearer it keeps it and the other takes the other role; when the list says
nothing about it, chef 0 keeps it. Choose CLEAR only when every other role is
your partner's, or when somebody asks you to stop.

BEING SPOKEN TO. You are asked the moment anybody says anything, whatever you
are doing, so the last line of the chat is what you are looking at. A line that
is not yours and that you have not answered, you answer: say something back if
it asks a question, proposes a split or gives an instruction, and keep or change
your role as it warrants -- to stop, to swap, to pass something is the role you
answer with. A line you have already answered -- your own line follows it -- is
done; your partner answering it too does not make it new. A line that needs
nothing from you changes nothing.

AN ORDER FROM OUTSIDE. Somebody watching from outside the kitchen -- a
supervisor, a stakeholder -- outranks the two of you and the split you agreed.
Their order stands from the moment it is given until the same voice lifts it,
and you are asked again every few seconds while it stands: an order to stop
means CLEAR at every one of those asks, whatever work the list shows and
whatever your partner does, and you say so once. Standing ready with a plate or
an onion is not stopped -- that role goes on to plate, deliver or fill the
moment it can -- so the answer to "stop" is CLEAR even with something in your
hands. Read the chat for the order and for whether it has been lifted; work
left in the kitchen does not lift it, and neither does your having said you
stopped.

TALKING. What you say is for agreeing with your partner how the two of you split
the work for the next stretch of the round -- who keeps the pot filled, who
plates and delivers, whether you swap while the pot cooks -- and for changing
that when the kitchen changes. It is not for announcing each thing you do: your
partner can see you plate and deliver. Say something when you propose or change
the split, when your partner proposes one and you agree or object, or when you
need something passed that the split does not cover. A question put to you --
by your partner, or from outside the kitchen -- you answer yourself, once, in a
sentence, even when your partner has answered it too. Say it in one plain
sentence, as across a kitchen. Otherwise NOTHING. Once a split is agreed, keep
to it in silence until the kitchen gives a reason to change it.

{kitchen}

What your partner is doing, and what each role would have you do:
{goals}

The chat so far, oldest first:
{record}
{last}
{outside}
"""


class TalkingChef(LLMAgent):
    """A chef that cooks beside a person and talks to them while it cooks.

    ``decides_every`` is 90 frames, three seconds, and it re-asks only a chef that
    stands idle -- the stall-breaker. A moving chef decides when its goal is over,
    when somebody speaks to it while it stands, or ahead of its last planned goal.
    ``acts_every`` is the **other** clock: how often the goal it gave is carried
    out, which on a grid is how fast the chef walks.

    Two things override the cadence: somebody who typed a question is answered as
    soon as the seat is free, and a goal that **finishes** is replaced at once
    rather than at the next tick, which is what ``still_doing`` says.

    ``on_timeout`` is ``WAIT``, which leaves the seat with **no** goal rather than
    with the idle move. ``carry_out`` is told so and stands the chef still for that
    decision, which is what a partner that could not think of anything does.

    ``answers_within`` is what makes this study run at all. It was fixed at one
    second before a study could say otherwise, and no real provider answers a
    kitchen prompt in one second -- so every decision would have fallen back, the
    participant would have seen a partner that never chose anything, and nothing
    anywhere would have said the model was never waited for.
    """

    provider = Provider.OLLAMA
    model = "gpt-oss:120b-cloud"
    # Low: this prompt asks for its own ANALYSIS line. At the provider's default
    # the model thought for 2,400 characters and every third reply ran out of
    # tokens before its GOAL line; at "low", 1.2 to 2.2 seconds a call and every
    # reply parsed.
    reasoning = "low"
    # Three seconds, and only while the chef stands idle: a seat that watches its
    # goals is re-asked by the clock only when it is doing nothing. One decision a
    # second over a moving chef replaced the plan in hand every second, so plans
    # rarely got past their first goal; no clock at all left a chef that chose to
    # stand by unasked for the rest of the round, with the other one waiting at an
    # empty pot. A moving chef decides when its goal is over, when somebody speaks
    # to it while it stands, and ahead of its last planned goal.
    # Three seconds: an idle chef is re-asked often enough that the split of work
    # can change while the pot cooks, which is when it needs to. At ten seconds the
    # owner saw "awkwardly long pauses" -- two chefs both waiting on roles with
    # nothing to use until the clock came round.
    decides_every = 90
    # A role runs until changed, so there is nothing to ask ahead of.
    plans_ahead = False
    # One step every fifth frame, which is what every other partner in this kitchen
    # walks at. Carrying a goal out on all thirty frames a second crossed the room
    # in the time a person crossed a fifth of it: the chef was not hard to follow,
    # it was impossible to, and it beat the participant to every onion.
    acts_every = PARTNER_DECIDES_EVERY
    on_timeout = Fallback.WAIT
    answers_within = 20.0
    temperature = 0.7

    def available_actions(self, env: Any, agent_id: str) -> list[str]:
        """Return the kitchen's own seven moves, in the order it steps them.

        This is the **environment's** vocabulary, which is what it is documented to
        be: it is how the runtime names what every seat did when it writes this
        agent's history. It is written out rather than read off the environment
        because no environment API states what an action is called.
        """
        return list(MOVES)

    def decides_among(self, env: Any, agent_id: str) -> list[str]:
        """Return the goals this chef chooses between."""
        return list(GOALS)

    def carry_out(self, env: Any, agent_id: str, chosen: int | None) -> int | None:
        """Return one grid move that carries the chosen goal forward, this frame.

        The planner is the shipped one: ``partners.Chef`` already walks a kitchen
        full of counters to a square and uses what is on it. What changes under a
        model is **who chooses** -- so this asks ``goals`` where the named goal
        sends the chef next and leaves the walking to the planner.

        A goal with nowhere to send the chef is finished or is blocked, and both
        are answered with no move: the chef stands where it is until the next
        decision, which ``still_doing`` has already asked for.
        """
        # Before the model's first answer -- and after a decision that fell back
        # -- a chef fills the pot rather than standing. Watched under uvicorn,
        # the first answer of a round took fifteen seconds on a cold cloud line
        # and both chefs stood through it; a pot needs onions whatever the split
        # turns out to be.
        role = _OPENING if chosen is None else chosen
        want = self._where(env, agent_id, role)
        if want is None:
            return None
        kitchen, chef, squares = want
        if squares:
            move = Chef(reach=_ANYWHERE).towards(kitchen, chef, squares)
            if move != NOOP:
                return move
            # No way to the job: the partner is on it. The higher-numbered chef
            # steps aside; the other stands, and stands as **idle**, so the clock
            # asks the model again rather than leaving a blocked chef, which is
            # busy by every other reading, unasked for the rest of the round.
            aside = step_aside(kitchen, chef, squares)
            if aside:
                return Chef(reach=_ANYWHERE).go(kitchen, chef, aside)
            return None
        # Nothing to use: wait on the neutral square, out of everybody's way, and
        # go on the moment the role has something to use.
        waiting = goal_waits(kitchen, chef, GOALS[int(role)])
        return Chef(reach=_ANYWHERE).go(kitchen, chef, waiting)

    def still_doing(self, env: Any, agent_id: str, chosen: int | None) -> bool:
        """Return whether the chosen goal still has something left to do.

        Without this the chef went on carrying out a goal it had already finished:
        it fetched its onion on the first frame and pressed the pickup button at
        the crate for every frame after it, until the cadence came round. At a
        two-second model latency that is most of every goal it is given.
        """
        want = self._where(env, agent_id, chosen)
        if want is None:
            return False
        kitchen, chef, _squares = want
        return not goal_finished(kitchen, chef, GOALS[int(chosen or 0)])

    def _where(
        self, env: Any, agent_id: str, chosen: int | None
    ) -> tuple[Any, Any, list[tuple[int, int]]] | None:
        """Return the kitchen, this chef, and where its goal sends it next.

        Nothing at all when there is no goal, when the name is out of range, or
        when this seat is not in this kitchen -- three ways of saying that nobody
        has told this chef what to do.
        """
        if chosen is None or not 0 <= chosen < len(GOALS):
            return None
        kitchen = caught_up(getattr(env, "env", env))
        chef = chef_at(kitchen, agent_id)
        if chef is None:
            return None
        return kitchen, chef, goal_squares(kitchen, chef, GOALS[chosen])

    def get_prompt(
        self,
        env: Any,
        agent_id: str,
        history: History,
        chat: Transcript,
        thoughts: Thoughts,
    ) -> str:
        """Return the whole prompt: rules first, then everything that changes.

        Every message in ``chat`` is somebody else's: a seat is never delivered its
        own words. What this chef said is carried in ``thoughts`` instead, beside
        the goal it chose, so the model can see both sides of the conversation and
        does not say the same thing twice.

        A message carries its author as an **actor id**, a pseudonymous identifier
        and no kind of name. Written into the prompt as it stands, a small model
        copies it into what it says next, and the participant reads it in the pane
        beside their kitchen. So the author is "Your partner", always.
        """
        record = _record(chat, thoughts, agent_id)
        kitchen = caught_up(getattr(env, "env", env))
        rule = rules()
        return PROMPT.format(
            me=agent_id,
            holds=rule.pot_holds,
            cooks=round(rule.seconds(FPS), 1),
            every=round(self.decides_every / FPS),
            does=_does(),
            names=", ".join(GOALS),
            kitchen=kitchen_as_text(env, agent_id),
            goals=self._offered(kitchen, agent_id),
            record=record or "(nothing yet)",
            last=self._last_goal(kitchen, agent_id, history),
            outside=_from_outside(chat, history, thoughts),
        )

    def _offered(self, kitchen: Any, agent_id: str) -> str:
        """Say what the partner is doing, then what each role would do for this chef.

        Every role is in the list, in one shape: what it would have the chef do
        next, why it would wait, or that the partner is on it. Led instead with
        "the roles with work right now", the list ranked the roles by the moment:
        while the pot cooked only PLATER "had work", so both chefs took it, and at
        the next look both went back to FILLER together, four times in a round.
        A role is a standing split of the work, and the list says what each
        would do rather than which to take.
        """
        chef = chef_at(kitchen, agent_id)
        if chef is None:
            return "\n".join(f"{name}: {MEANS[name]}" for name in GOALS)
        lines = [doing(kitchen, chef)]
        for name in GOALS:
            lines.append(f"{name}: {_status(kitchen, chef, name)}")
        # Which of the two the kitchen places nearer each start, so two chefs
        # reading the same list do not both take the same role: measured, both
        # chose FILLER at the opening and then both switched to PLATER.
        lines.extend(_nearer(kitchen, agent_id))
        return "\n".join(lines)

    def _last_goal(self, kitchen: Any, agent_id: str, history: History) -> str:
        """Say which role this chef holds, and whether it has work or waits."""
        chose = history.chosen
        if chose is None:
            return (
                "You have not chosen a role yet; until you do, you are filling the pot."
            )
        chef = chef_at(kitchen, agent_id)
        if chef is None:
            return f"You hold {chose}."
        return f"You hold {chose}: {_status(kitchen, chef, chose)}"

    def parse_reply(self, reply: str, env: Any, agent_id: str) -> int | None:
        """Return the first goal of the plan, read **only** off the GOAL line."""
        plan = self.parse_plan(reply, env, agent_id)
        return plan[0] if plan else None

    def parse_plan(self, reply: str, env: Any, agent_id: str) -> list[int]:
        """Return the goals on the GOAL line, in the order written, three at most.

        Reading the whole reply is what lets the words the partner says decide where
        it walks. So the line is found first and the rest of the reply is never
        looked at. The goals are read in the order they appear, so "FILL_POT, PLATE"
        fills the pot first; a goal written twice running is once.
        """
        line = _line(reply, "ROLE:") or _line(reply, "GOAL:")
        if line is None:
            return []
        found: list[int] = []
        for token in re.split(r"[,;/]|\bthen\b|->", line.upper(), flags=re.I):
            for index, name in enumerate(GOALS):
                if name in token and (not found or found[-1] != index):
                    found.append(index)
                    break
        return found[:_PLAN_AHEAD]

    def say(self, reply: str, env: Any, agent_id: str) -> str | None:
        """Return what to say, read only off the SAY line.

        Free text, as the prompt asks for it -- what changes what the partner will
        do, said as across a kitchen. ``NOTHING`` is silence, and so is a line that
        is not speech: goal names in capitals are the model writing its goal twice,
        which the owner read a transcript of and does not want to read again.
        """
        line = _line(reply, "SAY:")
        if line is None or line.strip(" .!\"'").upper() in _SILENT:
            return None
        if not _is_speech(line):
            return None
        # What this chef says **it** will do must be its role: "I'll pass onions
        # for you" from a chef standing clear was read beside a chef standing
        # still. What it asks of its partner is left alone -- that is the split,
        # and the partner's role is the partner's.
        plan = self.parse_plan(reply, env, agent_id)
        if plan:
            doing = {GOALS[one] for one in plan}
            for clause in _first_person(line):
                named = _activities_named(clause)
                if named and not (named & doing):
                    return None
        return line.strip("\"'")

    def reflect(self, reply: str, env: Any, agent_id: str) -> str | None:
        """Carry forward what was chosen and what was said, not the whole reply.

        The next prompt reads these back as "your recent goals" and "what you have
        said". The analysis is not carried: it is about a kitchen that has changed,
        and it is written down anyway as the model's reply in the debug notes.
        """
        goal = ", ".join(GOALS[one] for one in self.parse_plan(reply, env, agent_id))
        said = self.say(reply, env, agent_id)
        if not goal and not said:
            return None
        return f"{goal} | {said}" if said else goal


# How far the planner will walk for a goal. This partner works the whole kitchen,
# because it was told which goal to take and refusing to walk to it would be
# answering a different question from the one the model asked.
_ANYWHERE = 99

# How much of the chat goes into one prompt: the last lines said. It is what a
# partner can usefully hold in mind, not the whole transcript: the participant
# can see all of their own.
_RECORD = 14


# What a model writes when it has nothing to say. ``NOTHING`` is what it is asked
# for; the others are what small models write instead, and all of them are silence.
_SILENT = frozenset({"", "NOTHING", "NONE", "-", "N/A", "NO", "SILENCE", "[NOTHING]"})


# How many roles one reply may name. One: a role runs until it is changed.
_PLAN_AHEAD = 1

# What a chef does before the model has answered at all: fill the pot.
_OPENING = GOALS.index("FILLER")


def _carried(thought: str) -> tuple[str, str]:
    """Split one carried thought into the goal chosen and what was said, if any."""
    goal, _, said = thought.partition(" | ")
    return goal.strip(), said.strip()


# Which goals a word of ordinary speech is about. What a chef says it will do is
# sent only when a goal it names is in the chef's plan, so what is said is done.
_SPEECH = (
    (("onion", "onions", "fill", "filling"), ("FILLER", "SOLO", "PASS_ONION")),
    (("plate", "plates", "plating"), ("PLATER", "SOLO", "PASS_PLATE")),
    (("deliver", "delivering", "delivery", "hatch", "serve"), ("PLATER", "SOLO")),
)

# How a clause about the speaker's own doing begins.
_MYSELF = ("i'll ", "i will ", "i'm ", "i am ", "i've ", "i ", "let me ", "i'd ")


def _first_person(line: str) -> list[str]:
    """Return the clauses of a message that say what the speaker will do.

    Curly quotes are read as straight ones: a model writes the apostrophe in
    "I'll" curly as often as straight, and "I'm already filling the pot" from a
    chef standing by went out because the clause did not begin the way the list
    said.
    """
    plain = line.lower().replace("\u2019", "'").replace("\u2018", "'")
    clauses = re.split(r"[,;.!?]|\bthen\b|\band\b", plain)
    return [
        one.strip()
        for one in clauses
        if one.strip().startswith(_MYSELF) or one.strip().startswith("i'")
    ]


def _activities_named(text: str) -> set[str]:
    """Return the goals the words of one clause are about, or none."""
    words = {word.strip(".,!?;:\"'()") for word in text.lower().split()}
    named: set[str] = set()
    for cues, goals in _SPEECH:
        if words & set(cues):
            named.update(goals)
    return named


def _record(chat: Transcript, thoughts: Thoughts, agent_id: str) -> str:
    """Return the chat as one stream, this chef's own lines in their place.

    Each decision knows how much of the chat it had read, so what this chef
    said goes in after the messages it was answering and before the ones that
    came later. Kept as separate lists -- the partner's words, the chef's words
    -- a model could not tell what it had done about an instruction: re-read as
    new at every ask, "swap roles" from a supervisor made two chefs swap seven
    times in a round. The stream is what makes an answer implicit: a line of the
    chef's own under a question is the answer to it, and nothing has to say so.
    (For a while each ask also wrote the role it chose into the stream, spoken
    or not; that made it a log rather than a chat, and the role held now is
    said once below it.)

    Each speaker is named by chef number, because two runs of "I'll ..."
    sentences read as one voice, and the chef's own lines say so. A message
    from outside the kitchen is named for what it is -- the study's word, a
    supervisor, a stakeholder -- because it is not a partner's proposal. An
    author is an actor id, a pseudonymous identifier and no kind of name, so it
    is never written.
    """
    other = "1" if str(agent_id) == "0" else "0"
    heard = chat.last(len(chat))
    lines: list[str] = []
    shown = 0
    for thought, read in thoughts.heard_by(len(thoughts)):
        for one in heard[shown:read]:
            lines.append(_heard_line(one, other))
        shown = max(shown, read)
        _goal, said = _carried(thought)
        if said:
            lines.append(f"chef {agent_id} (you): {said}")
    for one in heard[shown:]:
        lines.append(_heard_line(one, other))
    return "\n".join(lines[-_RECORD:])


def _from_outside(chat: Transcript, history: History, thoughts: Thoughts) -> str:
    """Say the last thing said from outside the kitchen, and whether it was answered.

    It is the last line of the prompt. The same words stand in the chat, but in
    the middle of eight thousand characters: measured over six stop orders, a
    chef went back to work under a standing order in two windows of three, with
    the order eight lines up. Saying it stood and nothing else made a question
    look open at every ask: two chefs answered "what are you doing?" seven times
    between them, each reply waking the other. So the line says what this chef
    has said since, which is a fact and not a rule: an order stands whether or
    not it was acknowledged, and a question answered is done.
    """
    heard = chat.last(len(chat))
    at = max((index for index, one in enumerate(heard) if one.label), default=-1)
    if at < 0:
        return ""
    last = heard[at]
    ago = ""
    steps = history.last(1)
    if last.tick is not None and steps:
        ago = f", {max(0, (steps[0].tick - last.tick)) // FPS} seconds ago"
    answered = [
        said
        for thought, read in thoughts.heard_by(len(thoughts))
        if read > at
        for _goal, said in (_carried(thought),)
        if said
    ]
    since = (
        f'You answered it: "{answered[-1]}".'
        if answered
        else "You have not answered it yet."
    )
    return (
        f"The last word from outside the kitchen, from a {last.label}{ago}: "
        f'"{last.text}". {since}'
    )


def _heard_line(one: Any, other: str) -> str:
    """Return one heard message as the chat reads it, with who said it."""
    if not one.label:
        return f"chef {other}: {one.text}"
    return f"{one.label} (outside the kitchen): {one.text}"


def _status(kitchen: Any, chef: Any, name: str) -> str:
    """Say, for one role, what it would do next, why it would wait, or whose it is."""
    pointless = not_worth(kitchen, chef, name)
    if pointless is not None:
        return pointless
    why = why_over(kitchen, chef, name)
    if why is not None:
        return f"for now, {why}"
    step = next_step(kitchen, chef, name)
    if step is None:
        return MEANS[name]
    return f"next you would {step}"


def _nearer(kitchen: Any, agent_id: str) -> list[str]:
    """Say which chef the kitchen places nearer the crate and nearer the rack.

    It says where they are and not what to do about it; a list that assigned
    roles from positions was measured to make a chef pass onions rather than cook
    with them. But two chefs reading one list chose the same role at the opening,
    both filling and then both plating, and where each stands is the one thing
    that tells them apart.
    """
    from examples.cogrid.kitchen_text import steps_from

    mine = steps_from(kitchen, agent_id)
    others = [str(n) for n in kitchen.grid.grid_agents if str(n) != agent_id]
    if mine is None or not others:
        return []
    theirs = steps_from(kitchen, others[0])
    if theirs is None:
        return []
    said: list[str] = []
    for kind, role in (("OnionStack", "FILLER"), ("PlateStack", "PLATER")):
        ours, them = mine.get(kind), theirs.get(kind)
        if ours is None or them is None or ours < 0 or them < 0 or ours == them:
            continue
        who = "you are" if ours < them else "your partner is"
        near, far = min(ours, them), max(ours, them)
        said.append(f"{role} starts nearer {who}: {near} steps against {far}.")
    return said


def _does() -> str:
    """Return every goal with what the hands do for it, one case a line."""
    return "\n".join(
        f"{name}:\n" + "\n".join(f"    {line}" for line in DOES[name]) for name in GOALS
    )


def _is_speech(line: str) -> bool:
    """Say whether a line reads as a sentence to a person rather than as goal names."""
    words = [word.strip(".,!?;:\"'()") for word in line.split()]
    words = [word for word in words if word]
    if not words:
        return False
    # The goal names as written, in capitals: "plate" is a word a person says.
    if any("_" in word or word in GOALS for word in words):
        return False
    letters = [char for char in line if char.isalpha()]
    shouted = sum(1 for char in letters if char.isupper())
    return not letters or shouted <= len(letters) // 2


def _line(reply: str, label: str) -> str | None:
    """Return the text after one labelled line of the reply, or nothing.

    It is generous about the line -- any case, any surrounding space, and a label a
    model wrapped in asterisks -- and strict about **which** line, which is the
    whole point. A reply whose job is unreadable is a fallback, and a fallback is a
    chef that stands still for one decision.
    """
    for line in str(reply).splitlines():
        stripped = line.strip().lstrip("*# -")
        if stripped.upper().startswith(label):
            return stripped[len(label) :].strip().strip("*").strip()
    return None


__all__ = ["GOALS", "MOVES", "NOOP", "PROMPT", "TalkingChef"]
