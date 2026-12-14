"""A real browser shows a workspace: one shared document and a conversation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Page, expect

from mug import Model, Study, Workspace
from mug import Page as Words
from mug.providers import ModelCall, ModelCompletion, Usage
from tests.e2e_native.example_server import serving
from tests.e2e_native.test_ts_client_browser import (
    _BOOTSTRAP,  # pyright: ignore[reportPrivateUsage]
    _assemble_web_root,  # pyright: ignore[reportPrivateUsage]
)

pytestmark = pytest.mark.e2e


async def _partner(call: ModelCall) -> ModelCompletion:
    """Add one line to the document it was shown, and say so."""
    payload: Any = call.payload
    prompt = str(payload["messages"][0]["content"])
    shown = prompt.split("<document>\n")[-1].split("\n</document>")[0]
    return ModelCompletion(
        outcome="completed",
        resolved_model="fake-local",
        usage=Usage(input_tokens=1, output_tokens=1, cost_micros=0),
        output={
            "text": f"I added a line.\n<document>\n{shown}\n- by partner\n</document>"
        },
    )


@pytest.mark.parametrize("client", ["javascript", "typescript"])
def test_a_person_and_a_model_change_one_document(
    page: Page, tmp_path: Path, client: str
) -> None:
    mounted = {}
    if client == "typescript":
        if not _BOOTSTRAP.exists():
            pytest.skip("ts/dist-web is not built; run `npm run build:web` in ts/")
        mounted["web_root"] = _assemble_web_root(tmp_path)
    study = Study(
        Workspace(
            "plan",
            Model("fake-local", prompt="Help.", adapter=_partner),
            document="# Plan",
        ),
        Words("end", "# Thank you"),
    )

    with serving(study, **mounted) as url:
        page.goto(url)
        # The document is found by its label, as a screen reader finds it.
        box = page.get_by_label("The shared document")
        expect(box).to_have_value("# Plan", timeout=10_000)

        # The participant changes the document. The model sees it and adds a line.
        box.fill("# Plan\n- by me")
        expect(box).to_have_value("# Plan\n- by me\n- by partner", timeout=10_000)
        talk = page.get_by_test_id("chat-transcript")
        expect(talk).to_contain_text("I added a line.")

        # A message also wakes the model, which changes the document again.
        page.get_by_label("Your message").fill("One more, please.")
        page.keyboard.press("Enter")
        expect(box).to_have_value(
            "# Plan\n- by me\n- by partner\n- by partner", timeout=10_000
        )
        page.screenshot(path=str(tmp_path / f"workspace-{client}.png"))
        print("SCREENSHOT", tmp_path / f"workspace-{client}.png")
