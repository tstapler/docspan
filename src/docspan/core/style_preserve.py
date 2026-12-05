"""Keep local markdown style when a pulled (round-tripped) copy says the same thing.

A remote round-trip rewrites markdown stylistically: reference links become
inline, table separators get spaces, lists get blank lines, numbered lists
become bullets. ``preserve_local_style`` diffs on a style-insensitive key per
non-blank line and keeps the local line wherever the keys match, so only real
text changes reach the file.

Line-granular: a changed table row or list item replaces just that line.
"""
from __future__ import annotations

import difflib
import re

_REF_DEF = re.compile(r"^\s{0,3}\[([^\]]+)\]:\s*(\S+)(?:\s+.*)?$")
_REF_LINK = re.compile(r"\[([^\]]*)\]\[([^\]]*)\]")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{1,}:?\s*(\|\s*:?-{1,}:?\s*)*\|?\s*$")
_LIST_MARKER = re.compile(r"^(\s*)(?:[-*+]|\d+[.)])\s+")


def _ref_defs(lines: list[str]) -> dict[str, str]:
    defs: dict[str, str] = {}
    for line in lines:
        m = _REF_DEF.match(line)
        if m:
            defs[m.group(1).lower()] = m.group(2)
    return defs


def _key(line: str, defs: dict[str, str]) -> str:
    """Style-insensitive identity of one non-blank line."""
    text = line.strip()
    if "|" in text and _TABLE_SEP.match(text):
        return "|---|"
    text = _LIST_MARKER.sub(lambda m: m.group(1) + "- ", line.rstrip()).strip()
    text = _REF_LINK.sub(
        lambda m: f"[{m.group(1)}]({defs.get(((m.group(2) or m.group(1)).lower()), m.group(2))})",
        text,
    )
    if text.startswith("|"):
        text = re.sub(r"\s*\|\s*", "|", text)
    return re.sub(r"\s+", " ", text)


def _units(text: str, defs: dict[str, str]) -> list[tuple[str, str, int]]:
    """(key, line, blank lines following it) for each non-blank, non-definition line."""
    units: list[tuple[str, str, int]] = []
    for line in text.splitlines():
        if not line.strip():
            if units:
                k, l, n = units[-1]
                units[-1] = (k, l, n + 1)
            continue
        if _REF_DEF.match(line):
            continue
        units.append((_key(line, defs), line, 0))
    return units


def same_content(local: str, theirs: str) -> bool:
    """True when both texts differ only in style (links, tables, lists, blanks)."""
    defs = _ref_defs(local.splitlines())
    return [u[0] for u in _units(local, defs)] == [u[0] for u in _units(theirs, {})]


def preserve_local_style(local: str, theirs: str) -> str:
    """Return ``theirs``' content, keeping ``local``'s lines where text is unchanged.

    Local reference definitions (``[id]: url``) are kept at the end. Returns
    ``local`` unchanged when ``same_content`` holds.
    """
    local_lines = local.splitlines()
    defs = _ref_defs(local_lines)
    lu = _units(local, defs)
    tu = _units(theirs, {})
    if [u[0] for u in lu] == [u[0] for u in tu]:
        return local

    out: list[str] = []

    def emit(unit: tuple[str, str, int]) -> None:
        out.append(unit[1])
        out.extend([""] * max(unit[2], 0))

    sm = difflib.SequenceMatcher(None, [u[0] for u in lu], [u[0] for u in tu], autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for u in lu[i1:i2]:
                emit(u)
        elif tag in ("replace", "insert"):
            for u in tu[j1:j2]:
                emit(u)
    # Local reference definitions stay; links in changed lines were already inlined.
    ref_lines = [l for l in local_lines if _REF_DEF.match(l)]
    if ref_lines:
        while out and out[-1] == "":
            out.pop()
        out.append("")
        out.extend(ref_lines)
    return "\n".join(out).rstrip("\n") + "\n"
