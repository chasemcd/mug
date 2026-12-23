#!/usr/bin/env bash
# Build the arena for its two studies: its package, and all its 3D models.
#
#   examples/arena/build.sh path/to/experimentation/arena
#
# It reads the arena's rules (native/arena.h) and maps there, and changes nothing there.
# The result goes to examples/arena/dist, which git ignores: the arena is not public.
# Emscripten 3.1.58 (`emcc`) must be on the path: Pyodide 0.26.2 uses that version.
set -euo pipefail
arena="${1:?give the folder of the arena}"
maps=(cp_sunshine pd_split)
here="$(cd "$(dirname "$0")" && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cp -r "$here/package/." "$work"
for map in "${maps[@]}"; do cp "$arena/maps/$map.npz" "$work/mug_arena/"; done
# The same arithmetic in the two builds: no fused multiply-add and no fast math.
flags=(-O2 -std=c++17 -ffp-contract=off -fno-fast-math -I "$arena/native")
g++ "${flags[@]}" -fPIC -shared "$work/arena_capi.cpp" -o "$work/mug_arena/arena_native.lib"
emcc "${flags[@]}" -sSIDE_MODULE=1 "$work/arena_capi.cpp" -o "$work/mug_arena/arena_wasm.so"
mkdir -p "$here/dist"
uv build --wheel --out-dir "$here/dist" "$work"
for map in "${maps[@]}"; do
    (cd "$here/../.." && uv run --no-sync python -m examples.arena.art.town "$work/mug_arena/$map.npz" "$here/dist")
done
(cd "$here/../.." && uv run --no-sync python -m examples.arena.art.people "$here/dist")
uv pip install --no-deps --reinstall "$here"/dist/mug_arena-*.whl
