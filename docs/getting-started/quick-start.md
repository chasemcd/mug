# Quick Start

This page builds the smallest whole study: one person, one Gymnasium task, and
the activities around it. The finished code is `examples/mountain_car/` in the
repository.

## 1. Write the study

A study is an ordered list of activities. A participant meets them in the order
you write them.

```python
# study.py
from mug import Choice, Form, Game, Human, Likert, Page, Study

study = Study(
    Form(
        "consent",
        Choice("agree", "I agree to take part.", ["yes", "no"]),
    ),
    Page("instructions", "# Drive the car\n\nUse the **left** and **right** arrows."),
    Game("play", "MountainCar-v0", seats={"agent": Human()}),
    Form("survey", Likert("difficulty", "How hard was the task?", scale=7)),
    Page("debrief", "# Thank you"),
)

study.run()
```

MountainCar draws with pygame, so install it one time:

```bash
uv pip install "gymnasium[classic-control]"
```

The parts:

- **`Form`** asks questions and records the answers. `Choice`, `Likert`, and
  `Text` are the fields.
- **`Page`** shows Markdown.
- **`Game`** plays an environment. The second argument is the environment: a
  Gymnasium id, an environment class, or a function of your own that returns
  the environment (Gymnasium or PettingZoo). MUG reads the agents, the actions,
  the frame rate, and the episode length from the environment.
- **`seats`** says who plays each of the environment's agents. It is a map from
  the environment's agent name to `Human()`, `Bot(...)`, or `Model(...)`.
MountainCar declares its own key bindings, so this study writes none. For an
environment that does not, give `Game` the `keys`, `held_actions`, and
`default_action` arguments.

## 2. Run it

```bash
uv run python study.py
```

Open <http://127.0.0.1:8000> and walk through the study. Press Ctrl+C to stop it.

## 3. Draw the game yourself (optional)

Without more code, MUG shows the frames that the environment draws itself. A
`render` function of your own gives a sharper picture. It draws one frame on a `Surface` from what the step returned:

```python
def render(surface, state):
    """Draw one frame. Coordinates are relative: 0.0 to 1.0."""
    position = float(state.observation[0])
    x = (position + 1.2) / 1.8
    surface.line(points=[(0.0, 0.8), (1.0, 0.8)], color="#964b00", object_id="ground")
    surface.circle(x=x, y=0.77, radius=0.03, color="#101010", object_id="car")


Game("play", "MountainCar-v0", seats={"agent": Human()}, render=render)
```

A game that runs in the browser must have a `render` function.

## 4. Choose where the environment steps

The environment steps on the server by default. It can also step in the
participant's browser, through Pyodide, with the server verifying the run
afterwards. `examples/mountain_car/browser_demo.py` runs MountainCar that way:

```bash
uv run python -m examples.mountain_car.browser_demo
```

The game is the same game with one word added:

```python
Game("play", "MountainCar-v0", client_side=True, seats={"agent": Human()}, render=render)
```

MUG sends the environment and your `render` function to the browser. The
`render` function can use other functions and constants of its own file, and
the standard library. For now a browser game has one agent, and no `hud=` or
`scene=`.

## 5. Get the data

`study.run()` keeps the recorded data in the file `mug-data.db`, beside the
study. The data is still there after you stop and start the study. To read it,
write it as CSV tables:

```bash
uv run mug data out
```

This command writes files that open in a spreadsheet:

- `out/participants.csv`: the participant ID of each visit (see below).
- `out/forms.csv`: one row for each answer to a question of a form.
- `out/steps.csv`: one row for each frame of a game, with the action, the
  reward, and the seed of the episode.
- `out/messages.csv`: one row for each message of a conversation.

### Who took part

The address of the study names the participant. When a person opens
`http://127.0.0.1:8000`, MUG gives them a new ID (a UUID) and sends them to
`http://127.0.0.1:8000/<ID>`, so two windows are two people. You can also choose
the ID, and send each person their own address: `/alice`, or a `/` and then their
Prolific ID. An ID has letters, digits, `-` and `_`, and at most 64 of them.

- A person who opens their address again continues where they stopped. When you
  change the study, they start again.
- An ID is not a password: anyone who has the address can continue as that person.
- `participants.csv` gives the ID of each `visit_id`. Leave this file out when you
  share the data.

A study with `login=Google()` or launch tickets does not use an ID in the address.

### Data to fine-tune a model

The same command writes `out/examples.jsonl`. Each line is one training example
in the chat format that fine-tuning tools read:

```json
{"messages": [{"role": "user", "content": "..."}, {"role": "assistant", "content": "..."}],
 "metadata": {"source": "model", "kind": "game", "episode_id": "...", "seat": "...", "frame": 12}}
```

- A line with `"source": "model"` is a real model call: the exact prompt that
  MUG sent, and the exact answer. MUG keeps this for each model call.
- A line with `"source": "human"` is a move of a person: the prompt that the
  model would get in the place of the person, and what the person did as the
  answer. In a game, MUG writes a line when the action of the person changes.
  In a conversation or a workspace, it writes a line for each message and each
  change to the document.
- `metadata` joins a line to the tables (`episode_id`, `seat`, and `frame` to
  `steps.csv`; `visit_id` and `conversation` to `messages.csv`).

To choose which examples to train on, give the study label functions. A label
is a function that gets one example and the tables, and returns a dict:

```python
from mug.labels import edit_kept, reward, survey

def early(example, data):
    return {"early": example["metadata"].get("frame", 0) < 100}

study = Study(..., labels=[reward, edit_kept, survey, early])
```

Then name the study when you write the data. Each example gets
`metadata["labels"]`:

```bash
uv run mug data out --study study:study
```

MUG does not record the observation of each frame by default. An environment
that gives the same result for the same seed can be played again from the seed
and the actions. To record the observations, and the picture of each frame when
the environment draws its own, write
`Game("play", "MountainCar-v0", seats={"agent": Human()}, record_observations=True)`.

A deployment keeps its data in Postgres. Set `MUG_PG_DSN`, and `study.run()` and
`mug data` use it:

```bash
MUG_PG_DSN=postgresql://user:password@localhost/mug uv run python study.py
```

`mug export` writes the full dataset with its digests; `mug --help` lists the
other commands.

## 6. Work on a document with a model (optional)

A `Workspace` is an activity where a participant and a model work on one
document and talk at the same time.

```python
from mug import Model, Study, Workspace


def flights(origin: str, destination: str) -> list[str]:
    """Find the flights between two cities."""
    return [f"{origin} to {destination}, 09:00"]


study = Study(
    Workspace(
        "plan",
        Model("llama3.2", prompt="Help to plan a trip.", tools=[flights]),
        document="# Trip plan\n",
        idle_after=60,
    ),
)

if __name__ == "__main__":
    study.run()
```

- The participant sees the document and a conversation. Both sides can change
  the document.
- The model acts after a message, after a change to the document, and (with
  `idle_after`) one time when the participant does nothing for that many
  seconds. It can write a message, change the document, or do nothing.
- `tools` is a list of your Python functions. The model reads the name, the
  arguments, and the docstring of each, and can call them. A `Chat` can have
  tools also. A game seat cannot.
- `mug data out` also writes `documents.csv` (each version of the document and
  who made it) and `tools.csv` (each tool call and its result).

## 7. Ask participants to sign in (optional)

A study can ask each participant to sign in with a Google account. One account
can then take the study one time: a person who signs in again, on any browser,
continues the visit that they have.

```python
from mug import Google, Study

study = Study(..., login=Google())
```

- By default MUG keeps no email address. It keeps a one-way handle of the
  account, which tells it that the same person came back.
- `Google(keep_email=True)` also keeps the email address, apart from the
  research data. The sign-in page tells the participant. `mug data` does not
  write the address. This command writes which visit belongs to which address:

  ```bash
  uv run mug participants people.csv
  ```

To set it up, make an OAuth client in the Google Cloud console (type "Web
application"), add `<the address of your study>/login/google/callback` as an
authorized redirect URI, and give MUG the id and the secret:

```bash
export MUG_GOOGLE_CLIENT_ID=...
export MUG_GOOGLE_CLIENT_SECRET=...
uv run python study.py
```

On your own computer the address is `http://localhost:8000`. Behind a proxy,
also set `MUG_PUBLIC_URL` to the public address of the study.

## Where to go next

The [examples](../examples/index.md) show the other things a study can do: two
participants in one game, a trained policy as a partner, a language model that
plays and talks, and a preference judgement between two model replies.
