"""Keep what a model was asked and what it answered, as one training example.

Every model call goes through ``ModelProvider``, and the provider keeps one
example for each completed call. A human row is kept the same way: the prompt
that a model would get at that moment, with the action of the person as the
answer. The data export writes each example as one line of chat JSONL.

An artifact holds a list (``{"examples": [...]}``). Each example has three keys:

- ``payload``: the request as it was sent (``{"messages": [...]}``).
- ``output``: the answer, as the provider returned it.
- ``about``: where the example comes from. ``source`` is ``"model"`` or
  ``"human"``. The other keys name the activity, the seat, and the moment, so a
  reader can join the example to the other tables.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any, cast

from mug.kernel import DataHandlingRef
from mug.storage import ArtifactStore, json_bytes, stage_artifact

# A prompt can hold the words of a participant, so it is labelled like a message.
_HANDLING = DataHandlingRef(privacy_labels=["research", "sensitive"])


def example_artifact_id(example_id: str) -> str:
    """Return the address of the example that one id names.

    The address is made from the id, so a reader that has the id of a model
    call (or of a human row) can open its example without an index.
    """
    return "artifact_" + example_id.split("_", 1)[1]


async def keep_example(
    store: Any,
    example_id: str,
    *,
    payload: Any,
    output: Any,
    about: Mapping[str, Any],
) -> str:
    """Write one example and return the id of its artifact."""
    return await keep_examples(
        store,
        example_id,
        [{"payload": payload, "output": output, "about": dict(about)}],
    )


async def keep_examples(
    store: Any, owner_id: str, examples: Sequence[Mapping[str, Any]]
) -> str:
    """Write a list of examples as one artifact and return the id of it.

    ``owner_id`` is the id of what the examples belong to: a model call, or an
    episode for the human rows of one round.
    """
    unique = owner_id.split("_", 1)[1]
    reference = await stage_artifact(
        cast("ArtifactStore", store),
        data=json_bytes({"examples": list(examples)}),
        media_type="application/json",
        new_artifact_id=lambda: "artifact_" + unique,
        new_upload_id=lambda: "upload_" + unique,
        now=lambda: datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        data_handling=_HANDLING,
    )
    return reference.artifact_id


__all__ = ["example_artifact_id", "keep_example", "keep_examples"]
