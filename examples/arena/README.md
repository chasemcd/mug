# Arena

These documents use ASD-STE100 Simplified Technical English.

A small team shooter in the browser of the participant. One person plays, or two against
each other, and scripted players of the arena play all the others.

There are two games, each on its own map:

- **Control points** (`study.py`): take the five points of the map.
- **Plant and defuse** (`spike.py`): the attackers bring a spike to site A or B, plant it
  and protect it until it goes off. The defenders stop them or defuse it. A match has four
  rounds, and the people change sides after two. Hold **F** to plant or to defuse.
  A team has **five** players, and all are the same: each has a rifle (**1**), a healing
  gun that gives 100 health in a round (**2**), and one smoke (**Q**), one grenade (**E**)
  and one flash (**C**). A shot to the head puts a player down, and the body takes four.
  A flash makes the picture bright for up to 2.5 seconds, so tell participants who are
  sensitive to light about it.

The rules are the arena's own C
code, compiled to WebAssembly. The server plays each run again with the same rules and
compares the two, so a recorded run is a checked run.

```bash
# emcc (Emscripten 3.1.58) must be on the path
examples/arena/build.sh path/to/experimentation/arena
uv run python -m examples.arena.study        # one person
uv run python -m examples.arena.study duel   # two people: open it in two browser windows
uv run python -m examples.arena.spike        # plant and defuse, one person
uv run python -m examples.arena.spike duel   # plant and defuse, two people
uv run python -m examples.arena.spike teams  # plant and defuse, ten people and a lobby
```

The arena is not public. `build.sh` reads its rules (`native/arena.h`) and its two maps, and
writes the result to `examples/arena/dist`, which git ignores. **Build again when the
arena changes.**

| File | What it holds |
| --- | --- |
| `study.py` | Control points: the match, the controls, the drawing, the pages |
| `spike.py` | Plant and defuse: the rounds, the spike, its signs and its display. It uses the match and the drawing of `study.py` |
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

## Ten people and the lobby

People do not get a team from MUG here: they choose one. `spike_study` writes it like this:

```python
Game(
    "spike",
    ...,
    lobby=Lobby({"Red": red_agents, "Blue": blue_agents}, team_chat=True),
    chat=Chat("talk", max_messages=200),
)
```

- Each person writes a nickname, joins a team and presses "Ready". The match starts when
  all ten are ready. A person who comes when the lobby is full gets a new lobby.
- The nickname is the name in the lobby and in each conversation of the study after it.
- Everybody can talk in the lobby. With `team_chat=True`, only the team reads the
  messages of the match. **Tab** goes to the conversation and back to the game.
- `forms.csv` has the nickname, the team, the seat and the `episode_id` of each person. A
  nickname can be a real name, so treat it as personal data.
- Without `lobby=`, MUG forms the group and gives the teams by chance.

## What is not done

- The lobby waits as long as people need. There are no scripted players for empty places,
  and nobody can remove a person who is not ready.

- The other players follow the arena's script. Trained policies do not play yet.
- In plant and defuse, the scripted players go to site A in rounds 1 and 4 and to site B in
  rounds 2 and 3. A person who plays often can learn this.
- There is no music.
