"""A real browser shows two replies, and the participant picks one and rates them."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page, expect

from examples.preference_chat.ollama import LocalCounsellor
from examples.preference_chat.study import preference_chat_study
from mug.agents.adapters import HttpRequest, HttpResponse, adapter_for
from tests.e2e_native.example_server import serving

pytestmark = pytest.mark.e2e

_DRAFTS = ["Which matters more, money or time?", "Write down what you would regret."]


class _Runner:
    """A model runner that answers from a script, with no network."""

    def __init__(self) -> None:
        self.asked = 0

    async def __call__(self, request: HttpRequest) -> HttpResponse:
        text = _DRAFTS[self.asked % len(_DRAFTS)]
        self.asked += 1
        return HttpResponse(
            status=200,
            body={
                "model": "llama3.2",
                "message": {"role": "assistant", "content": text},
                "prompt_eval_count": 1,
                "eval_count": 1,
            },
        )


def test_a_participant_picks_a_reply_and_the_judgement_is_recorded(page: Page) -> None:
    study = preference_chat_study(
        LocalCounsellor(), adapter=adapter_for("oss", transport=_Runner())
    )
    with serving(study) as url:
        page.goto(url)
        for name in ("agree", "data-sharing"):
            page.locator(f"label:has(input[name='{name}'][value='yes'])").click()
        page.get_by_role("button", name="Continue").click()
        page.get_by_role("button", name="Continue").click()

        box = page.get_by_label("Your message")
        box.fill("Should I move?")
        page.keyboard.press("Enter")

        # The two replies are options in one named group, and nothing is sent yet.
        panel = page.get_by_test_id("chat-candidates")
        expect(panel).to_be_visible(timeout=15_000)
        expect(panel.get_by_role("radiogroup")).to_be_visible()
        send = page.get_by_test_id("chat-candidate-send")
        expect(send).to_be_disabled()
        # The participant cannot write until they choose.
        expect(box).to_be_disabled()

        # No scale starts with a mark, so an axis nobody answers records nothing.
        assert page.locator("[data-testid=chat-axis] input:checked").count() == 0
        # The label draws over the radio, so the keyboard marks it.
        page.get_by_label("Reply B is 1 of", exact=False).first.focus()
        page.keyboard.press("Space")
        said = panel.get_by_text("You said: Reply B is 1 of", exact=False)
        expect(said.first).to_be_visible()

        panel.locator("label.option").nth(1).click()
        expect(send).to_have_text("Go on with Reply B")
        send.click()

        # The panel goes away only when the server says the judgement is recorded.
        # The thread then goes on, and the box opens again.
        expect(panel).to_be_hidden(timeout=10_000)
        expect(box).to_be_enabled()
