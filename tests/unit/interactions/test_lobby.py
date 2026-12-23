"""People choose a team, a name and "ready" in one lobby.

These modules use ASD-STE100 Simplified Technical English.
"""

from __future__ import annotations

import pytest

from mug.interactions.lobby import LobbyRefusal, OpenLobby, clean_name


def _lobby(*names: str) -> OpenLobby:
    lobby = OpenLobby({"Red": ["r1", "r2"], "Blue": ["b1", "b2"]})
    for name in names:
        lobby.join(name)
        lobby.change(name, {"name": name})
    return lobby


def test_the_match_waits_for_each_seat_and_each_ready() -> None:
    lobby = _lobby("Ann", "Bo", "Cy")
    for name, team in (("Ann", "Blue"), ("Bo", "Red"), ("Cy", "Blue")):
        lobby.change(name, {"team": team})
        lobby.change(name, {"ready": True})
    assert not lobby.complete  # a seat is free
    lobby.join("Di", "Di")
    lobby.change("Di", {"team": "Red"})
    assert lobby.full and not lobby.complete  # Di is not ready
    lobby.change("Di", {"ready": True})
    assert lobby.complete
    assert lobby.seats() == {"Ann": "b1", "Bo": "r1", "Cy": "b2", "Di": "r2"}


def test_a_full_team_and_a_name_in_use_are_refused() -> None:
    lobby = _lobby("Ann", "Bo", "Cy")
    lobby.change("Ann", {"team": "Red"})
    lobby.change("Bo", {"team": "Red"})
    with pytest.raises(LobbyRefusal, match="Red is full"):
        lobby.change("Cy", {"team": "Red"})
    with pytest.raises(LobbyRefusal, match="already called"):
        lobby.change("Cy", {"name": " ann "})
    # A person who gives the seat back lets another one change team.
    lobby.change("Ann", {"team": None})
    lobby.change("Cy", {"team": "Red"})
    lobby.leave("Bo")
    assert [one["name"] for one in lobby.view("Cy")["teams"][0]["people"]] == ["Cy"]


def test_ready_needs_a_name_and_a_team_and_then_nothing_changes() -> None:
    lobby = OpenLobby({"Red": ["r"], "Blue": ["b"]})
    lobby.join("x")
    for asked in ({"ready": True}, {"team": "Red"}):
        with pytest.raises(LobbyRefusal, match="nickname"):
            lobby.change("x", asked)
    lobby.change("x", {"name": "Ann"})
    lobby.change("x", {"team": "Red"})
    lobby.change("x", {"ready": True})
    with pytest.raises(LobbyRefusal, match="You are ready"):
        lobby.change("x", {"team": "Blue"})
    lobby.change("x", {"ready": False})
    lobby.change("x", {"team": "Blue"})
    assert lobby.team_of("x") == "Blue"


@pytest.mark.parametrize("bad", [None, 7, "", "  ", "a" * 21, "a\u202eb", "a\u200bb"])
def test_a_name_that_is_not_safe_to_show_is_refused(bad: object) -> None:
    with pytest.raises(LobbyRefusal):
        clean_name(bad)


def test_a_name_is_made_tidy() -> None:
    assert clean_name("  Zo\u0065\u0301   X ") == "Zoé X"
