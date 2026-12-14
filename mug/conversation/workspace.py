"""What the people in a conversation work on together, and the shared document.

A workspace is an activity of its own: a conversation, and beside it something
that the participant and the models both change. The conversation engine
(``mug.participant_chat``) knows nothing about what that thing is. It talks to
it through ``SharedWork``, and gives it a ``WorkContext`` to reach the
participant and the records.

``DocumentWork`` is the one kind of shared work that MUG has now: one text
document. A new kind (code cells, a list, two documents) is a new class with the
same methods. Each saved version names its ``part``, so one workspace can hold
more than one thing.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Protocol

# The most characters one document holds. A longer document is cut.
MAX_DOCUMENT = 20_000

_BLOCK = re.compile(r"<document>\n?(.*?)\n?</document>", re.DOTALL)


class WorkContext(Protocol):
    """What the conversation engine gives to the shared work."""

    # The actor id of the participant on this connection.
    me: str

    async def send(self, frame: dict[str, Any]) -> None:
        """Send one frame to the screen of the participant."""
        ...

    async def save(self, part: str, text: str, author_actor_id: str) -> None:
        """Record one new version of a named part, with who made it."""
        ...

    async def last_saved(self, part: str) -> str | None:
        """Return the last recorded version of a part, or None."""
        ...

    async def human_row(self, answer: str, event: str) -> None:
        """Keep a training example with what the participant did as the answer.

        Call it before the work changes, because the prompt of the example shows
        the work as the participant saw it.
        """
        ...


class SharedWork(Protocol):
    """One thing that a participant and the models change together."""

    # The activity kind in the records, for example ``"workspace"``.
    kind: str
    # Seconds of silence after which the models are asked one time. None: never.
    idle_after: float | None

    def for_model(self) -> Any:
        """Return what ``get_prompt`` receives as ``env`` for a model seat."""
        ...

    def for_person(self) -> Any:
        """Return the same thing as the participant saw it, for a human row."""
        ...

    def about(self) -> dict[str, Any]:
        """Return facts for the metadata of a training example."""
        ...

    def happened(self, event: str) -> None:
        """Note what happened last, before the models are asked."""
        ...

    async def open(self, context: WorkContext) -> None:
        """Start, or continue after a refresh, and show the work."""
        ...

    async def on_frame(self, frame: dict[str, Any], context: WorkContext) -> str | None:
        """Take one frame of the participant that is not a message.

        Return the name of the event if the models must be asked now.
        """
        ...

    def read_reply(self, actor_id: str, reply: str) -> str:
        """Take the changes out of a model reply. Return the message that is left."""
        ...

    async def after_turn(self, context: WorkContext) -> None:
        """Apply, record, and show the changes that the models made in a turn."""
        ...


@dataclass
class SharedDocument:
    """The text of the document now, and what happened last.

    ``event`` is ``"start"``, ``"message"`` (the partner wrote a message),
    ``"edit"`` (the partner changed the document), or ``"idle"`` (the participant
    did nothing for some time). A model reads it in its prompt as ``env``.
    """

    text: str
    event: str = "start"


def split_reply(reply: str) -> tuple[str, str | None]:
    """Return the message and the new document that one model reply holds.

    The message is empty when the model wrote none or wrote ``WAIT``. The
    document is None when the reply does not change it.
    """
    block = _BLOCK.search(reply)
    if block is None:
        message, document = reply.strip(), None
    else:
        message = (reply[: block.start()] + reply[block.end() :]).strip()
        document = block.group(1)[:MAX_DOCUMENT]
    return ("" if message.upper() == "WAIT" else message), document


class DocumentWork:
    """One text document that the participant and the models both change."""

    kind = "workspace"
    # The name of the document in the records.
    part = "document"

    def __init__(self, text: str, idle_after: float | None) -> None:
        self.idle_after = idle_after
        self._now = SharedDocument(text)
        # What the models did last, as the participant sees it.
        self._partner_did = "start"
        # The documents that the models wrote in the turn in progress.
        self._written: list[tuple[str, str]] = []

    def for_model(self) -> SharedDocument:
        return self._now

    def for_person(self) -> SharedDocument:
        return SharedDocument(self._now.text, self._partner_did)

    def about(self) -> dict[str, Any]:
        return {"event": self._now.event}

    def happened(self, event: str) -> None:
        self._now.event = event

    async def open(self, context: WorkContext) -> None:
        # A participant who comes back gets the document as they left it.
        saved = await context.last_saved(self.part)
        if saved is not None:
            self._now.text = saved
        await context.send({"type": "doc", "text": self._now.text})

    async def on_frame(self, frame: dict[str, Any], context: WorkContext) -> str | None:
        if frame.get("type") != "doc":
            return None
        text = str(frame.get("text", ""))[:MAX_DOCUMENT]
        if text == self._now.text:
            return None
        await context.human_row(f"<document>\n{text}\n</document>", "edit")
        self._now.text = text
        await context.save(self.part, text, context.me)
        return "edit"

    def read_reply(self, actor_id: str, reply: str) -> str:
        message, written = split_reply(reply)
        if written is not None:
            self._written.append((actor_id, written))
            self._partner_did = "edit"
        elif message:
            self._partner_did = "message"
        return message

    async def after_turn(self, context: WorkContext) -> None:
        written, self._written = self._written, []
        for actor_id, text in written:
            if text == self._now.text:
                continue
            base, self._now.text = self._now.text, text
            # ``base`` is the text this change was made from. A screen that has
            # newer typing than ``base`` keeps the typing and does not show this.
            await context.send(
                {"type": "doc", "text": text, "base": base, "author_actor_id": actor_id}
            )
            await context.save(self.part, text, actor_id)


@dataclass(frozen=True)
class Document:
    """What an author writes for a workspace: the starting text of one document."""

    text: str = ""
    idle_after: float | None = None

    def begin(self) -> DocumentWork:
        """Return the work of one participant, at its start."""
        return DocumentWork(self.text, self.idle_after)


__all__ = [
    "MAX_DOCUMENT",
    "Document",
    "DocumentWork",
    "SharedDocument",
    "SharedWork",
    "WorkContext",
    "split_reply",
]
