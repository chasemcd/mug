"""One lobby: people give themselves a name, choose a team and say they are ready.

The matchmakers of this layer choose a group for the participants. In a lobby the
participants do it themselves. This module holds the rules of one lobby and nothing
else: no socket, no clock and no store. The caller names each person with a key of its
own, sends the changes in, and shows the result of ``view`` to each person.

These modules use ASD-STE100 Simplified Technical English.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, cast

# Long enough for a name, short enough for a chat line and a list.
MAX_NAME = 20


class LobbyRefusal(ValueError):
    """A change that the lobby does not take. The person reads the message."""


@dataclass
class Person:
    """One person in the lobby. ``name`` is empty until they give one."""

    name: str = ""
    seat: str | None = None
    ready: bool = False


def clean_name(raw: Any) -> str:
    """Return a name that is safe to show to other people, or refuse it."""
    if not isinstance(raw, str):
        raise LobbyRefusal("Write a nickname.")
    name = " ".join(unicodedata.normalize("NFKC", raw).split())
    if not name:
        raise LobbyRefusal("Write a nickname.")
    if len(name) > MAX_NAME:
        raise LobbyRefusal(f"A nickname has {MAX_NAME} characters or fewer.")
    # This also refuses marks that turn the text around or that nobody can see.
    if not name.isprintable():
        raise LobbyRefusal("Use letters, numbers and signs in a nickname.")
    return name


class OpenLobby:
    """The people of one lobby, and the seat that each one chose."""

    def __init__(self, teams: Mapping[str, Sequence[str]]) -> None:
        self.teams = {team: tuple(seats) for team, seats in teams.items()}
        self.people: dict[str, Person] = {}

    @property
    def size(self) -> int:
        """Return how many people the match needs."""
        return sum(len(seats) for seats in self.teams.values())

    @property
    def full(self) -> bool:
        """Say whether nobody else can come in."""
        return len(self.people) >= self.size

    @property
    def complete(self) -> bool:
        """Say whether each seat has a person and each person is ready."""
        return self.full and all(one.ready for one in self.people.values())

    def team_of(self, key: str) -> str | None:
        """Return the team that one person chose, or None."""
        seat = self.people[key].seat
        return next((team for team, seats in self.teams.items() if seat in seats), None)

    def join(self, key: str, name: str = "") -> None:
        """Let one person in. ``name`` is the one that they gave before."""
        if self.full:
            raise LobbyRefusal("This lobby is full.")
        self.people[key] = Person()
        if name and not self._taken(key, name):
            self.people[key].name = name

    def leave(self, key: str) -> None:
        """Take one person out. Their seat is free again."""
        self.people.pop(key, None)

    def change(self, key: str, asked: Mapping[str, Any]) -> None:
        """Make the one change that a person asked for: a name, a team, or ready."""
        me = self.people[key]
        if "name" in asked:
            self._to_change(me)
            name = clean_name(asked["name"])
            if self._taken(key, name):
                raise LobbyRefusal(f"Somebody here is already called {name}.")
            me.name = name
        elif "team" in asked:
            self._to_change(me)
            self._sit(key, asked["team"])
        elif "ready" in asked:
            if asked["ready"] is True and (not me.name or me.seat is None):
                raise LobbyRefusal("Give a nickname and choose a team first.")
            me.ready = asked["ready"] is True

    def view(self, key: str) -> dict[str, Any]:
        """Return what one person sees of the lobby."""
        me = self.people[key]
        sitting = {one.seat: (who, one) for who, one in self.people.items()}

        def shown(who: str, one: Person) -> dict[str, Any]:
            return {"name": one.name, "ready": one.ready, "you": who == key}

        return {
            "type": "lobby",
            "me": {"name": me.name, "team": self.team_of(key), "ready": me.ready},
            "size": self.size,
            "here": len(self.people),
            "teams": [
                {
                    "name": team,
                    "seats": len(seats),
                    "people": [
                        shown(*sitting[seat]) for seat in seats if seat in sitting
                    ],
                }
                for team, seats in self.teams.items()
            ],
            "no_team": [
                shown(who, one) for who, one in self.people.items() if one.seat is None
            ],
        }

    def _to_change(self, me: Person) -> None:
        """Refuse a change of somebody who said that they are ready."""
        if me.ready:
            raise LobbyRefusal("You are ready. Press “Not ready” to change this.")

    def _taken(self, key: str, name: str) -> bool:
        """Say whether another person of this lobby has the name."""
        return any(
            who != key and one.name.casefold() == name.casefold()
            for who, one in self.people.items()
        )

    def _sit(self, key: str, team: Any) -> None:
        """Give a person a free seat of a team. ``None`` gives the seat back."""
        me = self.people[key]
        if team is None:
            me.seat = None
            return
        if not me.name:
            raise LobbyRefusal("Give a nickname first.")
        if not isinstance(team, str) or team not in self.teams:
            raise LobbyRefusal("There is no such team.")
        if self.team_of(key) == team:
            return
        taken = {one.seat for one in self.people.values()}
        free = [seat for seat in self.teams[team] if seat not in taken]
        if not free:
            raise LobbyRefusal(f"{team} is full.")
        me.seat = free[0]

    def seats(self) -> dict[str, str]:
        """Return the seat of each person, when the lobby is complete."""
        return {who: cast("str", one.seat) for who, one in self.people.items()}


__all__ = ["MAX_NAME", "LobbyRefusal", "OpenLobby", "Person", "clean_name"]
