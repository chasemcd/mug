"""A game with a person and a model leaves training examples for both."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from mug.app import build_study_app
from mug.export.tables import write_tables
from mug.gateway import Gateway
from mug.labels import reward
from mug.storage import InMemoryStore
from tests.unit.app.test_debug_notes_of_a_run import (
    _speaks,  # pyright: ignore[reportPrivateUsage]
    _study,  # pyright: ignore[reportPrivateUsage]
    _walked,  # pyright: ignore[reportPrivateUsage]
)


async def test_the_model_and_the_person_each_leave_examples(tmp_path: Path) -> None:
    store = InMemoryStore()
    app = build_study_app(study=_study(_speaks), store=store, gateway=Gateway())
    _walked(TestClient(app))

    def early(example: Any, data: Any) -> dict[str, bool]:
        """A label an author writes: is the example from the start of the round?"""
        del data
        return {"early": example["metadata"].get("frame", 0) < 2}

    await write_tables(store, tmp_path, [reward, early])
    lines = (tmp_path / "examples.jsonl").read_text().splitlines()
    rows = [json.loads(line) for line in lines]
    played = [row for row in rows if row["metadata"].get("kind") == "game"]
    with (tmp_path / "steps.csv").open() as file:
        episodes = {step["episode_id"] for step in csv.DictReader(file)}

    # The model: the exact prompt, the exact reply, and where to join it.
    model = [row for row in played if row["metadata"]["source"] == "model"]
    assert model
    assert model[0]["messages"][0]["content"].startswith("you are the partner;")
    assert model[0]["messages"][-1]["content"] == "RIGHT\nSAY: taking the plates"
    assert model[0]["metadata"]["seat"] == "partner"
    assert model[0]["metadata"]["episode_id"] in episodes

    # The person: the prompt the model would get in the person's seat before the
    # first frame, and the action the person played as the answer. The person
    # holds one action for the whole round, so there is one row and not four.
    (human,) = [row for row in played if row["metadata"]["source"] == "human"]
    assert human["messages"] == [
        {"role": "user", "content": "you are the chef; you have played 0 frames"},
        {"role": "assistant", "content": "STAY"},
    ]
    assert human["metadata"]["frame"] == 0
    assert human["metadata"]["episode_id"] in episodes

    # The labels of the study are on each example. The round gives no reward.
    assert human["metadata"]["labels"] == {
        "return_after": 0.0,
        "round_return": 0.0,
        "early": True,
    }
