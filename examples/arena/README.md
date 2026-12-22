# Arena

These documents use ASD-STE100 Simplified Technical English.

A small team shooter in the browser of the participant. The person is the red soldier,
and scripted players of the arena play the other three. In a duel, a second person is the
blue soldier, and each of the two has a scripted medic. The rules are the arena's own C
code, compiled to WebAssembly. The server plays each run again with the same rules and
compares the two, so a recorded run is a checked run.

```bash
# emcc (Emscripten 3.1.58) must be on the path
examples/arena/build.sh path/to/experimentation/arena
uv run python -m examples.arena.study        # one person
uv run python -m examples.arena.study duel   # two people: open it in two browser windows
```

The arena is not public. `build.sh` reads its rules (`native/arena.h`) and its map, and
writes the result to `examples/arena/dist`, which git ignores. **Build again when the
arena changes.**

| File | What it holds |
| --- | --- |
| `study.py` | The game for one person, the controls, the drawing, the pages |
| `package/` | The Python package around the C rules. It has its own `sin`, `cos` and `atan2`, because the browser and the server must get the same last digit |
| `art/` | Code that makes the art: textures, the town, the players. No file of Team Fortress 2 is used |
| `sounds/` | Recorded sounds from the public domain. Its README names each source |

## Time

The screen shows 60 frames in a second, and the arena counts time in steps of its own
(`STEP_SECONDS` of the package). The view turns on every frame. Everything else moves
smoothly from the last step to this one, so a person sees it up to one step late.

## Two people

Each browser plays the whole match, and the two send each other only what the people do.
When an action arrives late, the browser goes back to that frame and plays the frames
again (rollback, as in GGPO). For this, `Duel` gives its whole state and takes it back
(`get_state` and `set_state`).

- An action counts 2 frames (0.03 seconds) after the person makes it. This hides a small
  delay of the connection.
- The server gets the match in parts of 5 seconds while the two play, so it has most of
  a match that somebody leaves.
- The two browsers find each other with the public STUN servers of Google, or with those
  in `MUG_STUN_URLS`. Behind a strict firewall they need a TURN server too: set
  `MUG_TURN_URLS` and `MUG_TURN_SECRET`.

## What is not done

- The other players follow the arena's script. Trained policies do not play yet.
- There is no music.
