"""Plant and defuse in the browser: for one person, two or ten.

One team carries a spike to site A or B and plants it, and the other team stops them or
defuses it. A team has five players, and all are the same: they have a rifle, heal a
little, and throw a smoke, a grenade and a flash. Nobody comes back in a round. A match
has four rounds, and the teams change sides after two. Everything else is the arena of
``study.py``.

Build the arena one time (see ``README.md``), then, from the top folder::

    uv run python -m examples.arena.spike        # one person
    uv run python -m examples.arena.spike duel   # two people, in two browsers
    uv run python -m examples.arena.spike teams  # ten people, in ten browsers

Scripted players take the places that no person has.
"""

from __future__ import annotations

import math
import sys
from typing import Any, ClassVar

from gymnasium import spaces

from examples.arena.study import (
    BLUE,
    CREAM,
    INK,
    PACKAGE,
    RED,
    Arena,
    Duel,
    Match,
    actions_of_a_person,
    controls,
    draw_clock,
    draw_health,
    draw_message,
    draw_sign,
    draw_world,
    files_for,
    moving_things,
    panel,
    team_color,
)
from mug import Chat, Choice, Form, Game, Human, Lobby, Page, Study

INSTRUCTIONS = """
# Plant and defuse

{who}

The **attackers** are red. They carry a spike to **site A** or **site B** and plant it
there. The **defenders** are blue. They stop them. You play four rounds, and you change
sides after two.

- The attackers win when the spike goes off, 45 seconds after the plant.
- The defenders win when they defuse it, or when it is not planted in 100 seconds.
- A team also wins when all players of the other team are down. After a plant, the
  defenders must still defuse the spike.
- A player who is down comes back in the next round.

How to play:

- Move the **mouse** to look around. **W**, **A**, **S** and **D** walk, and **Space**
  jumps.
- The **left mouse button** fires your **rifle**. A shot to the **head** puts a player
  down at once. The body takes four shots.
- The rifle is exact only when you **stand still** and fire a few shots at a time. The
  cross in the middle opens when your shots go wide.
- You have 25 shots, then the rifle loads for 2.5 seconds. **R** loads it before that.
- **2** takes the **healing gun**: hold the left mouse button and look at a teammate to
  heal them. You can give 100 health in a round. **1** takes the rifle again.
- You have three abilities, each **one time in a round**. They fly where you look, fall
  and bounce:
  - **Q**, a **smoke**: a cloud for 12 seconds that nobody sees through. Shots go
    through it.
  - **E**, a **grenade**: it goes off after 1.5 seconds and hurts players near it.
  - **C**, a **flash**: it goes off after 1 second and blinds everybody who looks at it,
    also you and your team. Look away! The picture then becomes bright for a moment.
- Hold **F** to plant the spike on the yellow ground of a site (4 seconds), or to defuse
  it (7 seconds). You cannot walk or fire while you do this.
- Walk over a spike on the ground to pick it up.
- **Esc** gives the mouse pointer back. Click the picture to play on.
"""

ALONE = """You play with **four teammates** against five other players. All of them are
programs."""
TOGETHER = """You play against **another person**. Each of you has four teammates, who
are programs. The match starts when the other person is here. Then **click the
picture**, so that the mouse belongs to the game."""
TEAMS = """You play with **four teammates** against five other players. All of them are
**people**. First you give yourself a nickname and choose a team, and you can write to
everybody. The match starts when all ten people are here and ready.

In the match only your team reads what you write. Press **Tab** to write, and **Tab**
again to play. **Click the picture**, so that the mouse belongs to the game. The colour
in the lower right corner is the colour of your team. Please stay until the end: if one
person leaves, the match ends for everyone."""

ROUNDS = 4
TEAM = 5  # players of one team
FUSE = 45  # seconds from the plant to the end, as in the rules
PLANT, DEFUSE = 4, 7  # seconds of work, as in the rules
# The scripted players go to site B in these rounds, and to site A in the others.
OTHER_SITE = (1, 2)
# In these rounds more of the scripted defenders wait at site B. So they are right in
# two rounds, and wrong in two.
OTHER_GUARDS = (1, 3)
HEALER_HANDS = ("hands-healer-red", "hands-healer-blue")
HEAL = 5  # what the hands do in the rules of the arena to heal. 6 loads the rifle
HEALTH = 150  # of a player who is not hurt


class SpikeMatch(Match):
    """A match of four rounds. After two, each person plays the other side."""

    after_win = 240
    medics = False
    teams = TEAM
    CHANGES = (*Match.CHANGES, "round", "began", "score", "beeped", "pops")
    CHANGES += ("weapon", "swapped", "shots", "head")
    swap_frames = 15  # a weapon can work after this time

    def make_rules(self) -> Any:
        from mug_arena import Rules

        return Rules(soldiers=TEAM, medics=0, seconds=100, spike=True)

    def scripted(self) -> Any:
        """Return the commands of the scripted players. The defenders do not know which
        site the attackers chose."""
        commands = self.rules.scripted(self.state, other_site=self.round in OTHER_SITE)
        guards = self.rules.scripted(self.state, other_site=self.round in OTHER_GUARDS)
        commands[TEAM:] = guards[TEAM:]
        return commands

    def start(self) -> None:
        super().start()
        self.pops: list[list[float]] = []  # the flashes: x, y, height, age in frames
        self.take_rifles()
        # ``score`` is for the team that attacks first, and for the other one.
        self.round, self.began, self.score = 0, 0, [0, 0]
        self.beeped = 0  # when the spike last made a sound
        self.first_people = getattr(self, "first_people", self.people)
        self.take_sides()

    def take_sides(self) -> None:
        """Give each person the soldier of the side that they play in this round."""
        turned = TEAM if self.round >= ROUNDS // 2 else 0
        self.people = [(player + turned) % (2 * TEAM) for player in self.first_people]

    def take_rifles(self) -> None:
        """Give each person the rifle: weapon 1. Weapon 2 is the healing gun."""
        # The shots of the last moment: from x, y, height, to x, y, height, the player,
        # what it hit, and the age in frames.
        self.shots: list[list[float]] = []
        self.head = [0 for _ in self.people]  # frames that still show a hit to the head
        self.weapon = [1 for _ in self.people]
        self.swapped = [-self.swap_frames for _ in self.people]

    def go_back(self, kept: dict[str, Any]) -> None:
        super().go_back(kept)
        self.take_sides()

    def next_round(self) -> None:
        time, number, score = self.time, self.round + 1, self.score
        super().start()
        self.pops = []
        self.take_rifles()
        self.time, self.steps = time, int(time / self.frames)
        self.healed = [time] * 2 * TEAM
        self.round, self.began, self.score = number, time, score
        self.take_sides()

    def spike(self) -> dict[str, float]:
        """Return the numbers of the spike, and the seconds on the clock."""
        from mug_arena import SPIKE, parts

        numbers = parts(self.state, 2 * TEAM)[2].tolist()
        return {**dict(zip(SPIKE, numbers, strict=True)), "left": float(self.state[-1])}

    def play(self, actions: list[Any]) -> None:
        if self.winner >= 0 and self.time >= self.won_at + self.after_win:
            if self.round == ROUNDS - 1:
                return
            self.next_round()
        self.pops = [[*at, age + 1] for *at, age in self.pops if age < 20]
        self.shots = [[*one, age + 1] for *one, age in self.shots if age < 5]
        self.head = [max(0, left - 1) for left in self.head]
        for who, action in enumerate(actions):
            if action["weapon"] not in (0, self.weapon[who]):
                self.weapon[who] = int(action["weapon"])
                self.swapped[who] = self.time
                self.noise("swap", self.people[who], hears=self.people[who])
        super().play(actions)
        spike = self.spike()
        at = [spike[axis] for axis in "xyz"]
        if self.won_now():
            group = self.winner if self.round < ROUNDS // 2 else 1 - self.winner
            self.score = [won + (team == group) for team, won in enumerate(self.score)]
            if spike["planted"]:
                if self.winner == 1:
                    self.noise("defused", 0)
                elif spike["left"] <= 0:
                    self.noise("boom", 0, at)
        if self.winner >= 0:
            return
        if spike["planted"]:
            # It beeps faster and faster, so a person hears how much time is left.
            gone = FUSE - spike["left"]
            often = 1 if gone < 25 else 2 if gone < 35 else 4 if gone < 40 else 8
            if self.time - self.beeped >= 60 / often:
                self.beeped = self.time
                self.noise("beep", 0, at)
        if spike["user"] >= 0 and self.time % 20 == 0:
            self.noise("key", 0, at)

    def play_step(self, actions: list[Any]) -> None:
        """Play one step of the arena, and remember what the throws did."""
        from mug_arena import FLYING, OPEN, SPENT, THROW, abilities

        hands = []
        for who, action in enumerate(actions):
            use = action["use"]
            if self.time - self.swapped[who] < self.swap_frames:
                self.fire[who] = 0
            elif self.weapon[who] == 2:
                if use == 0 and (action["fire"] or self.fire[who]):
                    use = HEAL
                self.fire[who] = 0
            hands.append({**action, "use": use})
        super().play_step(hands)
        stage, up = THROW.index("stage"), THROW.index("vz")
        old_throws = abilities(self.before, 2 * TEAM)[0].tolist()
        for number, (old, new) in enumerate(
            zip(old_throws, abilities(self.state, 2 * TEAM)[0].tolist(), strict=True)
        ):
            at, kind = new[:3], number % 3
            if new[stage] == FLYING:
                if old[stage] != FLYING:
                    self.noise("throw", number, at)
                elif old[up] < -100 and new[up] > 0:
                    self.noise("bounce", number, at)
            elif new[stage] == OPEN and old[stage] == FLYING:
                self.noise("smoke", number, at)
            elif new[stage] == SPENT and old[stage] == FLYING:
                if kind == 2:
                    self.pops.append([*at, 0])
                    self.noise("flash", number, at)
                    continue
                self.noise("blast", number, at)
                # One blast, and four around it.
                for east, north in ((0, 0), (90, 0), (-90, 0), (0, 90), (0, -90)):
                    x, y, z = at[0] + east, at[1] + north, at[2] + 20
                    land = self.rules.land
                    if land.height(*land.place(x, y)[:2]) * land.cell < z:
                        self.blasts.append([x, y, z, 0])

    def shot(self, number: int, old: list[Any], new: list[Any]) -> None:
        from mug_arena import GEAR, abilities

        gear = abilities(self.state, 2 * TEAM)[1][number].tolist()
        first = GEAR.index("shot_x")
        x, y, z = new[:3]
        hit = gear[GEAR.index("hit")]
        self.shots.append([x, y, z + 68, *gear[first : first + 3], number, hit, 0])
        self.noise("rifle", number, old[:3])

    def show_hit(self, who: int, player: int, lost: list[float]) -> None:
        from mug_arena import BODY, HEAD

        # The shots of this step are the last ones.
        mine = [
            hit for *_, one, hit, _ in self.shots[self.old_shots :] if one == player
        ]
        if HEAD in mine:
            self.head[who] = 30
            self.noise("head", player, hears=player)
        elif BODY in mine:
            self.noise("hit", player, hears=player)
        if HEAD in mine or BODY in mine:
            self.hit[who] = 12

    def happened(self, before: list[Any], now: list[Any]) -> None:
        from mug_arena import CLIP, PLAYER

        self.old_shots = len(self.shots)
        super().happened(before, now)
        clip, load = PLAYER.index("clip"), PLAYER.index("reload")
        for number, (old, new) in enumerate(zip(before, now, strict=True)):
            if new[load] > 0 >= old[load] and new[clip] < CLIP:
                self.noise("swap", number, new[:3])

    def goals_changed(self, before: list[Any], now: list[Any]) -> None:
        from mug_arena import SPIKE

        carrier, planted = SPIKE.index("carrier"), SPIKE.index("planted")
        if now[planted] > before[planted]:
            self.noise("planted", 0)
        elif now[carrier] >= 0 > before[carrier]:
            self.noise("reload", int(now[carrier]), hears=int(now[carrier]))

    def over(self) -> bool:
        return self.round == ROUNDS - 1 and super().over()

    # The longest match: each round has its time to plant, the fuse, and its end.
    length = ROUNDS * ((100 + FUSE) * 60 + after_win + 10)


class SpikeArena(Arena):
    """A match for one person, who attacks first."""

    def make_match(self, people: list[int]) -> Any:
        return SpikeMatch(people)

    def make_actions(self) -> Any:
        return actions_of_a_person(use=spaces.Discrete(7), weapon=spaces.Discrete(3))


class SpikeDuel(Duel):
    """A match for two people. The person ``red`` attacks first."""

    soldiers: ClassVar[dict[str, int]] = {"red": 0, "blue": TEAM}

    def make_match(self, people: list[int]) -> Any:
        return SpikeMatch(people)

    def action_space(self, agent: Any) -> Any:
        return actions_of_a_person(use=spaces.Discrete(7), weapon=spaces.Discrete(3))


class SpikeTeams(SpikeDuel):
    """A match for ten people. The five red ones attack first."""

    soldiers: ClassVar[dict[str, int]] = {
        **{f"red-{number + 1}": number for number in range(TEAM)},
        **{f"blue-{number + 1}": TEAM + number for number in range(TEAM)},
    }


def spike_arena() -> Any:
    """Make the match for one person."""
    return SpikeArena()


def spike_duel() -> Any:
    """Make the match for two people."""
    return SpikeDuel()


def spike_teams() -> Any:
    """Make the match for ten people."""
    return SpikeTeams()


def spike_controls(keys: Any, mouse: Any) -> dict[str, Any]:
    """Make the action of one frame from the keys and the mouse. ``use`` is what the
    hands do besides the weapon: 0 nothing, 1 the spike, 2 a smoke, 3 a grenade, 4 a
    flash, 6 load the rifle. ``weapon`` is 1 or 2 to take that one, and 0 to
    keep what is there."""
    use = 0
    for number, key in ((6, "r"), (4, "c"), (3, "e"), (2, "q"), (1, "f")):
        if key in keys:
            use = number
    weapon = 1 if "1" in keys else 2 if "2" in keys else 0
    return {**controls(keys, mouse), "use": use, "weapon": weapon}


def spike_scene(env: Any) -> dict[str, Any]:
    """Give what the picture needs."""
    from mug_arena import FLYING, GEAR, OPEN, READY, abilities

    match, seen = env.match, moving_things(env)
    land = match.rules.land
    spike = match.spike()
    spike["at"] = land.place(*(spike[axis] for axis in "xyz"))
    if spike["carrier"] >= 0:
        spike["at"] = seen["players"][int(spike["carrier"])]["at"]
    # A scripted player takes the healing gun when it heals.
    for one in seen["players"]:
        one["gun"] = "healer" if one["healing"] >= 0 else "rifle"
        one["head"] = 0
    for who, number in enumerate(match.people):
        one = seen["players"][number]
        one["gun"] = "healer" if match.weapon[who] == 2 else "rifle"
        one["head"] = match.head[who]
        gone = match.time - match.swapped[who]
        one["swap"] = max(0.0, 1 - gone / match.swap_frames)
    left, low = land.origin
    throws, gear = abilities(match.state, 2 * TEAM)
    for one, row in zip(seen["players"], gear.tolist(), strict=True):
        for name in ("blind", "aid", "spread"):
            one[name] = row[GEAR.index(name)]
    flying, smokes = [], []
    for number, (x, y, z, _, _, _, stage, seconds) in enumerate(throws.tolist()):
        if stage == FLYING:
            flying.append((number, land.place(x, y, z)))
        elif stage == OPEN:
            smokes.append((number, land.place(x, y, z), seconds))
    return {
        **seen,
        "spike": spike,
        "flying": flying,
        "smokes": smokes,
        "pops": [(*land.place(*at), age) for *at, age in match.pops],
        "shots": [
            (land.place(*one[:3]), land.place(*one[3:6]), *one[6:])
            for one in match.shots
        ],
        "ready": (throws[:, 6] == READY).reshape(2 * TEAM, 3).tolist(),
        "blinks": match.time - match.beeped < 7,
        "sites": [land.place(*middle) for middle in land.middles],
        "grounds": [
            [
                (one - (low if n % 2 else left)) / land.cell
                for n, one in enumerate(zone[:4])
            ]
            for zone in land.zones
        ],
        "size": land.floor.shape,
        "round": match.round,
        "score": match.score,
        "age": match.time - match.began,  # of the round, in frames
        "ended": match.time - match.won_at if match.winner >= 0 else 0,
    }


def draw_spike(surface: Any, seen: Any, me: Any, player: int) -> None:
    """Draw the spike, the signs over the sites, and the end of the fuse."""
    spike, team = seen["spike"], player // TEAM
    carrier, planted = int(spike["carrier"]), spike["planted"] > 0
    x, y, z = spike["at"]
    went_off = seen["winner"] == 0 and planted and spike["left"] <= 0
    if went_off:
        draw_boom(surface, (x, y, z), seen["ended"])
    elif spike["user"] >= 0 or carrier < 0:
        if carrier == player:  # the person sees it in front of their feet
            x, y = x + 0.8 * math.cos(me["view"]), y + 0.8 * math.sin(me["view"])
        surface.model("spike", "spike", at=(x, y, z))
        bright = seen["blinks"] or not planted
        light = "#ff4b2e" if planted else "#ffd166"
        surface.capsule(
            "spike-light", at=(x, y, z + 0.1), radius=0.1, height=0.54, color=light,
            alpha=0.95 if bright else 0.4, glow=True,
        )  # fmt: skip
        if planted and bright and seen["winner"] < 0:
            surface.disc(
                "spike-ring", at=(x, y, z + 0.03), radius=0.9, color=light, alpha=0.35,
                glow=True,
            )  # fmt: skip
    elif carrier != player:
        # On the back of the player that carries it.
        one = seen["players"][carrier]
        back = (
            x - 0.3 * math.cos(one["yaw"]),
            y - 0.3 * math.sin(one["yaw"]),
            z + 0.95,
        )
        surface.model("spike", "spike", at=back, yaw=one["yaw"], scale=0.6)
    if seen["winner"] >= 0:
        return
    if planted:
        word = "DEFUSE" if team else "PROTECT"
        draw_sign(surface, "sign-spike", word, (x, y, z + 2.6), me, "#ff8a5c")
        return
    for name, (east, north, floor) in zip("AB", seen["sites"], strict=True):
        at = (east, north, floor + 4)
        draw_sign(surface, f"sign-{name}", name, at, me, "#ffc04d")
    if team == 0 and carrier < 0:
        draw_sign(surface, "sign-spike", "SPIKE", (x, y, z + 1.6), me, "#ffd166")


def draw_boom(surface: Any, at: Any, age: int) -> None:
    """Draw the spike that goes off: a ball of light that grows over the site, and
    then smoke. ``age`` is in frames."""
    x, y, z = at
    grown = 1 - (1 - min(1, age / 70)) ** 3
    fades = max(0.0, 1 - age / 150)
    shells = (("#fff6d8", 0.45, 0.9), ("#ffb03b", 0.75, 0.6), ("#e8641b", 1, 0.35))
    for number, (color, wide, alpha) in enumerate(shells):
        if fades > 0:
            surface.sphere(
                f"boom-{number}", at=(x, y, z + 0.5), radius=0.3 + 13 * grown * wide,
                color=color, alpha=round(alpha * fades, 2), glow=True,
            )  # fmt: skip
    if age > 12:
        for ball in range(14):
            turn, up = ball * 2.4, (ball % 5) / 4
            out = 8 * grown * (1.1 - 0.6 * up)
            surface.sphere(
                f"cloud-{ball}",
                at=(
                    x + out * math.cos(turn),
                    y + out * math.sin(turn),
                    z + 0.8 + 7 * grown * up + age * 0.01,
                ),
                radius=0.8 + 1.7 * grown,
                color="#8d8478",
                alpha=round(max(0.0, 0.8 * (1 - age / 235)), 2),
            )


SMOKE_COLOR = "#c9c6bd"


def draw_throws(surface: Any, seen: Any) -> None:
    """Draw what flies, the clouds of smoke, and the light of a flash."""
    for number, (x, y, z) in seen["flying"]:
        color = ("#8d8f8c", "#46542f", "#eceae0")[number % 3]
        surface.sphere(f"throw-{number}", at=(x, y, z + 0.1), radius=0.13, color=color)
        surface.sphere(
            f"glow-{number}", at=(x, y, z + 0.1), radius=0.2,
            color=team_color(number // (3 * TEAM)), alpha=0.45, glow=True,
        )  # fmt: skip
    for number, (x, y, z), left in seen["smokes"]:
        # It opens fast. Its edge is where the rules stop the sight: 4 cells.
        size = min(1, (12 - left) / 0.3 + 0.25) * min(1, left / 0.4 + 0.2)
        surface.sphere(
            f"smoke-{number}", at=(x, y, z), radius=3.9 * size, color=SMOKE_COLOR
        )
        for puff in range(16):
            turn = puff * 2.4 + 0.1 * left
            up = 0.1 + 0.85 * (puff % 6) / 5
            out = math.sqrt(1 - up * up)
            at = (
                x + 3.1 * size * out * math.cos(turn),
                y + 3.1 * size * out * math.sin(turn),
                z + 3.1 * size * up,
            )
            shade = ("#d3d0c7", "#c2bfb6", "#cbc8bf")[puff % 3]
            surface.sphere(
                f"puff-{number}-{puff}", at=at, radius=1.25 * size, color=shade
            )
    for number, (x, y, z, age) in enumerate(seen["pops"]):
        if age < 10:
            surface.sphere(
                f"light-{number}", at=(x, y, z + 0.2), radius=0.5 + 0.12 * age,
                color="#fffbe8", alpha=round(0.95 - 0.09 * age, 2), glow=True,
            )  # fmt: skip


def draw_bullets(surface: Any, seen: Any, watched: int) -> None:
    """Draw the line of each shot, the fire at the rifle, and what it hit."""
    for number, (start, end, player, hit, age) in enumerate(seen["shots"]):
        x, y, z = start
        away = max(0.1, math.dist(start, end))
        way = [(b - a) / away for a, b in zip(start, end, strict=True)]
        flat = max(0.01, math.hypot(way[0], way[1]))
        # The rules fire from the eyes. The line starts at the end of the rifle.
        mine = player == watched
        tip, aside, down = (0.34, 0.065, 0.065) if mine else (1.0, 0.13, 0.12)
        start = (
            x + tip * way[0] + aside * way[1] / flat,
            y + tip * way[1] - aside * way[0] / flat,
            z + tip * way[2] - down,
        )
        color = team_color(player // TEAM)
        if away > 1.5:
            surface.beam(
                f"bullet-{number}", start=start, end=end, width=0.012, color="#ffe9b0",
                alpha=round(0.75 - 0.14 * age, 2),
            )  # fmt: skip
        if age < 2:
            size = 0.013 if mine else 0.1
            surface.sphere(
                f"muzzle-{number}", at=start, radius=size, color="#ffd27a", glow=True
            )
        size, color = (0.05, "#d8cfbd") if hit == 0 else (0.12, color)
        if hit == 2:
            size, color = 0.24, "#ffd166"
        surface.sphere(
            f"hit-{number}", at=end, radius=size + 0.02 * age, color=color,
            alpha=round(0.9 - 0.15 * age, 2), glow=hit == 2,
        )  # fmt: skip


def draw_aim(surface: Any, me: Any) -> None:
    """Draw the cross in the middle. It is as wide as the shots go now. It is yellow for
    a hit to the body, and red with corners for a hit to the head."""
    if me["hurt"]:
        for x, y, w, h in (
            (0, 0, 0.06, 1), (0.94, 0, 0.06, 1), (0, 0, 1, 0.1), (0, 0.9, 1, 0.1),
        ):  # fmt: skip
            surface.rect(x=x, y=y, w=w, h=h, color="#c1121f", alpha=0.02 * me["hurt"])
    if me["health"] <= 0:
        return
    head = me["head"] > 0
    main = "#ff4b2e" if head else "#ffd166" if me["hit"] else "#ffffff"
    # The picture shows 75 degrees from the bottom to the top.
    wide = 0.006 + math.tan(0.003 + me["spread"]) / (2 * math.tan(math.radians(37.5)))
    wide = 0.006 if me["gun"] == "healer" else wide
    for thick, long, color in ((0.0052, 0.0165, INK), (0.0028, 0.0145, main)):
        for way in (-1, 1):
            middle = way * (wide + 0.00725)
            surface.rect(
                x=0.5 + (middle - long / 2) * 9 / 16, y=0.5 - thick / 2,
                w=long * 9 / 16, h=thick, color=color, alpha=0.9,
            )  # fmt: skip
            surface.rect(
                x=0.5 - thick * 9 / 32, y=0.5 + middle - long / 2,
                w=thick * 9 / 16, h=long, color=color, alpha=0.9,
            )  # fmt: skip
    if head:
        for east in (-1, 1):
            for north in (-1, 1):
                points = [
                    (0.5 + east * a * 9 / 16, 0.5 + north * b)
                    for a, b in ((0.02, 0.024), (0.024, 0.02), (0.045, 0.045))
                ]
                surface.polygon(points=points, color=main)
        surface.text(text="HEADSHOT", x=0.53, y=0.47, font_size=22, color=main)
    elif me["hit"]:
        surface.text(text="HIT", x=0.53, y=0.47, font_size=18, color=main)


def draw_sightless(surface: Any, seen: Any, watched: int) -> None:
    """Cover the picture when the eyes are in a smoke, or blind after a flash."""
    x, y, z = seen["players"][watched]["at"]
    for _, at, _ in seen["smokes"]:
        away = math.dist((x, y, z + 1.36), at)
        if away < 4.3:
            alpha = round(min(1, (4.3 - away) / 0.3) * 0.96, 2)
            surface.rect(x=0, y=0, w=1, h=1, color=SMOKE_COLOR, alpha=alpha)
    # One bright moment that gets weaker, and nothing that blinks.
    left = seen["players"][watched]["blind"]
    if left > 0 and seen["players"][watched]["health"] > 0:
        alpha = round(min(1, left / 0.9) * 0.97, 2)
        surface.rect(x=0, y=0, w=1, h=1, color="#f1ede0", alpha=alpha)


def draw_hands(surface: Any, seen: Any, player: int) -> None:
    """Draw the abilities and the weapons of the person, with their keys. An ability
    that is used is dark."""
    me = seen["players"][player]
    names = (("Q", "SMOKE"), ("E", "GRENADE"), ("C", "FLASH"))
    for number, (key, name) in enumerate(names):
        x = 0.625 + 0.066 * number
        is_ready = seen["ready"][player][number]
        panel(surface, x, 0.875, 0.052, 0.075, "#5b4a3c" if is_ready else INK)
        color = CREAM if is_ready else "#6d635a"
        surface.text(text=key, x=x + 0.019, y=0.915, font_size=24, color=color)
        at = x + 0.026 - 0.0036 * len(name)
        surface.text(text=name, x=at, y=0.94, font_size=11, color=color)
    # The rounds in the rifle, or that it loads.
    panel(surface, 0.83, 0.86, 0.14, 0.09, team_color(me["team"]))
    loads = me["reload"] > 0
    text = "LOADS" if loads else f"{me['clip']:.0f}"
    size = 26 if loads else 44
    surface.text(text=text, x=0.845, y=0.93, font_size=size, color=CREAM)
    for shot in range(25):
        color = CREAM if shot < me["clip"] and not loads else INK
        x, y = 0.905 + 0.011 * (shot % 5), 0.877 + 0.0125 * (shot // 5)
        surface.rect(x=x, y=y, w=0.007, h=0.008, color=color)
    # The two weapons. The one in the hands is bright.
    for number, name in ((1, "RIFLE"), (2, f"HEAL {me['aid']:.0f}")):
        x = 0.83 + 0.072 * (number - 1)
        held = (me["gun"] == "healer") == (number == 2)
        panel(surface, x, 0.8, 0.068, 0.036, CREAM if held else "#5b4a3c")
        color = INK if held else CREAM
        surface.text(
            text=f"{number}  {name}", x=x + 0.007, y=0.823, font_size=11, color=color
        )


def ring_of(x: float, y: float, size: float, count: int = 12) -> list[Any]:
    """Return the corners of a round shape. The picture is 16 by 9."""
    turns = [2 * math.pi * one / count for one in range(count)]
    return [(x + size * math.cos(a) * 9 / 16, y + size * math.sin(a)) for a in turns]


def draw_plan(surface: Any, seen: Any, player: int) -> None:
    """Draw the map from above, with the team of the person and what they know."""
    left, top, wide, high = 0.015, 0.027, 0.17, 0.17 * 16 / 9
    rows, columns = seen["size"]
    panel(surface, left, top, wide, high, INK)
    surface.image(image_name="plan-pd_split", x=left, y=top, w=wide, h=high)

    def at(x: float, y: float) -> tuple[float, float]:
        return left + wide * x / columns, top + high * (1 - y / rows)

    for name, (x, y, _) in zip("AB", seen["sites"], strict=True):
        across, down = at(x, y)
        surface.text(
            text=name, x=across - 0.005, y=down + 0.011, font_size=17, color=INK
        )
    for _, (x, y, _), _ in seen["smokes"]:
        across, down = at(x, y)
        size = high * 4 / rows
        surface.polygon(
            points=ring_of(across, down, size), color=SMOKE_COLOR, alpha=0.8
        )
    team, spike = player // TEAM, seen["spike"]
    if team == 0 or spike["planted"]:
        across, down = at(*spike["at"][:2])
        color = "#ff4b2e" if spike["planted"] else "#ffd166"
        surface.polygon(points=ring_of(across, down, 0.017), color=INK)
        surface.polygon(points=ring_of(across, down, 0.014), color=color)
    # The person is last, on top of the others.
    mates = [one for one in range(team * TEAM, team * TEAM + TEAM) if one != player]
    for number in (*mates, player):
        one = seen["players"][number]
        if one["health"] <= 0:
            continue
        across, down = at(*one["at"][:2])
        color = "#ffffff" if number == player else team_color(team)
        if number != player:
            surface.polygon(points=ring_of(across, down, 0.009), color=color)
            continue
        # An arrow that points where the person looks.
        corners = []
        for turn, size in ((0, 0.018), (2.5, 0.014), (-2.5, 0.014)):
            a = one["view"] + turn
            corners.append(
                (across + size * math.cos(a) * 9 / 16, down - size * math.sin(a))
            )
        surface.polygon(points=corners, color=color)


def draw_top(surface: Any, seen: Any, player: int) -> None:
    """Draw the clock or the light of the spike, the rounds that each side won, and who
    still lives."""
    spike = seen["spike"]
    if spike["planted"]:
        # Nobody sees the time of the fuse. A person must listen to the spike.
        panel(surface, 0.455, 0.025, 0.09, 0.062, "#5b2a24")
        size = 0.024 if seen["blinks"] else 0.017
        surface.polygon(points=ring_of(0.5, 0.056, size), color="#ff4b2e")
        surface.polygon(points=ring_of(0.5, 0.056, 0.009), color=CREAM)
    else:
        draw_clock(surface, max(0, math.ceil(spike["left"])))
    team = player // TEAM
    # The people change sides, and their score goes with them.
    group = team if seen["round"] < ROUNDS // 2 else 1 - team
    for side, x in ((team, 0.41), (1 - team, 0.55)):
        won = seen["score"][group if side == team else 1 - group]
        panel(surface, x, 0.025, 0.04, 0.062, team_color(side))
        surface.text(text=str(won), x=x + 0.0125, y=0.071, font_size=28, color=CREAM)
        for place in range(TEAM):
            lives = seen["players"][TEAM * side + place]["health"] > 0
            at = x + 0.0084 * place
            surface.rect(x=at, y=0.1, w=0.0066, h=0.014, color=INK)
            if lives:
                color = team_color(side)
                surface.rect(x=at + 0.001, y=0.102, w=0.0046, h=0.01, color=color)


def draw_progress(surface: Any, word: str, spike: Any, y: float = 0.59) -> None:
    """Draw how far a plant or a defuse is, and how many seconds are left of it. ``y``
    is the top of the bar."""
    planted, done = spike["planted"] > 0, min(1, spike["progress"])
    x, wide = 0.35, 0.3
    color = "#4cc9f0" if planted else "#ffb629"
    panel(surface, x, y, wide, 0.1, INK)
    surface.text(text=word, x=x + 0.012, y=y + 0.042, font_size=20, color=CREAM)
    left = f"{(1 - done) * (DEFUSE if planted else PLANT):.1f} s"
    surface.text(text=left, x=x + wide - 0.05, y=y + 0.042, font_size=20, color=color)
    x, y, wide = x + 0.012, y + 0.056, wide - 0.024
    surface.rect(x=x, y=y, w=wide, h=0.032, color="#5a4a42")
    surface.rect(x=x, y=y, w=wide * done, h=0.032, color=color)
    if planted:  # the first half is kept when the player lets go
        surface.rect(
            x=x + wide / 2 - 0.0015, y=y - 0.006, w=0.003, h=0.044, color=CREAM
        )


def draw_work(surface: Any, seen: Any, player: int, watched: int) -> None:
    """Draw what the person can do with the spike now, or how far it is. A person who
    is down sees how far a teammate is."""
    spike, me = seen["spike"], seen["players"][watched]
    if seen["winner"] >= 0 or me["health"] <= 0:
        return
    planted, team = spike["planted"] > 0, player // TEAM
    user = int(spike["user"])
    if user == watched:
        draw_progress(surface, "DEFUSING" if planted else "PLANTING", spike)
        return
    if user >= 0 and user // TEAM == team:  # only one player at a time can do it
        word = "A TEAMMATE DEFUSES" if planted else "A TEAMMATE PLANTS"
        draw_progress(surface, word, spike, y=0.15)  # not where the person aims
        return
    if watched != player:
        return
    x, y, z = me["at"]
    word = ""
    if team == 1 and planted:
        near = math.dist((x, y), spike["at"][:2]) < 2 and abs(z - spike["at"][2]) < 2
        if near and spike["progress"] > 0:
            draw_progress(surface, "HALF DONE: HOLD F", spike)
        elif near:
            word = "Hold F to defuse"
    elif spike["carrier"] == player:
        on_site = any(
            left <= x <= right and low <= y <= high and abs(z - site[2]) < 2.5
            for (left, low, right, high), site in zip(
                seen["grounds"], seen["sites"], strict=True
            )
        )
        word = "Hold F to plant" if on_site else ""
        panel(surface, 0.4, 0.9, 0.17, 0.052, "#ffb629")
        words = "YOU HAVE THE SPIKE"
        surface.text(text=words, x=0.414, y=0.934, font_size=16, color=INK)
    if word:
        panel(surface, 0.42, 0.66, 0.16, 0.05, INK)
        at = 0.5 - 0.0045 * len(word)
        surface.text(text=word, x=at, y=0.694, font_size=20, color=CREAM)


def draw_words(surface: Any, seen: Any, player: int, watched: int) -> None:
    """Draw how a round starts and ends, and what a person sees who is down."""
    spike, team, winner = seen["spike"], player // TEAM, seen["winner"]
    large, small, color = "", "", team_color(team)
    if winner >= 0:
        if winner == 0:
            off = spike["planted"] and spike["left"] <= 0
            small = "The spike went off" if off else "The defenders are down"
        elif spike["planted"]:
            small = "The spike is defused"
        else:
            small = (
                "The time is over" if spike["left"] <= 0 else "The attackers are down"
            )
        large = "ROUND WON" if winner == team else "ROUND LOST"
        if seen["round"] == ROUNDS - 1:
            group = 1 - team
            mine, theirs = seen["score"][group], seen["score"][1 - group]
            large = (
                "DRAW" if mine == theirs else "YOU WIN" if mine > theirs else "YOU LOSE"
            )
            large += f"  {mine} : {theirs}"
        color = BLUE if winner else RED
    elif seen["age"] < 240:
        large = "YOU DEFEND" if team else "YOU ATTACK"
        small = "Stop the spike at A and B" if team else "Take the spike to site A or B"
        small = f"Round {seen['round'] + 1} of {ROUNDS}:  {small}"
    elif seen["players"][player]["health"] <= 0:
        words = "You are down until the next round"
        if watched != player:
            words += ". You see what a teammate sees"
        wide = 0.0083 * len(words) + 0.03
        panel(surface, 0.5 - wide / 2, 0.84, wide, 0.05, INK)
        at = 0.5 - wide / 2 + 0.015
        surface.text(text=words, x=at, y=0.873, font_size=18, color=CREAM)
    if large:
        draw_message(surface, large, color)
        wide = 0.0083 * len(small) + 0.03
        panel(surface, 0.5 - wide / 2, 0.42, wide, 0.045, INK)
        surface.text(
            text=small, x=0.5 - wide / 2 + 0.015, y=0.45, font_size=18, color=CREAM
        )


def spike_render(surface: Any, step: Any) -> None:
    """Draw the match through the eyes of the person. A person who is down sees what
    a teammate sees."""
    seen, player = step.info["scene"], step.info["player"]
    players = seen["players"]
    first = player // TEAM * TEAM
    lives = [one for one in range(first, first + TEAM) if players[one]["health"] > 0]
    watched = player if player in lives or not lives else lives[0]
    me = players[watched]
    works = seen["spike"]["user"] == player
    draw_world(surface, seen, player, "pd_split", watched=watched, hands=not works)
    draw_throws(surface, seen)
    draw_bullets(surface, seen, watched)
    draw_spike(surface, seen, me, player)
    draw_sightless(surface, seen, watched)
    draw_aim(surface, players[player])
    draw_plan(surface, seen, player)
    draw_top(surface, seen, player)
    draw_work(surface, seen, player, watched)
    draw_health(surface, players[player], HEALTH)
    if players[player]["health"] > 0:
        draw_hands(surface, seen, player)
    # The browser gets a model when it is drawn for the first time. These wait far under
    # the map, so that the first person who takes the healing gun does not see a gap.
    for name in ("healer-body-red", "healer-body-blue", *HEALER_HANDS):
        surface.model(f"ready-{name}", name, at=(0, 0, -500))
    draw_words(surface, seen, player, watched)


def spike_study(people: int = 1) -> Study:
    """Return the ordered activities one participant walks through. ``people`` is how
    many play one match: 1, 2 or 10."""
    make, agents, who = {
        1: (spike_arena, ["agent"], ALONE),
        2: (spike_duel, list(SpikeDuel.soldiers), TOGETHER),
        10: (spike_teams, list(SpikeTeams.soldiers), TEAMS),
    }[people]
    return Study(
        Form(
            "consent",
            Choice(
                "agree",
                "I have read the information sheet and agree to take part.",
                ["yes", "no"],
            ),
        ),
        Page("instructions", INSTRUCTIONS.format(who=who)),
        Game(
            "spike",
            make,
            client_side=True,
            seats={agent: Human() for agent in agents},
            controls=spike_controls,
            scene=spike_scene,
            render=spike_render,
            assets=files_for("pd_split"),
            packages=[str(PACKAGE)],
            size=(1120, 630),
            # With ten people, each one chooses a team. Two people are matched.
            lobby=Lobby({"Red": agents[:TEAM], "Blue": agents[TEAM:]}, team_chat=True)
            if people == 10
            else None,
            chat=Chat("talk", max_messages=200) if people == 10 else None,
            start_button=people == 1,  # people who play together start together
        ),
        Page("debrief", "# Thank you\n\nThat is the end of the study."),
    )


if __name__ == "__main__":
    how = sys.argv[1] if len(sys.argv) > 1 else "alone"
    spike_study({"alone": 1, "duel": 2, "teams": 10}[how]).run()
