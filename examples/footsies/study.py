"""Footsies in the browser: one person against an opponent that acts by chance.

Footsies is a small fighting game by HiFight. The game here is FootsiesGym: the
rules in C, compiled to WebAssembly, so the browser of the participant runs the
same code that a policy is trained on. The server checks each run afterwards.

The opponent is a place-holder: it takes a random action on each frame. A
trained policy replaces it later.

Install the game, then run the study from the top folder of the repository::

    uv pip install 'footsies-gym>=1.2'
    uv run python -m examples.footsies.study
"""

from __future__ import annotations

import random
from pathlib import Path
from typing import Any, ClassVar

from pettingzoo import ParallelEnv

from examples.footsies.sprite_data import ANIMATION, FRAMES, HUD
from mug import Bot, Choice, Form, Game, Human, Likert, Page, Study, Text
from mug.content.assets import Image, Sheet
from mug.game.controllers import HeuristicController

INSTRUCTIONS = """
# Footsies

You are the fighter on the left. Knock out your opponent to win a round. The
first fighter to win three rounds wins the match.

- **Left arrow** moves back. Hold it to guard.
- **Right arrow** moves forward.
- **Space** attacks. One attack does not win.
- Press **Space** two times quickly for the special attack. It wins.
- Or hold **Space** for one second, then release it.

In this version your opponent moves and attacks by chance.
"""

DEBRIEF = """
# Thank you

That is the end of the study.
"""

# The picture is 16 units wide and 9 units high. A fighter picture is 6 by 5.
WIDE, HIGH = 6 / 16, 5 / 9
# The places below are from the Unity game, which is 1600 by 900.
# The feet of the fighters, as a part of the height.
GROUND = 0.70
# One unit of the game (the stage is 10 units wide), as a part of the width.
UNIT = 145 / 1600


class Match(ParallelEnv):  # type: ignore[type-arg]
    """A match of Footsies: FootsiesGym (the C rules), with the start and the end
    of the game around it.

    FootsiesGym starts the fight on the first frame and stops on the frame of the
    knock-out. The game itself shows "READY", then "FIGHT", and holds on "K.O.".
    ``Match`` adds those frames, and plays rounds until one fighter has won three.
    The fighters do not move in the added frames.

    ``player_frame_skip`` gives, for each fighter, how many frames pass from one
    choice to the next. ``player_action_delay`` gives, for each fighter, how many
    frames pass before a choice starts. A person has 1 and 0.
    """

    metadata: ClassVar[dict[str, Any]] = {
        "name": "footsies_match",
        "render_fps": 60,
    }
    # The start of a round, as the Unity game shows it: "READY", a short
    # time with no word, then "FIGHT". The fight starts after three seconds.
    # shortcut: the words do not fade in and out; add that if it is missed.
    ready = 180  # frames before the fighters can move
    ready_until = 85  # "READY" goes away
    fight_from, fight_until = 110, 175  # "FIGHT" is on the screen
    hold = 150  # frames of "K.O." before the next round
    to_win = 3  # rounds: the first fighter to win three wins the match
    most_rounds = 5  # a round with no knock-out has no winner
    max_steps = most_rounds * (ready + 3600 + hold)  # a round: one minute

    def __init__(
        self,
        player_frame_skip: dict[str, int],
        player_action_delay: dict[str, int],
    ) -> None:
        import footsiesgym

        self.player_frame_skip = player_frame_skip
        self.player_action_delay = player_action_delay
        self.game: Any = footsiesgym.make(
            backend="c",
            frame_skip=1,
            action_delay=0,
            max_t=3600,
            return_fight_state_in_infos=True,
        )
        self.possible_agents = list(self.game.possible_agents)
        self.agents = list(self.possible_agents)
        self.seed: Any = None
        self.frame = self.round_from = self.rounds = 0
        self.over_at: int | None = None
        self.wins = {"p1": 0, "p2": 0}
        self.seen: Any = {}
        self.state: Any = {}
        self.chosen: dict[str, list[int]] = {}

    def observation_space(self, agent: Any) -> Any:
        return self.game.observation_space(agent)

    def action_space(self, agent: Any) -> Any:
        return self.game.action_space(agent)

    def reset(self, seed: Any = None, options: Any = None) -> Any:
        self.agents = list(self.possible_agents)
        self.seed, self.frame, self.rounds = seed, 0, 0
        self.wins = {"p1": 0, "p2": 0}
        self.start_round()
        return self.seen, self.infos()

    def start_round(self) -> None:
        self.round_from, self.over_at = self.frame, None
        self.rounds += 1
        self.chosen = {agent: [] for agent in self.possible_agents}
        self.seen, infos = self.game.reset(seed=self.seed)
        self.state = dict(infos["p1"])

    def get_state(self) -> Any:
        """Give all of the match at this frame. Rollback netcode (GGPO)
        keeps it, and gives it to ``set_state`` to go back to this frame."""
        # shortcut: reads the C state through private names of FootsiesGym
        # 1.2.0; use its own get_state when FootsiesGym has one.
        return {
            "game": self.game._c_env._env.state.copy(),
            "fighting": list(self.game.agents),
            "seen": self.seen,
            "state": dict(self.state),
            "wins": dict(self.wins),
            "chosen": {agent: list(told) for agent, told in self.chosen.items()},
            "counts": (self.frame, self.round_from, self.rounds, self.over_at),
            "seed": self.seed,
        }

    def set_state(self, state: Any) -> None:
        """Go back to a frame that ``get_state`` gave."""
        self.game._c_env._env.state = state["game"]
        self.game.agents = list(state["fighting"])
        self.seen, self.state = dict(state["seen"]), dict(state["state"])
        self.wins, self.seed = dict(state["wins"]), state["seed"]
        self.chosen = {agent: list(told) for agent, told in state["chosen"].items()}
        self.frame, self.round_from, self.rounds, self.over_at = state["counts"]

    def infos(self) -> Any:
        """Give the state of the fight, the rounds that each fighter has won,
        and the word that is on the screen."""
        into = self.frame - self.round_from
        word = ""
        if self.over_at is not None:
            knocked_out = self.state["p1_is_dead"] or self.state["p2_is_dead"]
            word = "ko" if knocked_out else ""
        elif into < self.ready_until:
            word = "ready"
        elif self.fight_from <= into < self.fight_until:
            word = "fight"
        state = dict(
            self.state,
            word=word,
            p1_rounds=self.wins["p1"],
            p2_rounds=self.wins["p2"],
        )
        return {agent: state for agent in self.possible_agents}

    def paced(self, actions: Any, into: int) -> Any:
        """Give the actions that the fighters do on frame ``into`` of a fight.

        A fighter chooses on each frame that its frame skip divides. The choice
        starts after its action delay and stays until the next choice starts.
        Before its first choice starts, the fighter does nothing.
        """
        done: dict[str, int] = {}
        for agent in self.possible_agents:
            skip = self.player_frame_skip[agent]
            if into % skip == 0:
                self.chosen[agent].append(int(actions[agent]))
            at = (into - self.player_action_delay[agent]) // skip
            done[agent] = self.chosen[agent][at] if at >= 0 else 0
        return done

    def step(self, actions: Any) -> Any:
        self.frame += 1
        no_reward = dict.fromkeys(self.possible_agents, 0.0)
        no = dict.fromkeys(self.possible_agents, False)
        if self.frame - self.round_from <= self.ready:
            return self.seen, no_reward, no, no, self.infos()
        if self.over_at is None:
            into = self.frame - self.round_from - self.ready - 1
            acted = self.paced(actions, into)
            self.seen, rewards, ended, cut, infos = self.game.step(acted)
            self.state = dict(infos["p1"])
            if ended["p1"] or cut["p1"]:
                self.over_at = self.frame
                for player, other in (("p1", "p2"), ("p2", "p1")):
                    if self.state[f"{other}_is_dead"]:
                        self.wins[player] += 1
            return self.seen, rewards, no, no, self.infos()
        # After the round the rules have stopped. The fall plays to its end,
        # and then the winner takes the winning pose.
        held = self.frame - self.over_at
        knocked_out = self.state["p1_is_dead"] or self.state["p2_is_dead"]
        for player in ("p1", "p2"):
            self.state[f"{player}_current_action_frame"] += 1
            if held == 60 and knocked_out and not self.state[f"{player}_is_dead"]:
                self.state[f"{player}_current_action_id"] = 510
                self.state[f"{player}_current_action_frame"] = 0
        if held < self.hold:
            return self.seen, no_reward, no, no, self.infos()
        won = max(self.wins.values()) >= self.to_win
        if won or self.rounds >= self.most_rounds:
            over = dict.fromkeys(self.possible_agents, True)
            return self.seen, no_reward, over, no, self.infos()
        self.start_round()
        return self.seen, no_reward, no, no, self.infos()


def footsies() -> Any:
    """Make the match of this study. The person acts on each frame with no delay.
    The opponent chooses on each fourth frame, and its choice starts eight frames
    later."""
    return Match(
        player_frame_skip={"p1": 1, "p2": 4},
        player_action_delay={"p1": 0, "p2": 8},
    )


def random_fighter(observation: Any) -> int:
    """Play the opponent: one of the six actions, by chance."""
    return random.randrange(6)


def render(surface: Any, step: Any) -> None:
    """Draw the stage and the two fighters from the state of the game."""
    surface.rect(x=0, y=0, w=1, h=1, color="#ffffff")
    surface.image(image_name="window", x=2.5 / 160, y=2.5 / 90, w=155 / 160, h=65 / 90)
    state = step.info
    if not state:
        return
    for player in ("p1", "p2"):
        frame = state[f"{player}_current_action_frame"]
        picture = "m0"
        for first, last, name in ANIMATION.get(
            state[f"{player}_current_action_id"], ()
        ):
            if first <= frame <= last:
                picture = name
        if not state[f"{player}_is_face_right"]:
            picture += "_flip"
        # A fighter that is hit shakes from side to side.
        shake = state[f"{player}_sprite_shake_position"] / 1600
        middle = 0.5 + state[f"{player}_position_x"] * UNIT + shake
        surface.image(
            image_name="fighter",
            frame=picture,
            x=middle - WIDE / 2,
            y=GROUND - HIGH,
            w=WIDE,
            h=HIGH,
        )
        # The guard that the fighter has left: three shields at the start.
        for shield in range(state[f"{player}_guard_health"]):
            from_edge = (10 + 12.5 * shield) / 160
            surface.image(
                image_name="guard",
                x=from_edge if player == "p1" else 1 - from_edge - 10 / 160,
                y=8.5 / 90,
                w=10 / 160,
                h=10 / 90,
            )
    # Under the window: the two names, the title, and three round marks each.
    words = [("p1", 10, 70), ("p2", 140, 70), ("title", 58, 76)]
    for mark in range(3):
        p1_won = mark < state["p1_rounds"]
        p2_won = mark < state["p2_rounds"]
        words.append(("round_won" if p1_won else "round_empty", 10 + 9 * mark, 79))
        words.append(("round_won" if p2_won else "round_empty", 142 - 9 * mark, 79))
    # In the window, above the fighters: READY, FIGHT, or K.O.
    if state["word"]:
        words.append((state["word"], 55, 8.5))
    for name, left, top in words:
        _, _, wide, high = HUD[name]
        surface.image(
            image_name="hud",
            frame=name,
            x=left / 160,
            y=top / 90,
            w=wide / 160,
            h=high / 90,
        )


def footsies_study() -> Study:
    """Return the ordered activities one participant walks through."""
    return Study(
        Form(
            "consent",
            Choice(
                "agree",
                "I have read the information sheet and agree to take part.",
                ["yes", "no"],
            ),
        ),
        Page("instructions", INSTRUCTIONS),
        Game(
            "fight",
            footsies,
            client_side=True,
            seats={"p1": Human(), "p2": Bot(HeuristicController(random_fighter))},
            keys={
                "ArrowLeft": 1,
                "ArrowRight": 2,
                " ": 3,
                ("ArrowLeft", " "): 4,
                ("ArrowRight", " "): 5,
            },
            held_actions=True,
            default_action=0,
            fps=60,
            render=render,
            size=(640, 360),
            start_button=True,
            assets=[
                Sheet("fighter", "assets/sprites/fighter.png", frames=FRAMES),
                Image("window", "assets/sprites/window.png"),
                Image("guard", "assets/sprites/guard.png"),
                Sheet("hud", "assets/sprites/hud.png", frames=HUD),
            ],
        ),
        Form(
            "post-survey",
            Likert("difficulty", "How hard was it to control the fighter?", scale=7),
            Text("comments", "Anything to add? (optional)", required=False),
        ),
        Page("debrief", DEBRIEF),
        asset_root=str(Path(__file__).resolve().parent),
    )


if __name__ == "__main__":
    footsies_study().run()
