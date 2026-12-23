"""The lobby and the conversation of one browser peer-to-peer group.

The coordinator owns the sockets and the match. This module holds what a group has
before and beside the match: who is in the lobby (``mug.interactions.lobby``), and the
conversation that starts there and goes on while they play. It writes to no socket.

These modules use ASD-STE100 Simplified Technical English.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from mug.conversation.room import ChatRoom, RoomChannel, RoomMember
from mug.interactions.lobby import OpenLobby
from mug.interactions.types import Interaction
from mug.kernel import VersionStamp, etag
from mug.kernel.refs import StudyVersionRef
from mug.storage import Store

# What a key of a recorded cast can be (API-06).
_CAST_KEY = re.compile(r"[a-z][a-z0-9]*(?:[-_.][a-z0-9]+)*")


@dataclass(frozen=True)
class TalkSeat:
    """The place of one person in the conversation of their group."""

    room: ChatRoom
    actor_id: str


@dataclass(frozen=True)
class TalkConfig:
    """What a conversation of a group is made from."""

    channel: str
    store: Store
    now: Callable[[], datetime]
    # A person has the same actor on each connection, so a page that loads again
    # still shows their own messages as theirs.
    actor_of: Callable[[str], str]
    study_version: StudyVersionRef


class PeerTalk:
    """One conversation of one group, in the lobby and beside the match."""

    def __init__(
        self, config: TalkConfig, interaction_id: str, teams: Sequence[str] = ()
    ) -> None:
        self._config = config
        self._team_channel = {
            team: f"{config.channel}-team-{number}"
            for number, team in enumerate(teams, start=1)
        }
        self.room = ChatRoom(
            store=config.store,
            interaction_id=interaction_id,
            channels=[
                RoomChannel(key=config.channel),
                *(RoomChannel(one, "team") for one in self._team_channel.values()),
            ],
            now=config.now,
        )

    def seat(self, visit_id: str, name: str) -> TalkSeat:
        """Let one person into the conversation, or give them their new name."""
        actor_id = self._config.actor_of(visit_id)
        member = self.room.member(actor_id)
        if member is None:
            self.room.add_member(
                RoomMember(actor_id, (self._config.channel,), name=name)
            )
        else:
            member.name = name
        return TalkSeat(self.room, actor_id)

    def to_team(self, visit_id: str, team: str) -> str:
        """Let one person write to their team only. Return the channel."""
        member = self.room.member(self._config.actor_of(visit_id))
        assert member is not None, "a person with a team has a name"
        channel = self._team_channel[team]
        member.channels = (channel,)
        return channel

    def opened(self, seat_of_visit: Mapping[str, str]) -> Interaction:
        """Return the record of who is in the conversation, by their seat."""
        cast = {
            seat
            if _CAST_KEY.fullmatch(seat)
            else f"seat-{number}": self._config.actor_of(visit)
            for number, (visit, seat) in enumerate(seat_of_visit.items(), start=1)
        }
        visits = list(seat_of_visit)
        return Interaction(
            interaction_id=self.room.interaction_id,
            study_version=self._config.study_version,
            visit_ids=visits,
            cast=cast,
            channels=list(self.room.channel_keys),
            status="active",
            version=VersionStamp(
                revision=1, etag=etag({"cast": dict(cast), "visits": visits})
            ),
        )


@dataclass
class LobbyRun:
    """One open lobby and its conversation. A person is named by their connection."""

    lobby: OpenLobby
    talk: PeerTalk | None = None


@dataclass(frozen=True)
class LobbyPlace:
    """What one person chose in the lobby, for the records."""

    nickname: str
    team: str
    seat: str
    episode_id: str


__all__ = ["LobbyPlace", "LobbyRun", "PeerTalk", "TalkConfig", "TalkSeat"]
