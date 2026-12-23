"""Define a whole study: the ordered activities a participant walks through.

This is the study author's surface. A study is a list of steps in the order the
participant meets them -- a consent form, a survey, the game, another survey, a
debrief -- and the game is one step among the others, not the thing everything
else is arranged around.

    study = Study(
        Form("consent", Choice("agree", "Do you consent to take part?", YES_NO)),
        Form("pre", Likert("mood", "How do you feel right now?", scale=5)),
        Game("play"),
        Form("post", Likert("teamwork", "How well did you work together?", 7)),
        Page("debrief", "# Thank you\\n\\nYou have finished the study."),
    )

The builders return the frozen API-17 records (``FormSpec``, ``ContentSpec``), so
what an author writes here is what the contract validates and what the ledger
records. They exist because writing those records by hand is a lot of ceremony
for "ask one question", and ceremony in the author's way is how studies end up
copied from a demo instead of written.

A ``Comparison`` (``mug.authoring``) is a step too, written directly in the list.
It asks the participant about runs they made earlier in the same study, so each
option names one of the study's own game activities:

    study = Study(
        Game("practice"),
        Game("play"),
        Comparison(
            key="which-was-better",
            ask="Which round went better?",
            options={"Practice": "practice", "Real round": "play"},
        ),
    )

The author's labels are for their own analysis and the participant never sees
them; the platform shows the two runs blinded, in an order it randomizes and
commits to (see ``mug.participant_comparison``).

A comparison may also be about model outputs rather than runs. Each option then
names one of the generations the study recorded before its participants arrived,
and the participant reads the two answers with no provider contacted and no
provider named:

    Comparison(
        key="which-answer",
        ask="Which answer is better?",
        of="model_output",
        options={"Warm": "warm-answer", "Dry": "dry-answer"},
    )

The generations themselves are the deployment's own, because a study can not
import a vendor: ``build_study_app(..., generate=GenerationSet(...))`` records
them once (see ``mug.agents.generation``).

A study that manipulates something writes the manipulation where it takes effect,
and the platform assigns, balances, and records it (see ``mug.visits.design``):

    difficulty = Treatment("difficulty", {"easy": easy_spec, "hard": hard_spec})

    study = Study(
        Page("intro", difficulty.map({"easy": "Take your time.",
                                      "hard": "You have 30 seconds."})),
        Game("play", difficulty),
    )
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Annotated, Any, Literal, cast

from pydantic import Field

from mug.authoring import Comparison
from mug.content import order as ordering
from mug.content.assets import Asset, package_asset, resolve_sheets
from mug.content.players import Human, Lobby, Model, Seating
from mug.content.types import ContentBody, ContentSpec, FormField, FormSpec
from mug.conversation.workspace import Document
from mug.game.environments import Derived, EnvFactory, as_factory, derive
from mug.game.frames import frame_scene, paint_frame
from mug.interactions.monitoring import Screen
from mug.kernel._base import KernelModel
from mug.visits.design import (
    Assign,
    Design,
    Order,
    Placement,
    Scope,
    Treatment,
    Unit,
    placed,
)
from mug.visits.eligibility import EligibilityRule, rule_name
from mug.visits.state import State, declared
from mug.visits.types import FieldRef

AuthoringKey = Annotated[
    str, Field(pattern=r"^[a-z][a-z0-9]*(?:[-_.][a-z0-9]+)*$", max_length=128)
]
ActivityKind = Literal["form", "content", "game", "chat", "workspace", "comparison"]

# Where a game activity's environment steps. Two words, because there are two places
# it can: the server the study runs on, or the participant's own browser.
#
# It is written rather than derived, and it stays on the activity rather than moving to
# the application, because it is a study decision the participant feels. A browser run
# is a Python runtime downloaded before the first round, and it changes what
# verification means -- the server re-executes the reported run instead of recording it
# as it is stepped. So it is never acquired silently.
Execution = Literal["server", "browser"]

# How each execution is said in a message an author reads. "in the server" is not
# English, and a refusal an author has to translate is a worse refusal.
WHERE: Mapping[str, str] = {
    "server": "on the server",
    "browser": "in the participant's browser",
}


class Activity(KernelModel):
    """One authored study step: a key, a kind, and the content it presents.

    A comparison activity holds no content here: what it presents is the runs the
    participant made earlier in this visit, which exist only once they play. The
    study keeps the author's ``Comparison`` beside the activities and the mount
    resolves it per participant.
    """

    key: AuthoringKey
    kind: ActivityKind
    form: FormSpec | None = None
    content: ContentSpec | None = None


# -- the fields a form asks -----------------------------------------------------


def Choice(
    key: str, label: str, options: Sequence[str], *, required: bool = True
) -> FormField:
    """Ask the participant to pick one of the named options."""
    return FormField(
        field_key=key,
        kind="choice",
        label=label,
        required=required,
        options=list(options),
    )


def Likert(key: str, label: str, scale: int = 5, *, required: bool = True) -> FormField:
    """Ask the participant to rate something from one to ``scale``."""
    return FormField(
        field_key=key, kind="likert", label=label, required=required, scale=scale
    )


def Text(key: str, label: str, *, required: bool = False) -> FormField:
    """Ask the participant to write something. Optional unless you say otherwise."""
    return FormField(field_key=key, kind="text", label=label, required=required)


# -- the steps a study is made of -----------------------------------------------


@dataclass(frozen=True)
class Step:
    """One step of a study: the activity it records and any runtime it needs.

    ``content`` is set instead of ``activity.content`` when the page a participant
    reads depends on their condition: it holds one written page per level, and the
    platform picks the one their assignment names.
    """

    activity: Activity
    game: Any = None
    # Whether a game activity records the observation of each frame.
    record_observations: bool = False
    comparison: Comparison | None = None
    content: Placement | None = None
    rounds: Rounds | None = None
    # What this activity plays, and everything read off it. Set when the study named
    # its own environment rather than leaving the application to mount one.
    plays: GameActivity | None = None
    # The conversation this activity **is**, when it is one. Distinct from ``chat``,
    # which is a conversation beside a game: this is the whole activity.
    talk: Conversation | None = None
    # What the participant reads beside the game while they play it: the controls,
    # which chef is theirs, what a delivered dish is worth. It is written material
    # like any page, so it is markdown and it may name the study's own pictures.
    caption: str | None = None
    # How large the picture this game draws is, in pixels.
    size: tuple[int, int] | None = None
    # The conversation this activity also carries, when it carries one, as the
    # author wrote it. What it compiles to lives well above the written study, so
    # what is held here is ``Chat(...)`` and never the runtime's own specification.
    chat: Conversation | None = None
    # Who is in this activity's environment, when the study says: one map from the
    # environment's own agent to the ``Human`` / ``Model`` / ``Bot`` that plays it.
    # Opaque here for the same reason the game specification is -- what a seat needs
    # to run lives well above the study.
    seats: Any = None
    # The pictures a multi-seat game declares. A single-seat game carries its own
    # on ``plays``; a multi-seat one has no ``plays``, and what it declared used
    # to be dropped with nothing said.
    assets: tuple[Asset, ...] = ()

    def field(self, field_key: str) -> FieldRef:
        """Return a pointer to one of this form's fields.

        It is what ``Assign.stratified(by=...)`` names, so a study writes
        ``Assign.stratified(by=pre.field("handedness"))`` rather than repeating the
        two keys as strings.
        """
        return FieldRef(activity_key=self.activity.key, field_key=field_key)


def Form(key: str, *fields: FormField, version: int = 1) -> Step:
    """Ask the participant a set of questions before they may continue."""
    if not fields:
        raise ValueError(f"the form {key!r} asks nothing")
    return Step(
        Activity(
            key=key,
            kind="form",
            form=FormSpec(form_key=key, fields=list(fields), version=version),
        )
    )


def _page(key: str, markdown: str, version: int) -> ContentSpec:
    """Build one written page."""
    return ContentSpec(
        content_key=key,
        body=ContentBody(
            origin="author",
            source="inline",
            format="markdown",
            executable=False,
            text=markdown,
        ),
        response_required=False,
        version=version,
    )


def Page(key: str, markdown: Any, *, version: int = 1) -> Step:
    """Show the participant something to read: instructions, a debrief, a notice.

    ``markdown`` is usually the text. It may instead be a treatment placed here --
    ``Page("intro", difficulty.map({"easy": ..., "hard": ...}))`` -- and then the
    participant reads the page their assigned level names.
    """
    placement = placed(markdown)
    if placement is None:
        return Step(
            Activity(key=key, kind="content", content=_page(key, markdown, version))
        )
    return Step(
        Activity(key=key, kind="content"),
        content=Placement(
            treatment=placement.treatment,
            values={
                level: _page(key, placement.value_for(level), version)
                for level in placement.treatment.level_keys
            },
        ),
    )


@dataclass(frozen=True)
class Rounds:
    """How many times one game activity is played, and what sits between rounds.

    ``count`` is the episode limit: the activity ends after that many rounds
    whatever the environment does. ``between`` is the screen a participant reads
    between them -- the interval, where they rest, read their score, or simply
    press on when they are ready.
    """

    count: int = 1
    between: str | None = None

    def __post_init__(self) -> None:
        if self.count < 1:
            raise ValueError("a game activity plays at least one round")


@dataclass(frozen=True)
class GameActivity:
    """One game activity's whole play: what it runs, where, and who is in it.

    An author writes none of this directly. It is what ``Game`` holds once it has read
    the environment the study named -- the agents, the action set, the frame rate, the
    episode bound, the drawing, and the packages a browser must install are all on
    ``found``. So a mount is chosen from what the study said and what its environment
    is, rather than from a keyword the author had to pick.
    """

    key: str
    env: EnvFactory
    found: Derived
    runs: Execution
    seats: Seating | None = None
    keys: Mapping[str, int] | None = None
    held_actions: bool | None = None
    default_action: int | None = None
    fps: int | None = None
    render: Any = None
    scene: Any = None
    hud: Any = None
    assets: tuple[Asset, ...] = ()
    episodes: int = 1
    between: str | None = None
    caption: str | None = None
    size: tuple[int, int] | None = None
    chat: Conversation | None = None
    lobby: Lobby | None = None
    start_button: bool = False
    controls: Any = None
    packages: tuple[str, ...] = ()

    @property
    def rate(self) -> int | None:
        """Return the frame rate to play at, or ``None`` for the mount's own default.

        The study's ``fps=`` outranks the environment, because how fast a person plays
        is a study decision: the same environment is a training task at one rate and an
        experiment at another. With none written, the environment's declared
        ``render_fps`` stands.
        """
        if self.fps is not None:
            return self.fps
        return self.found.fps

    @property
    def people(self) -> int:
        """Count the seats a person plays."""
        return sum(1 for seat in (self.seats or {}).values() if isinstance(seat, Human))

    @property
    def models(self) -> int:
        """Count the seats a model plays."""
        return sum(1 for seat in (self.seats or {}).values() if isinstance(seat, Model))

    @property
    def bindings(self) -> Mapping[str, int]:
        """Return the key bindings this activity plays with, written or read.

        A study's own ``keys=`` wins, because a study that writes them has said the
        environment's are not the ones it wants. With none, the environment's own
        ``get_keys_to_action`` bindings are used, and with neither there are none --
        which only a game with no person in it may have.
        """
        return self.keys or self.found.keys or {}

    @property
    def held(self) -> bool:
        """Say whether a bound key acts on every frame it is down.

        A study that binds its own keys says this itself, because a grid and a court
        want opposite answers. A study that takes the environment's bindings takes
        ``True`` with them: the ``gymnasium.utils.play`` convention those come from is
        a map from the keys **held** on a frame to the action for that frame.
        """
        if self.held_actions is not None:
            return self.held_actions
        return self.keys is None and self.found.keys is not None

    @property
    def idle_action(self) -> int:
        """Return what a frame with no bound key takes."""
        if self.default_action is not None:
            return self.default_action
        if self.keys is None and self.found.default_action is not None:
            return self.found.default_action
        return 0


def Game(
    key: str,
    env: Any = None,
    *,
    client_side: bool = False,
    seats: Any = None,
    keys: Mapping[str, int] | None = None,
    held_actions: bool | None = None,
    default_action: int | None = None,
    controls: Any = None,
    fps: int | None = None,
    render: Any = None,
    scene: Any = None,
    hud: Any = None,
    assets: Sequence[Asset] = (),
    packages: Sequence[str] = (),
    episodes: int = 1,
    between: str | None = None,
    caption: str | None = None,
    size: tuple[int, int] | None = None,
    chat: Any = None,
    lobby: Lobby | None = None,
    record_observations: bool = False,
    start_button: bool = False,
) -> Step:
    """Play a game. This is one activity of a study.

    The smallest game is ``Game("play", "CartPole-v1", seats={"agent": Human()})``
    with ``keys`` and ``render`` added. The arguments are:

    ``key``
        The name of this activity in the recorded data.
    ``env``
        The environment. Write a Gymnasium id (``"MountainCar-v0"``), an
        environment class, or a function of your own that takes no arguments and
        returns the environment. Gymnasium and PettingZoo (``ParallelEnv`` and
        ``AECEnv``) environments are accepted. MUG builds a new environment for
        each participant and reads the agents, the actions, the frame rate, and
        the episode length from it.
    ``client_side``
        ``True`` to step the environment in the browser of the participant.
        Without it, the environment steps on the server.
    ``seats``
        Who plays each agent of the environment. It is a dictionary from the
        agent name of the environment to ``Human()``, ``Bot(...)``, or
        ``Model(...)``: ``seats={"car": Human(), "light": Model(controller)}``.
        A list is refused, because the order of a list does not say who plays
        which agent.
    ``keys``
        Which key gives which action: ``keys={"ArrowLeft": 0, "ArrowRight": 2}``.
        An environment that has ``get_keys_to_action`` supplies its own keys, and
        then you do not write ``keys``, ``held_actions``, or ``default_action``.
    ``held_actions``
        ``True`` if a key acts on each frame while it is down (a car, a court).
        ``False`` if a key acts one time for each press (a grid, a card game).
    ``default_action``
        The action of a frame on which no key is down.
    ``controls``
        A function of your own for a game that uses the mouse, or that has an
        action with more than one part. Write it in place of ``keys``. It gets
        the keys that are down and the mouse, and it returns the action of the
        frame: ``def controls(keys, mouse): return {"turn": mouse.dx * 0.002,
        "fire": mouse.left}``. ``keys`` is a set of key names (``"w"``, ``" "``,
        ``"ArrowLeft"``). ``mouse.dx`` and ``mouse.dy`` are how far the mouse
        moved since the last frame. ``mouse.left`` and ``mouse.right`` are true
        while the button is down, and for one frame after a quick click. The
        action is a number, a list, or a dictionary of plain values. The game
        takes the mouse when the participant clicks on it, or on "Play".
        The game must have ``client_side=True``.
    ``fps``
        The number of frames in one second. Without it, the ``render_fps`` of the
        environment is used.
    ``render``
        A function ``render(surface, step)`` that draws one frame. Without it,
        MUG shows the frames that the environment draws itself, if the
        environment is made with ``render_mode="rgb_array"`` (a Gymnasium id is)
        and the game runs on the server.
    ``scene``
        A function of the environment that returns the data ``render`` needs and
        the observation does not hold. MUG calls it one time for each frame and
        records the result. ``render`` reads it from ``step.info["scene"]``.
    ``hud``
        A function of the step that returns one line of text, such as the score.
        MUG draws the line on the game and records it.
    ``assets``
        The pictures that this activity draws. The participant downloads them
        immediately before this activity.
    ``episodes``
        The number of rounds. Each round is recorded as its own episode.
    ``between``
        The text that the participant reads between two rounds.
    ``caption``
        Markdown text that the participant reads beside the game during play.
    ``size``
        The largest size of the picture in pixels: ``size=(600, 400)`` is the
        default. The picture becomes smaller when the window is too small.
    ``chat``
        A ``Chat(...)`` that runs beside the game, so that the players can talk
        while they play. All rounds of one activity share one conversation. Two
        game activities that are given the same ``Chat`` object also share one.
    ``lobby``
        A ``Lobby(...)`` in which people choose their own team and give themselves
        a nickname before the match. Without it, MUG chooses the group. The game
        must have ``client_side=True`` and more than one person. With ``chat=``,
        people can also talk in the lobby.

    ``record_observations``
        ``True`` to record the observation of each frame, and the picture of
        each frame when the environment draws its own. By default MUG records
        the actions, the rewards, and the seed of each episode, and not the
        observations: an environment that gives the same result for the same
        seed can be played again from them. Set it to ``True`` for an
        environment that does not.

    ``packages``
        The package files (``.whl``) of an environment that the browser cannot
        get from PyPI: ``packages=["arena-0.1-py3-none-any.whl"]``. The study
        serves each file, and the browser installs it. The server must have the
        same package installed, because it plays each run again to check it.
    ``start_button``
        ``True`` to show a "Play" button when the game is ready. The round starts
        when the participant clicks it, with no countdown. It is for a browser
        game that one person plays: people who play together must start together.
    A study can hold more than one game activity, for example a practice round
    and then the real round.

    ``env`` can also be an older written specification. Do not use that form in
    a new study.
    """
    env = as_factory(env)
    seating = _seating(key, seats)
    talk = _talked(key, chat)
    _refuse_a_size_that_is_not_one(key, size)
    found = _read_environment(env, action_has_parts=controls is not None)
    if found is None:
        if lobby is not None:
            raise ValueError(
                f"the game {key!r} has a lobby. Write its environment as a class or "
                "a function, so that MUG can read its agents."
            )
        return Step(
            Activity(key=key, kind="game"),
            game=env,
            rounds=Rounds(count=episodes, between=between),
            caption=caption,
            size=size,
            chat=talk,
            seats=seating,
            assets=tuple(assets),
            record_observations=record_observations,
        )
    plays = GameActivity(
        key=key,
        env=cast("EnvFactory", env),
        found=found,
        runs="browser" if client_side else "server",
        seats=cast("Seating | None", seating),
        keys=keys,
        held_actions=held_actions,
        default_action=default_action,
        fps=fps,
        render=render,
        scene=scene,
        hud=hud,
        assets=(*assets, *(_package(one) for one in packages)),
        episodes=episodes,
        between=between,
        caption=caption,
        size=size,
        chat=talk,
        lobby=lobby,
        start_button=start_button,
        controls=controls,
        packages=tuple(Path(one).name for one in packages),
    )
    if _shows_own_frames(plays):
        plays = replace(plays, render=paint_frame, scene=frame_scene)
    _refuse_what_cannot_be_played(plays)
    return Step(
        Activity(key=key, kind="game"),
        rounds=Rounds(count=episodes, between=between),
        caption=caption,
        size=size,
        chat=talk,
        seats=seating,
        plays=plays,
        record_observations=record_observations,
    )


def _refuse_a_size_that_is_not_one(key: str, size: tuple[int, int] | None) -> None:
    """Refuse a picture size that describes no picture.

    It is refused while the author reads their own code rather than on the screen,
    where a nought or a negative number is a canvas of no height and a game nobody
    can see.
    """
    if size is None:
        return
    if len(size) != 2 or any(one <= 0 for one in size):
        raise ValueError(
            f"the game {key!r} says its picture is {size!r}. A size is a width and "
            "a height in pixels, both above nought: size=(225, 180)."
        )


def _no_settings() -> Mapping[str, Any]:
    """Return an empty, typed settings map for a conversation's default."""
    return {}


@dataclass(frozen=True)
class Conversation:
    """One conversation activity, as its author wrote it.

    An author writes ``Chat(...)`` and this is what it holds. It is the author's own
    words and nothing derived: the pinned build each model seat records, the actor it
    is recorded as, and the provider adapter it reaches are all computed where the
    conversation is mounted, because none of them is a study decision.
    """

    key: str
    speakers: tuple[Any, ...] = ()
    participants: int = 1
    greeting: str | None = None
    max_messages: int = 20
    placement: Literal["beside", "below", "drawer"] = "beside"
    elicit: Any = None
    watchers: str | None = None
    icons: Mapping[str, str] | None = None
    # What is worked on beside the talk. Only a ``Workspace`` has one.
    work: Any = None
    settings: Mapping[str, Any] = field(default_factory=_no_settings)


def Chat(
    key: str,
    *speakers: Any,
    participants: int = 1,
    greeting: str | None = None,
    max_messages: int = 20,
    placement: Literal["beside", "below", "drawer"] = "beside",
    elicit: Any = None,
    watchers: str | None = None,
    icons: Mapping[str, str] | None = None,
    **settings: Any,
) -> Step:
    """Hold a conversation. It is an activity of its own, not a game with no game.

    A study used to write ``Game("talk")`` and hand the application a conversation,
    which replaced the whole game hook. Three things were wrong with that at once: the
    study said "a game" where a conversation happens, the recorded activity kind said
    the participant played a game, and a study could hold a conversation **or** a game
    but never one of each.

    ``speakers`` are the models in the room, written exactly as a game activity's
    seating writes one: ``Chat("interview", Model(interviewer))``. A conversation with
    no model in it is a conversation between participants, which is what
    ``participants=2`` and no speaker means.

    ``participants`` is how many people share one room, so two people and one model is
    ``participants=2``. ``greeting`` is what the room opens with. ``max_messages``
    bounds it, so a participant who never leaves still reaches the next activity.
    ``elicit`` asks them to choose between candidate replies on the turns the study
    elicits, and the conversation goes on from the reply they chose.

    A conversation **beside a game** is written the same way and handed to the game
    (``Game(..., chat=Chat(...))``), because it happens there: the participants play
    and talk in one interaction. ``placement`` is where it sits against the game --
    ``beside`` it (the default), ``below`` it, or in a ``drawer`` that opens over it.
    It is a design variable rather than decoration, because a transcript below the
    fold is read less than one beside the canvas. An activity that is only a
    conversation ignores it, because there is nothing to place it against.

    ``watchers`` is for a participant who **watches** the game -- a study that seats
    models or bots in every agent and gives the person none. By default a watcher
    reads the conversation and cannot write into it: the screen shows no message
    box. Given a word -- ``watchers="supervisor"``, ``"stakeholder"``, ``"external
    viewer"`` -- a watcher may write, and that word is how the seats and the other
    participants are told who is speaking, so a model can weigh an instruction
    from outside the game as the study means it to.

    ``icons`` puts a picture beside a speaker's name. It maps what the screen
    calls a speaker -- the seat's own word (``"0"``, ``"1"``), or the word given
    to watchers -- to the name of a picture the study declares (``Image``), so a
    kitchen shows each chef's face by their lines: ``Chat("kitchen-talk",
    icons={"0": "blue-chef", "1": "green-chef"})``. A speaker the mapping does not
    name has no picture, and a picture the study does not declare is refused when
    the study is built. The picture is served by its own digest like every other,
    so nothing here is a path or an address.
    """
    return Step(
        Activity(key=key, kind="chat"),
        talk=Conversation(
            key=key,
            speakers=speakers,
            participants=participants,
            greeting=greeting,
            max_messages=max_messages,
            placement=placement,
            elicit=elicit,
            watchers=watchers,
            icons=None if icons is None else dict(icons),
            settings=settings,
        ),
    )


def Workspace(
    key: str,
    *speakers: Any,
    document: str = "",
    idle_after: float | None = None,
    greeting: str = "Hello. We can work on this document together.",
    max_messages: int = 40,
) -> Step:
    """Work with a model on one shared document. This is one activity of a study.

    The participant sees a conversation and a document. The participant and the
    model can both write messages and change the document:
    ``Workspace("plan", Model("llama3.2", prompt="Help to plan a trip."))``.

    ``key``
        The name of this activity in the recorded data.
    ``speakers``
        The models in the workspace, written as ``Model(...)``.
    ``document``
        The text that the document starts with.
    ``idle_after``
        A number of seconds. When the participant does nothing for this time,
        each model is asked one time if it wants to act. Without it, a model
        acts only after a message or a change to the document.
    ``greeting``
        The first message of the conversation. A workspace always has one,
        because a model must be shown one message or more before it acts.
    ``max_messages``
        The number of participant messages after which the activity ends.

    A model acts after each message and after each change that the participant
    makes to the document. It can write a message, change the document, or do
    nothing. ``mug.authoring.agents.WORKSPACE_REPLY`` is the reply shape that an
    ``LLMAgent`` with its own ``get_prompt`` must give to its model; the short
    form ``Model("name", prompt=...)`` adds it for you. In ``get_prompt``,
    ``env.text`` is the document and ``env.event`` is what happened last.

    Each version of the document is recorded with who made it.

    A workspace is an activity kind of its own (``"workspace"`` in the records).
    Its talk is a conversation like a ``Chat``, and the document is the shared
    work beside it (``mug.conversation.workspace``).
    """
    # shortcut: one participant for each workspace; share the work between
    # participants when a study needs two people in one workspace.
    return Step(
        Activity(key=key, kind="workspace"),
        talk=Conversation(
            key=key,
            speakers=speakers,
            greeting=greeting,
            max_messages=max_messages,
            work=Document(text=document, idle_after=idle_after),
        ),
    )


def _talked(key: str, chat: Any) -> Conversation | None:
    """Return the conversation an activity carries, from what the author wrote.

    An author writes ``Chat(...)``, which is a whole step, and hands it here. What
    is kept is the conversation inside it, because the step's activity is not this
    activity: this activity is the game, and the conversation happens in it.

    Anything else is refused by name. It used to be that the runtime's own
    ``ChatSpec`` was what this keyword took -- a dataclass of twenty fields, none of
    them a decision an author should be making -- and a study that passed the
    author's own ``Chat(...)`` instead got no conversation and no complaint.
    """
    if chat is None:
        return None
    if isinstance(chat, Step) and chat.talk is not None:
        if chat.talk.work is not None:
            raise ValueError(
                f"the game {key!r} was given a Workspace as its conversation. A "
                "workspace is an activity of its own: put it in the Study as a step."
            )
        return chat.talk
    if isinstance(chat, Conversation):
        return chat
    raise ValueError(
        f"the game {key!r} must say its conversation as the author's own: "
        f'Game(key, env, chat=Chat("talk")). It was given a '
        f"{type(chat).__name__}."
    )


def _read_environment(env: Any, *, action_has_parts: bool = False) -> Derived | None:
    """Read the environment a study named, or answer None for what is not one.

    Two things reach here, and they are told apart by whether they can be **called**.
    An environment is something that builds one and takes no arguments, so it is
    callable; a written specification and a treatment over written specifications are
    values, so they are not. Nothing that has ever been passed as a specification is
    callable, and nothing that builds an environment is not, so the question has one
    answer for each.

    A **name** is neither, and is sent to be refused rather than read as a
    specification: a registered id is what an author who has read the older
    documentation writes, so they are told what to write instead of being left with a
    failure much further on.
    """
    if env is None or (not callable(env) and not isinstance(env, str)):
        return None
    return derive(cast("EnvFactory", env), action_has_parts=action_has_parts)


def _seating(key: str, seats: Any) -> dict[Any, Any] | None:
    """Return the activity's seating, refusing anything that does not name agents.

    A sequence of players is refused rather than accepted positionally: the point
    of the map is that the environment agent each player takes is stated, and a
    list states it only by accident of order.
    """
    if seats is None:
        return None
    if not isinstance(seats, Mapping):
        raise ValueError(
            f"the game {key!r} must say which agent each player takes: "
            'Game(key, env, seats={"car": Human(), "traffic-light": Model(x)})'
        )
    written = cast("Mapping[Any, Any]", seats)
    if not written:
        raise ValueError(f"the game {key!r} names a seating with nobody in it")
    for agent, player in written.items():
        if getattr(player, "tools", ()):
            # shortcut: tools run in a conversation only; give them to a game
            # seat when a study needs a model that uses tools while it plays.
            raise ValueError(
                f"the game {key!r} gives tools to the model at {agent!r}. A model "
                "uses tools in a Chat or a Workspace, and not in a game seat."
            )
    return dict(written)


# -- what a game activity is refused for ----------------------------------------


def _refuse_what_cannot_be_played(plays: GameActivity) -> None:
    """Refuse a game activity that cannot be played as it is written.

    Every one of these is silent today: the study builds, the participant arrives, and
    the fault reads as the platform failing. They are asked here, where the author is
    still reading their own code, and each is asked of the environment rather than of
    something the author had to declare -- which is what reading the environment buys.
    """
    _refuse_an_execution_it_cannot_run(plays)
    _refuse_a_start_button_it_cannot_show(plays)
    _refuse_a_lobby_it_cannot_open(plays)
    _refuse_a_model_beside_a_peer_game(plays)
    _refuse_an_unknown_agent(plays)
    _refuse_rounds_that_cannot_loop(plays)
    _refuse_a_model_that_cannot_reach_a_provider(plays)
    _refuse_controls_it_cannot_use(plays)
    _refuse_a_person_with_no_keys(plays)
    _refuse_keys_that_do_not_say_how_they_act(plays)
    _refuse_a_game_nobody_can_see(plays)
    _refuse_a_scene_with_no_reader(plays)


def _refuse_an_execution_it_cannot_run(plays: GameActivity) -> None:
    """Refuse a browser run the environment's own packages cannot support.

    The reasons come from the environment: study code a browser cannot import,
    compiled code with no wheel for the browser runtime's platform, a distribution
    that is not installed at all. Today this is a download that fails in front of a
    participant.
    """
    if plays.runs == "browser" and plays.found.blocks:
        raise ValueError(
            f"the game {plays.key!r} cannot run in a browser: {plays.found.blocks[0]}"
        )


def _refuse_a_start_button_it_cannot_show(plays: GameActivity) -> None:
    """Refuse a "Play" button where a click cannot start the round."""
    if not plays.start_button:
        return
    if plays.people > 1:
        raise ValueError(
            f"the game {plays.key!r} has start_button=True and seats {plays.people} "
            "people. People who play together must start together, so one click "
            "cannot start the round. Take start_button out."
        )
    if plays.runs != "browser":
        # shortcut: a server game starts its loop on a timer; add a start
        # command when a server game needs the button.
        raise ValueError(
            f"the game {plays.key!r} has start_button=True and runs on the server. "
            "The button is for a browser game for now (client_side=True)."
        )


def _refuse_a_lobby_it_cannot_open(plays: GameActivity) -> None:
    """Refuse a lobby whose teams are not the people of the game."""
    lobby = plays.lobby
    if lobby is None:
        return
    if plays.runs != "browser" or plays.people < 2:
        # shortcut: only the browser peer game has a lobby; add it to the seats of a
        # server game when a study needs one there.
        raise ValueError(
            f"the game {plays.key!r} has a lobby. A lobby is for a game that two "
            "people or more play in their browsers for now (client_side=True)."
        )
    people = [one for one, seat in (plays.seats or {}).items() if seat == Human()]
    listed = [agent for team in lobby.teams.values() for agent in team]
    if sorted(map(str, listed)) != sorted(map(str, people)):
        raise ValueError(
            f"the lobby of the game {plays.key!r} must name each person's agent one "
            f"time. The game seats {people}, and the teams name {listed}"
        )
    if not all(lobby.teams.values()):
        raise ValueError(f"the lobby of the game {plays.key!r} has an empty team")
    if lobby.team_chat and plays.chat is None:
        raise ValueError(
            f"the lobby of the game {plays.key!r} has team_chat=True and the game has "
            'no conversation. Add chat=Chat("talk").'
        )


def _refuse_a_model_beside_a_peer_game(plays: GameActivity) -> None:
    """Refuse a model that talks beside a game of several browsers."""
    if plays.runs != "browser" or plays.people < 2 or plays.chat is None:
        return
    if plays.chat.speakers:
        # shortcut: people only; each person's connection would ask the model, so give
        # the group one asker when a study needs a model here.
        raise ValueError(
            f"the game {plays.key!r} is played in several browsers, and its "
            "conversation is for the people only. Take the model out of the Chat, or "
            "run the game on the server."
        )


def _refuse_an_unknown_agent(plays: GameActivity) -> None:
    """Refuse a seating that names an agent the environment does not have.

    The agents are read off the environment, so this needs nothing from the author. A
    mistyped seat survives the build today and raises ``KeyError`` on the first frame
    of a participant's run.
    """
    if plays.seats is None:
        return
    unknown = sorted(str(one) for one in set(plays.seats) - set(plays.found.agents))
    if unknown:
        has = ", ".join(repr(one) for one in plays.found.agents)
        raise ValueError(
            f"the game {plays.key!r} seats {', '.join(unknown)}, which its environment "
            f"does not have; its agents are: {has}"
        )


def _refuse_rounds_that_cannot_loop(plays: GameActivity) -> None:
    """Refuse rounds the execution plays once and says nothing about.

    A browser run is written by the client and reported once, so ``episodes=5`` would
    play **one** round and move on. That is the worst kind of fault: the author said
    what they wanted, the platform read it, and nothing in the records would say it had
    been dropped.
    """
    if plays.episodes > 1 and plays.runs != "server":
        raise ValueError(
            f"the game {plays.key!r} asks for {plays.episodes} rounds, and a browser "
            "run plays one: the client writes the whole episode and reports it once. "
            f"Write {plays.episodes} game activities, or run it on the server."
        )


def _refuse_a_model_that_cannot_reach_a_provider(plays: GameActivity) -> None:
    """Refuse a model seat in an execution that has no way to reach a provider.

    A participant's browser holds no credential and must never be given one, so a
    model seat needs the server in the loop. An exported network is a different kind
    of seat (``Bot``) and runs in either place.
    """
    if plays.seats is None or plays.runs == "server":
        return
    models = sorted(
        str(one) for one, seat in plays.seats.items() if isinstance(seat, Model)
    )
    if models:
        raise ValueError(
            f"the game {plays.key!r} gives {', '.join(models)} to a model, and a "
            "browser run cannot reach a provider: a credential must not travel to a "
            "participant's browser. Run it on the server, or seat an exported network "
            "with Bot(...)."
        )


def _package(path: str) -> Asset:
    """Return the asset that serves one package file."""
    if not path.endswith(".whl"):
        raise ValueError(f"the package {path!r} is not a package file (.whl)")
    return Asset(name=package_asset(path), path=path, media_type="application/zip")


def _refuse_controls_it_cannot_use(plays: GameActivity) -> None:
    """Refuse a ``controls`` function where the platform cannot call it."""
    if plays.controls is None:
        return
    if plays.keys is not None:
        raise ValueError(
            f"the game {plays.key!r} has controls= and keys=. Write one of them: "
            "controls= reads the keys itself."
        )
    if plays.runs != "browser":
        # shortcut: the server path sends key names only; add the mouse to its
        # input message when a server game needs controls=.
        raise ValueError(
            f"the game {plays.key!r} has controls=, and that works only in a game "
            "that runs in the browser. Add client_side=True."
        )


def _refuse_a_person_with_no_keys(plays: GameActivity) -> None:
    """Refuse a person at a keyboard that is bound to nothing.

    Neither environment API says which key is which action, and the
    ``gymnasium.utils.play`` convention is the only place one is ever declared. An
    environment that declares none and a study that writes none leaves a participant
    pressing keys that do nothing.
    """
    if plays.bindings or not plays.people or plays.controls is not None:
        return
    space = next(iter(plays.found.actions.values()), "unknown")
    # shortcut: the example names two keys whatever the space is; the author
    # changes it. Write one key for each action if authors copy it unchanged.
    raise ValueError(
        f"the game {plays.key!r} seats a person, and nothing says which key is which "
        "action: its environment declares no get_keys_to_action. Its action space "
        f"is {space}. Add these three arguments and change them to fit your game:\n\n"
        '    keys={"ArrowLeft": 0, "ArrowRight": 1},\n'
        "    held_actions=True,   # False if a key acts one time for each press\n"
        "    default_action=0,    # the action when no key is down\n"
    )


def _refuse_keys_that_do_not_say_how_they_act(plays: GameActivity) -> None:
    """Refuse a key binding that leaves how it acts, or what nothing does, unsaid.

    Both are refused rather than defaulted, and each for a failure that has happened
    here: held keys turned a 100 ms tap into three actions, and an action ``0`` that is
    "walk north" rather than "do nothing" makes a chef walk upward for a whole round
    with nothing in the records to say why.
    """
    if plays.keys is None:
        return
    if not plays.keys:
        raise ValueError(f"the game {plays.key!r} binds no keys, so it binds nothing")
    missing: list[str] = []
    if plays.held_actions is None:
        missing.append(
            "  held_actions=True if a bound key acts on every frame it is down (a "
            "court, a car),\n  held_actions=False if one press is worth one action "
            "however long it is held (a grid).\n  The two play completely "
            "differently, so neither is a safe guess."
        )
    if plays.default_action is None:
        missing.append(
            "  default_action= what a frame with no bound key takes. Action 0 is a "
            "no-op in\n  some environments and a move in others, so guessing it makes "
            "a chef walk\n  north for a whole round."
        )
    if missing:
        raise ValueError(
            f"the game {plays.key!r} binds keys and does not say how they act:\n"
            + "\n".join(missing)
        )


def _shows_own_frames(plays: GameActivity) -> bool:
    """Say whether this game shows the frames its environment draws.

    It does when a person plays, the study wrote no ``render`` and no ``scene``,
    and the environment returns a frame from ``render()``.
    """
    # shortcut: server runs only, because a browser must draw exactly the same
    # pixels as the server for the run to verify; add it when a study needs it.
    return (
        plays.people > 0
        and plays.render is None
        and plays.scene is None
        and plays.found.draws
        and plays.runs == "server"
    )


def _refuse_a_game_nobody_can_see(plays: GameActivity) -> None:
    """Refuse a game with a person in it and no picture to show them."""
    if plays.render is not None or not plays.people:
        return
    why = (
        "frames that the environment draws are shown only when the game runs on "
        "the server and has no scene= of its own"
        if plays.found.draws
        else f"the environment drew nothing ({plays.found.draw_blocked_by})"
    )
    raise ValueError(
        f"the game {plays.key!r} seats a person and has no picture it can show: "
        f'{why}. Make the environment with render_mode="rgb_array", or write '
        "render= to draw the game from what a step returns."
    )


def _refuse_a_scene_with_no_reader(plays: GameActivity) -> None:
    """Refuse a scene on an activity whose runtime carries no per-frame metrics.

    A turn-based episode records a move and the observations it produced, and nothing
    else: ``TurnState`` has no metrics field, and a turn-based game draws no picture on
    this platform at all. So a scene written here would be computed on every turn and
    read by nobody.

    It is refused rather than accepted, because a keyword that silently does nothing is
    the failure this platform keeps finding in itself: a field with no reader looks
    exactly like a field that works.
    """
    if plays.scene is None or not plays.found.takes_turns:
        return
    raise ValueError(
        f"the game {plays.key!r} writes scene= and takes turns, and a turn-based "
        "episode carries no per-frame metrics for a scene to ride in -- nothing would "
        "read it. Record what a turn produced in the environment's own observation."
    )


def _conversations(written: list[Step]) -> dict[str, str]:
    """Name the conversation each activity takes part in, by the author's own value.

    The author decides the scope by writing one value or two: the same
    conversation passed to two activities is one conversation that carries across
    them, and two written conversations are two. So the grouping is by **identity**
    and not by equality -- ``Chat(...)`` written twice makes two equal values that
    are meant to be two separate conversations.

    The name is the first activity that used it, never the object's address, which
    would differ between the process that published the study and the process that
    runs it.
    """
    named: dict[int, str] = {}
    conversations: dict[str, str] = {}
    for step in written:
        if step.chat is None:
            continue
        conversations[step.activity.key] = named.setdefault(
            id(step.chat), step.activity.key
        )
    return conversations


def _flat(steps: Sequence[Any]) -> tuple[list[Any], tuple[ordering.Shuffled, ...]]:
    """Return the steps with the wrappers opened, and what each Shuffle orders."""
    flat: list[Any] = []
    shuffles: list[ordering.Shuffled] = []
    for step in steps:
        if isinstance(step, ordering.Sequence):
            flat.extend(step.steps)
        elif isinstance(step, ordering.Shuffle):
            items = tuple(
                tuple(_as_step(one).activity.key for one in item.steps)
                for item in step.items
            )
            flat.extend(one for item in step.items for one in item.steps)
            shuffles.append(ordering.shuffled(step, items))
        else:
            flat.append(step)
    return flat, tuple(shuffles)


def _as_step(step: Step | Comparison) -> Step:
    """Read one written step, turning an author's comparison into its activity."""
    if isinstance(step, Comparison):
        return Step(Activity(key=step.key, kind="comparison"), comparison=step)
    return step


def _gathered_assets(
    study_wide: Sequence[Asset], written: Sequence[Step]
) -> tuple[Asset, ...]:
    """Gather every picture the study serves, refusing one name that means two files.

    Two activities may declare the same sheet -- a practice round and a real one draw
    the same kitchen -- and it is read and served once. What is refused is one **name**
    standing for two different files, which would make a drawing paint whichever
    happened to be staged last. The message names both places, because an author whose
    two sheets are both called ``terrain`` has to be told which two.

    The order is the study's own pictures first and then each activity's in the order
    they are written, so one study always gathers to one list -- and therefore to one
    study version.
    """
    where: dict[str, tuple[str, str]] = {}
    gathered: list[Asset] = []
    sources: list[tuple[str, Sequence[Asset]]] = [("the study", study_wide)]
    sources += [
        (f"the game {step.plays.key!r}", step.plays.assets)
        for step in written
        if step.plays is not None
    ]
    sources += [
        (f"the game {step.activity.key!r}", step.assets)
        for step in written
        if step.plays is None and step.assets
    ]
    for source, assets in sources:
        for asset in assets:
            held = where.get(asset.name)
            if held is None:
                where[asset.name] = (source, asset.path)
                gathered.append(asset)
                continue
            if held[1] != asset.path:
                raise ValueError(
                    f"the picture {asset.name!r} is declared by {held[0]} as "
                    f"{held[1]!r} and by {source} as {asset.path!r}; one study serves "
                    "each picture by one name, so rename one of them"
                )
    return tuple(gathered)


def _icons_are_declared(chats: Mapping[str, Any], assets: Sequence[Asset]) -> None:
    """Refuse a chat icon that names a picture the study does not declare.

    Refused while the author is still reading their own code: a name nobody
    declared draws nothing on the participant's screen and says nothing, which is
    how a study ships with a chef and no face beside their lines.
    """
    declared = {asset.name for asset in assets}
    for key, talk in chats.items():
        icons = getattr(talk, "icons", None)
        if not icons:
            continue
        for speaker, picture in icons.items():
            if picture not in declared:
                held = ", ".join(sorted(declared)) or "nothing"
                raise ValueError(
                    f"the conversation {key!r} gives the speaker {speaker!r} the "
                    f"icon {picture!r}, which no asset declares; the study declares "
                    f"{held}. Declare it with Image({picture!r}, <path>) on the "
                    "study or on the game the conversation sits beside"
                )


# -- the study ------------------------------------------------------------------


@dataclass(frozen=True)
class Study:
    """The ordered activities one participant walks through, start to finish.

    The order is the order they are written. A study needs at least one step, and
    the platform holds it as data: the same value materializes each visit's flow,
    presents each activity, and checks each answer.

    A study may play more than one game -- a practice round, then the real one --
    and each game activity is one episode with its own identity. The only rule is
    that each activity has its own key, because the key is how a step is presented,
    answered, and recorded.

    A ``Comparison`` is written straight into the list, with no wrapper: it is the
    author's whole definition of that step, so the study reads it as one.

    ``design`` is the optional crossing: with none, every treatment the study places
    is balanced on its own, which is what independent factors mean. With one, the
    named factors are balanced jointly, cell by cell.

    ``screen`` is the connection quality the study needs (``Screen``): the platform
    measures it, warns, and then excludes, and records every step. ``admit`` is the
    study's own entry rule -- a plain module-level function that reads what the
    server knows about the connection and returns True or a reason to refuse. Both
    are optional, and a study that declares neither is screened on nothing.

    ``assets`` are the pictures the **whole study** needs (``Image``, ``Atlas``): the
    ones a page shows, or that every activity draws. The pictures one game activity
    draws are declared on that activity (``Game(..., assets=[...])``), so they are
    needed before it and not before everything. Each is read, digested, and served by
    its own digest, and a drawing names it by name alone. ``asset_root`` is the
    directory the paths are relative to; it defaults to the working directory the study
    runs from.

    ``state`` declares what a participant carries from one activity to the next
    (``State``): each namespace is versioned on its own and says who may read it
    and who may write it. A namespace nobody declared cannot be written, and a
    later part of a study receives only the namespaces it declares itself.
    """

    activities: tuple[Activity, ...]
    games: Mapping[str, Any]
    game_activities: Mapping[str, GameActivity]
    # The keys of the game activities that record the observation of each frame.
    records_observations: frozenset[str]
    talks: Mapping[str, Conversation]
    seats: Mapping[str, Mapping[str, Any]]
    chats: Mapping[str, Conversation]
    conversations: Mapping[str, str]
    comparisons: Mapping[str, Comparison]
    contents: Mapping[str, Placement]
    rounds: Mapping[str, Rounds]
    captions: Mapping[str, str]
    sizes: Mapping[str, tuple[int, int]]
    design: Design | None
    screen: Screen | None
    admit: EligibilityRule | None
    assets: tuple[Asset, ...]
    study_assets: tuple[Asset, ...]
    asset_root: str | None
    state: Mapping[str, State]
    labels: tuple[Callable[..., Any], ...]
    login: Any
    programs: dict[str, Any]
    shuffles: tuple[ordering.Shuffled, ...]

    def __init__(
        self,
        *steps: Step | Comparison | ordering.Sequence | ordering.Shuffle,
        design: Design | None = None,
        screen: Screen | None = None,
        admit: EligibilityRule | None = None,
        assets: Sequence[Asset] = (),
        asset_root: str | None = None,
        state: Sequence[State] = (),
        labels: Sequence[Callable[..., Any]] = (),
        login: Any = None,
    ) -> None:
        # How a participant signs in before the study, written as ``Google()``
        # (``mug.login``). None: anyone with the address can take the study.
        object.__setattr__(self, "login", login)
        # Functions that add facts to each training example of the data export
        # (``mug.labels``). The study only holds them; the export calls them.
        object.__setattr__(self, "labels", tuple(labels))
        if not steps:
            raise ValueError("a study needs at least one activity")
        flat, shuffles = _flat(steps)
        # The Shuffle wrappers of the study: which activities each one orders.
        object.__setattr__(self, "shuffles", shuffles)
        written = [_as_step(step) for step in flat]
        keys = [step.activity.key for step in written]
        if len(set(keys)) != len(keys):
            twice = sorted({key for key in keys if keys.count(key) > 1})
            raise ValueError(
                f"a study names each activity once, and this study uses "
                f"{', '.join(map(repr, twice))} more than one time"
            )
        object.__setattr__(self, "activities", tuple(step.activity for step in written))
        # The browser program that MUG writes for each game that runs in a
        # browser. The application fills it when it mounts the study.
        object.__setattr__(self, "programs", {})
        object.__setattr__(
            self,
            "games",
            {
                step.activity.key: step.game
                for step in written
                if step.activity.kind == "game" and step.game is not None
            },
        )
        object.__setattr__(
            self,
            "game_activities",
            {
                step.activity.key: step.plays
                for step in written
                if step.plays is not None
            },
        )
        object.__setattr__(
            self,
            "records_observations",
            frozenset(
                step.activity.key for step in written if step.record_observations
            ),
        )
        object.__setattr__(
            self,
            "talks",
            {step.activity.key: step.talk for step in written if step.talk is not None},
        )
        object.__setattr__(
            self,
            "seats",
            {
                step.activity.key: step.seats
                for step in written
                if step.seats is not None
            },
        )
        object.__setattr__(
            self,
            "chats",
            {step.activity.key: step.chat for step in written if step.chat is not None},
        )
        object.__setattr__(self, "conversations", _conversations(written))
        object.__setattr__(
            self,
            "comparisons",
            {
                step.activity.key: step.comparison
                for step in written
                if step.comparison is not None
            },
        )
        object.__setattr__(
            self,
            "contents",
            {
                step.activity.key: step.content
                for step in written
                if step.content is not None
            },
        )
        object.__setattr__(
            self,
            "rounds",
            {
                step.activity.key: step.rounds
                for step in written
                if step.rounds is not None and step.rounds.count > 1
            },
        )
        object.__setattr__(
            self,
            "captions",
            {
                step.activity.key: step.caption
                for step in written
                if step.caption is not None
            },
        )
        object.__setattr__(
            self,
            "sizes",
            {step.activity.key: step.size for step in written if step.size is not None},
        )
        object.__setattr__(self, "design", design)
        object.__setattr__(self, "screen", screen)
        if admit is not None:
            # Refused while the author is still reading their own code, rather than
            # at the first participant: a rule with no addressable name can not be
            # recorded, and a screen nobody can find again is not evidence.
            rule_name(admit)
        object.__setattr__(self, "admit", admit)
        # A sheet's frames are read here, because this is the one place that knows
        # both the declaration and the asset root. The study version is computed from
        # what an asset is, so an unread sheet would give one version for two packings.
        object.__setattr__(
            self, "study_assets", resolve_sheets(assets, root=asset_root)
        )
        object.__setattr__(
            self,
            "assets",
            resolve_sheets(_gathered_assets(assets, written), root=asset_root),
        )
        _icons_are_declared({**self.chats, **self.talks}, self.assets)
        object.__setattr__(self, "asset_root", asset_root)
        object.__setattr__(self, "state", declared(state))

    def run(
        self, *, port: int = 8000, data: str = "mug-data.db", debug: bool = False
    ) -> None:
        """Start the study on this computer. Stop it with Ctrl+C.

        Write ``study.run()`` at the end of the file, then ``python study.py``.
        The recorded data is kept in the file ``data``, so it is still there
        after a restart; ``mug data out`` writes it as tables. When ``MUG_PG_DSN``
        is set, the data goes to Postgres instead. ``debug=True`` shows what each
        model was asked and what it answered, in a panel on the study screen.
        """
        # The study is below the application in the layers. This one import is
        # the permitted exception (pyproject.toml), so that a study starts itself.
        from mug.app import run

        run(self, port=port, data=data, debug=debug)

    def comparison(self, key: str) -> Comparison:
        """Return the author's comparison for one comparison activity."""
        return self.comparisons[key]

    def activity(self, key: str) -> Activity:
        """Return the authored activity for one key."""
        for activity in self.activities:
            if activity.key == key:
                return activity
        raise KeyError(key)

    def assets_for(self, key: str) -> tuple[Asset, ...]:
        """Return the pictures that must be loaded before one activity.

        This is what declaring a picture on the activity buys. Every picture a study
        ships is marked "needed before the activity", so with all of them at study
        level a study with two environments makes a participant wait for both sets
        before the first round.

        The pictures come from the study's own gathered list rather than from the
        activity's declaration, so each is the one whose frames were read against the
        asset root -- one value, read once, wherever it is asked for.
        """
        found = self.game_activities.get(key)
        wanted = {one.name for one in self.study_assets}
        if found is not None:
            wanted.update(one.name for one in found.assets)
        return tuple(one for one in self.assets if one.name in wanted)

    @property
    def game_keys(self) -> tuple[str, ...]:
        """Return the keys of the study's game activities, in their own order.

        A study may have none (a questionnaire), one, or several. Each one is a
        separate episode with its own identity, so a practice round and the real
        round are recorded beside each other rather than one over the other.
        """
        return tuple(
            activity.key for activity in self.activities if activity.kind == "game"
        )

    @property
    def requires(self) -> tuple[str, ...]:
        """Return every package this study's environments need, pinned and merged.

        Derived, so a study with two environments cannot pin one and forget the other,
        and the pin a participant's browser installs cannot drift from the version the
        server verifies its run against. Written by hand in two places, those two were
        once allowed to differ, and the consequence is that every honest run is
        refused.
        """
        found: set[str] = set()
        for plays in self.game_activities.values():
            found.update(plays.found.requires)
        return tuple(sorted(found))


__all__ = [
    "Activity",
    "ActivityKind",
    "Assign",
    "AuthoringKey",
    "Chat",
    "Choice",
    "Comparison",
    "Conversation",
    "Design",
    "Execution",
    "Form",
    "Game",
    "GameActivity",
    "Likert",
    "Order",
    "Page",
    "Placement",
    "Rounds",
    "Scope",
    "Screen",
    "Step",
    "Study",
    "Text",
    "Treatment",
    "Unit",
    "Workspace",
]
