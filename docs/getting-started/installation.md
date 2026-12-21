# Installation

MUG needs Python 3.10 or later and a modern web browser.

!!! warning "Install from source for now"

    The release on PyPI (`0.1.3`) is the earlier Flask runtime, which this
    documentation no longer describes. Until the next release, install MUG from
    the repository.

```bash
git clone https://github.com/chasemcd/mug
cd mug
uv sync --all-extras
```

## What the extras are

| Extra | What it adds | When you need it |
| --- | --- | --- |
| `serve` | `uvicorn`, the server that runs a study | Always, to run a study |
| `game` | `gymnasium` and `pettingzoo` | A study with a game |
| `llm` | `httpx`, for the Ollama, Anthropic, and OpenAI adapters | A study with a language-model seat |
| `postgres` | `asyncpg` | A deployment that keeps its data in Postgres |

A study of forms and conversations needs no environment package, so `game` is
optional.

## Environments are the study's choice

MUG installs no simulation environment. An example installs the one it uses:

```bash
uv pip install cogrid==0.3.2   # examples/cogrid (Overcooked)
uv pip install slimevb         # examples/slime_volleyball
uv pip install onnxruntime     # to run an exported policy on the server
```

## Check the installation

```bash
uv run python -m examples.mountain_car.native_demo
```

Open <http://127.0.0.1:8000>. You see a consent form, then the game.

Next: [Quick Start](quick-start.md).
