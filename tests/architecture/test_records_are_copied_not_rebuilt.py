"""A record copied into its own type is copied, not rebuilt field by field.

A rebuild that names its fields by hand can leave one out, and a field left out is
**not** a field that keeps its default: it is one the rebuild throws away, with
nothing anywhere to say so. The caller sets it, the value never arrives, and every
layer in between looks correct.

It has happened. ``ChatRoom.add_member`` rebuilds the member it is given so it can
cut the channels down to the ones the room declares. A ``name`` field was added to
``RoomMember``, set by every caller and dropped here, and every message in a room of
three read "Them" while the whole chain that set it worked.

``dataclasses.replace`` cannot do that: it names only what changes. So a call that
copies a record **into its own type** must use it.

This is not about every rebuild. A call that builds a **different** record from this
one is a conversion, and naming each of its fields is exactly right -- there is no
shared shape to copy and no field that could go missing without a reader noticing.

These modules use ASD-STE100 Simplified Technical English.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2] / "mug"

# How many same-named fields a call must copy off one object before it is read as a
# copy rather than as a call that happens to pass a few things through.
_ENOUGH = 3


def _copies(tree: ast.AST) -> list[tuple[int, str, str, int]]:
    """Return every call that copies several same-named fields off one object."""
    found: list[tuple[int, str, str, int]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not node.keywords:
            continue
        if not isinstance(node.func, ast.Name) or not node.func.id[0].isupper():
            continue
        off: dict[str, int] = {}
        for keyword in node.keywords:
            if (
                keyword.arg
                and isinstance(keyword.value, ast.Attribute)
                and keyword.value.attr == keyword.arg
                and isinstance(keyword.value.value, ast.Name)
            ):
                name = keyword.value.value.id
                off[name] = off.get(name, 0) + 1
        if not off:
            continue
        source, copied = max(off.items(), key=lambda one: one[1])
        if copied >= _ENOUGH:
            found.append((node.lineno, node.func.id, source, copied))
    return found


def _typed(text: str, source: str, line: int) -> str:
    """Return the nearest written type of one name above a line, or ""."""
    for back in range(line - 1, max(0, line - 90), -1):
        one = text.splitlines()[back - 1]
        marker = f"{source}: "
        if marker in one and "=" not in one.split(marker)[0]:
            return one.strip().rstrip(",")
    return ""


def _names(written: str, source: str) -> str:
    """Return the type one written annotation gives a name.

    It has to survive the shapes an annotation really comes in: a parameter inside
    a signature (``def add(self, member: RoomMember) -> RoomMember:``), a field on
    a dataclass (``held: CaptureProgress``), and an optional (``found: Room |
    None``). The first version of this read the parameter case as ``RoomMember)``
    and matched nothing -- so it passed over the one rebuild it was written for.
    """
    after = written.split(f"{source}: ", 1)[-1].strip()
    return re.split(r"->|[)|,=:\[]", after)[0].strip().strip("\"'")


def test_a_record_copied_into_its_own_type_uses_replace() -> None:
    """Every same-type copy in the platform names only what it changes.

    The check reads the source's **written type**: a call that builds ``Thing`` out
    of a variable annotated ``Thing`` is a copy, and one that builds ``Thing`` out
    of something else is a conversion and is left alone. An unannotated source is
    left alone too, because this must not guess.
    """
    rebuilt: list[str] = []
    for path in sorted(_ROOT.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        for line, built, source, copied in _copies(ast.parse(text, str(path))):
            written = _typed(text, source, line)
            if not written:
                continue
            if _names(written, source) != built:
                continue
            here = path.relative_to(_ROOT.parent)
            rebuilt.append(
                f"{here}:{line} builds {built} out of {copied} fields of a "
                f"{built}: use dataclasses.replace, which cannot drop a field"
            )
    assert not rebuilt, "\n".join(rebuilt)
