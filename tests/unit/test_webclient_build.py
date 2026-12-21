"""The client that MUG serves is the build of the TypeScript source in ``ts/``."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[2]
_TSC = _REPO / "ts" / "node_modules" / ".bin" / "tsc"
_SERVED = _REPO / "mug" / "webclient"


def _scripts(root: Path) -> dict[str, str]:
    return {
        str(path.relative_to(root)): path.read_text(encoding="utf-8")
        for folder in ("client", "kernel")
        for path in sorted((root / folder).rglob("*.js"))
    }


def test_the_committed_client_is_the_build_of_the_source(tmp_path: Path) -> None:
    """After a change in ``ts/src``, run ``npm run build:web`` in ``ts/``."""
    if not _TSC.exists():
        pytest.skip("the TypeScript compiler is not installed: npm install in ts/")
    built = subprocess.run(
        [str(_TSC), "-p", "tsconfig.web.json", "--outDir", str(tmp_path)],
        cwd=_REPO / "ts",
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert built.returncode == 0, built.stdout
    fresh, served = _scripts(tmp_path), _scripts(_SERVED)
    assert sorted(fresh) == sorted(served), (
        "a served file has no source, or the reverse"
    )
    stale = [name for name in fresh if fresh[name] != served[name]]
    assert not stale, f"build the client again (npm run build:web in ts/): {stale}"
