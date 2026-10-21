"""A speaker's picture beside their lines: declared by name, refused when not.

``Chat(..., icons={"0": "blue-chef"})`` maps what the screen calls a speaker to the
name of a picture the study declares. The delivery carries the names and the
client resolves them in its own asset table, so nothing the study writes is an
address. A name no asset declares is refused when the study is built.

These modules use ASD-STE100 Simplified Technical English.
"""

from __future__ import annotations

import base64
from collections.abc import Mapping
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from mug.app import build_study_app
from mug.authoring import Fallback, History, LLMAgent, Provider, Thoughts, Transcript
from mug.content import Chat, Game, Model, Page, Study
from mug.content.assets import Image
from mug.content.seats import MultiSeatGame
from mug.game.multiseat import MultiStepResult
from mug.gateway import Gateway
from mug.providers import ModelCall, ModelCompletion, Usage
from mug.storage import InMemoryStore

# One white pixel, so the study has a real picture to declare.
_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA"
    "60e6kgAAAABJRU5ErkJggg=="
)


class _Stays(LLMAgent):
    provider = Provider.OSS
    model = "fake-local"
    decides_every = 1
    on_timeout = Fallback.WAIT

    def available_actions(self, env: Any, agent_id: str) -> list[str]:
        return ["stay"]

    def get_prompt(
        self,
        env: Any,
        agent_id: str,
        history: History,
        chat: Transcript,
        thoughts: Thoughts,
    ) -> str:
        return "go"


class _Adapter:
    async def __call__(self, call: ModelCall) -> ModelCompletion:
        return ModelCompletion(
            outcome="completed",
            resolved_model="fake-local",
            usage=Usage(input_tokens=1, output_tokens=1, cost_micros=0),
            output={"text": "stay"},
        )


class _TwoSeats:
    def reset(self) -> MultiStepResult:
        return self._seen()

    def step(self, actions: Mapping[str, int]) -> MultiStepResult:
        return self._seen()

    def _seen(self) -> MultiStepResult:
        return MultiStepResult(
            observations={"a": [0.0], "b": [0.0]},
            rewards={"a": 0.0, "b": 0.0},
            terminated=False,
            truncated=False,
        )


def _kitchen(tmp_path: Path, **chat: Any) -> Study:
    face = tmp_path / "face.png"
    face.write_bytes(_PNG)
    adapter = _Adapter()
    return Study(
        Game(
            "play",
            MultiSeatGame(
                make_env=_TwoSeats, channel_key="two-seats", fps=30, max_steps=30
            ),
            seats={
                "a": Model(_Stays(), adapter=adapter),
                "b": Model(_Stays(), adapter=adapter),
            },
            chat=Chat("talk", **chat),
            assets=[Image("face-a", str(face))],
        ),
        Page("debrief", "# Thanks"),
    )


def _first_delivery(study: Study, kind: str) -> dict[str, Any]:
    app = build_study_app(study=study, store=InMemoryStore(), gateway=Gateway())
    with TestClient(app).websocket_connect("/ws") as socket:
        assert socket.receive_json()["type"] == "handshake_ack"
        for _ in range(400):
            frame = cast("dict[str, Any]", socket.receive_json())
            delivery = cast("dict[str, Any]", frame.get("delivery") or {})
            if frame.get("type") == "delivery" and delivery.get("kind") == kind:
                return delivery
    raise AssertionError(f"no {kind} delivery arrived")


def test_a_game_s_conversation_delivers_its_icons_by_name(tmp_path: Path) -> None:
    """The composed delivery names each speaker's picture; the client resolves it."""
    delivery = _first_delivery(_kitchen(tmp_path, icons={"a": "face-a"}), "game")
    assert delivery["chat"]["icons"] == {"a": "face-a"}, delivery["chat"]


def test_a_conversation_with_no_icons_delivers_none(tmp_path: Path) -> None:
    delivery = _first_delivery(_kitchen(tmp_path), "game")
    assert "icons" not in delivery["chat"], delivery["chat"]


def test_a_conversation_of_its_own_delivers_its_icons(tmp_path: Path) -> None:
    """A conversation that is the whole activity carries the same mapping."""
    face = tmp_path / "face.png"
    face.write_bytes(_PNG)
    study = Study(
        Chat("talk", Model(_Stays(), adapter=_Adapter()), icons={"them": "face"}),
        assets=[Image("face", str(face))],
    )
    delivery = _first_delivery(study, "chat")
    assert delivery["icons"] == {"them": "face"}, delivery


def test_an_icon_no_asset_declares_is_refused_when_the_study_is_built(
    tmp_path: Path,
) -> None:
    """A name that draws nothing is refused where the author can read it."""
    with pytest.raises(ValueError, match="'nobody', which no asset declares"):
        _kitchen(tmp_path, icons={"a": "nobody"})
