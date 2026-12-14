"""The rewrite is at least as well covered as the platform it replaces.

That is a claim, and a claim nobody checks is a hope. This holds the coverage map
in ``_legacy_manifest`` to the replacements: every entry must name a file that
exists and has tests in it. The legacy suite itself was removed on 2026-12-12, after
this map covered all 35 of its tests.

It fails on the day somebody deletes a replacement, which running the suite does not
catch.

These modules use ASD-STE100 Simplified Technical English.
"""

from __future__ import annotations

from tests.robustness._legacy_manifest import COVERAGE, REPO


def test_the_map_still_names_every_legacy_test() -> None:
    """The suite is gone, so the map is the only record of what it held.

    The legacy suite had 35 tests when it was removed. An entry that disappears
    from here is a capability whose replacement nobody is holding any more.
    """
    assert len({one.legacy for one in COVERAGE}) == 35


def test_every_replacement_exists_and_has_tests_in_it() -> None:
    """A replacement is a file with tests in it, not a file name.

    Naming a module that was deleted, or one that holds only helpers, would let the
    map claim coverage that nobody runs.
    """
    for entry in COVERAGE:
        assert entry.now, f"{entry.legacy} claims no replacement"
        for named in entry.now:
            module = REPO / named
            assert module.is_file(), f"{entry.legacy} names {named}, which is not there"
            body = module.read_text(encoding="utf-8")
            assert "def test_" in body, f"{named} has no tests in it"


def test_every_entry_says_what_it_proves_rather_than_what_it_is_called() -> None:
    """The map is read by somebody deciding whether a capability is safe to drop.

    A title repeats the test's own name; what is wanted is the capability, so that
    a reader can tell whether the replacement really covers it.
    """
    for entry in COVERAGE:
        assert len(entry.proves.split()) >= 5, f"{entry.legacy} says too little"
        assert not entry.proves.startswith("test"), f"{entry.legacy} repeats its name"


def test_a_replacement_that_changed_shape_says_so() -> None:
    """Where the claim is not the same claim, the entry explains the difference.

    Four capabilities are covered differently rather than identically -- the
    two-file comparison, the focus timeout, and the two shipped browser
    environments. Each of them carries a note, because a reader who assumed a
    like-for-like replacement would be wrong.
    """
    explained = [one for one in COVERAGE if one.note]

    assert len(explained) >= 4
    for entry in explained:
        assert len(entry.note.split()) >= 10, f"{entry.legacy} explains too little"
