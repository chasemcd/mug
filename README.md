# Multi-User Gymnasium (MUG)

![PyPI - Version](https://img.shields.io/pypi/v/multi-user-gymnasium)
![PyPI - Downloads](https://img.shields.io/pypi/dm/multi-user-gymnasium)

<div align="center">
  <img src="docs/assets/images/mug_logo.png" alt="MUG logo" width="300"/>
</div>

Multi-User Gymnasium (MUG) converts [Gymnasium](https://gymnasium.farama.org/) and [PettingZoo](https://pettingzoo.farama.org/) environments into browser-based, multi-user experiments. It enables Python simulation environments to be accessed online, allowing humans to interact with them individually or alongside AI agents and other participants.

## What does MUG offer?

- **Same environment, training to deployment.** Run user experiments in the browser against the exact same simulation environments you use to train your AI agents without any rewrites or ports.
- **In-browser execution.** Python environments and AI policies can run client-side for zero-latency experiences for participants. Heavier environments---or those that can't be compiled to run in the browser---can be run on the server.
- **Multi-human Experiments.** Built-in networking, rollback netcode, and waiting rooms for multi-participant experiments.
- **Study orchestration.** Forms, pages, games, conversations, treatment assignment, and data export out of the box.
- **Language-model partners.** A model can hold a seat in the game, talk with participants while it plays, and have its replies judged.

Get started by reading the [documentation](https://multi-user-gymnasium.readthedocs.io/).

## Installation

The release on PyPI is the earlier runtime. Until the next release, install from
the repository:

```bash
git clone https://github.com/chasemcd/mug && cd mug
uv sync --all-extras
```

**MUG installs no simulation environment.** The environment is the study's own
choice, so an example installs its own:

```bash
uv pip install cogrid==0.3.2   # examples/cogrid — Overcooked
uv pip install slimevb         # examples/slime_volleyball
uv pip install onnxruntime     # to score a trained policy on the server
```

An example says which package it wants rather than failing part way through a
run, and each example directory has a README with the command.

<div align="center">
  <img src="docs/assets/images/overcooked_example.apng" alt="Overcooked human-AI demo" width="600"/>
</div>


## Development

MUG uses [uv](https://docs.astral.sh/uv/) for package management. From a cloned repository:

```bash
# Create the environment and install all dependencies (serve, game, llm, test, docs)
uv sync --all-extras

# The example environments are not dependencies; the tests that need one skip
# without it. Install them to run the whole suite.
uv pip install cogrid==0.3.2 slimevb onnxruntime

# Run the tests. The browser tests run as their own process
# (they need `uv run playwright install chromium`).
uv run pytest --ignore tests/e2e_native
uv run pytest tests/e2e_native

# Run an example
uv run python -m examples.slime_volleyball.human_ai
```

Dependencies are locked in `uv.lock`; after changing dependencies in
`pyproject.toml`, run `uv lock` and commit the updated lockfile.

### Releasing

Bump `version` in `pyproject.toml`, then build and publish with uv:

```bash
uv build
uv publish  # reads UV_PUBLISH_TOKEN or prompts for PyPI credentials
```

## Citation

If you use MUG in your research, please cite:

```bibtex
@article{mcdonald2026cogrid,
  title={CoGrid \& the Multi-User Gymnasium: A Framework for Multi-Agent Experimentation},
  author={McDonald, Chase and Gonzalez, Cleotilde},
  journal={arXiv preprint arXiv:2604.15044},
  year={2026}
}
```

## MUG in the Wild

Below are a list of projects that have used MUG. If you use it in your research, please let us know or open a PR for it to be added here.

```bibtex
@article{mcdonald2025controllable,
  title={Controllable Complementarity: Subjective Preferences in Human-AI Collaboration},
  author={McDonald, Chase and Gonzalez, Cleotilde},
  journal={arXiv preprint arXiv:2503.05455},
  year={2025}
}
```

## Acknowledgements

- This project was originally inspired by the work by Carroll et al. in their [Overcooked-AI demo](https://github.com/HumanCompatibleAI/overcooked-demo/tree/master). Most notably in the use of their Overcooked environment and assets in our examples, as well as the use of Phaser (with their client-server implementation).
