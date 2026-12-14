"""An agent may decide at a coarser grain than the environment steps (W24).

A model that answers in seconds cannot usefully choose one frame of movement. At
thirty frames a second and two seconds a decision it would act about ten times in a
twenty second round, and a partner that acts ten times has not played. So it chooses
something that **lasts** -- "fetch an onion", "take the next exit" -- and the study
says what carrying that out looks like on any one frame.

Two methods say the whole of it and both default to the environment's own actions:

- ``decides_among`` -- the names the agent chooses between;
- ``carry_out`` -- one environment action that carries the choice forward, asked
  once for every frame the seat is read.

What is checked here is what would otherwise be wrong in silence:

- the seat steps what ``carry_out`` says and not what the model chose, so a choice
  that means "walk to the pot" is not stepped as action 3;
- one decision drives **many** frames, which is the whole point;
- ``available_actions`` still names every seat's moves in the **environment's**
  words, so a partner's grid move is never recorded under a job name;
- a fallback is read through the agent's own rule, because ``REPEAT_LAST`` and
  ``WAIT`` mean different things to a choice that lasts;
- an agent that writes neither method behaves exactly as it did before.

These modules use ASD-STE100 Simplified Technical English.
"""

from __future__ import annotations

import asyncio
import itertools
from collections.abc import Mapping
from dataclasses import replace
from typing import Any, ClassVar, cast

import pytest

from mug.agents import (
    AgentGameSpec,
    AgentIds,
    AgentSeatSpec,
    HumanSeatSpec,
    build_agent_episode,
)
from mug.agents.game import _waits_for  # pyright: ignore[reportPrivateUsage]
from mug.authoring import Fallback, History, LLMAgent, Provider, Thoughts, Transcript
from mug.diagnostics import RecordingDiagnostics
from mug.game.multiseat import MultiStepResult
from mug.gateway import Gateway
from mug.kernel import Digest
from mug.providers import ModelCall, ModelCompletion, Usage
from mug.runtime import CommandContext
from mug.storage import InMemoryStore

_UUID = "019b6000-0000-7000-8000-{:012x}"
_EPISODE_LEN = 12
_DIGEST = Digest(algorithm="sha-256", hex="a" * 64)

# The environment's own actions, and the jobs the agent decides among instead.
STAY, LEFT, RIGHT = range(3)
MOVES = ("STAY", "LEFT", "RIGHT")
JOBS = ("GO_TO_THE_END", "COME_BACK", "STAND_BY")


class _Corridor:
    """Two seats walking one corridor. A seat's action moves it by one square."""

    ACTIONS: ClassVar[list[str]] = list(MOVES)
    LENGTH = 6

    def __init__(self) -> None:
        self.at: dict[str, int] = {"walker": 0, "person": 0}
        self._t = 0

    def reset(self) -> MultiStepResult:
        self.at = {"walker": 0, "person": 0}
        self._t = 0
        return self._seen()

    def step(self, actions: Mapping[str, int]) -> MultiStepResult:
        self._t += 1
        for who, action in actions.items():
            step = {LEFT: -1, RIGHT: 1}.get(int(action), 0)
            self.at[who] = max(0, min(self.LENGTH, self.at[who] + step))
        return self._seen()

    def _seen(self) -> MultiStepResult:
        done = self._t >= _EPISODE_LEN
        return MultiStepResult(
            observations={who: [float(where)] for who, where in self.at.items()},
            rewards=dict.fromkeys(self.at, 0.0),
            terminated=done,
            truncated=False,
        )


class _Walker(LLMAgent):
    """An agent that decides where to get to, and walks there one square a frame."""

    provider = Provider.OSS
    model = "fake-local"
    decides_every = 1
    on_timeout = Fallback.WAIT
    answers_within = 7.5

    def available_actions(self, env: Any, agent_id: str) -> list[str]:
        return list(MOVES)

    def decides_among(self, env: Any, agent_id: str) -> list[str]:
        return list(JOBS)

    def carry_out(self, env: Any, agent_id: str, chosen: int | None) -> int | None:
        if chosen is None or JOBS[chosen] == "STAND_BY":
            return None
        here = cast("_Corridor", env).at[agent_id]
        target = cast("_Corridor", env).LENGTH if JOBS[chosen] == "GO_TO_THE_END" else 0
        if here == target:
            return None
        return RIGHT if target > here else LEFT

    def get_prompt(
        self,
        env: Any,
        agent_id: str,
        history: History,
        chat: Transcript,
        thoughts: Thoughts,
    ) -> str:
        return f"at {cast('_Corridor', env).at[agent_id]}"


class _Plain(LLMAgent):
    """An agent that writes neither method: it decides one environment action."""

    provider = Provider.OSS
    model = "fake-local"
    decides_every = 1
    on_timeout = Fallback.REPEAT_LAST

    def available_actions(self, env: Any, agent_id: str) -> list[str]:
        return list(MOVES)

    def get_prompt(
        self,
        env: Any,
        agent_id: str,
        history: History,
        chat: Transcript,
        thoughts: Thoughts,
    ) -> str:
        return "go"


class _Answers:
    """A keyless adapter that answers on a script and counts what it was asked."""

    def __init__(self, *replies: str) -> None:
        self._replies = list(replies) or ["GO_TO_THE_END"]
        self.prompts: list[str] = []

    async def __call__(self, call: ModelCall) -> ModelCompletion:
        payload: Any = call.payload
        self.prompts.append(payload["messages"][0]["content"])
        said = self._replies[min(len(self.prompts) - 1, len(self._replies) - 1)]
        return ModelCompletion(
            outcome="completed",
            resolved_model="fake-local",
            usage=Usage(input_tokens=1, output_tokens=1, cost_micros=0),
            output={"text": said},
        )


class _Unreadable:
    """An adapter whose replies name no job, so every decision falls back.

    It answers **at once**. An adapter that hung would be a truer picture of a slow
    provider and a worse test: the loop would finish the episode before the first
    deadline passed, no fallback would ever be applied, and the test would pass
    whatever the fallback did.
    """

    def __init__(self) -> None:
        self.calls = 0

    async def __call__(self, call: ModelCall) -> ModelCompletion:
        self.calls += 1
        return ModelCompletion(
            outcome="completed",
            resolved_model="fake-local",
            usage=Usage(input_tokens=1, output_tokens=1, cost_micros=0),
            output={"text": "I am not going to name a job"},
        )


def _ids(word: str) -> AgentIds:
    return AgentIds(
        agent_version_id="agentver_" + _UUID.format(0x900),
        agent_definition_id="agentdef_" + _UUID.format(0x901),
        agent_key=word,
        version_number=1,
        prompt_version_id="promptver_" + _UUID.format(0x902),
        fallback_policy_key="walk-fallback",
    )


def _spec(
    agent: LLMAgent, adapter: Any, *, timeout: float = 5.0, fps: int = 0
) -> AgentGameSpec:
    return AgentGameSpec(
        channel_key="corridor",
        make_env=_Corridor,
        seats=(
            AgentSeatSpec(
                agent=agent,
                adapter=adapter,
                ids=_ids("walker"),
                agent_id="walker",
                seat_key="walker",
                actor_id="actor_" + _UUID.format(0x910),
            ),
        ),
        humans=(HumanSeatSpec(agent_id="person", seat_key="person"),),
        default_action=STAY,
        decision_timeout=timeout,
        fps=fps,
        max_steps=_EPISODE_LEN + 4,
    )


def _run(spec: AgentGameSpec, *, diagnostics: Any = None) -> tuple[Any, _Corridor]:
    """Run one episode of the corridor and return its result and the environment."""
    gateway = Gateway()
    episode = build_agent_episode(
        spec,
        store=InMemoryStore(),
        new_context=_Factory(),
        new_decision_id=lambda: gateway.new_id("decision"),
        new_generation_id=lambda: gateway.new_id("generation"),
        now=gateway.clock,
        interaction_id=gateway.new_id("interaction"),
        episode_id=gateway.new_id("episode"),
        diagnostics=diagnostics,
    )
    result = asyncio.run(episode.run())
    return result, cast("_Corridor", episode._env)  # pyright: ignore[reportPrivateUsage]


class _Factory:
    """Mint a fresh command context on an aggregate's stream, keyed by its id."""

    def __init__(self) -> None:
        self._counter = itertools.count(1)

    def __call__(self, aggregate_id: str) -> CommandContext:
        n = next(self._counter)
        body = _UUID.format(n)
        return CommandContext.model_validate(
            {
                "command_id": "command_" + body,
                "receipt_id": "receipt_" + body,
                "error_id": "error_" + body,
                "idempotency_key": "idem_" + f"{n:021d}" + "A",
                "event_id": "event_" + body,
                "stream_id": "stream_" + aggregate_id.split("_", 1)[1],
                "producer": {
                    "epoch_id": "prodepoch_" + _UUID.format(9),
                    "sequence": n,
                    "content_digest": _DIGEST.model_dump(mode="json"),
                },
                "aggregate_id": aggregate_id,
                "principal": {"kind": "service", "id": "service_" + _UUID.format(0xA)},
                "recorded_at": "2026-07-22T00:00:00.000000Z",
                "event_data_handling": {"privacy_labels": ["research"]},
            }
        )


def test_the_environment_steps_what_carry_out_says_not_what_the_model_chose() -> None:
    """A choice is not an action, and the seat steps the action.

    The model chooses ``GO_TO_THE_END``, which is position 0 in its own list. If
    the choice were stepped as an environment action the walker would take action 0
    -- ``STAY`` -- and never move at all. It walks.
    """
    _result, env = _run(_spec(_Walker(), _Answers("GO_TO_THE_END")))

    assert env.at["walker"] == env.LENGTH, (
        f"the walker reached {env.at['walker']} of {env.LENGTH}: it stepped its "
        "choice rather than what carrying the choice out looks like"
    )


def test_one_decision_drives_many_frames() -> None:
    """The whole point: a decision that lasts is carried out on every frame.

    The adapter answers once and is then asked again on the agent's own cadence,
    but the corridor is longer than the number of decisions would allow if a
    decision moved the walker one square. Six squares from one standing choice is
    what a coarser grain buys.
    """
    adapter = _Answers("GO_TO_THE_END")
    _result, env = _run(_spec(_Walker(), adapter))

    assert env.at["walker"] == env.LENGTH
    assert env.LENGTH > 1, "a corridor of one square would prove nothing"


def test_a_seats_history_names_moves_in_the_environments_own_words() -> None:
    """``available_actions`` is the environment's list, and stays it.

    This is the part that would have gone wrong in silence. If the coarser list
    were ``available_actions``, the runtime would name **every** seat's move with
    it -- so the person walking beside the model would be recorded as having done
    ``GO_TO_THE_END``, and nothing anywhere would say otherwise.
    """
    result, _env = _run(_spec(_Walker(), _Answers("GO_TO_THE_END")))

    seat = result.seats["walker"]
    assert seat.decisions, "the seat never decided"
    # Every decision is a position in the job list, which is shorter than the
    # environment's action list -- so the two vocabularies really are different.
    chosen = [one for one in seat.decisions if not one.used_fallback]
    assert chosen and all(0 <= one.action < len(JOBS) for one in chosen)
    assert set(MOVES).isdisjoint(set(JOBS)), "the test needs two vocabularies"


def test_a_wait_fallback_leaves_the_seat_with_no_choice_at_all() -> None:
    """``WAIT`` is not "choose the idle action": it is "nobody has said".

    The walker's ``carry_out`` answers ``None`` for no choice, and the seat then
    takes the game's own default. What must not happen is the default action being
    applied as a **choice**: ``STAY`` is 0, and job 0 is ``GO_TO_THE_END``, so a
    seat that confused the two would walk the whole corridor on decisions that all
    failed. That is not a hypothetical -- it is what applying the fallback action
    to the seat unchanged does, and this test is what catches it.
    """
    adapter = _Unreadable()
    _result, env = _run(_spec(_Walker(), adapter))

    assert adapter.calls, "the seat never decided, so no fallback was ever applied"
    assert env.at["walker"] == 0, (
        "a seat whose every decision failed walked anyway: the fallback action was "
        "applied as a choice, and choice 0 is a job rather than the idle move"
    )


def test_a_repeat_last_fallback_keeps_the_job_the_seat_was_already_doing() -> None:
    """The other rule, which for a choice that lasts means "carry on".

    Repeating a grid move walks an extra square, which is why a kitchen partner
    asks to wait. Repeating a **job** is not a move at all: a partner half way to
    the pot goes on to the pot. So the two rules are read apart, and the last
    *decided* choice is what a repeat repeats -- never a fallback's own action.
    """

    class _Stubborn(_Walker):
        on_timeout = Fallback.REPEAT_LAST

    # It names a job once and is unreadable ever after.
    adapter = _Answers("GO_TO_THE_END", "nothing you can read")
    _result, env = _run(_spec(_Stubborn(), adapter))

    assert len(adapter.prompts) > 1, "the seat decided once, so nothing fell back"
    assert env.at["walker"] == env.LENGTH, (
        "the walker stopped where the first decision left it: a repeat-last "
        "fallback dropped the job instead of carrying it on"
    )


def test_an_agent_that_writes_neither_method_decides_an_environment_action() -> None:
    """Nothing written before a coarser grain existed changes.

    The plain agent's reply names an environment action, it is parsed against the
    environment's own list, and the seat holds and steps it.
    """
    _result, env = _run(_spec(_Plain(), _Answers("RIGHT")))

    assert env.at["walker"] == env.LENGTH, (
        "an agent that decides an environment action no longer steps it"
    )


def test_the_deadline_is_the_longest_any_seat_asked_for() -> None:
    """The seats share one scheduler, so there is one deadline, and it is the longest.

    A shorter one would make a slower model fall back on every decision it ever
    made, with nothing in the records to say the study had never waited for it.
    That is what a fixed one second did: it was unreachable from a study, and no
    real provider answers a kitchen prompt inside it.
    """
    spec = _spec(_Walker(), _Answers())

    assert spec.seats[0].agent.answers_within == 7.5
    assert _waits_for(spec.seats, spec.decision_timeout) == 7.5
    # A study that asked for longer than its agent keeps its own answer.
    assert _waits_for(spec.seats, 30.0) == 30.0
    # And a game with no model seat is unchanged.
    assert _waits_for((), 1.0) == 1.0


def test_a_message_wakes_a_seat_that_would_otherwise_wait_out_its_cadence() -> None:
    """Somebody who writes to a partner is answered as soon as it is free.

    A seat decides at its own cadence, which for a model that plays is once every
    ``decides_every`` frames. Without waking, a participant who typed "get a plate"
    would wait out the rest of that cadence for any sign they had been heard -- and
    a partner you have to wait on is not one you talk to.

    The cadence here is longer than the whole episode, so the seat would decide
    **nothing** of its own accord. Every decision it makes is one somebody asked
    for, which is what makes the count unambiguous.
    """

    class _Slow(_Walker):
        decides_every = 1000

    adapter = _Answers("STAND_BY")
    spec = _spec(_Slow(), adapter)
    gateway = Gateway()
    episode = build_agent_episode(
        spec,
        store=InMemoryStore(),
        new_context=_Factory(),
        new_decision_id=lambda: gateway.new_id("decision"),
        new_generation_id=lambda: gateway.new_id("generation"),
        now=gateway.clock,
        interaction_id=gateway.new_id("interaction"),
        episode_id=gateway.new_id("episode"),
    )

    async def play() -> None:
        running = asyncio.ensure_future(episode.run())
        await asyncio.sleep(0)
        episode.post_message(sender="person", text="are you there?")
        await running

    asyncio.run(play())

    assert adapter.prompts, (
        "nothing the participant wrote made the seat decide: a message does not "
        "wake it, so a partner answers only when its own cadence comes round"
    )


def test_a_seat_nobody_speaks_to_keeps_its_own_cadence() -> None:
    """Waking is the exception, so silence leaves the cadence exactly as written.

    This is the control for the test above. Without it, a seat that decided on
    every frame whatever its cadence said would pass that one and mean nothing.

    The one decision counted here is the opening frame, which every seat gets: at
    the start of a round it holds no choice, so there is nothing for the cadence to
    protect. Every decision **after** it would be one nobody asked for.
    """

    class _Slow(_Walker):
        decides_every = 1000

    adapter = _Answers("STAND_BY")
    _result, _env = _run(_spec(_Slow(), adapter))

    assert len(adapter.prompts) == 1, (
        f"a seat nobody spoke to decided {len(adapter.prompts)} times on a cadence "
        "of one decision every thousand frames over an episode of "
        f"{_EPISODE_LEN}: one is the opening frame, and every one after it is a "
        "cadence that is not being kept"
    )


def test_a_wake_that_arrives_mid_decision_is_not_lost() -> None:
    """Somebody who writes while the seat is thinking still gets an answer.

    A seat already deciding cannot start another, so the wake has to be kept until
    it can. Dropping it is the kind of fault nobody reports: the participant writes,
    the partner is busy, and their message is answered on a cadence they were never
    told about -- here, never.

    Two messages are written while the cadence would produce no decision at all.
    The first starts one; the second arrives while that one is in flight.
    """

    class _Slow(_Walker):
        decides_every = 1000

    class _Thinking(_Answers):
        """An adapter that takes a moment, so a decision is really in flight."""

        asked = 0

        async def __call__(self, call: ModelCall) -> ModelCompletion:
            self.asked += 1
            await asyncio.sleep(0.05)
            return await super().__call__(call)

    # The frames take real time, so the episode outlasts a decision in flight.
    # With no frame delay the run finishes before the first reply comes back and
    # the second message never has a decision to be held behind.
    adapter = _Thinking("STAND_BY")
    spec = _spec(_Slow(), adapter, fps=40)
    gateway = Gateway()
    episode = build_agent_episode(
        spec,
        store=InMemoryStore(),
        new_context=_Factory(),
        new_decision_id=lambda: gateway.new_id("decision"),
        new_generation_id=lambda: gateway.new_id("generation"),
        now=gateway.clock,
        interaction_id=gateway.new_id("interaction"),
        episode_id=gateway.new_id("episode"),
    )

    async def play() -> None:
        running = asyncio.ensure_future(episode.run())
        await asyncio.sleep(0.01)
        episode.post_message(sender="person", text="are you there?")
        # Long enough that the first decision is really under way, short enough
        # that it has not come back: this is the moment the wake must survive.
        await asyncio.sleep(0.02)
        episode.post_message(sender="person", text="and can you fetch a plate?")
        await running

    asyncio.run(play())

    assert adapter.asked >= 2, (
        f"two messages produced {adapter.asked} decisions: the second "
        "arrived while the seat was thinking and its wake was thrown away"
    )


class _Finishing(_Walker):
    """A walker that says when its choice is over: at the end of the corridor."""

    decides_every = 1000
    asked: ClassVar[list[int | None]] = []

    def still_doing(self, env: Any, agent_id: str, chosen: int | None) -> bool:
        self.asked.append(chosen)
        if chosen is None or JOBS[chosen] == "STAND_BY":
            return False
        here = cast("_Corridor", env).at[agent_id]
        target = cast("_Corridor", env).LENGTH if JOBS[chosen] == "GO_TO_THE_END" else 0
        return here != target


def test_a_choice_that_finishes_is_replaced_without_waiting_for_the_cadence() -> None:
    """A choice that lasts ends, and the seat must not go on carrying out the end.

    The cadence here is one decision every thousand frames, so the opening frame is
    the only decision the clock would ever produce. The walker is sent to the end of
    a six-square corridor, arrives on the sixth frame, and is asked again on the
    seventh because there is nothing left to do -- not because any timer said so.

    Without it the seat carries out a finished choice for the rest of its cadence.
    That is what the shipped Overcooked chef did: it fetched its onion on the first
    frame of a job and then pressed the pickup button at the crate for every frame
    after it.
    """
    adapter = _Answers("GO_TO_THE_END", "COME_BACK")
    _result, env = _run(_spec(_Finishing(), adapter))

    assert len(adapter.prompts) >= 2, (
        f"the seat decided {len(adapter.prompts)} times on a cadence of one every "
        "thousand frames: arriving at the end of the corridor finished its choice "
        "and nothing asked it what to do next"
    )
    assert 0 <= env.at["walker"] < _Corridor.LENGTH, (
        f"the walker finished at {env.at['walker']}, the end it was first sent to: "
        "it was given a second choice and never carried it out"
    )


def test_a_choice_that_is_never_finished_keeps_the_cadence_it_was_given() -> None:
    """The control. A wake is an event, so a seat with no event keeps its cadence.

    Without this the test above would pass just as well for a seat that asked on
    every frame, and asking on every frame is a model call every thirty-third of a
    second.
    """

    class _Never(_Finishing):
        def still_doing(self, env: Any, agent_id: str, chosen: int | None) -> bool:
            return True

    adapter = _Answers("STAND_BY")
    _result, _env = _run(_spec(_Never(), adapter))

    # One for the opening frame, and at most one more: the ask-ahead for what
    # follows a choice, made once a choice. Neither is the cadence.
    assert len(adapter.prompts) <= 2, (
        f"a seat whose choice never finished decided {len(adapter.prompts)} times "
        "on a cadence longer than the episode: the cadence is not being kept"
    )


def test_a_choice_that_stays_finished_costs_one_call_for_each_choice_made() -> None:
    """The wake is the edge, and the edge is what bounds the cost.

    A study can write a goal that is finished the moment it is chosen. Read as a
    **level**, such a seat would be woken on every frame it stayed finished for,
    whether or not anything had changed -- and a seat woken while a decision is
    already in flight would queue another the instant it landed.

    Read as the edge it is one wake for each choice that finishes, so the cost is
    one extra call per decision. That is the honest bound and it is not "one call
    an episode": with a model that answers instantly, a decision lands on every
    frame and each one earns its wake, so twelve frames really is twelve calls.
    A real provider answers in seconds and decides at its own latency.

    What must never happen is a wake that arrives without a decision behind it --
    more calls than frames.
    """

    class _Always(_Finishing):
        def still_doing(self, env: Any, agent_id: str, chosen: int | None) -> bool:
            return False

    adapter = _Answers("STAND_BY")
    _result, _env = _run(_spec(_Always(), adapter))

    assert len(adapter.prompts) > 1, (
        "a choice that finishes at once never woke the seat, so the cadence of one "
        "decision every thousand frames was the only thing asking"
    )
    assert len(adapter.prompts) <= _EPISODE_LEN + 1, (
        f"the seat decided {len(adapter.prompts)} times over {_EPISODE_LEN} frames: "
        "there are more decisions than frames to have earned them, so a finished "
        "choice is waking the seat more than once"
    )


def test_a_finished_choice_is_written_down_once_and_not_on_every_frame() -> None:
    """The notes are for a person, and a note a frame buries the ones that matter.

    Whether the seat is woken on the frame the answer changed or on every frame it
    stays changed makes no difference to a single decision. It makes all the
    difference to whoever opened the drawer: two model chefs wrote 365 of these
    into a ten-second round and pushed the model calls out of the ring the notes
    are kept in.

    The adapter here **takes a moment**, which is the whole of what makes this
    test able to see the fault: with a model that answers instantly a decision
    lands on every frame, each one starts a fresh choice, and one note a choice and
    one note a frame are the same number. A real provider answers in seconds, and
    the choice stays finished for every frame it is waiting.
    """

    class _Always(_Finishing):
        def still_doing(self, env: Any, agent_id: str, chosen: int | None) -> bool:
            return False

    class _Thinking(_Answers):
        """An adapter slow enough that a choice stays finished while it thinks."""

        async def __call__(self, call: ModelCall) -> ModelCompletion:
            await asyncio.sleep(0.05)
            return await super().__call__(call)

    watch = RecordingDiagnostics()
    adapter = _Thinking("STAND_BY")
    _run(_spec(_Always(), adapter, fps=40), diagnostics=watch)

    notes = watch.snapshot()["notes"]
    written = [one for one in notes if one["kind"] == "agent.finished"]
    assert written, "a choice that finished at once was never written down"
    assert len(written) <= len(adapter.prompts), (
        f"{len(written)} notes for {len(adapter.prompts)} decisions over "
        f"{_EPISODE_LEN} frames: a finished choice is being written down on every "
        "frame it stays finished rather than on the frame it finished"
    )


def test_a_note_names_the_goal_the_model_chose_and_not_a_move() -> None:
    """An index is a name that means nothing on its own, and this is where it shows.

    The seat's choice is a position in ``decides_among``. Labelled from
    ``available_actions`` instead -- which is the **environment's** list, and is a
    different list for any agent that decides at a coarser grain -- the drawer
    reports a chef choosing UP and DOWN, which it never does. That was the shipped
    reading, and two model chefs in a real kitchen are what showed it.
    """
    watch = RecordingDiagnostics()
    _run(_spec(_Walker(), _Answers("GO_TO_THE_END")), diagnostics=watch)

    chose = [one for one in watch.snapshot()["notes"] if one["kind"] == "agent.action"]
    assert chose, "nothing was written down about what the model chose"
    named = {str(one["fields"]["action_name"]) for one in chose}
    assert named == {"GO_TO_THE_END"}, (
        f"the notes say the seat chose {sorted(named)}: those are the "
        "environment's own action names, and this agent decides among "
        f"{list(JOBS)}"
    )


def test_an_agent_that_writes_no_still_doing_is_never_asked_about_its_choice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The study is not called on every frame of every seat to be told the default.

    An agent that did not write the method must not pay for it: this is asked once
    a frame for every model seat in the run, and the answer for an agent that never
    overrode it is known without asking.

    The default is replaced with one that refuses to be called, so the claim is
    tested rather than assumed. Without the guard the episode raises here.
    """

    def _refuse(self: Any, env: Any, agent_id: str, chosen: int | None) -> bool:
        raise AssertionError("the default still_doing was called")

    monkeypatch.setattr(LLMAgent, "still_doing", _refuse)

    class _Slow(_Walker):
        decides_every = 1000

    adapter = _Answers("STAND_BY")
    _result, _env = _run(_spec(_Slow(), adapter))

    assert len(adapter.prompts) == 1


def test_a_seat_that_has_chosen_nothing_is_asked_about_nothing() -> None:
    """No choice and the idle action are two different things at this seam.

    The seat must answer what it **holds**, which is nothing until its first
    decision lands. Answering the game's default action instead -- which is what a
    seat has to answer the loop, because the loop needs an action -- would have the
    study asked whether the choice at position zero was finished, before anybody
    had chosen anything. For the shipped kitchen that is "is COOK done?" asked of a
    chef that was never told to cook.
    """
    _Finishing.asked.clear()
    adapter = _Answers("GO_TO_THE_END")
    _run(_spec(_Finishing(), adapter))

    assert _Finishing.asked, "the study was never asked whether its choice was over"
    assert _Finishing.asked[0] is None, (
        f"the first frame asked about choice {_Finishing.asked[0]!r}, but nothing "
        "had been chosen yet"
    )


def test_the_agent_reads_back_the_name_it_chose_and_not_a_position() -> None:
    """A position is a name that means nothing on its own.

    The prompt for the next decision says what this seat chose last time, and a
    study that read back ``1`` would be reading an index into a list it has to hope
    has not moved. The name is what the study wrote and what the model answered
    with.
    """

    class _Remembers(_Finishing):
        def get_prompt(
            self,
            env: Any,
            agent_id: str,
            history: History,
            chat: Transcript,
            thoughts: Thoughts,
        ) -> str:
            return f"last:{history.chosen}"

    adapter = _Answers("GO_TO_THE_END", "COME_BACK")
    _run(_spec(_Remembers(), adapter))

    assert adapter.prompts[0] == "last:None", (
        f"the first prompt read {adapter.prompts[0]!r}: nothing had been chosen yet"
    )
    assert len(adapter.prompts) > 1, "there was no second decision to read back into"
    assert adapter.prompts[1] == "last:GO_TO_THE_END", (
        f"the second prompt read {adapter.prompts[1]!r}, so the seat read back "
        "something other than the name it chose"
    )


def test_two_seats_of_one_agent_are_written_down_apart() -> None:
    """One agent definition may play several seats, and the notes must say which.

    An agent holds no seat and no state, which is what lets a study seat the same
    partner twice -- two model chefs in one kitchen is the ordinary way to write
    self-play. Both seats then labelled every note with the author's one name for
    the agent, so the drawer said "localchef chose COOK" twice and never which of
    the two had chosen it.

    A seat that is the only one playing its agent keeps the plain name, because
    that is every study with a single model partner.
    """
    watch = RecordingDiagnostics()
    spec = _spec(_Walker(), _Answers("GO_TO_THE_END"))
    twice = replace(
        spec,
        seats=(
            spec.seats[0],
            replace(
                spec.seats[0],
                agent_id="person",
                seat_key="person",
                actor_id="actor_" + _UUID.format(0x911),
            ),
        ),
        humans=(),
    )
    _run(twice, diagnostics=watch)

    said = {
        str(one["subject"])
        for one in watch.snapshot()["notes"]
        if one["kind"] == "agent.action"
    }
    assert len(said) == 2, (
        f"two seats of one agent wrote their notes under {sorted(said)}: a reader "
        "cannot tell which of the two chose anything"
    )
    assert all("walker" in one for one in said), (
        f"the author's own name for the agent was lost: {sorted(said)}"
    )


def test_the_only_seat_of_an_agent_keeps_the_authors_plain_name() -> None:
    """The control: a single model partner is every study, and it reads plainly."""
    watch = RecordingDiagnostics()
    _run(_spec(_Walker(), _Answers("GO_TO_THE_END")), diagnostics=watch)

    said = {
        str(one["subject"])
        for one in watch.snapshot()["notes"]
        if one["kind"] == "agent.action"
    }
    assert said == {"walker"}, f"one seat was labelled {sorted(said)}"


def test_a_choice_is_carried_out_at_the_pace_the_agent_asked_for() -> None:
    """How often a seat **acts** is not how often it is **asked**.

    A choice lasts until the next decision replaces it, and carrying it out is a
    move on a grid: done on all thirty frames a second, a partner crosses the room
    in the time a person crosses a fifth of it. Every other seat on a grid already
    has this frame skip; a model seat without it was six times faster than the
    partner it is meant to look like.

    The walker is sent to the end of a six-square corridor and acts every third
    frame, so over twelve frames it takes four steps rather than six and does not
    arrive.
    """

    class _Strolling(_Walker):
        decides_every = 1000
        acts_every = 3

    _result, env = _run(_spec(_Strolling(), _Answers("GO_TO_THE_END")))

    assert 0 < env.at["walker"] < env.LENGTH, (
        f"the walker reached {env.at['walker']} of {env.LENGTH} over "
        f"{_EPISODE_LEN} frames acting every third one: it is not being paced"
    )


def test_a_seat_that_names_no_pace_acts_on_every_frame() -> None:
    """The control, and what every agent did before there were two clocks."""
    _result, env = _run(_spec(_Walker(), _Answers("GO_TO_THE_END")))

    assert env.at["walker"] == env.LENGTH, (
        f"the walker reached {env.at['walker']} of {env.LENGTH} with no pace asked "
        "for, so a seat is being slowed down that nobody slowed"
    )


def test_a_seat_that_holds_an_environment_action_is_not_paced() -> None:
    """A held action is a thing to keep doing, not a thing to do again.

    An agent that decides one environment action holds it, and holding is what the
    seat does between decisions anyway. Pacing that would put the idle action
    between a slime's presses of left and let go of a key nobody let go of.
    """

    class _Held(_Plain):
        acts_every = 5

    _result, env = _run(_spec(_Held(), _Answers("RIGHT")))

    assert env.at["walker"] == env.LENGTH, (
        f"a seat holding an environment action reached {env.at['walker']} of "
        f"{env.LENGTH}: holding was paced, and holding is not acting again"
    )


class _Planning(_Finishing):
    """A walker whose one reply plans two jobs, the second to follow the first."""

    def parse_plan(self, reply: str, env: Any, agent_id: str) -> list[int]:
        words = [word.strip() for word in str(reply).split(",")]
        return [JOBS.index(word) for word in words if word in JOBS]


def test_a_reply_that_plans_two_jobs_carries_both_out_on_one_model_call() -> None:
    """The second job starts the moment the first is over, with no model call.

    Every job that ends used to be a fresh call, and at three seconds a call the
    chef stood still for most of a twenty-second round. Here the walker is sent to
    the end of the corridor and back in one reply, arrives, turns round without
    asking, and comes back -- one prompt for two jobs.
    """
    adapter = _Answers("GO_TO_THE_END, COME_BACK")
    watch = RecordingDiagnostics()
    _result, env = _run(_spec(_Planning(), adapter), diagnostics=watch)

    kinds = [note["kind"] for note in watch.snapshot()["notes"]]
    assert "agent.next" in kinds, "the planned second job was never taken up"
    # One prompt started the plan. A second may follow once the last planned job
    # is under way -- that one asks for what comes after the plan, not for the
    # second job, which was taken up with no call.
    assert adapter.prompts[0] == "at 0" and len(adapter.prompts) <= 2, (
        f"the walker decided at {adapter.prompts}: the second job of its plan cost "
        "a model call"
    )
    # Six squares out and six back is the whole episode, less the frame the
    # decision took, so it ends one square from home.
    assert env.at["walker"] <= 1, (
        f"the walker ended at {env.at['walker']}: it went to the end and did not "
        "come back, so the planned second job was not carried out"
    )
    # What was chosen on the one reply, and what was taken up after it, by name.
    notes = watch.snapshot()["notes"]
    chosen = [
        str(n["fields"].get("action_name"))
        for n in notes
        if n["kind"] == "agent.action"
    ]
    taken = [
        str(n["fields"].get("action_name")) for n in notes if n["kind"] == "agent.next"
    ]
    # A later decision (the ask-ahead for what follows the plan) may add to
    # ``chosen``; the first choice and the one taken up are the plan.
    assert chosen[:1] == ["GO_TO_THE_END"] and taken == ["COME_BACK"], (
        f"chosen {chosen}, then taken up {taken}: not the plan in the order written"
    )


def test_a_message_interrupts_a_seat_that_is_doing_something_without_stopping_it() -> (
    None
):
    """A seat half way down the corridor is asked again, and keeps walking meanwhile.

    Somebody who types "stop" must be read at once and not when the current
    errand is over. The walker here is sent down the corridor on a cadence longer
    than the episode; a message arrives while it walks; it is asked again, and the
    choice it holds runs through the call, so it does not stand.
    """

    class _Slow(_Walker):
        decides_every = 1000

    adapter = _Answers("GO_TO_THE_END")
    spec = _spec(_Slow(), adapter)
    gateway = Gateway()
    watch = RecordingDiagnostics()
    episode = build_agent_episode(
        spec,
        store=InMemoryStore(),
        new_context=_Factory(),
        new_decision_id=lambda: gateway.new_id("decision"),
        new_generation_id=lambda: gateway.new_id("generation"),
        now=gateway.clock,
        interaction_id=gateway.new_id("interaction"),
        episode_id=gateway.new_id("episode"),
        diagnostics=watch,
    )
    corridor = cast("_Corridor", episode._env)  # pyright: ignore[reportPrivateUsage]

    async def play() -> None:
        running = asyncio.ensure_future(episode.run())
        for _ in range(60):
            await asyncio.sleep(0)
            if adapter.prompts and corridor.at["walker"] >= 2:
                break
        assert corridor.at["walker"] >= 2, "the walker never set off"
        episode.post_message(sender="person", text="are you there?")
        await running

    asyncio.run(play())
    heard = [n for n in watch.snapshot()["notes"] if n["kind"] == "agent.heard"]
    assert heard and heard[0]["fields"].get("woke") is True, (
        "a message did not wake a seat that was walking"
    )
    assert len(adapter.prompts) == 2, (
        f"the seat decided {len(adapter.prompts)} times: a message must ask a "
        "walking seat again, once"
    )
    assert corridor.at["walker"] == corridor.LENGTH, (
        f"the walker stopped at {corridor.at['walker']}: being asked must not "
        "stop the choice it holds"
    )


def test_a_message_during_a_call_queues_one_that_reads_it_right_after() -> None:
    """The call in flight is never withdrawn; the one that reads the message follows.

    The adapter here answers the first call only when released; a message
    arrives while it hangs; the call is not cancelled, and the frame after it
    returns starts a call whose prompt carries the message.
    """

    class _Slow(_Walker):
        decides_every = 1000

        def get_prompt(
            self,
            env: Any,
            agent_id: str,
            history: History,
            chat: Transcript,
            thoughts: Thoughts,
        ) -> str:
            heard = " ".join(message.text for message in chat.last(len(chat)))
            return f"at {cast('_Corridor', env).at[agent_id]} heard [{heard}]"

    class _Hangs(_Answers):
        def __init__(self) -> None:
            super().__init__("GO_TO_THE_END")
            self.cancelled = 0
            self.release = asyncio.Event()

        async def __call__(self, call: ModelCall) -> ModelCompletion:
            if not self.prompts:
                try:
                    await self.release.wait()
                except asyncio.CancelledError:
                    self.cancelled += 1
                    raise
            return await super().__call__(call)

    adapter = _Hangs()
    # The frames take real time, so the episode outlasts the hung call.
    spec = _spec(_Slow(), adapter, fps=40)
    gateway = Gateway()
    watch = RecordingDiagnostics()
    episode = build_agent_episode(
        spec,
        store=InMemoryStore(),
        new_context=_Factory(),
        new_decision_id=lambda: gateway.new_id("decision"),
        new_generation_id=lambda: gateway.new_id("generation"),
        now=gateway.clock,
        interaction_id=gateway.new_id("interaction"),
        episode_id=gateway.new_id("episode"),
        diagnostics=watch,
    )
    corridor = cast("_Corridor", episode._env)  # pyright: ignore[reportPrivateUsage]

    async def play() -> None:
        running = asyncio.ensure_future(episode.run())
        for _ in range(60):
            await asyncio.sleep(0.005)
            if any(note["kind"] == "model.call" for note in watch.snapshot()["notes"]):
                break
        episode.post_message(sender="person", text="go on then")
        await asyncio.sleep(0.05)
        assert adapter.cancelled == 0 and not adapter.prompts, (
            "the call in flight was withdrawn: nothing may withdraw one"
        )
        adapter.release.set()
        await running

    asyncio.run(play())
    assert len(adapter.prompts) == 2 and "heard [go on then]" in adapter.prompts[1], (
        f"the seat was asked {adapter.prompts}: the call after the one in flight "
        "must read the message"
    )
    turns = [
        note for note in watch.snapshot()["notes"] if note["kind"] == "agent.action"
    ]
    assert len(turns) == 2, f"{len(turns)} decisions landed, not two"
    assert corridor.at["walker"] == corridor.LENGTH, (
        f"the walker stopped at {corridor.at['walker']}"
    )


def test_the_next_choice_is_asked_for_while_the_last_one_still_runs() -> None:
    """The answer is there when the choice is over, and applied with no wait.

    Every goal that ended used to cost the seat a wait for the model, standing:
    profiled at three seconds a call, thirty of a forty-five second round. The
    walker here is sent to the end of the corridor; while it walks, the model is
    asked what comes after, answers "come back", and the walker turns round on the
    frame it arrives -- two prompts, no standing.
    """
    adapter = _Answers("GO_TO_THE_END", "COME_BACK")
    watch = RecordingDiagnostics()
    _result, env = _run(_spec(_Finishing(), adapter), diagnostics=watch)

    kinds = [note["kind"] for note in watch.snapshot()["notes"]]
    assert "agent.ahead" in kinds, "nothing was asked for ahead of the choice ending"
    # The ask for what follows came while the walker was still walking out, not
    # when it arrived: "at 1", the frame after the first decision landed. The
    # third prompt is the same again for what follows coming back.
    assert adapter.prompts[:2] == ["at 0", "at 1"], (
        f"the walker decided at {adapter.prompts}: the next choice was not asked "
        "for while the last one still ran"
    )
    assert env.at["walker"] <= 1, (
        f"the walker ended at {env.at['walker']}: it stood at the end waiting for a "
        "decision that should already have been held"
    )


def test_the_clock_re_asks_an_idle_seat_and_leaves_a_moving_one_alone() -> None:
    """For a seat that watches its choices, the cadence is a stall-breaker.

    Read as a timer over a moving seat, a one-second cadence replaced the plan in
    hand every second; with no clock at all, a seat that chose to stand by was
    never asked again and the kitchen stalled. So the clock asks only a seat that
    is standing idle. The walker walks six frames on a cadence of two and is not
    asked on the way; a stander on the same cadence is asked again and again.
    """

    class _Ticking(_Finishing):
        decides_every = 2

    adapter = _Answers("GO_TO_THE_END")
    _result, _env = _run(_spec(_Ticking(), adapter))
    on_the_way = [
        one for one in adapter.prompts if one in ("at 2", "at 3", "at 4", "at 5")
    ]
    assert not on_the_way, (
        f"the clock asked a walking seat at {on_the_way}: its plan was thrown away"
    )

    stander = _Answers("STAND_BY")
    _result, _env = _run(_spec(_Ticking(), stander))
    assert len(stander.prompts) >= 3, (
        f"a seat standing by was asked {len(stander.prompts)} times on a cadence of "
        "two frames: the stall-breaker is not breaking stalls"
    )


def test_two_seats_of_one_agent_are_not_re_asked_on_the_same_frame() -> None:
    """The clock of a second seat stands half a cadence from the first, first ask too.

    Two seats with one clock were asked on the same frame, read the same kitchen,
    and answered the same: both chefs took the plate, then both went back to the
    pot, four times in a round. The second seat's clock is spread across the
    cadence, so it is asked after the first has chosen and can read the choice.
    """

    class _Standing(_Walker):
        """A seat whose choice never ends: standing by is idle, not finished."""

        decides_every = 4
        plans_ahead = False

        def still_doing(self, env: Any, agent_id: str, chosen: int | None) -> bool:
            # No choice yet reads as finished, as the shipped chef's does: it
            # must not wake the seat before its first ask.
            return chosen is not None

        def get_prompt(
            self,
            env: Any,
            agent_id: str,
            history: History,
            chat: Transcript,
            thoughts: Thoughts,
        ) -> str:
            return f"frame {cast('_Corridor', env)._t}"  # pyright: ignore[reportPrivateUsage]

    first, second = _Answers("STAND_BY"), _Answers("STAND_BY")
    spec = _spec(_Standing(), first)
    twice = replace(
        spec,
        seats=(
            spec.seats[0],
            replace(
                spec.seats[0],
                adapter=second,
                agent_id="person",
                seat_key="person",
                actor_id="actor_" + _UUID.format(0x911),
            ),
        ),
        humans=(),
    )
    _run(twice)
    asked_first = [int(one.split()[1]) for one in first.prompts]
    asked_second = [int(one.split()[1]) for one in second.prompts]
    assert len(asked_first) >= 3 and len(asked_second) >= 3, (asked_first, asked_second)
    assert asked_first[0] < asked_second[0], (
        f"the second seat was first asked at {asked_second[0]}, not after the first "
        f"seat's ask at {asked_first[0]}"
    )
    assert all((a - b) % 4 == 2 for a in asked_first[1:] for b in asked_second[1:]), (
        f"the second seat's clock is not half a cadence from the first: "
        f"{asked_first} against {asked_second}"
    )
