"""Tools that a model in a conversation can use.

A tool is a plain Python function that the author gives to a model:
``Model("llama3.2", prompt="...", tools=[search_flights])``. This module tells
the model about the tools, reads a tool call out of a reply, and runs the
function.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import re
from collections.abc import Callable, Iterable, Mapping
from typing import Any

# The most tool calls a model makes before it must reply to its partner.
MAX_CALLS = 3
# The most seconds one tool runs.
TIME_LIMIT = 30.0
# The most characters of a result that the model is shown.
MAX_RESULT = 4000

_CALL = re.compile(r"<tool>(.*?)</tool>", re.DOTALL)


def tools_text(tools: Iterable[Callable[..., Any]]) -> str:
    """Return the part of a prompt that tells a model about its tools."""
    lines = ["You can use these tools:"]
    for tool in tools:
        about = (inspect.getdoc(tool) or "").split("\n\n")[0].replace("\n", " ")
        # A file with postponed annotations gives each type in quotes.
        takes = str(inspect.signature(tool)).replace("'", "")
        lines.append(f"- {tool.__name__}{takes}: {about}")
    lines.append(
        "To use a tool, reply with only one line in this shape, and nothing else:\n"
        '<tool>{"name": "the_tool", "args": {"an_argument": "a value"}}</tool>\n'
        "You then get the result and reply again."
    )
    return "\n".join(lines)


def call_in(reply: str) -> tuple[str, dict[str, Any]] | None:
    """Return the tool name and arguments in a reply, or None if it has no call.

    A call that is not valid JSON has the name ``""``, so the model is told
    about its error and does not show the bad line to its partner.
    """
    found = _CALL.search(reply)
    if found is None:
        return None
    try:
        asked: Any = json.loads(found.group(1))
        name, args = asked["name"], asked.get("args", {})
    except (ValueError, KeyError, TypeError, AttributeError):
        return "", {}
    if not isinstance(name, str) or not isinstance(args, dict):
        return "", {}
    return name, args  # pyright: ignore[reportUnknownVariableType]


async def run_tool(
    tools: Mapping[str, Callable[..., Any]], name: str, args: Mapping[str, Any]
) -> str:
    """Run one tool and return its result as text. An error is also text.

    The model reads an error and can try again. A tool that fails must not end
    the activity of the participant.
    """
    tool = tools.get(name)
    if tool is None:
        return f"error: there is no tool with the name {name!r}"
    try:
        if inspect.iscoroutinefunction(tool):
            result = await asyncio.wait_for(tool(**args), TIME_LIMIT)
        else:
            # shortcut: a thread that passes the time limit continues to run;
            # use an async tool when a tool can hang.
            result = await asyncio.wait_for(asyncio.to_thread(tool, **args), TIME_LIMIT)
    except Exception as error:
        return f"error: {type(error).__name__}: {error}"
    text = result if isinstance(result, str) else json.dumps(result, default=str)
    return text[:MAX_RESULT]


__all__ = ["MAX_CALLS", "call_in", "run_tool", "tools_text"]
