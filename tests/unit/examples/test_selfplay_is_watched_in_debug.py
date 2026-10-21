"""The self-play kitchen runs in debug mode always.

Watching two models cook is what the study is for, and the drawer -- what each
chef was asked, what came back, what it did -- is how it is watched. An
environment variable a watcher has to know about is a drawer most watchers never
open.

These modules use ASD-STE100 Simplified Technical English.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


def test_the_selfplay_app_serves_the_debug_notes() -> None:
    pytest.importorskip("cogrid", reason="uv pip install cogrid==0.3.2")
    from examples.cogrid.overcooked_llm_selfplay import build

    client = TestClient(build())
    assert client.get("/_debug").status_code == 200, (
        "the self-play study is not in debug mode, so the drawer is never built"
    )
    assert client.get("/_debug/notes").status_code == 200
