"""``controls=`` makes the action of a frame from the keys and the mouse."""

from __future__ import annotations

from typing import Any

import pytest

from examples.room3d.study import controls, render, room
from mug import Game, Human, Study
from mug.game.browser import client_manifest
from mug.game.surface import Surface
from mug.mounts import browser_game_for


def _game(**more: Any) -> Any:
    said: dict[str, Any] = {
        "client_side": True,
        "seats": {"agent": Human()},
        "controls": controls,
        "render": render,
    }
    return Game("room", room, **{**said, **more})


def _program(function: Any) -> dict[str, Any]:
    spec = browser_game_for(Study(_game(controls=function)).game_activities["room"])
    program: dict[str, Any] = {}
    exec(spec.source_bundle, program)
    return program


def odd_numbers(keys: Any, mouse: Any) -> Any:
    return {"still": -0.0 * mouse.dx, "whole": 2.0, "part": 0.25, "list": (1.0, 0.5)}


def test_an_action_has_the_same_text_in_python_and_in_javascript() -> None:
    # JavaScript writes -0.0 as 0 and 2.0 as 2, and the digest is of the text.
    action = _program(odd_numbers)["act"]([], 0, 0, False, False)
    assert repr(action) == "{'still': 0, 'whole': 2, 'part': 0.25, 'list': [1, 0.5]}"


def test_the_manifest_says_that_the_study_makes_the_action() -> None:
    spec = browser_game_for(Study(_game()).game_activities["room"])
    told = client_manifest(spec, episode_id="e", interaction_id="i", seat_key="s")
    assert told["controls"] is True


def test_controls_on_the_server_or_beside_keys_are_refused() -> None:
    with pytest.raises(ValueError, match="client_side=True"):
        _game(client_side=False)
    with pytest.raises(ValueError, match="Write one of them"):
        _game(keys={"a": 0}, held_actions=True, default_action=0)


def test_a_package_that_is_not_a_package_file_is_refused() -> None:
    with pytest.raises(ValueError, match="not a package file"):
        _game(packages=["arena.zip"])


def test_a_3d_drawing_on_the_server_says_what_to_write() -> None:
    with pytest.raises(NotImplementedError, match="client_side=True"):
        Surface().sphere("ball", at=(0, 0, 0), radius=1)
