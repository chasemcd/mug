"""The self-play kitchen runs in debug mode always.

Watching two models cook is what the study is for, and the drawer -- what each
chef was asked, what came back, what it did -- is how it is watched. An
environment variable a watcher has to know about is a drawer most watchers never
open.

These modules use ASD-STE100 Simplified Technical English.
"""

from __future__ import annotations

import runpy
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from fastapi.testclient import TestClient


def test_the_selfplay_study_starts_with_the_debug_notes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pytest.importorskip("cogrid", reason="uv pip install cogrid==0.3.2")
    served: list[Any] = []

    def serve(app: Any, **_: Any) -> None:
        served.append(app)

    monkeypatch.setattr(uvicorn, "run", serve)
    monkeypatch.delenv("MUG_DEBUG", raising=False)
    monkeypatch.chdir(tmp_path)  # the data file of the run goes here

    # Start the example as ``python -m`` does, with no server.
    runpy.run_module("examples.cogrid.overcooked_llm_selfplay", run_name="__main__")

    client: Any = TestClient(served[0])
    assert client.get("/_debug").status_code == 200, (
        "the self-play study is not in debug mode, so the drawer is never built"
    )
    assert client.get("/_debug/notes").status_code == 200
