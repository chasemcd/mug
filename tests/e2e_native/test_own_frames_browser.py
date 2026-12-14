"""A real browser shows the frames an environment draws itself, in both clients."""

from __future__ import annotations

from pathlib import Path

import pytest
from playwright.sync_api import Page

from mug.content import Game, Human
from tests.e2e_native.example_server import ink, one_game_study, serving
from tests.e2e_native.test_ts_client_browser import (
    _BOOTSTRAP,  # pyright: ignore[reportPrivateUsage]
    _assemble_web_root,  # pyright: ignore[reportPrivateUsage]
)
from tests.unit.game.test_own_frames import KEYS, Dot

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize("client", ["javascript", "typescript"])
def test_a_game_with_no_render_is_seen_and_moves(
    page: Page, tmp_path: Path, client: str
) -> None:
    mounted = {}
    if client == "typescript":
        if not _BOOTSTRAP.exists():
            pytest.skip("ts/dist-web is not built; run `npm run build:web` in ts/")
        mounted["web_root"] = _assemble_web_root(tmp_path)
    study = one_game_study("dot", Game("dot", Dot, seats={"agent": Human()}, **KEYS))

    with serving(study, **mounted) as url:
        page.goto(url)
        page.get_by_role("button", name="Continue").click()
        page.wait_for_selector("canvas", timeout=10_000)
        page.wait_for_function(
            "() => { const c = document.querySelector('canvas');"
            " return c && c.getContext('2d').getImageData(0, 0, c.width, c.height)"
            ".data.some((v) => v !== 0); }",
            timeout=15_000,
        )
        first = ink(page)
        # The game starts after a countdown, so give the square time to move.
        later = first
        for _ in range(40):
            page.wait_for_timeout(250)
            later = ink(page)
            if later is None or first is None or later != first:
                break

    assert first is not None and later is not None
    # The whole canvas is painted (a white frame with a red square), in two colours.
    assert first["painted"] == first["pixels"]
    assert first["colours"] >= 2
    # The square moved, so the picture changed.
    assert first["signature"] != later["signature"]
