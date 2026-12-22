"""Write the Python that a browser runs for a game that the study named.

A study writes one game, and one argument says where it steps::

    Game("play", "MountainCar-v0", client_side=True, seats=..., render=render)

For a browser run, the browser of the participant must build the environment
and draw each frame. This module writes that program from the same two things
a server run uses: the environment and the ``render`` function.

The functions of the study travel as source text: the function that builds the
environment, ``render``, ``scene``, ``hud``, and the function of each partner.
What each one uses of the study travels with it: other functions, classes,
constants, and imports. A thing that cannot travel is refused, with a message
that says which.

These modules use ASD-STE100 Simplified Technical English.
"""

from __future__ import annotations

import ast
import dis
import functools
import inspect
import sys
import textwrap
from collections.abc import Callable, Iterator
from importlib import metadata
from types import CodeType
from typing import Any, cast

from mug.game import runtime, surface


class BrowserRefused(ValueError):
    """A function cannot travel to the browser, and the message says why."""


def _globals_read(code: CodeType) -> Iterator[str]:
    """Give each global name that this code reads, nested functions included."""
    for step in dis.get_instructions(code):
        if step.opname == "LOAD_GLOBAL":
            yield str(step.argval)
    for part in code.co_consts:
        if inspect.iscode(part):
            yield from _globals_read(part)


def _is_plain(value: Any) -> bool:
    """Say whether Python can write this value as text and read it again."""
    try:
        return ast.literal_eval(repr(value)) == value
    except (ValueError, SyntaxError):
        return False


def _root(value: Any) -> str:
    """Return the top package of the module that defines this value."""
    name = value.__name__ if inspect.ismodule(value) else value.__module__
    return str(name or "").split(".")[0]


def _is_installed(root: str) -> bool:
    """Say whether a browser can get this package: the standard library, or a
    package that is installed here. MUG itself does not go to the browser."""
    if root in sys.stdlib_module_names:
        return True
    return root != "mug" and root in metadata.packages_distributions()


def _is_study_code(value: Any) -> bool:
    """Say whether this is a function or a class that the study wrote."""
    if not (inspect.isfunction(value) or inspect.isclass(value)):
        return False
    return _root(value) not in ("mug", "builtins") and not _is_installed(_root(value))


def _codes(value: Any) -> Iterator[CodeType]:
    """Give the code of a function, or of each method of a class."""
    if inspect.isfunction(value):
        yield value.__code__
        return
    members = cast("dict[str, Any]", vars(value)).values()
    for member in members:
        for part in (member, getattr(member, "__func__", None), *_accessors(member)):
            if inspect.isfunction(part):
                yield part.__code__


def _accessors(member: Any) -> tuple[Any, ...]:
    """Return the functions of a property, or nothing."""
    if isinstance(member, property):
        return (member.fget, member.fset, member.fdel)
    return ()


def _read_at_definition(source: str) -> list[str]:
    """Return the names that Python reads when it makes a function or a class:
    in default values, in decorators, in the bases and the body of a class."""
    found: list[str] = []

    def read(nodes: Any) -> None:
        for node in nodes:
            if node is not None:
                found.extend(
                    one.id for one in ast.walk(node) if isinstance(one, ast.Name)
                )

    def made(node: Any) -> None:
        read(node.decorator_list)
        if isinstance(node, ast.ClassDef):
            read(node.bases)
            for part in node.body:
                if isinstance(part, ast.FunctionDef | ast.ClassDef):
                    made(part)
                elif not isinstance(part, ast.AnnAssign):
                    read([part])
                else:
                    read([part.value])
        else:
            read([*node.args.defaults, *node.args.kw_defaults])

    made(ast.parse(source).body[0])
    return found


class _Lines(dict[str, str]):
    """The text for each name that travels, and the value that the name stands for."""

    def __init__(self) -> None:
        super().__init__()
        self.owners: dict[str, Any] = {}


def _refused(name: str) -> BrowserRefused:
    return BrowserRefused(
        f"the browser program uses {name!r}, and {name!r} cannot go to the browser. "
        "It can use functions, classes and constants of the study, the standard "
        "library, and packages that are installed. Put what it needs inside the "
        "function."
    )


def _take(name: str, value: Any, lines: _Lines) -> None:
    """Add the text that gives one global name to the browser program."""
    if not name.isidentifier():
        return  # a name that a tool added (pytest does this); no source uses it
    if name in lines:
        if lines.owners[name] is not value:
            raise BrowserRefused(
                f"two different things of the study have the name {name!r}, and "
                "the browser program is one file. Give one of them a different name."
            )
        return
    if _is_study_code(value):
        _carry(value, lines)
        if name != value.__name__:
            lines.owners[name] = value
            lines[name] = f"{name} = {value.__name__}"
        return
    lines.owners[name] = value
    if inspect.ismodule(value) and _is_installed(_root(value)):
        lines[name] = f"import {value.__name__} as {name}"
    elif (
        hasattr(value, "__module__")
        and hasattr(value, "__name__")
        and _is_installed(_root(value))
    ):
        lines[name] = f"from {value.__module__} import {value.__name__} as {name}"
    elif _is_plain(value):
        lines[name] = f"{name} = {value!r}"
    else:
        raise _refused(name)


def _carry(value: Any, lines: _Lines) -> None:
    """Collect a function or a class of the study, and what it uses, by name."""
    name = value.__name__
    if name in lines:
        if lines.owners[name] is not value:
            _take(name, value, lines)  # refuses: one name, two things
        return
    if getattr(value, "__closure__", None) or name == "<lambda>":
        raise BrowserRefused(
            f"{name!r} is a lambda or is made inside another function. Write it "
            "with def, at the top level of a file."
        )
    source = textwrap.dedent(inspect.getsource(value))
    module = vars(sys.modules[value.__module__])
    # What Python reads when it makes the function or the class comes first in
    # the program: a default value, a decorator, the class that a class is from.
    for used in _read_at_definition(source):
        if used in module and used != name:
            _take(used, module[used], lines)
    lines.owners[name] = value
    lines[name] = source
    for code in _codes(value):
        for used in _globals_read(code):
            if used in module and used != name:
                _take(used, module[used], lines)


def _said(target: Any, lines: _Lines) -> str:
    """Collect a function of the study and return the text that names it.

    A ``functools.partial`` of a function travels as the same partial.
    """
    if isinstance(target, functools.partial):
        given = [repr(one) for one in target.args]
        given += [f"{key}={one!r}" for key, one in target.keywords.items()]
        plain = [*target.args, *target.keywords.values()]
        if not all(_is_plain(one) for one in plain):
            raise _refused(getattr(target.func, "__name__", "a partial"))
        _take("functools", functools, lines)
        return f"functools.partial({', '.join([_said(target.func, lines), *given])})"
    if not _is_study_code(target):
        raise _refused(getattr(target, "__name__", repr(target)))
    _carry(target, lines)
    return str(target.__name__)


def _text(lines: _Lines) -> str:
    return "\n\n".join(lines.values())


def carried(function: Callable[..., Any]) -> str:
    """Return the source of ``function`` and of what it uses, as one text."""
    lines = _Lines()
    _carry(function, lines)
    return _text(lines)


def factory_for(source: Any) -> tuple[str, str]:
    """Return the text that a study's own environment function needs, and the
    text of the call that builds the environment."""
    lines = _Lines()
    build = f"{_said(source, lines)}()"
    return _text(lines), build


def _surface_source() -> str:
    """Return the drawing surface of MUG, without the two lines a browser lacks."""
    skip = ("from __future__ import", "from mug.game.types import")
    kept = [
        line
        for line in inspect.getsource(surface).splitlines()
        if not line.startswith(skip)
    ]
    return "\n".join(kept)


# The drawing part of the program. It comes after the part that defines
# ``make_env`` (``mug.game.environments.bundle_for``).
_DRAWING = '''

class SurfaceCommand:
    """One drawing command, kept as plain fields."""

    def __init__(self, **fields):
        self.__dict__.update(fields)

    def __eq__(self, other):
        return self.__dict__ == other.__dict__


{surface}


{carried}

{below}

_SCENE = {scene}
_HUD = {hud}
_BAND = {band!r}


class _Step:
    """What ``render`` reads: the result of the last step."""

    def __init__(self, observation, reward, terminated, truncated, info):
        self.observation = observation
        self.reward = reward
        self.terminated = terminated
        self.truncated = truncated
        self.info = info


_last = []
_make_plain_env = make_env


def make_env():
    """Build the environment, and remember the result of each step."""
    env = _make_plain_env()
    plain_step, plain_reset = env.step, env.reset

    def told(info):
        # The scene of the study: what a picture needs, read from the environment.
        if _SCENE is None:
            return info
        return {{**info, "scene": dict(_SCENE(getattr(env, "shared", env)))}}

    def step(action):
        result = plain_step(action)
        _last[:] = (*result[1:4], told(result[4]))
        return result

    def reset(**options):
        observation, info = plain_reset(**options)
        _last[:] = (0.0, False, False, told(info))
        return observation, info

    env.step, env.reset = step, reset
    return env


def draw(observation):
    """Return the drawing commands of one frame."""
    if hasattr(observation, "tolist"):
        observation = observation.tolist()
    drawn = Surface()
    state = _Step(observation, *(_last or (0.0, False, False, {{}})))
    if _HUD is None:
        {render}(drawn, state)
    else:
        # The status line of the study, in a band above its drawing.
        {render}(_Below(drawn, _BAND), state)
        draw_hud(drawn, str(_HUD(state)), _BAND)
    return [
        {{key: value for key, value in vars(one).items() if value is not None}}
        for one in drawn.commands()
    ]
'''


# The controls part of the program: the function of the study that makes the
# action of a frame from the keys and the mouse.
_CONTROLS = '''

import json as _json

{carried}


class _Mouse:
    """What the mouse did since the last frame."""

    def __init__(self, dx, dy, left, right):
        self.dx, self.dy, self.left, self.right = dx, dy, left, right


def _plain(value):
    # JavaScript writes 1.0 as 1 and -0.0 as 0. The record goes through it, so a
    # whole number is made whole here, before the game or a digest uses it.
    if isinstance(value, dict):
        return {{key: _plain(one) for key, one in value.items()}}
    if isinstance(value, list):
        return [_plain(one) for one in value]
    if isinstance(value, float) and value.is_integer() and abs(value) < 2**53:
        return int(value)
    return value


def act(keys, dx, dy, left, right):
    """Return the action of this frame, as plain values."""
    mouse = _Mouse(int(dx), int(dy), bool(left), bool(right))
    action = {controls}(frozenset(str(key) for key in keys), mouse)
    # The server plays the run again from the recorded action. The round trip
    # gives the environment here the same values that the server reads.
    return _plain(_json.loads(_json.dumps(action, allow_nan=False)))
'''


def controls_for(controls: Callable[..., Any]) -> str:
    """Return the controls part of a browser program."""
    lines = _Lines()
    name = _said(controls, lines)
    return _CONTROLS.format(carried=_text(lines), controls=name)


# The seating part of the program, for an environment with two or more agents.
# It comes after the part that defines ``make_env`` and before the drawing part.
_SEATED = '''

import random as _random

{carried}

_make_shared_env = make_env
_PERSON = {person!r}
# For each agent that a function plays: the function, what it is shown, how many
# frames pass between two decisions, and what it does on the frames between.
_FUNCTIONS = {{{functions}}}
# The agent that an exported network plays. The browser scores the network.
_NETWORK = {network!r}
_network_action = 0
_seat = None


def partner_acts(action):
    """Take the action that the network chose for this frame."""
    global _network_action
    _network_action = int(action)


def partner_observation():
    """Return the numbers that the network is scored on this frame."""
    seen = _seat.seen[_NETWORK]
    seen = seen.ravel().tolist() if hasattr(seen, "ravel") else seen
    return [float(one) for one in seen]


class _OneSeat:
    """The environment as one person sees it. Partners play the other agents."""

    def __init__(self):
        global _seat
        _seat = self
        self.env = self.shared = _make_shared_env()
        self.seen = {{}}
        self.asked = 0
        self.held = {{}}

    def reset(self, seed=None, options=None):
        # A policy that uses ``random`` then does the same in the check on the server.
        _random.seed(seed)
        self.asked, self.held = 0, {{}}
        self.seen, infos = self.env.reset(seed=seed)
        return self.seen[_PERSON], infos.get(_PERSON, {{}})

    def _decided(self, agent, decide, sees, every, between):
        if self.asked % every:
            return self.held.get(agent, 0) if between is None else between
        shown = self.seen[agent] if sees is None else sees(self.env, agent)
        self.held[agent] = int(decide(shown))
        return self.held[agent]

    def step(self, action):
        actions = {{
            agent: self._decided(agent, *how) for agent, how in _FUNCTIONS.items()
        }}
        if _NETWORK is not None:
            actions[_NETWORK] = _network_action
        actions[_PERSON] = action
        self.asked += 1
        self.seen, rewards, ended, cut, infos = self.env.step(actions)
        return (
            self.seen[_PERSON],
            rewards[_PERSON],
            ended[_PERSON],
            cut[_PERSON],
            infos.get(_PERSON, {{}}),
        )


def make_env():
    return _OneSeat()
'''


def seating_for(person: Any, partners: dict[Any, Any], network: Any = None) -> str:
    """Return the seating part of a browser program.

    ``person`` is the agent of the participant. ``partners`` gives a
    ``HeuristicController`` for each agent that a function plays. ``network`` is
    the agent that an exported network plays, if there is one.
    """
    lines = _Lines()
    functions: list[str] = []
    for agent, partner in partners.items():
        decide = _said(partner.policy, lines)
        sees = "None" if partner.sees is None else _said(partner.sees, lines)
        pace = f"{partner.decide_every!r}, {partner.between!r}"
        functions.append(f"{agent!r}: ({decide}, {sees}, {pace})")
    return _SEATED.format(
        carried=_text(lines),
        person=person,
        functions=", ".join(functions),
        network=network,
    )


# The last part of the program of a game that several people play, each in their own
# browser. Each browser plays the whole game, and the peers send only their actions
# (``mug.game.browser_mesh_driver``). When an action arrives late, the browser goes
# back to a kept state and plays the frames again.
_PEERS = '''

import copy as _copy
import random as _rng
import sys as _sys

_AGENTS = {agents!r}
_draw_frame = draw


def _as_plain(value):
    """Return a state as plain values, so that the peers can compare a digest."""
    if isinstance(value, dict):
        return {{str(key): _as_plain(one) for key, one in value.items()}}
    if isinstance(value, (list, tuple)):
        return [_as_plain(one) for one in value]
    if isinstance(value, (bytes, bytearray)):
        return value.hex()
    if hasattr(value, "tobytes"):
        return [str(value.dtype), list(value.shape), value.tobytes().hex()]
    return value


class _Table:
    """The environment that each peer plays, and what one person sees of it."""

    def __init__(self, handles, seed):
        # The server makes the same choice (``BrowserMeshSpec.agent_of``).
        self.agents = dict(zip(sorted(handles), _AGENTS))
        self.env = _make_plain_env()
        _rng.seed(seed)
        self.numpy = _sys.modules.get("numpy")
        if self.numpy is not None:
            self.numpy.random.seed(seed)
        self.seen, infos = self.env.reset(seed=seed)
        self.result = ({{}}, False, False, infos)

    def step(self, actions):
        before = list(self.env.agents)
        self.seen, rewards, ended, cut, infos = self.env.step(
            {{
                agent: actions[handle]
                for handle, agent in self.agents.items()
                if agent in before
            }}
        )
        over = all(ended.get(agent) or cut.get(agent) for agent in before)
        terminated = over and any(ended.get(agent) for agent in before)
        self.result = (rewards, terminated, over and not terminated, infos)
        paid = {{
            handle: float(rewards.get(agent, 0.0))
            for handle, agent in self.agents.items()
        }}
        state = _as_plain(self.env.get_state())
        return state, paid, terminated, over and not terminated, None

    def snapshot(self):
        numbers = None if self.numpy is None else self.numpy.random.get_state()
        # An environment empties ``agents`` at its end, and its own state can leave
        # that out. A late action can still take the game back before the end.
        agents = list(self.env.agents)
        return _copy.deepcopy(self.env.get_state()), agents, _rng.getstate(), numbers

    def restore(self, kept):
        state, agents, plain, numbers = kept
        self.env.set_state(_copy.deepcopy(state))
        self.env.agents = list(agents)
        _rng.setstate(plain)
        if numbers is not None:
            self.numpy.random.set_state(numbers)


def make_replica(handles, seed):
    return _Table(handles, seed)


def draw(table):
    """Return the drawing commands for the person at this browser.

    ``step.info["agent"]`` says to the drawing which agent this person plays.
    """
    me = table.agents[table.local_actor_id]
    rewards, terminated, truncated, infos = table.result
    info = dict(infos.get(me) or {{}})
    info["agent"] = me
    if _SCENE is not None:
        info["scene"] = dict(_SCENE(table.env))
    _last[:] = (float(rewards.get(me, 0.0)), terminated, truncated, info)
    return _draw_frame(table.seen.get(me))
'''


def peers_for(agents: tuple[Any, ...]) -> str:
    """Return the part of a browser program that several people need.

    ``agents`` gives the agent of each person. It comes after the drawing part.
    """
    return _PEERS.format(agents=agents)


def _below_source() -> str:
    """Return the part of MUG that draws a status line above a drawing."""
    names = ("_HUD_BACKGROUND", "_HUD_COLOR", "_HUD_FONT", "_DEFAULT_BAND")
    values = [f"{name} = {getattr(runtime, name)!r}" for name in names]
    below = runtime._Below  # pyright: ignore[reportPrivateUsage]
    parts = [inspect.getsource(below), inspect.getsource(runtime.draw_hud)]
    return "\n".join(values) + "\n\n\n" + "\n\n".join(parts)


def drawing_for(
    render: Callable[..., Any],
    *,
    scene: Any = None,
    hud: Any = None,
    band: float = 0.0,
) -> str:
    """Return the drawing part of a browser program.

    ``render`` draws one frame. ``scene`` reads what a picture needs from the
    environment, and ``hud`` gives the status line; a game can have none of the
    two. ``band`` is the part of the picture that the status line takes.
    """
    lines = _Lines()
    names = [None if one is None else _said(one, lines) for one in (render, scene, hud)]
    return _DRAWING.format(
        surface=_surface_source(),
        carried=_text(lines),
        below=_below_source(),
        render=names[0],
        scene=names[1],
        hud=names[2],
        band=band,
    )


__all__ = [
    "BrowserRefused",
    "carried",
    "controls_for",
    "drawing_for",
    "factory_for",
    "peers_for",
    "seating_for",
]
