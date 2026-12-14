"""Write the Python that a browser runs for a game that the study named.

A study writes one game, and one word says where it steps::

    Game("play", "MountainCar-v0", runs="browser", seats=..., render=render)

For a browser run, the browser of the participant must build the environment
and draw each frame. This module writes that program from the same two things
a server run uses: the environment and the ``render`` function.

The ``render`` function travels as source text. The parts of its own module
that it uses travel with it: other functions, constants, and imports from the
standard library. All other parts are refused, with a message that says which.

These modules use ASD-STE100 Simplified Technical English.
"""

from __future__ import annotations

import ast
import dis
import inspect
import sys
import textwrap
from collections.abc import Callable, Iterator
from types import CodeType
from typing import Any

from mug.game import surface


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


def _line_for(name: str, value: Any, home: str, lines: dict[str, str]) -> str:
    """Return the text that gives one global name to the browser program."""
    if inspect.ismodule(value):
        if value.__name__.split(".")[0] in sys.stdlib_module_names:
            return f"import {value.__name__} as {name}"
    elif inspect.isfunction(value) and value.__module__ == home:
        _carry(value, lines)
        return textwrap.dedent(inspect.getsource(value))
    elif getattr(value, "__module__", "") in sys.stdlib_module_names:
        return f"from {value.__module__} import {value.__name__} as {name}"
    elif _is_plain(value):
        return f"{name} = {value!r}"
    raise BrowserRefused(
        f"the drawing uses {name!r}, and {name!r} cannot go to the browser. A "
        "drawing can use functions and constants of its own file and the "
        "standard library. Put what it needs inside the function."
    )


def _carry(function: Callable[..., Any], lines: dict[str, str]) -> None:
    """Collect what ``function`` uses from its own module, by name."""
    if getattr(function, "__closure__", None) or function.__name__ == "<lambda>":
        raise BrowserRefused(
            f"the drawing {function.__name__!r} is a lambda or is made inside "
            "another function. Write it with def, at the top level of a file."
        )
    module = vars(sys.modules[function.__module__])
    for name in _globals_read(function.__code__):
        if name in lines or name not in module:
            continue
        lines[name] = ""  # stops a function that calls itself
        lines[name] = _line_for(name, module[name], function.__module__, lines)


def carried(function: Callable[..., Any]) -> str:
    """Return the source of ``function`` and of what it uses, as one text."""
    lines: dict[str, str] = {}
    _carry(function, lines)
    lines.pop(function.__name__, None)
    own = textwrap.dedent(inspect.getsource(function))
    return "\n\n".join([*lines.values(), own])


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

    def step(action):
        result = plain_step(action)
        _last[:] = result[1:]
        return result

    def reset(**options):
        observation, info = plain_reset(**options)
        _last[:] = (0.0, False, False, info)
        return observation, info

    env.step, env.reset = step, reset
    return env


def draw(observation):
    """Return the drawing commands of one frame."""
    if hasattr(observation, "tolist"):
        observation = observation.tolist()
    drawn = Surface()
    {render}(drawn, _Step(observation, *(_last or (0.0, False, False, {{}}))))
    return [
        {{key: value for key, value in vars(one).items() if value is not None}}
        for one in drawn.commands()
    ]
'''


# The seating part of the program, for an environment with two or more agents.
# It comes after the part that defines ``make_env`` and before the drawing part.
_SEATED = '''

import random as _random

{carried}

_make_shared_env = make_env
_PERSON = {person!r}
_POLICIES = {{{policies}}}


class _OneSeat:
    """The environment as one person sees it. Policies play the other agents."""

    def __init__(self):
        self.env = _make_shared_env()
        self.seen = {{}}

    def reset(self, seed=None, options=None):
        # A policy that uses ``random`` then does the same in the check on the server.
        _random.seed(seed)
        self.seen, infos = self.env.reset(seed=seed)
        return self.seen[_PERSON], infos.get(_PERSON, {{}})

    def step(self, action):
        actions = {{
            agent: int(policy(self.seen[agent])) for agent, policy in _POLICIES.items()
        }}
        actions[_PERSON] = action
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


def seating_for(person: Any, policies: dict[Any, Callable[..., Any]]) -> str:
    """Return the seating part of a browser program: one person, and one policy
    function for each other agent."""
    lines: dict[str, str] = {}
    for policy in policies.values():
        _carry(policy, lines)
        lines[policy.__name__] = textwrap.dedent(inspect.getsource(policy))
    return _SEATED.format(
        carried="\n\n".join(lines.values()),
        person=person,
        policies=", ".join(
            f"{agent!r}: {one.__name__}" for agent, one in policies.items()
        ),
    )


def drawing_for(render: Callable[..., Any]) -> str:
    """Return the drawing part of a browser program, from a ``render`` function."""
    return _DRAWING.format(
        surface=_surface_source(), carried=carried(render), render=render.__name__
    )


__all__ = ["BrowserRefused", "carried", "drawing_for", "seating_for"]
