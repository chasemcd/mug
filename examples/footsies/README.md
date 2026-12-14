# Footsies

These documents use ASD-STE100 Simplified Technical English.

Footsies is a small fighting game by HiFight. This example runs it **in the
browser of the participant**. The game is FootsiesGym: the rules in C, compiled
to WebAssembly, and a PettingZoo environment around them. The server steps each
run again with the native library and compares the states, so a recorded run is
a checked run.

```bash
uv pip install 'footsies-gym>=1.2' # needs Python 3.12 and a C compiler
uv run python -m examples.footsies.study
```

| File | What it holds |
| --- | --- |
| `study.py` | The study: the game for one person, the drawing, the pages |
| `sprite_data.py` | Where each picture is in the sheet, and which picture each frame of each action shows |
| `extract_sprites.py` | The tool that made `sprite_data.py` and `assets/sprites` from the Unity project |
| `assets/sprites/` | The pictures. **They are GPL-3.0**: see `NOTICE.md` in that folder |

## The match

FootsiesGym starts the fight on the first frame and stops on the frame of the
knock-out. `Match` in `study.py` puts the start and the end of the game around
it: "READY", then "FIGHT" (three seconds, as in the Unity game), and a hold on "K.O." while the loser
falls and the winner takes the winning pose. The fighters do not move in these
frames. A match is the first to three rounds, and five rounds at the most (a
round that runs the full minute has no winner). The names, the title and the round marks under the window come from
the art of the game.

## What is not done

- **The opponent acts by chance.** It is a place-holder (`random_fighter` in
  `study.py`). A trained policy replaces it later.
- **The browser needs FootsiesGym 1.2.0 or later on PyPI.** The browser
  installs the same version that the server has, by name. Version 1.1.0 has no
  browser support.
- The legacy study around the game (seven training conditions, the surveys) is
  not ported. It was a Unity WebGL build before; the old files are in
  `assets/web_gl` and `static`.
