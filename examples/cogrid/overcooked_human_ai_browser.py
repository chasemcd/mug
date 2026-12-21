"""Overcooked with two AI partners, run entirely in the participant's browser.

The same study as ``overcooked_human_ai``, with one argument changed: each game
says ``client_side=True``. Nothing steps on the server. The kitchen runs in the
participant's own browser through Pyodide. The partner written by hand is plain
Python in the same program, and the trained network is scored beside it by the
browser's build of the inference runtime that the server uses.

Choose this over the server-run version when the study must scale past what one
server can step, when a round trip per frame would be felt, or when the deployment
must do no per-participant computing at all. The cost is the download: the browser
fetches a Python runtime, the environment package, and the model before the first
round, so the study does that while the participant reads the instructions.

**What is recorded, and what verification means here.** The browser writes the
episode and reports it. The server re-executes the same program under the reported
actions and checks every state hash, which is what turns the report into evidence.
The trained partner is scored by a runtime the server has no copy of, so its
decisions travel with the run and are replayed into the re-execution.

Run it with::

    uv run python -m examples.cogrid.overcooked_human_ai_browser

Install the environment first: ``uv pip install cogrid==0.3.2``. The server needs
no inference runtime: the model is served to the browser, not run here.
"""

from __future__ import annotations

from examples.cogrid.overcooked_human_ai import overcooked_human_ai_study
from mug import Study


def overcooked_human_ai_browser_study() -> Study:
    """Return the human-AI study, with each kitchen in the browser."""
    return overcooked_human_ai_study(client_side=True)


if __name__ == "__main__":
    overcooked_human_ai_browser_study().run()
