"""``Shuffle`` gives its items in a random order; ``Sequence`` keeps steps together."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from typing import Any

import pytest

from mug import Page, Sequence, Shuffle, Study
from mug.content.plan import draft_plan, drawn_orders
from mug.gateway import Gateway
from mug.visits.assignment import counterbalanced_order


def _study(balanced: bool = False) -> Study:
    return Study(
        Page("start", "# Start"),
        Shuffle(
            Sequence(Page("round-one", "# One"), Page("after-one", "# After one")),
            Sequence(Page("round-two", "# Two"), Page("after-two", "# After two")),
            balanced=balanced,
        ),
        Page("end", "# End"),
    )


def _seed(visit: str) -> Callable[[str], bytes]:
    def seed(name: str) -> bytes:
        return f"{visit}:{name}".encode()

    return seed


def _walk(study: Study, visit: str, orders: dict[str, list[str]] | None = None) -> Any:
    seed = _seed(visit)
    if orders is None:
        orders = drawn_orders(study, visit_id=visit, seed=seed)
    return draft_plan(
        study,
        visit_id=visit,
        orders=orders,
        derive=Gateway().derived_id,
        seed=seed,
    )


def test_each_participant_meets_the_items_in_a_drawn_order_and_it_is_recorded() -> None:
    one_first = ["start", "round-one", "after-one", "round-two", "after-two", "end"]
    two_first = ["start", "round-two", "after-two", "round-one", "after-one", "end"]
    seen = Counter[str]()
    for number in range(40):
        visit = f"visit{number}"
        plan = _walk(_study(), visit)
        walked = [one.key for one in plan.occurrences]
        assert walked in (one_first, two_first)  # an item never comes apart
        assert walked == [one.key for one in _walk(_study(), visit).occurrences]
        (outcome,) = plan.outcomes
        assert outcome.chosen == [walked[1], walked[3]]
        seen[walked[1]] += 1
    assert set(seen) == {"round-one", "round-two"}, "one order was never drawn"


def test_a_balanced_shuffle_takes_the_order_that_was_used_least() -> None:
    study = _study(balanced=True)
    (shuffle,) = study.shuffles
    counts = {((f"{shuffle.order.key}.order", "n1-n2"),): 3}
    order = counterbalanced_order(
        shuffle.order, counts=counts, seed=_seed("v"), version_id="version"
    )
    assert order == ["n2", "n1"]
    walked = [
        one.key for one in _walk(study, "v", {shuffle.order.key: order}).occurrences
    ]
    assert walked[1] == "round-two"


def test_a_study_with_a_shuffle_is_not_the_same_study_without_it() -> None:
    from mug.content.publish import normalized_study

    plain = Study(Page("a", "# A"), Page("b", "# B"))
    mixed = Study(Shuffle(Page("a", "# A"), Page("b", "# B")))
    assert "shuffles" not in normalized_study(plain)
    assert normalized_study(plain) != normalized_study(mixed)


def test_wrappers_that_mean_nothing_are_refused() -> None:
    with pytest.raises(ValueError, match="two items"):
        Shuffle(Page("a", "# A"))
    with pytest.raises(ValueError, match="cannot hold a Shuffle"):
        Shuffle(Page("a", "# A"), Shuffle(Page("b", "# B"), Page("c", "# C")))
