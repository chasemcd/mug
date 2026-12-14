"""Labels for the training examples of a study.

The data export writes one training example for each model call and for each
move of a person (``examples.jsonl``). A label is a plain function that adds
facts to an example, so that you can keep the examples you want to train on:

    from mug.labels import reward, survey

    def fast(example, data):
        return {"early": example["metadata"].get("frame", 0) < 100}

    study = Study(..., labels=[reward, survey, fast])

A label gets two things:

- ``example``: one line of the file. ``example["messages"]`` is the prompt and
  the answer. ``example["metadata"]`` says where the example comes from.
- ``data``: the tables of the whole export. ``data["steps"]``,
  ``data["messages"]``, ``data["documents"]``, ``data["tools"]`` and
  ``data["forms"]`` are lists of rows, and each row is a dict with the column
  names of the CSV file as its keys.

A label returns a dict. The export puts it in ``metadata["labels"]``. Run the
export with the study to apply its labels: ``mug data out --study study:study``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from mug.conversation.workspace import split_reply

Example = Mapping[str, Any]
Data = Mapping[str, Sequence[Mapping[str, Any]]]
Label = Callable[[Example, Data], Mapping[str, Any] | None]


def reward(example: Example, data: Data) -> dict[str, Any]:
    """Add the reward that the seat got in a game.

    ``return_after`` is the sum of the rewards after the example. ``round_return``
    is the sum for the whole round.
    """
    about = example["metadata"]
    if about.get("kind") != "game":
        return {}
    mine = [
        step
        for step in data["steps"]
        if step["episode_id"] == about["episode_id"] and step["seat"] == about["seat"]
    ]
    return {
        "return_after": sum(
            step["reward"] or 0 for step in mine if step["frame"] > about["frame"]
        ),
        "round_return": sum(step["reward"] or 0 for step in mine),
    }


def edit_kept(example: Example, data: Data) -> dict[str, Any]:
    """Add how much of a document edit was still there at the end.

    ``edit_kept`` is between 0 and 1: the part of the lines that this edit added
    that the last version of the document has. For the first edit of a
    workspace, the lines of the starting document also count as added.
    """
    about = example["metadata"]
    if about.get("kind") != "workspace":
        return {}
    _, written = split_reply(example["messages"][-1]["content"])
    versions = [
        row["text"]
        for row in data["documents"]
        if row["visit_id"] == about["visit_id"]
        and row["conversation"] == about["conversation"]
    ]
    if written is None or written not in versions:
        return {}
    at = versions.index(written)
    before = versions[at - 1].splitlines() if at else []
    added = [line for line in written.splitlines() if line not in before]
    last = versions[-1].splitlines()
    if not added:
        return {}
    return {"edit_kept": sum(line in last for line in added) / len(added)}


def survey(example: Example, data: Data) -> dict[str, Any]:
    """Add the form answers of the participant, as ``"form.question": answer``."""
    about = example["metadata"]
    visits = {about.get("visit_id")}
    for step in data["steps"]:
        if step["episode_id"] == about.get("episode_id"):
            visits.update(step["visit_ids"].split(";"))
    return {
        f"{row['form']}.{row['question']}": row["answer"]
        for row in data["forms"]
        if row["visit_id"] in visits
    }


__all__ = ["Label", "edit_kept", "reward", "survey"]
