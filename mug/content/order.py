"""Steps that stay together, and steps that come in a random order.

A study is a list of steps, and each participant meets them in the written order.
Two wrappers change that::

    Study(
        consent,
        Shuffle(
            Sequence(round_with_partner_one, page_after_one),
            Sequence(round_with_partner_two, page_after_two),
        ),
        survey,
    )

``Sequence`` holds steps that stay together, in the written order. ``Shuffle``
gives its items to each participant in a random order. An item is one step or one
``Sequence``. MUG makes the draw from the seed of the visit and records the order,
so a participant who loads the page again keeps the same order.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from mug.visits.design import Order, Treatment


class Sequence:
    """Steps that stay together, in the order they are written."""

    def __init__(self, *steps: Any) -> None:
        if not steps:
            raise ValueError("a Sequence needs one step at least")
        for step in steps:
            if isinstance(step, Sequence | Shuffle):
                # shortcut: one level only; allow more when a study needs it.
                raise ValueError(
                    f"a Sequence holds steps. It cannot hold a {type(step).__name__}."
                )
        self.steps = steps


class Shuffle:
    """Items that each participant meets in a random order.

    An item is one step, or a ``Sequence`` of steps that stay together.

    ``balanced=True`` uses each possible order equally often across the
    participants (counterbalancing). Without it, each participant gets an order by
    chance, and a small study can have more of one order than of another.
    """

    def __init__(self, *items: Any, balanced: bool = False) -> None:
        if len(items) < 2:
            raise ValueError("a Shuffle needs two items at least")
        if balanced and len(items) > 5:
            # shortcut: balance counts each possible order, and six items have
            # 720 orders; use a Latin square when a study needs more items.
            raise ValueError(
                "a balanced Shuffle can hold five items at most. "
                "Use balanced=False for more."
            )
        for item in items:
            if isinstance(item, Shuffle):
                # shortcut: one level only; allow more when a study needs it.
                raise ValueError("a Shuffle cannot hold a Shuffle")
        self.items = tuple(
            item if isinstance(item, Sequence) else Sequence(item) for item in items
        )
        self.balanced = balanced


@dataclass(frozen=True)
class Shuffled:
    """One ``Shuffle`` as a study holds it: the activity keys of each item.

    ``order`` is a within-subject factor with one level per item ("n1", "n2", ...).
    It is how the order is drawn, counted and recorded with the code that does
    this for a treatment.
    """

    items: tuple[tuple[str, ...], ...]
    order: Treatment

    @property
    def keys(self) -> tuple[str, ...]:
        """Every activity key in this shuffle, in the written order."""
        return tuple(key for item in self.items for key in item)

    def in_order(self, levels: Any) -> list[tuple[str, ...]]:
        """Return the items in the order that the drawn levels give."""
        return [self.items[int(level[1:]) - 1] for level in levels]


def shuffled(shuffle: Shuffle, items: tuple[tuple[str, ...], ...]) -> Shuffled:
    """Return what a study holds for one ``Shuffle`` with these activity keys."""
    return Shuffled(
        items=items,
        order=Treatment(
            f"order-of-{items[0][0]}",
            [f"n{place + 1}" for place in range(len(items))],
            within=True,
            order=Order.COUNTERBALANCED if shuffle.balanced else Order.RANDOMIZED,
        ),
    )


__all__ = ["Sequence", "Shuffle", "Shuffled", "shuffled"]
