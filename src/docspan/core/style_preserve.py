"""Keep local markdown style when a pulled (round-tripped) copy says the same thing.

A remote round-trip restyles markdown: reference links become inline, table
cells get padded, lists gain blank lines, numbered lists become bullets.
``preserve_local_style`` diffs on a per-line key that erases only those
transforms and keeps the local line wherever the keys match.

The key is deliberately narrow, but it is a heuristic and can miss an edit
(joined paragraphs, definition edge cases). The protection that matters is the
render gate: the merged result is kept only if it renders to the same HTML as
the remote text (ordered vs bullet lists and tight vs loose items aside, and
raw ``<pre>``/``<textarea>``/``<script>``/``<style>`` bodies compared verbatim);
otherwise the remote text wins. Line-granular: a changed line is replaced as a whole.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field

import mistune

_FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
_REF_DEF = re.compile(
    r"^\s{0,3}\[([^\]]+)\]:\s*<?([^\s>]+)>?"
    r"(?:\s+(\"[^\"]*\"|'[^']*'|\([^)]*\)))?\s*$"
)
_REF_LINK = re.compile(r"\[([^\]]*)\]\[([^\]]*)\]")
_SHORTCUT = re.compile(r"\[([^\]]+)\](?![\[(:])")
_BULLET = re.compile(r"^(\s*)[-*+]\s+(.*)$")
_ORDERED = re.compile(r"^(\s*)(\d+)[.)]\s+(.*)$")
_SEP_CELL = re.compile(r"^:?-+:?$")
_NEWLINE = "\n"
# Whitespace after a block tag is layout; between inline tags (e.g. in a raw <pre>) it is content.
_BLOCK_TAG_GAP = re.compile(
    r"(</?(?:p|ul|ol|li|h[1-6]|table|thead|tbody|tr|th|td|blockquote|pre|hr|div)\b[^>]*>)\s+(?=<)"
)
_RAW_TEXT_BLOCK = re.compile(r"<(pre|textarea|script|style)\b.*?</\1>", re.DOTALL | re.IGNORECASE)
_PARAGRAPH_BREAK = "\u00b6"


@dataclass
class _Unit:
    key: str
    line: str
    tail: list[str] = field(default_factory=list)  # blank/definition lines that follow
    ordered_number: str = ""


def _lines(text: str) -> list[str]:
    """Split on newlines only (``splitlines`` also splits on U+2028, form feed, ...)."""
    lines = text.split(_NEWLINE)
    return lines[:-1] if lines and lines[-1] == "" else lines


def _fence_closes(line: str, opener: str) -> bool:
    m = _FENCE.match(line)
    if not m:
        return False
    fence = m.group(1)
    return fence[0] == opener[0] and len(fence) >= len(opener) and not line.strip()[len(fence):].strip()


def _definitions(lines: list[str]) -> dict[str, str]:
    """Reference definitions outside code fences, keyed by lowercase label."""
    defs: dict[str, str] = {}
    fence = ""
    for line in lines:
        if fence:
            if _fence_closes(line, fence):
                fence = ""
            continue
        m = _FENCE.match(line)
        if m:
            fence = m.group(1)
            continue
        d = _REF_DEF.match(line)
        if d:
            defs[d.group(1).lower()] = d.group(2) + (f" {d.group(3)}" if d.group(3) else "")
    return defs


def _resolve_links(text: str, defs: dict[str, str]) -> str:
    def ref(m: re.Match) -> str:
        label = (m.group(2) or m.group(1)).lower()
        return f"[{m.group(1)}]({defs[label]})" if label in defs else m.group(0)

    def short(m: re.Match) -> str:
        label = m.group(1).lower()
        return f"[{m.group(1)}]({defs[label]})" if label in defs else m.group(0)

    return _SHORTCUT.sub(short, _REF_LINK.sub(ref, text))


def _table_cells(line: str) -> list[str]:
    inner = line.strip()
    inner = inner[1:] if inner.startswith("|") else inner
    inner = inner[:-1] if inner.endswith("|") else inner
    return [c.strip() for c in inner.split("|")]


def _key(line: str, defs: dict[str, str], is_local: bool) -> tuple[str, str]:
    """(key, ordered-list number) of a prose line outside a code fence."""
    text = _resolve_links(line, defs)
    if text.lstrip().startswith("|") and "|" in text.strip()[1:]:
        cells = _table_cells(text)
        if all(_SEP_CELL.match(c) for c in cells):
            return "T:" + "|".join(
                (":" if c.startswith(":") else "") + "-" + (":" if c.endswith(":") else "")
                for c in cells
            ), ""
        return "T:" + "|".join(cells), ""
    ordered = _ORDERED.match(text)
    if ordered:
        indent, number, body = ordered.groups()
        # The remote turns numbered lists into bullets, so a local numbered
        # line matches a bullet; a remote line that kept its number must match
        # that number, or prose like "2023. Revenue" would hide an edit.
        return (f"{indent}- {body}" if is_local else f"{indent}{number}. {body}"), number
    bullet = _BULLET.match(text)
    if bullet:
        return f"{bullet.group(1)}- {bullet.group(2)}", ""
    return text, ""


def _parse(text: str, defs: dict[str, str], is_local: bool) -> list[_Unit]:
    used = {
        label
        for m in _REF_LINK.finditer(text)
        for label in [(m.group(2) or m.group(1)).lower()]
    } | {m.group(1).lower() for m in _SHORTCUT.finditer(text)}
    units: list[_Unit] = []
    fence = ""
    for line in _lines(text):
        if fence:
            units.append(_Unit("F:" + line, line))
            if _fence_closes(line, fence):
                fence = ""
            continue
        opener = _FENCE.match(line)
        if opener:
            fence = opener.group(1)
            units.append(_Unit("F:" + line, line))
            continue
        definition = _REF_DEF.match(line)
        if not line.strip() or (is_local and definition and definition.group(1).lower() in used):
            if units:
                units[-1].tail.append(line)
            continue
        key, number = _key(line, defs, is_local)
        units.append(_Unit(key, line, ordered_number=number))
    _mark_paragraph_breaks(units)
    return units


def _is_prose(unit: _Unit) -> bool:
    key = unit.key
    return not key.startswith(("F:", "T:", "#")) and not _BULLET.match(key) and not _ORDERED.match(key)


def _mark_paragraph_breaks(units: list[_Unit]) -> None:
    """Make a blank line between two prose lines significant: it splits a paragraph."""
    for prev, unit in zip(units, units[1:]):
        if _is_prose(prev) and _is_prose(unit) and any(not t.strip() for t in prev.tail):
            unit.key = _PARAGRAPH_BREAK + unit.key


def _adopt_local_marker(theirs: _Unit, local: _Unit) -> str:
    """A changed line that was numbered locally keeps its number, not the remote's bullet."""
    bullet = _BULLET.match(theirs.line)
    if bullet and local.ordered_number:
        return f"{bullet.group(1)}{local.ordered_number}. {bullet.group(2)}"
    return theirs.line


_markdown = mistune.create_markdown(escape=False, plugins=["table", "strikethrough"])


def _rendered(text: str) -> tuple[str, list[str]]:
    """HTML of ``text`` with round-trip differences removed, plus its raw-text blocks verbatim."""
    html = str(_markdown(text))
    raw_blocks = [m.group(0) for m in _RAW_TEXT_BLOCK.finditer(html)]
    html = re.sub(r"<(/?)ol\b([^>]*)>", r"<\1ul\2>", html)  # keeps start="N"
    html = re.sub(r"<li>\s*<p>(.*?)</p>\s*</li>", r"<li>\1</li>", html, flags=re.DOTALL)
    return _BLOCK_TAG_GAP.sub(r"\1", html).strip(), raw_blocks


def same_rendering(a: str, b: str) -> bool:
    try:
        return _rendered(a) == _rendered(b)
    except Exception:  # noqa: BLE001 - an unrenderable file must fall back to the remote text
        return False


def preserve_local_style(local: str, theirs: str) -> str:
    """Return ``theirs``' content, keeping ``local``'s lines where the text is unchanged.

    Returns ``local`` unchanged when it renders the same as ``theirs``. Callers
    must not pass CRLF text: the result is LF-only.
    """
    candidate = _merge_keeping_local_lines(local, theirs)
    return candidate if same_rendering(candidate, theirs) else theirs


def _merge_keeping_local_lines(local: str, theirs: str) -> str:
    defs = _definitions(_lines(local))
    local_units = _parse(local, defs, is_local=True)
    their_units = _parse(theirs, {}, is_local=False)
    if [u.key for u in local_units] == [u.key for u in their_units]:
        return local

    out: list[str] = []
    orphan_defs: list[str] = []
    matcher = difflib.SequenceMatcher(
        None, [u.key for u in local_units], [u.key for u in their_units], autojunk=False
    )
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for unit in local_units[i1:i2]:
                out.append(unit.line)
                out.extend(unit.tail)
        elif tag == "delete":
            for unit in local_units[i1:i2]:
                orphan_defs.extend(t for t in unit.tail if _REF_DEF.match(t))
        else:
            paired = tag == "replace" and (i2 - i1) == (j2 - j1)
            for offset, unit in enumerate(their_units[j1:j2]):
                if unit.key.startswith(_PARAGRAPH_BREAK) and out and out[-1].strip():
                    out.append("")
                if paired:
                    local_unit = local_units[i1 + offset]
                    out.append(_adopt_local_marker(unit, local_unit))
                    out.extend(local_unit.tail)
                else:
                    out.append(unit.line)
                    out.extend(unit.tail)
            if not paired:
                for unit in local_units[i1:i2]:
                    orphan_defs.extend(t for t in unit.tail if _REF_DEF.match(t))

    body = _NEWLINE.join(out)
    referenced = {
        (m.group(2) or m.group(1)).lower() for m in _REF_LINK.finditer(body)
    } | {m.group(1).lower() for m in _SHORTCUT.finditer(body)}
    kept_defs = [
        d for d in orphan_defs
        if (m := _REF_DEF.match(d)) and m.group(1).lower() in referenced and d not in out
    ]
    if kept_defs:
        out.extend(["", *kept_defs])
    return _NEWLINE.join(out).rstrip(_NEWLINE) + _NEWLINE
