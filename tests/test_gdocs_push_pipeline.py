"""End-to-end tests of the Google Docs push pipeline, against a model of the API.

Everything else in the suite exercises one component at a time: the parser
tests hand it raw Docs JSON, the request-builder tests hand it hand-built
nodes with hand-picked indices. Nothing crosses the boundary, so the builder's
assumptions about what the parser produces — and about what the document looks
like *after* pass 1's requests are applied — were never checked against each
other. Both bugs this module exists to pin down live exactly there.

So these tests run the real chain:

    markdown  --MarkdownToParagraphParser-->  target nodes
    doc JSON  --DocsStructureParser-------->  current nodes
                --DocsRequestBuilder.build--> pass-1 requests
                --DocModel.apply------------> the document those requests produce
                --DocsRequestBuilder.build_span_style_requests--> pass-2 requests

``DocModel`` is a small executable model of the two Docs API rules that make
this hard, taken from the DeleteContentRangeRequest reference:

  * "Deleting the last newline character of a Body ... " is invalid.
  * "Deleting the newline character before a Table, TableOfContents or
    SectionBreak without deleting the element" is invalid.

It checks those rules rather than any particular arithmetic, so a *different*
wrong trim (one that handled tables but not section breaks, say) fails here
too — which is the thing the hand-set-the-flag-and-assert-the-number unit
tests in test_docs_request_builder.py cannot do.

Deliberate simplifications, so nothing here is read as more than it is:

  * A table, table of contents or section break occupies a single index unit.
    Real tables span many, and contain their own paragraphs. The rules above
    only care about the element's boundary, and the model and the JSON it
    generates agree with each other, so delete/insert index arithmetic is
    exercised faithfully; table *cell* indices are not modelled and pass-2
    cell filling is not tested here (test_gdocs_tables_and_styles.py covers it).
  * Reconstructing a document after applying requests keeps text and structure
    only — every rebuilt paragraph is NORMAL_TEXT. Paragraph-level styling is
    asserted on the emitted requests instead.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple
from unittest.mock import MagicMock

import pytest

from docspan.backends.google_docs.backend import GoogleDocsBackend
from docspan.backends.google_docs.docs_request_builder import DocsRequestBuilder
from docspan.backends.google_docs.docs_structure_parser import (
    BLOCKQUOTE_BORDER_MARKER,
    BLOCKQUOTE_INDENT_PT_PER_LEVEL,
    UNDELETABLE_BOUNDARY_KEYS,
    DocsParagraphNode,
    DocsStructureParser,
    DocsTableNode,
    TextSpan,
)
from docspan.backends.google_docs.markdown_to_paragraph_parser import MarkdownToParagraphParser
from docspan.backends.google_docs.nodes_to_markdown import render_nodes_to_markdown
from docspan.backends.google_docs.projection import describe_residue, project

parser = MarkdownToParagraphParser()
structure = DocsStructureParser()
builder = DocsRequestBuilder()

# Non-paragraph elements are single private-use code points in the flat model.
SECTION_BREAK_UNIT = chr(0xE000)
TABLE_OF_CONTENTS_UNIT = chr(0xE001)
_FIRST_TABLE_UNIT = 0xE100  # tables get one private-use char each, so a delete
_LAST_TABLE_UNIT = 0xE1FF   # can't confuse one table with another

_UNIT_KIND = {
    SECTION_BREAK_UNIT: "sectionBreak",
    TABLE_OF_CONTENTS_UNIT: "tableOfContents",
}


def _utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def _is_table_unit(char: str) -> bool:
    return _FIRST_TABLE_UNIT <= ord(char) <= _LAST_TABLE_UNIT


def _unit_kind(char: str) -> Optional[str]:
    if _is_table_unit(char):
        return "table"
    return _UNIT_KIND.get(char)


class InvalidDeleteRange(AssertionError):
    """Raised when a request violates a modelled Docs API deletion rule.

    The real API answers the same situation with HTTP 400 "Invalid deletion
    range. Cannot delete the requested range." and rejects the *whole* batch.
    """


class InvalidRange(AssertionError):
    """Raised when a request names a range the document does not contain.

    Covers the non-delete requests: an insert index past the end of the body
    ("Index N must be less than the end index of the referenced segment") and a
    styling range applied before the insert that creates it exists. The real API
    rejects the whole batch in both cases.
    """


# ─────────────────────────────────────────────────────────────────────────────
# Document units
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class Para:
    text: str
    style: str = "NORMAL_TEXT"
    bullet: bool = False


@dataclass
class SectionBreak:
    pass


@dataclass
class TableOfContents:
    pass


@dataclass
class Table:
    rows: List[List[str]] = field(default_factory=list)


Unit = object  # Para | SectionBreak | TableOfContents | Table


class DocModel:
    """A Google Docs body, as a flat index space plus the rules that govern it."""

    def __init__(self, units: List[Unit]) -> None:
        self.units = list(units)

    # ── rendering ────────────────────────────────────────────────────────────

    def flat(self) -> Tuple[str, Dict[str, List[List[str]]]]:
        """Render the body as a string whose 0-based offset i is document index i+1."""
        chars: List[str] = []
        tables: Dict[str, List[List[str]]] = {}
        next_table = _FIRST_TABLE_UNIT
        for unit in self.units:
            if isinstance(unit, Para):
                chars.append(unit.text + "\n")
            elif isinstance(unit, SectionBreak):
                chars.append(SECTION_BREAK_UNIT)
            elif isinstance(unit, TableOfContents):
                chars.append(TABLE_OF_CONTENTS_UNIT)
            elif isinstance(unit, Table):
                char = chr(next_table)
                next_table += 1
                tables[char] = unit.rows
                chars.append(char)
            else:  # pragma: no cover - guard against a malformed fixture
                raise TypeError(f"unknown unit {unit!r}")
        return "".join(chars), tables

    def doc(self) -> dict:
        """Render as a Google Docs `documents.get` body, with real index arithmetic."""
        content: List[dict] = []
        index = 1
        for unit in self.units:
            if isinstance(unit, Para):
                end = index + _utf16_len(unit.text) + 1
                paragraph: dict = {
                    "elements": [{"textRun": {"content": unit.text + "\n"}}],
                    "paragraphStyle": {"namedStyleType": unit.style},
                }
                if unit.bullet:
                    paragraph["bullet"] = {"listId": "list-1", "nestingLevel": 0}
                content.append({"startIndex": index, "endIndex": end, "paragraph": paragraph})
            elif isinstance(unit, Table):
                end = index + 1
                content.append({
                    "startIndex": index,
                    "endIndex": end,
                    "table": {
                        "rows": len(unit.rows),
                        "columns": max((len(r) for r in unit.rows), default=0),
                        "tableRows": [
                            {"tableCells": [_cell(text) for text in row]} for row in unit.rows
                        ],
                    },
                })
            else:
                end = index + 1
                key = "sectionBreak" if isinstance(unit, SectionBreak) else "tableOfContents"
                content.append({"startIndex": index, "endIndex": end, key: {}})
            index = end
        return {"body": {"content": content}}

    def _meta(self) -> List[Optional[Tuple[str, bool]]]:
        """Per-character paragraph attributes (style, bullet), parallel to flat().

        Every character of a paragraph carries its paragraph's attributes, so a
        newline inserted mid-paragraph splits it into two paragraphs that both
        keep them. Non-paragraph units carry None.
        """
        meta: List[Optional[Tuple[str, bool]]] = []
        for unit in self.units:
            if isinstance(unit, Para):
                meta.extend([(unit.style, unit.bullet)] * (len(unit.text) + 1))
            else:
                meta.append(None)
        return meta

    def end_index(self) -> int:
        content = self.doc()["body"]["content"]
        return content[-1]["endIndex"] if content else 1

    def paragraph_texts(self) -> List[str]:
        return [u.text for u in self.units if isinstance(u, Para)]

    def text_at(self, start: int, end: int) -> str:
        """The document content a request range covers — how a range is judged."""
        flat, _ = self.flat()
        return flat[start - 1:end - 1]

    # ── applying a batch ─────────────────────────────────────────────────────

    def apply(self, requests: List[dict]) -> "DocModel":
        """Apply a batchUpdate request list in order, enforcing the API's rules.

        Requests arrive already sorted highest-index-first by build(); they are
        applied in exactly that order against the *current* state, which is what
        makes a wrong trim show up as an index error rather than as silence.
        """
        flat, tables = self.flat()
        meta = self._meta()
        next_table = max((ord(c) for c in tables), default=_FIRST_TABLE_UNIT - 1) + 1

        for request in requests:
            if "deleteContentRange" in request:
                rng = request["deleteContentRange"]["range"]
                start, end = rng["startIndex"], rng["endIndex"]
                _check_delete(flat, start, end)
                flat = flat[:start - 1] + flat[end - 1:]
                # UNVERIFIED against a live Doc: a deleted paragraph break leaves the
                # surviving final newline's attributes, i.e. the second paragraph's.
                meta = meta[:start - 1] + meta[end - 1:]
            elif "insertText" in request:
                inner = request["insertText"]
                index = inner["location"]["index"]
                _check_insert(flat, index)
                flat = flat[:index - 1] + inner["text"] + flat[index - 1:]
                # Typed-in text lands in, and so takes the attributes of, the
                # paragraph at the insert point (UNVERIFIED against a live Doc).
                meta = meta[:index - 1] + [meta[index - 1]] * len(inner["text"]) + meta[index - 1:]
            elif "insertTable" in request:
                inner = request["insertTable"]
                index = inner["location"]["index"]
                _check_insert(flat, index)
                char = chr(next_table)
                next_table += 1
                tables[char] = [[""] * inner["columns"] for _ in range(inner["rows"])]
                # "A newline character will be inserted before the inserted
                # table." (InsertTableRequest reference) — that newline is a
                # whole extra paragraph the caller never asked for.
                flat = flat[:index - 1] + "\n" + char + flat[index - 1:]
                # The new newline splits the paragraph at the insert point, so it
                # inherits that paragraph's style and bullet (#190, UNVERIFIED
                # against a live Doc); the table itself has none.
                meta = meta[:index - 1] + [meta[index - 1], None] + meta[index - 1:]
            else:
                # updateParagraphStyle / createParagraphBullets /
                # deleteParagraphBullets / updateTextStyle move no indices, so
                # the model does not apply them — but their range still has to
                # exist at the moment they run. Checking that catches ordering
                # bugs the index arithmetic alone cannot: a styling request
                # sorted ahead of the insert it describes names a range that is
                # not there yet, and the API rejects the batch. That is how the
                # append-past-the-last-node fix first went wrong — its paragraph
                # sits one index after the insert point, so its style request
                # carried a higher startIndex and the old flat descending sort
                # put it first.
                for key in _STYLE_ONLY_KEYS:
                    if key in request:
                        _check_style_range(flat, key, request[key]["range"])
                _apply_paragraph_attrs(flat, meta, request)

        return DocModel(_units_from_flat(flat, tables, meta))


def _cell(text: str) -> dict:
    return {"content": [{"paragraph": {"elements": [{"textRun": {"content": text + "\n"}}]}}]}


_STYLE_ONLY_KEYS = (
    "updateParagraphStyle",
    "createParagraphBullets",
    "deleteParagraphBullets",
    "updateTextStyle",
)


def _check_insert(flat: str, index: int) -> None:
    """Enforce where an insertText/insertTable index may point.

    Two rules from InsertTextRequest:

    * "Index N must be less than the end index of the referenced segment" — the
      body's end index is ``len(flat) + 1``, so the last legal index is the
      terminal newline at ``len(flat)``.
    * "Text must be inserted inside the bounds of an existing Paragraph." The
      index of a Table, TableOfContents or SectionBreak is that element's own
      bound, not a paragraph's. #22 recorded the live consequence for a table:
      the text lands in the first cell rather than in the body — silent
      misplacement rather than an error. Modelled as invalid either way, since
      both outcomes are the bug.
    """
    if not 1 <= index <= len(flat):
        raise InvalidRange(
            f"insert index {index} outside body [1, {len(flat)}] — the body's "
            f"end index is {len(flat) + 1} and an insert must name a lower one"
        )
    kind = _unit_kind(flat[index - 1])
    if kind is not None:
        raise InvalidRange(
            f"insert index {index} is the {kind}'s own index, not a position "
            f"inside a paragraph — insert in front of the newline at {index - 1} "
            f"instead"
        )


def _check_style_range(flat: str, key: str, rng: dict) -> None:
    """A styling range must exist in the document at the moment it is applied."""
    start, end = rng["startIndex"], rng["endIndex"]
    if start < 1 or end <= start:
        raise InvalidRange(f"{key}: degenerate range [{start}, {end})")
    if end > len(flat) + 1:
        raise InvalidRange(
            f"{key}: range [{start}, {end}) is not in the document yet "
            f"(body is [1, {len(flat) + 1})) — is it ordered before the insert "
            f"that creates it?"
        )


def _check_delete(flat: str, start: int, end: int) -> None:
    """Enforce the DeleteContentRangeRequest rules this codebase can violate."""
    if start < 1 or end <= start:
        raise InvalidDeleteRange(f"degenerate range [{start}, {end})")
    if end > len(flat) + 1:
        raise InvalidDeleteRange(f"range [{start}, {end}) runs past the body")
    if end > len(flat):
        raise InvalidDeleteRange(
            f"range [{start}, {end}) deletes the body's terminal newline at {len(flat)}"
        )
    for index in range(start, end):
        if flat[index - 1] != "\n":
            continue
        following = index + 1
        if following > len(flat):
            continue
        kind = _unit_kind(flat[following - 1])
        if kind is None:
            continue
        if following >= end:  # the boundary element itself survives this delete
            raise InvalidDeleteRange(
                f"range [{start}, {end}) deletes the newline at {index}, which anchors "
                f"the {kind} at {following}, without deleting the {kind}"
            )


def _apply_paragraph_attrs(
    flat: str, meta: List[Optional[Tuple[str, bool]]], request: dict
) -> None:
    """Apply the bullet/style requests to every paragraph their range touches."""
    for key in ("updateParagraphStyle", "createParagraphBullets", "deleteParagraphBullets"):
        if key not in request:
            continue
        rng = request[key]["range"]
        start, end = rng["startIndex"] - 1, rng["endIndex"] - 1
        # Widen to whole paragraphs: attributes belong to the paragraph.
        first = flat.rfind("\n", 0, start) + 1
        last = flat.find("\n", max(end - 1, start))
        stop = len(flat) if last == -1 else last + 1
        for i in range(first, stop):
            current = meta[i]
            if current is None:
                continue
            style, bullet = current
            if key == "updateParagraphStyle":
                style = request[key]["paragraphStyle"].get("namedStyleType", style)
            else:
                bullet = key == "createParagraphBullets"
            meta[i] = (style, bullet)


def _units_from_flat(
    flat: str,
    tables: Dict[str, List[List[str]]],
    meta: Optional[List[Optional[Tuple[str, bool]]]] = None,
) -> List[Unit]:
    units: List[Unit] = []
    buffer: List[str] = []
    for position, char in enumerate(flat):
        kind = _unit_kind(char)
        if kind is None:
            buffer.append(char)
            if char == "\n":
                attrs = meta[position] if meta is not None else None
                style, bullet = attrs or ("NORMAL_TEXT", False)
                units.append(Para("".join(buffer[:-1]), style=style, bullet=bullet))
                buffer = []
            continue
        if buffer:  # pragma: no cover - a paragraph must end before a boundary
            raise AssertionError("boundary element not preceded by a newline")
        if kind == "table":
            units.append(Table(rows=tables[char]))
        elif kind == "sectionBreak":
            units.append(SectionBreak())
        else:
            units.append(TableOfContents())
    if buffer:  # pragma: no cover - a well-formed body ends with a newline
        raise AssertionError("body did not end with a newline")
    return units


def _pass1(model: DocModel, markdown: str) -> Tuple[List[dict], list]:
    target = parser.parse(markdown)
    current = structure.parse(model.doc())
    return builder.build(current, target, model.end_index()), target


def _boundary_ranges(doc: dict) -> List[Tuple[str, int, int]]:
    return [
        (key, element["startIndex"], element["endIndex"])
        for element in doc["body"]["content"]
        for key in UNDELETABLE_BOUNDARY_KEYS
        if key in element
    ]


# ─────────────────────────────────────────────────────────────────────────────
# Scenarios — each is (live document, local markdown)
# ─────────────────────────────────────────────────────────────────────────────

LINK_MARKDOWN = "Intro\n\nAlpha\n\n[Beta](https://example.com)\n"

SCENARIOS: List[Tuple[str, DocModel, str]] = [
    (
        "paragraph removed above a section break",
        DocModel([Para("Intro"), Para("Doomed"), SectionBreak(),
                  Para("Alpha"), Para("Beta"), Para("")]),
        LINK_MARKDOWN,
    ),
    (
        "paragraph removed above a table",
        DocModel([Para("Intro"), Para("Doomed"), Table([["A", "B"]]),
                  Para("Alpha"), Para("Beta"), Para("")]),
        "Intro\n\n| A | B |\n| --- | --- |\n\nAlpha\n\n[Beta](https://example.com)\n",
    ),
    (
        "paragraph removed above a table of contents",
        DocModel([Para("Intro"), Para("Doomed"), TableOfContents(),
                  Para("Alpha"), Para("Beta"), Para("")]),
        LINK_MARKDOWN,
    ),
    (
        "heading removed above a table",
        DocModel([Para("Intro"), Para("Old heading", style="HEADING_2"), Table([["A"]]),
                  Para("Alpha"), Para("")]),
        "Intro\n\n| A |\n| --- |\n\nAlpha\n",
    ),
    (
        "paragraph edited directly above a section break",
        DocModel([Para("Intro"), Para("Old text"), SectionBreak(), Para("Beta"), Para("")]),
        "Intro\n\nNew text\n\n[Beta](https://example.com)\n",
    ),
    (
        "boundary elements back to back",
        DocModel([Para("Doomed"), SectionBreak(), SectionBreak(), Para("Alpha"), Para("")]),
        "Alpha\n",
    ),
    (
        "document opens on a doomed paragraph above a boundary",
        DocModel([Para("Doomed"), TableOfContents(), Para("Alpha"), Para("")]),
        "Alpha\n",
    ),
    (
        "table removed along with the paragraph above it",
        DocModel([Para("Intro"), Para("Doomed"), Table([["A", "B"]]), Para("Alpha"), Para("")]),
        "Intro\n\nAlpha\n",
    ),
    (
        "everything before a boundary replaced",
        DocModel([Para("One"), Para("Two"), Para("Three"), SectionBreak(),
                  Para("Beta"), Para("")]),
        "Uno\n\nDos\n\n[Beta](https://example.com)\n",
    ),
    (
        "table inserted where the live doc has none",
        DocModel([Para("Intro"), Para("Alpha"), Para("Beta"), Para("")]),
        "Intro\n\n| A | B |\n| --- | --- |\n| 1 | 2 |\n\nAlpha\n\n"
        "[Beta](https://example.com)\n",
    ),
]

SCENARIO_IDS = [name for name, _model, _markdown in SCENARIOS]


# ─────────────────────────────────────────────────────────────────────────────
# The delete-range rule
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(("_name", "model", "markdown"), SCENARIOS, ids=SCENARIO_IDS)
def test_no_delete_ends_on_the_newline_anchoring_a_boundary(
    _name: str, model: DocModel, markdown: str
) -> None:
    """The invariant, stated as a rule rather than as an expected integer.

    A deleteContentRange whose endIndex equals a Table/TableOfContents/
    SectionBreak's startIndex has, by definition, deleted the newline
    immediately before that element as its last index — which the API allows
    only when the element itself is deleted too, and an endIndex that stops at
    the element's startIndex never covers it.
    """
    doc = model.doc()
    requests, _target = _pass1(model, markdown)
    boundaries = _boundary_ranges(doc)

    for request in requests:
        if "deleteContentRange" not in request:
            continue
        rng = request["deleteContentRange"]["range"]
        for kind, boundary_start, boundary_end in boundaries:
            if rng["endIndex"] != boundary_start:
                continue
            covers_element = (
                rng["startIndex"] <= boundary_start and boundary_end <= rng["endIndex"]
            )
            assert covers_element, (
                f"delete [{rng['startIndex']}, {rng['endIndex']}) ends on the newline "
                f"anchoring the {kind} at {boundary_start} without deleting the {kind}"
            )


@pytest.mark.parametrize(("_name", "model", "markdown"), SCENARIOS, ids=SCENARIO_IDS)
def test_every_pass1_batch_is_accepted_by_the_api_rule_model(
    _name: str, model: DocModel, markdown: str
) -> None:
    """Stronger than the endIndex check: replay the batch against the rules.

    Applies the requests in the order build() sorted them, against the state
    each previous request left behind, so a range that only becomes illegal
    after an earlier delete shifted the document is caught too.
    """
    requests, _target = _pass1(model, markdown)
    model.apply(requests)  # raises InvalidDeleteRange if any rule is broken


def test_the_rule_model_rejects_an_untrimmed_delete() -> None:
    """Guard on the guard: the model must actually fail the thing it models.

    Without this, a model that accepted everything would make the two tests
    above pass vacuously.
    """
    model = DocModel([Para("Intro"), Para("Doomed"), SectionBreak(), Para("Alpha"), Para("")])
    # "Doomed" is [7, 14); 13 is the newline anchoring the section break at 14.
    untrimmed = [{"deleteContentRange": {"range": {"startIndex": 7, "endIndex": 14}}}]
    with pytest.raises(InvalidDeleteRange, match="anchors the sectionBreak"):
        model.apply(untrimmed)


def test_the_rule_model_rejects_deleting_the_body_terminal_newline() -> None:
    model = DocModel([Para("Alpha"), Para("")])
    with pytest.raises(InvalidDeleteRange, match="terminal newline"):
        model.apply([{"deleteContentRange": {"range": {"startIndex": 7, "endIndex": 8}}}])


# ─────────────────────────────────────────────────────────────────────────────
# Pass 2 — styling must land on the paragraph it was written for
# ─────────────────────────────────────────────────────────────────────────────

def _link_ranges(requests: List[dict]) -> List[dict]:
    return [
        r["updateTextStyle"]["range"]
        for r in requests
        if "updateTextStyle" in r and "link" in r["updateTextStyle"]["textStyle"]
    ]


@pytest.mark.parametrize(
    ("_name", "model", "markdown"),
    [s for s in SCENARIOS if "[Beta]" in s[2]],
    ids=[name for name, _m, markdown in SCENARIOS if "[Beta]" in markdown],
)
def test_pass2_link_lands_on_the_text_it_was_written_for(
    _name: str, model: DocModel, markdown: str
) -> None:
    """The defect, asserted on content instead of on indices.

    Pass 1 does not leave the document matching ``target`` node-for-node: a
    delete trimmed to protect an anchoring newline leaves an empty paragraph
    where a node used to be, and insertTable adds a newline of its own. Pairing
    the re-fetched document with ``target`` by position then shifts every later
    paragraph by a slot, and `[Beta](…)`'s link is written over the *previous*
    paragraph's first four characters — a perfectly valid range, applied to the
    wrong words, with nothing raised. This asserts the covered characters, so it
    fails on the corruption itself rather than on an arithmetic expectation.
    """
    requests, target = _pass1(model, markdown)
    after = model.apply(requests)

    second_pass = builder.build_span_style_requests(after.doc(), target)
    ranges = _link_ranges(second_pass)

    assert len(ranges) == 1, "expected exactly one link to be styled"
    covered = after.text_at(ranges[0]["startIndex"], ranges[0]["endIndex"])
    assert covered == "Beta"


def test_pass2_skips_a_paragraph_it_cannot_place_rather_than_guessing() -> None:
    """A target paragraph whose text isn't in the written doc gets no styling.

    Both halves matter: nothing is emitted for the unplaceable paragraph, and
    the *other* paragraphs are still styled correctly rather than being dragged
    out of alignment by it.
    """
    after = DocModel([Para("Intro"), Para("something else entirely"),
                      Para("Beta"), Para("")])
    target = parser.parse(
        "Intro\n\n[Gamma](https://example.com/g)\n\n[Beta](https://example.com/b)\n"
    )

    requests = builder.build_span_style_requests(after.doc(), target)
    covered = [
        after.text_at(r["startIndex"], r["endIndex"]) for r in _link_ranges(requests)
    ]
    assert covered == ["Beta"]

    unaligned = builder.unaligned_span_targets(after.doc(), target)
    assert [n.text for n in unaligned] == ["Gamma"]


def test_pass2_never_writes_a_range_past_the_paragraph_it_targets() -> None:
    """Last line of defence: a range may not cross into the next paragraph.

    Span offsets come from the target's span *texts*, so a paragraph whose
    document length disagrees with its text length (a smart chip, an inline
    object) could otherwise push a range into its neighbour. The alignment
    should make that unreachable; this checks the bound holds regardless.
    """
    after = DocModel([Para("Intro"), Para("Beta"), Para("Gamma"), Para("")])
    target = parser.parse("Intro\n\n[Beta](https://example.com)\n\nGamma\n")

    requests = builder.build_span_style_requests(after.doc(), target)
    paragraphs = [
        (e["startIndex"], e["endIndex"]) for e in after.doc()["body"]["content"]
    ]
    for rng in _link_ranges(requests):
        assert any(
            start <= rng["startIndex"] and rng["endIndex"] <= end - 1
            for start, end in paragraphs
        ), f"range {rng} is not contained in a single paragraph's text"


def test_pass2_drops_a_span_longer_than_the_paragraph_it_was_matched_to() -> None:
    """The bound above, exercised where it actually binds.

    ``test_pass2_never_writes_a_range_past_the_paragraph_it_targets`` cannot
    fail for the reason the clamp exists: it uses a document whose paragraph
    text equals the target's, so the range is naturally contained and removing
    the clamp changes nothing (verified by mutation — the whole suite still
    passed with the clamp deleted).

    The clamp is for the case the alignment is *supposed* to make unreachable:
    a target paragraph whose spans are longer than its own ``text``. That is
    reachable in principle — ``text`` is what the alignment matches on, while
    the offsets come from the spans — so it is built by hand here rather than
    through the markdown parser. Without the clamp the link range runs past
    this paragraph's newline and lands on the next paragraph's first
    characters, silently.

    Both halves are asserted: the range is not written, *and* the paragraph is
    reported. A clamp on its own would only convert corruption into a silent
    no-op, which is the same trade this PR's second commit was written to undo.
    """
    after = DocModel([Para("Intro"), Para("Beta"), Para("Gamma"), Para("")])
    target = [
        DocsParagraphNode(style="NORMAL_TEXT", text="Intro"),
        DocsParagraphNode(
            style="NORMAL_TEXT",
            text="Beta",  # aligns against the document's "Beta"
            # ...but the spans claim more characters than the paragraph holds.
            spans=[TextSpan(text="Beta and then some", link="https://example.com")],
        ),
        DocsParagraphNode(style="NORMAL_TEXT", text="Gamma"),
    ]

    requests = builder.build_span_style_requests(after.doc(), target)

    assert _link_ranges(requests) == [], (
        "an over-long span must be dropped, not written past its paragraph"
    )
    assert [n.text for n in builder.unaligned_span_targets(after.doc(), target)] == [
        "Beta"
    ], "a dropped span must be reported, not silently skipped"


# ─────────────────────────────────────────────────────────────────────────────
# The paragraph a trimmed delete leaves behind
# ─────────────────────────────────────────────────────────────────────────────

def test_trimmed_delete_normalizes_the_residue_out_of_the_outline() -> None:
    """Deleting a heading above a table must not leave an empty heading.

    namedStyleType lives on the paragraph, and the trim removes only the text —
    so without an explicit reset the residue stays an HEADING_2 and shows up in
    the document outline, and a tab-scoped pull renders it as a literal "## "
    line that re-parses into a real node.
    """
    model = DocModel([Para("Intro"), Para("Old heading", style="HEADING_2"),
                      Table([["A"]]), Para("Alpha"), Para("")])
    requests, _target = _pass1(model, "Intro\n\n| A |\n| --- |\n\nAlpha\n")

    # "Old heading" is [7, 19); the table is at 19.
    normalize = [
        i for i, r in enumerate(requests)
        if "updateParagraphStyle" in r
        and r["updateParagraphStyle"]["range"]["startIndex"] == 7
        and r["updateParagraphStyle"]["paragraphStyle"]["namedStyleType"] == "NORMAL_TEXT"
    ]
    delete = [
        i for i, r in enumerate(requests)
        if "deleteContentRange" in r
        and r["deleteContentRange"]["range"]["startIndex"] == 7
    ]
    assert normalize and delete
    assert normalize[0] < delete[0], "the reset must run before the text is deleted"
    model.apply(requests)


def test_trimmed_delete_clears_the_residues_bullet() -> None:
    """Same for a bullet: an empty bullet is still a visible bullet."""
    model = DocModel([Para("Intro"), Para("doomed item", bullet=True), SectionBreak(),
                      Para("Alpha"), Para("")])
    requests, _target = _pass1(model, "Intro\n\nAlpha\n")

    bullets = [
        r for r in requests
        if "deleteParagraphBullets" in r
        and r["deleteParagraphBullets"]["range"]["startIndex"] == 7
    ]
    assert bullets, "the residue keeps its bullet unless it is explicitly cleared"
    assert requests.index(bullets[0]) < next(
        i for i, r in enumerate(requests) if "deleteContentRange" in r
    )
    model.apply(requests)


def test_an_untouched_residue_produces_no_requests_so_push_stays_idempotent() -> None:
    """The residue can't be removed, so pushing twice must not keep rewriting it.

    A second push sees the empty paragraph as a removal it cannot express; it
    must emit nothing at all rather than re-issuing the style reset forever.
    """
    model = DocModel([Para("Intro"), Para(""), SectionBreak(), Para("Alpha"), Para("")])
    requests, _target = _pass1(model, "Intro\n\nAlpha\n")
    assert requests == []


def test_an_unremovable_difference_is_still_reported_by_diff_summary() -> None:
    """...and the diff must keep reporting it, so push() can say so honestly.

    diff_summary() feeds the open-comment/checkbox safety gate, so it has to
    over-report rather than be filtered down to match build(). The mismatch is
    real; push() is what has to stop calling it "No changes detected".
    """
    model = DocModel([Para("Intro"), Para(""), SectionBreak(), Para("Alpha"), Para("")])
    current = structure.parse(model.doc())
    target = parser.parse("Intro\n\nAlpha\n")
    entries, _unchanged = builder.diff_summary(current, target)
    # The pinned empty paragraph and the body's terminal one — neither is
    # deletable, both are honestly reported as removals.
    assert entries and all(e.kind == "remove" for e in entries)
    assert builder.build(current, target, model.end_index()) == []




# ─────────────────────────────────────────────────────────────────────────────
# Appending past the last node (#21)
# ─────────────────────────────────────────────────────────────────────────────

def test_appending_past_the_last_node_stays_inside_the_body() -> None:
    """Issue #21: an append aimed one index too far, rejected by the API.

    build()'s insert branch places an insert at ``current[i1 - 1].end_index``.
    When the insert is *past the last node*, that node is the body's final
    paragraph and its end_index IS ``doc_end_index`` — one past the last legal
    insert position, so the API answers "Index N must be less than the end
    index of the referenced segment" and rejects the whole batch.

    It survived because it is masked whenever the document ends with an empty
    paragraph: the diff then pairs the new text against that paragraph, so the
    opcode is a *replace* (which inserts at a start_index, always in range)
    rather than an insert. This document deliberately ends with a paragraph
    that has text, which is the ordinary shape of a Google Doc body.

    Asserted through DocModel so it is the API's rule that fails the test, not
    an arithmetic expectation.
    """
    model = DocModel([Para("Intro"), Para("Alpha")])
    current = structure.parse(model.doc())
    target = parser.parse("Intro\n\nAlpha\n\nAppended\n")

    requests = builder.build(current, target, model.end_index())

    after = model.apply(requests)  # raises if the insert index is out of range
    assert [p.text for p in structure.parse(after.doc())] == [
        "Intro",
        "Alpha",
        "Appended",
    ]


def test_replacing_the_doc_end_paragraph_does_not_leave_a_stray_blank_paragraph() -> None:
    """(#62) Replacing a document's last paragraph must not duplicate the
    newline the doc-end clamp already spares. Unlike the #21 masking case
    above, this document has no trailing empty Para("") — the "Alpha"
    paragraph itself IS the doc's last paragraph, so the replace's bare-text
    insert must not leave a stray "" paragraph behind it."""
    model = DocModel([Para("Intro"), Para("Alpha")])
    current = structure.parse(model.doc())
    target = parser.parse("Intro\n\nReplaced\n")

    after = model.apply(builder.build(current, target, model.end_index()))
    assert [p.text for p in structure.parse(after.doc())] == [
        "Intro",
        "Replaced",
    ]


def test_an_appended_heading_does_not_restyle_the_paragraph_above_it() -> None:
    """The tail insert's paragraph range must cover only the new paragraph.

    Writing ``"\\ntext"`` puts the paragraph one index later than the insert
    point. If the accompanying updateParagraphStyle keeps using the insert point
    as its start, its range begins on the *previous* paragraph's terminal
    newline — so Docs applies namedStyleType to both paragraphs and appending a
    heading silently turns the paragraph above it into a heading too.

    DocModel deliberately ignores styling requests (they move no indices), so
    this is asserted against the emitted range rather than the rebuilt document.
    """
    model = DocModel([Para("Intro"), Para("Alpha")])
    current = structure.parse(model.doc())
    target = parser.parse("Intro\n\nAlpha\n\n## Appended\n")

    requests = builder.build(current, target, model.end_index())
    after = model.apply(requests)

    styles = [
        r["updateParagraphStyle"] for r in requests if "updateParagraphStyle" in r
    ]
    assert len(styles) == 1
    assert styles[0]["paragraphStyle"]["namedStyleType"] == "HEADING_2"

    appended = [p for p in structure.parse(after.doc()) if p.text == "Appended"]
    assert len(appended) == 1
    assert (styles[0]["range"]["startIndex"], styles[0]["range"]["endIndex"]) == (
        appended[0].start_index,
        appended[0].end_index,
    ), "the style range must be exactly the appended paragraph"


def test_appending_to_a_document_that_ends_with_a_blank_paragraph_still_works() -> None:
    """The masking case from #21 — must keep working, and must stay a replace.

    The trailing "" is the body's own terminal paragraph. Every Docs body has
    one and markdown cannot express it, so it is expected in the result rather
    than a sign the append went wrong.
    """
    model = DocModel([Para("Intro"), Para("Alpha"), Para("")])
    current = structure.parse(model.doc())
    target = parser.parse("Intro\n\nAlpha\n\nAppended\n")

    after = model.apply(builder.build(current, target, model.end_index()))
    assert [p.text for p in structure.parse(after.doc())] == [
        "Intro",
        "Alpha",
        "Appended",
        "",
    ]


def test_editing_the_documents_true_last_paragraph_does_not_add_a_newline() -> None:
    """#62 — a single replace of the doc's true last paragraph stays flat.

    No trailing blank paragraph exists here: `Old text` is itself the body's
    last paragraph. The old code inserted `target_text + "\\n"` on top of the
    terminal newline `_delete_bounds` already spares, splitting this one
    paragraph into two ("New text", "").
    """
    model = DocModel([Para("Intro"), Para("Old text")])
    current = structure.parse(model.doc())
    target = parser.parse("Intro\n\nNew text\n")

    after = model.apply(builder.build(current, target, model.end_index()))
    assert [p.text for p in structure.parse(after.doc())] == ["Intro", "New text"]


def test_editing_the_last_paragraph_stays_flat_across_repeated_push_cycles() -> None:
    """#62 criterion 2 — a document with no trailing blank paragraph, whose
    true last paragraph is edited on every push, must not grow without bound.

    Replays several fetch -> diff -> push cycles through DocModel.apply(),
    re-parsing the live document each time exactly as the real backend does.
    """
    model = DocModel([Para("Intro"), Para("Old text")])
    for revision in range(1, 5):
        current = structure.parse(model.doc())
        target = parser.parse(f"Intro\n\nRevision {revision}\n")
        model = model.apply(builder.build(current, target, model.end_index()))
        assert [p.text for p in structure.parse(model.doc())] == [
            "Intro",
            f"Revision {revision}",
        ]


def test_trailing_blank_paragraph_growth_self_limits_and_does_not_recompound() -> None:
    """#62 criterion 3 — a document that already has a trailing blank paragraph
    grows by exactly +1 on the append that creates a new last paragraph, and
    pushing the same target again afterward must not add another blank.
    """
    model = DocModel([Para("Intro"), Para("Alpha"), Para("")])
    target_markdown = "Intro\n\nAlpha\n\nAppended\n"

    current = structure.parse(model.doc())
    target = parser.parse(target_markdown)
    model = model.apply(builder.build(current, target, model.end_index()))
    assert [p.text for p in structure.parse(model.doc())] == [
        "Intro",
        "Alpha",
        "Appended",
        "",
    ]

    # Pushing the identical target again must be a no-op — no recompounding.
    current = structure.parse(model.doc())
    target = parser.parse(target_markdown)
    requests = builder.build(current, target, model.end_index())
    assert requests == []
    model = model.apply(requests)
    assert [p.text for p in structure.parse(model.doc())] == [
        "Intro",
        "Alpha",
        "Appended",
        "",
    ]


def test_a_mid_document_insert_still_lands_after_the_preceding_paragraph() -> None:
    """The clamp must not move a mid-document insert.

    ``c74bea2`` removed a ``- 1`` here deliberately: for an insert in the
    middle, ``current[i1 - 1].end_index`` is the first index of the *following*
    paragraph, which is where the new paragraph belongs. Clamping that too
    would put the new text inside the preceding paragraph.
    """
    model = DocModel([Para("Intro"), Para("Omega")])
    current = structure.parse(model.doc())
    target = parser.parse("Intro\n\nMiddle\n\nOmega\n")

    after = model.apply(builder.build(current, target, model.end_index()))
    assert [p.text for p in structure.parse(after.doc())] == [
        "Intro",
        "Middle",
        "Omega",
    ]


# ─────────────────────────────────────────────────────────────────────────────
# Inserting directly before a boundary element (#22)
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    ("_name", "units", "markdown"),
    [
        (
            "table",
            [Para("Alpha"), Table([["a", "b"]]), Para("")],
            "Alpha\n\nInserted\n\n| a | b |\n| --- | --- |\n",
        ),
        (
            "section break",
            [Para("Alpha"), SectionBreak(), Para("Omega"), Para("")],
            "Alpha\n\nInserted\n\nOmega\n",
        ),
        (
            "table of contents",
            [Para("Alpha"), TableOfContents(), Para("Omega"), Para("")],
            "Alpha\n\nInserted\n\nOmega\n",
        ),
    ],
    ids=["table", "section break", "table of contents"],
)
def test_insert_before_a_boundary_element_lands_in_the_body(
    _name: str, units: List[object], markdown: str
) -> None:
    """Issue #22: the insert targeted the boundary element's own index.

    ``current[i1 - 1].end_index`` is normally the first index of the following
    paragraph. When a Table, TableOfContents or SectionBreak follows instead,
    it is that element's own start index — not a position inside any paragraph,
    which InsertTextRequest requires ("Text must be inserted inside the bounds
    of an existing Paragraph"). For a table the text lands in the first cell
    instead of the body.

    The fix is the same one the tail append needed: step back onto the
    preceding paragraph's newline and write in front of it.

    DocsStructureParser drops section breaks and tables of contents entirely,
    so ``precedes_structural_element`` is the only trace of them the builder
    has — which is why all three variants are exercised rather than just the
    table.
    """
    model = DocModel(units)  # type: ignore[arg-type]
    current = structure.parse(model.doc())
    target = parser.parse(markdown)

    requests = builder.build(current, target, model.end_index())
    after = model.apply(requests)  # raises if the insert names the boundary

    texts = [
        node.text for node in structure.parse(after.doc())
        if isinstance(node, DocsParagraphNode)
    ]
    assert "Inserted" in texts
    assert texts.index("Alpha") + 1 == texts.index("Inserted"), (
        "the new paragraph must sit between Alpha and the boundary"
    )
    # And the boundary itself survives.
    assert UNDELETABLE_BOUNDARY_KEYS  # named for the reader; the model asserts below
    assert any(
        any(key in element for key in UNDELETABLE_BOUNDARY_KEYS)
        for element in after.doc()["body"]["content"]
    ), "the boundary element must still be there"


# ─────────────────────────────────────────────────────────────────────────────
# Bullet bleed onto inserted non-list paragraphs (#24)
#
# Asserted on the emitted requests, not on a rebuilt document. DocModel tracks
# text and structure only — it has no paragraph properties, so it cannot show a
# bullet being inherited across a split, and extending it to do so would be
# modelling an assumption about the API rather than a rule from its reference.
# The live behaviour is recorded in #24: an HEADING_1 and an HEADING_2 inserted
# before a list both came back with `bullet` set. What is checkable here is that
# every inserted non-list paragraph carries a bullet-clearing request over
# exactly its own range, ordered after the insert that creates it.
# ─────────────────────────────────────────────────────────────────────────────

def _requests_for(markdown: str, units: List[object]) -> List[dict]:
    model = DocModel(units)  # type: ignore[arg-type]
    current = structure.parse(model.doc())
    target = parser.parse(markdown)
    requests = builder.build(current, target, model.end_index())
    model.apply(requests)  # every range must be legal at the point it runs
    return requests


def test_inserted_headings_before_a_list_clear_the_inherited_bullet() -> None:
    """Issue #24: the heading above a list came back rendered as a list item.

    Inserts run in reverse at a shared index, so each one splits the paragraph
    in front of it. Splitting an already-bulleted paragraph gives the new one
    the same bullet, and updateParagraphStyle writes only namedStyleType — it
    never clears a bullet. The result is a paragraph that is a heading *and* a
    list item.
    """
    requests = _requests_for(
        "# Title\n\n## Section two\n\n- first item\n",
        [Para("first item", bullet=True), Para("")],
    )

    cleared = [
        r["deleteParagraphBullets"]["range"] for r in requests
        if "deleteParagraphBullets" in r
    ]
    styled = {
        r["updateParagraphStyle"]["paragraphStyle"]["namedStyleType"]: r[
            "updateParagraphStyle"
        ]["range"]
        for r in requests
        if "updateParagraphStyle" in r
    }

    assert "HEADING_1" in styled and "HEADING_2" in styled
    # Each heading's bullet is cleared over exactly the paragraph it styles.
    assert styled["HEADING_1"] in cleared
    assert styled["HEADING_2"] in cleared


def test_an_inserted_list_item_keeps_its_bullet() -> None:
    """The other direction: clearing must not fire on a node that wants a bullet."""
    requests = _requests_for(
        "Intro\n\n- an item\n",
        [Para("Intro"), Para("")],
    )

    created = [
        r["createParagraphBullets"]["range"] for r in requests
        if "createParagraphBullets" in r
    ]
    cleared = [
        r["deleteParagraphBullets"]["range"] for r in requests
        if "deleteParagraphBullets" in r
    ]

    assert len(created) == 1, "the list item must still get its bullet"
    assert created[0] not in cleared, "a list item must not have its bullet cleared"


def test_a_bullet_clear_is_ordered_after_the_insert_it_applies_to() -> None:
    """Ordering, because a request cannot style a paragraph that isn't there yet.

    _requests_for already applies the batch through DocModel, which rejects a
    styling range outside the document — this asserts the stronger property that
    the clear follows *its own* insert rather than merely being in range.
    """
    requests = _requests_for(
        "# Title\n\n- first item\n",
        [Para("first item", bullet=True), Para("")],
    )

    kinds = [next(iter(r)) for r in requests]
    for position, kind in enumerate(kinds):
        if kind == "deleteParagraphBullets":
            assert "insertText" in kinds[:position], (
                "a bullet clear must come after the insert that created the paragraph"
            )


# ─────────────────────────────────────────────────────────────────────────────
# Whole-pipeline shape
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(("_name", "model", "markdown"), SCENARIOS, ids=SCENARIO_IDS)
def test_pass1_writes_every_target_paragraph_into_the_document(
    _name: str, model: DocModel, markdown: str
) -> None:
    """Whatever else pass 1 leaves behind, the markdown's paragraphs are all there."""
    requests, target = _pass1(model, markdown)
    after = model.apply(requests)
    written = after.paragraph_texts()
    for node in target:
        if hasattr(node, "text") and node.text:
            assert node.text in written, f"{node.text!r} missing from {written!r}"


@pytest.mark.parametrize(("_name", "model", "markdown"), SCENARIOS, ids=SCENARIO_IDS)
def test_pass1_leaves_nothing_but_empty_paragraphs_behind(
    _name: str, model: DocModel, markdown: str
) -> None:
    """Every extra paragraph pass 1 leaves is empty — which is what makes the
    pass-2 content alignment sound, since markdown can never produce an empty
    paragraph node for one to be confused with."""
    requests, target = _pass1(model, markdown)
    after = model.apply(requests)
    expected = [n.text for n in target if hasattr(n, "text")]
    extra = list(after.paragraph_texts())
    for text in expected:
        if text in extra:
            extra.remove(text)
    assert all(text == "" for text in extra), f"unexpected leftover paragraphs: {extra!r}"


# ─────────────────────────────────────────────────────────────────────────────
# Empty paragraphs are projected out of the diff (#17)
# ─────────────────────────────────────────────────────────────────────────────

def test_a_zero_edit_round_trip_over_a_blank_paragraph_emits_nothing() -> None:
    """Issue #17's non-checkbox half, end to end.

    A document with a blank paragraph renders to markdown whose blank lines are
    *separators*, so re-parsing yields fewer nodes than the document has. The
    diff read that asymmetry as a deletion the user asked for and emitted an
    unflagged deleteContentRange against a live document, on a sync where the
    user changed nothing.
    """
    model = DocModel([Para("Alpha"), Para(""), Para("Omega"), Para("")])
    current, _ = project(structure.parse(model.doc()))
    target, _ = project(parser.parse(render_nodes_to_markdown(structure.parse(model.doc()))))

    assert builder.build(current, target, model.end_index()) == []
    entries, _unchanged = builder.diff_summary(current, target)
    assert entries == []


def test_the_blank_paragraph_is_reported_rather_than_silently_ignored() -> None:
    """Preserving it is only half the fix — a silent no-op is worse than the bug."""
    nodes = structure.parse(DocModel([Para("Alpha"), Para(""), Para("Omega")]).doc())
    kept, residue = project(nodes)

    assert [n.text for n in kept] == ["Alpha", "Omega"]
    assert [(r.kind, r.index) for r in residue] == [("empty_paragraph", 1)]
    assert "blank paragraph" in describe_residue(residue)


def test_projection_is_idempotent() -> None:
    """Load-bearing: both sides of the diff pass through it, possibly twice."""
    nodes = structure.parse(
        DocModel([Para(""), Para("Alpha"), Para(""), Para(""), Para("Omega")]).doc()
    )
    once, _ = project(nodes)
    twice, residue_of_projected = project(once)

    assert [n.text for n in twice] == [n.text for n in once]
    assert residue_of_projected == []


def test_projection_does_not_disturb_the_indices_of_surviving_nodes() -> None:
    """The builder does index arithmetic on these nodes, so dropping one must
    not renumber its neighbours."""
    nodes = structure.parse(DocModel([Para("Alpha"), Para(""), Para("Omega")]).doc())
    kept, _ = project(nodes)

    by_text = {n.text: (n.start_index, n.end_index) for n in nodes}
    for node in kept:
        assert (node.start_index, node.end_index) == by_text[node.text]


def test_a_table_is_never_projected_out() -> None:
    """Only empty *paragraphs* are unrepresentable; a table is not."""
    nodes = structure.parse(DocModel([Para(""), Table([["a"]]), Para("x")]).doc())
    kept, residue = project(nodes)

    assert any(isinstance(n, DocsTableNode) for n in kept)
    assert len(residue) == 1


# ─────────────────────────────────────────────────────────────────────────────
# Rewriting a table must not leave a stray blank paragraph or empty bullet (#190)
# ─────────────────────────────────────────────────────────────────────────────

_TABLE_THEN_PARAGRAPH = [
    Para(""), Table([["Shape", "Example"], ["A", "one"]]),
    Para("Old paragraph."), Para("A closing paragraph."), Para(""),
]
_THREE_COLUMN_TABLE = "| Shape | Example | Scope |\n|---|---|---|\n| A | one | Now |\n\n"
_BULLETS = "- **A** is the first thing.\n- **B** is the second thing.\n\n"


def _projected_push(model: DocModel, markdown: str) -> Tuple[List[dict], DocModel]:
    current, _ = project(structure.parse(model.doc()))
    target, _ = project(parser.parse(markdown))
    requests = builder.build(current, target, model.end_index())
    return requests, model.apply(requests)


@pytest.mark.parametrize(
    "middle",
    [_BULLETS, "Old paragraph.\n\n"],
    ids=["paragraph after table becomes bullets", "table changes alone"],
)
def test_rewriting_a_table_anchored_by_a_blank_paragraph_adds_no_blank(middle: str) -> None:
    """The old blank anchor and insertTable's own newline must not both survive."""
    requests, after = _projected_push(
        DocModel(_TABLE_THEN_PARAGRAPH),
        _THREE_COLUMN_TABLE + middle + "A closing paragraph.\n",
    )

    kinds = [u.text if isinstance(u, Para) else "TABLE" for u in after.units]
    assert kinds[:2] == ["", "TABLE"], kinds
    assert kinds.count("") == 2, f"expected only the leading anchor and terminal blank: {kinds}"


def test_the_newline_insert_table_adds_does_not_inherit_a_bullet() -> None:
    """insertTable lands at the front of the first new bullet; its newline splits it."""
    requests, _after = _projected_push(
        DocModel(_TABLE_THEN_PARAGRAPH),
        _THREE_COLUMN_TABLE + _BULLETS + "A closing paragraph.\n",
    )

    table_at = next(
        i for i, r in enumerate(requests) if "insertTable" in r
    )
    index = requests[table_at]["insertTable"]["location"]["index"]
    resets = [
        r["deleteParagraphBullets"]["range"]
        for r in requests[table_at + 1:]
        if "deleteParagraphBullets" in r
    ]
    assert {"startIndex": index, "endIndex": index + 1} in resets


def _anchor_deletes(requests: List[dict], model: DocModel) -> List[dict]:
    """Delete requests that remove exactly one empty paragraph ("\\n") from the doc."""
    return [
        r for r in requests
        if "deleteContentRange" in r
        and r["deleteContentRange"]["range"]["endIndex"]
        - r["deleteContentRange"]["range"]["startIndex"] == 1
        and model.text_at(
            r["deleteContentRange"]["range"]["startIndex"],
            r["deleteContentRange"]["range"]["endIndex"],
        ) == "\n"
    ]


def _anchored_flags(doc: dict) -> List[bool]:
    return [
        n.anchored_by_empty_paragraph
        for n in structure.parse(doc)
        if isinstance(n, DocsTableNode)
    ]


def test_a_table_after_an_empty_paragraph_is_flagged_anchored() -> None:
    assert _anchored_flags(DocModel([Para(""), Table([["a"]]), Para("")]).doc()) == [True]


def test_a_table_after_a_non_empty_paragraph_is_not_flagged_anchored() -> None:
    assert _anchored_flags(DocModel([Para("Intro"), Table([["a"]]), Para("")]).doc()) == [False]


def test_a_table_directly_after_another_table_is_not_flagged_anchored() -> None:
    doc = DocModel([Para("Intro"), Table([["a"]]), Table([["b"]]), Para("")]).doc()
    assert _anchored_flags(doc) == [False, False]


def test_a_table_after_an_empty_blockquote_paragraph_is_not_flagged_anchored() -> None:
    doc = DocModel([Para(""), Table([["a"]]), Para("")]).doc()
    quote_style = doc["body"]["content"][0]["paragraph"]["paragraphStyle"]
    quote_style["borderLeft"] = dict(BLOCKQUOTE_BORDER_MARKER)
    quote_style["indentStart"] = {"magnitude": BLOCKQUOTE_INDENT_PT_PER_LEVEL, "unit": "PT"}
    paragraph = next(n for n in structure.parse(doc) if isinstance(n, DocsParagraphNode))
    assert paragraph.is_blockquote and paragraph.text == ""
    assert _anchored_flags(doc) == [False]


def test_a_table_after_a_multi_index_empty_paragraph_is_not_flagged_anchored() -> None:
    doc = DocModel([Para(""), Table([["a"]]), Para("")]).doc()
    content = doc["body"]["content"]
    content[0]["endIndex"] += 1  # an empty-text paragraph that is not a bare "\n"
    content[1]["startIndex"] += 1
    content[1]["endIndex"] += 1
    paragraph = next(n for n in structure.parse(doc) if isinstance(n, DocsParagraphNode))
    assert paragraph.text == "" and paragraph.end_index - paragraph.start_index == 2
    assert _anchored_flags(doc) == [False]


def test_a_table_after_an_empty_heading_or_bullet_is_not_flagged_anchored() -> None:
    heading = DocModel([Para("", style="HEADING_1"), Table([["a"]]), Para("")]).doc()
    bullet = DocModel([Para("", bullet=True), Table([["a"]]), Para("")]).doc()
    assert _anchored_flags(heading) == [False]
    assert _anchored_flags(bullet) == [False]


@pytest.mark.parametrize("barrier", [SectionBreak(), TableOfContents()], ids=["section", "toc"])
def test_a_table_after_an_empty_paragraph_and_a_barrier_is_not_flagged_anchored(
    barrier: Unit,
) -> None:
    doc = DocModel([Para(""), barrier, Table([["a"]]), Para("")]).doc()
    assert _anchored_flags(doc) == [False]


def test_two_anchored_tables_replaced_by_one_table_delete_exactly_one_anchor() -> None:
    model = DocModel([
        Para("Intro"), Para(""), Table([["a", "b"]]), Para(""), Table([["c", "d"]]),
        Para("Tail."), Para(""),
    ])
    requests, _after = _projected_push(
        model, "Intro\n\n| x | y | z |\n|---|---|---|\n| 1 | 2 | 3 |\n\nTail.\n"
    )
    assert len(_anchor_deletes(requests, model)) == 1


def test_the_anchor_delete_runs_after_the_insert_at_the_same_index() -> None:
    model = DocModel(_TABLE_THEN_PARAGRAPH)
    requests, _after = _projected_push(
        model, _THREE_COLUMN_TABLE + "Old paragraph.\n\nA closing paragraph.\n"
    )
    anchor_at = next(i for i, r in enumerate(requests) if r in _anchor_deletes(requests, model))
    table_at = next(i for i, r in enumerate(requests) if "insertTable" in r)
    assert table_at < anchor_at


def test_no_anchor_is_deleted_for_a_table_after_a_non_empty_paragraph() -> None:
    model = DocModel([
        Para("Intro"), Table([["Shape", "Example"], ["A", "one"]]),
        Para("Old paragraph."), Para(""),
    ])
    requests, _after = _projected_push(
        model, "Intro\n\n" + _THREE_COLUMN_TABLE + "Old paragraph.\n"
    )
    assert any("insertTable" in r for r in requests)
    assert _anchor_deletes(requests, model) == []


def test_rewriting_a_table_resets_the_inserted_paragraph_to_normal_text() -> None:
    requests, _after = _projected_push(
        DocModel(_TABLE_THEN_PARAGRAPH),
        _THREE_COLUMN_TABLE + _BULLETS + "A closing paragraph.\n",
    )
    table_at = next(i for i, r in enumerate(requests) if "insertTable" in r)
    index = requests[table_at]["insertTable"]["location"]["index"]
    style_resets = [
        r["updateParagraphStyle"] for r in requests[table_at + 1:]
        if "updateParagraphStyle" in r
        and r["updateParagraphStyle"]["paragraphStyle"] == {"namedStyleType": "NORMAL_TEXT"}
    ]
    assert {
        "range": {"startIndex": index, "endIndex": index + 1},
        "paragraphStyle": {"namedStyleType": "NORMAL_TEXT"},
        "fields": "namedStyleType",
    } in style_resets


def test_a_heading_before_an_anchored_table_in_the_changed_block_adds_no_blank() -> None:
    model = DocModel([
        Para("Head"), Para(""), Table([["Shape", "Example"], ["A", "one"]]),
        Para("Old paragraph."), Para("Mid."), Para(""),
    ])
    _requests, after = _projected_push(
        model, "Heading text\n\n" + _THREE_COLUMN_TABLE + "New paragraph.\n\nMid.\n"
    )
    kinds = [u.text if isinstance(u, Para) else "TABLE" for u in after.units]
    assert kinds.count("") == 2, f"only the new anchor and terminal blank: {kinds}"


def test_replacing_two_tables_around_an_empty_paragraph_adds_no_blank() -> None:
    model = DocModel([
        Para("Intro"), Table([["a", "b"]]), Para(""), Table([["c", "d"]]),
        Para("Tail."), Para(""),
    ])
    target = (
        "Intro\n\n| x | y | z |\n|---|---|---|\n| 1 | 2 | 3 |\n\n"
        "| p | q | r |\n|---|---|---|\n| 4 | 5 | 6 |\n\nTail.\n"
    )
    _requests, after = _projected_push(model, target)
    kinds = [u.text if isinstance(u, Para) else "TABLE" for u in after.units]
    assert kinds.count("") == 3, f"leading and between anchors plus terminal: {kinds}"


# ── #206: the model now tracks bullets, so "no empty bullet" is checked, not inferred ──
#
# Docs API reference, InsertTableRequest (documents/request#inserttablerequest):
# "A newline character will be inserted before the inserted table, therefore the
# table start index will be at the specified location index + 1."
# DocModel.apply mirrors that. Whether the inserted newline also inherits the
# bullet of the paragraph it splits is NOT in the reference — it is the #190
# claim and stays UNVERIFIED until run against a live Doc.

_BULLET_LIST_BEFORE_TABLE = [
    Para("Intro."), Para("Existing item.", bullet=True), Para(""),
    Table([["Shape", "Example"], ["A", "one"]]), Para("Closing."), Para(""),
]


def _empty_bullets(model: DocModel) -> List[int]:
    return [i for i, u in enumerate(model.units) if isinstance(u, Para) and u.bullet and u.text == ""]


def test_the_model_puts_the_table_start_one_index_after_the_insert_location() -> None:
    """Model-only: pins the simulator's mirror of the API sentence, not production."""
    model = DocModel([Para("Intro."), Para("")])
    after = model.apply([{"insertTable": {"location": {"index": 8}, "rows": 1, "columns": 1}}])
    content = after.doc()["body"]["content"]
    table = next(e for e in content if "table" in e)
    assert table["startIndex"] == 9


def test_the_model_carries_a_bullet_onto_the_newline_insert_table_adds() -> None:
    """Model-only: pins the simulator's assumed inheritance, not production."""
    model = DocModel([Para("Item.", bullet=True), Para("")])
    after = model.apply([{"insertTable": {"location": {"index": 1}, "rows": 1, "columns": 1}}])
    assert _empty_bullets(after) == [0], "split newline must inherit the bullet"


def test_the_model_clears_a_bullet_and_resets_a_style_by_range() -> None:
    model = DocModel([Para("Item.", style="HEADING_1", bullet=True), Para("")])
    after = model.apply([
        {"updateParagraphStyle": {
            "range": {"startIndex": 1, "endIndex": 2},
            "paragraphStyle": {"namedStyleType": "NORMAL_TEXT"}, "fields": "namedStyleType"}},
        {"deleteParagraphBullets": {"range": {"startIndex": 1, "endIndex": 2}}},
    ])
    first = after.units[0]
    assert isinstance(first, Para) and (first.style, first.bullet) == ("NORMAL_TEXT", False)


def test_rewriting_a_table_into_a_bullet_list_leaves_no_empty_bullet() -> None:
    model = DocModel(_TABLE_THEN_PARAGRAPH)
    _requests, after = _projected_push(
        model, _THREE_COLUMN_TABLE + _BULLETS + "A closing paragraph.\n"
    )
    assert _empty_bullets(after) == [], [(u.text, u.bullet) for u in after.units if isinstance(u, Para)]


def test_withholding_the_bullet_reset_is_caught_by_the_model() -> None:
    """Hand-built mutation: filter the reset out of the requests (production builder untouched)
    and show the model then reports an empty bullet."""
    model = DocModel(_TABLE_THEN_PARAGRAPH)
    requests, _after = _projected_push(
        model, _THREE_COLUMN_TABLE + _BULLETS + "A closing paragraph.\n"
    )
    table_at = next(i for i, r in enumerate(requests) if "insertTable" in r)
    mutated = [
        r for i, r in enumerate(requests)
        if not (i > table_at and ("deleteParagraphBullets" in r or "updateParagraphStyle" in r)
                and _starts_at(r, requests[table_at]["insertTable"]["location"]["index"]))
    ]
    assert len(mutated) < len(requests), "mutation removed nothing"
    assert _empty_bullets(model.apply(mutated)) != []


def test_the_anchor_delete_alone_removes_the_blank_before_a_rewritten_table() -> None:
    """Only the anchor delete can remove the user's blank here: the table is the whole change."""
    model = DocModel([
        Para("Intro."), Para(""), Table([["a", "b"]]), Para("Tail."), Para(""),
    ])
    requests, after = _projected_push(
        model, "Intro.\n\n| x | y | z |\n|---|---|---|\n| 1 | 2 | 3 |\n\nTail.\n"
    )
    deletes = _anchor_deletes(requests, model)
    assert len(deletes) == 1, requests
    assert deletes[0]["deleteContentRange"]["range"] == {"startIndex": 8, "endIndex": 9}
    kinds = [u.text if isinstance(u, Para) else "TABLE" for u in after.units]
    assert kinds == ["Intro.", "", "TABLE", "Tail.", ""], kinds


def _starts_at(request: dict, index: int) -> bool:
    key = "deleteParagraphBullets" if "deleteParagraphBullets" in request else "updateParagraphStyle"
    return bool(request[key]["range"]["startIndex"] == index)


# #206 item 4: a table after a non-empty paragraph keeps one blank before it,
# because insertTable always writes its own newline and that newline cannot be
# deleted afterwards (it anchors the table). This pins the accepted behaviour:
# one blank, and no growth on later pushes.

def test_a_table_after_a_paragraph_adds_one_blank_and_a_second_push_is_a_no_op() -> None:
    model = DocModel([Para("Intro."), Para("Tail."), Para("")])
    markdown = "Intro.\n\n" + _THREE_COLUMN_TABLE + "Tail.\n"
    requests, after = _projected_push(model, markdown)
    kinds = [u.text if isinstance(u, Para) else "TABLE" for u in after.units]
    assert kinds.count("") == 2, kinds  # the new blank before the table, plus the terminal one

    # The model leaves new cells empty (pass 2 fills them); fill them as pass 2 would.
    for unit in after.units:
        if isinstance(unit, Table):
            unit.rows = [["Shape", "Example", "Scope"], ["A", "one", "Now"]]
    again, after_again = _projected_push(after, markdown)
    assert [r for r in again if "insertTable" in r or "deleteContentRange" in r] == []
    assert after_again.units == after.units


# ─────────────────────────────────────────────────────────────────────────────
# TITLE / SUBTITLE have no markdown syntax (projection rule 2)
# ─────────────────────────────────────────────────────────────────────────────

def _round_trip(style: str) -> tuple[int, int, list[str]]:
    """pull → push over a one-paragraph doc. Returns (diffs, requests, residue)."""
    live = [DocsParagraphNode(style=style, text="My Doc", start_index=1, end_index=8)]
    pulled, residue = project(live)
    markdown = render_nodes_to_markdown(pulled)
    current, _ = project(live)
    target, _ = project(parser.parse(markdown))
    entries, _unchanged = builder.diff_summary(current, target)
    return len(entries), len(builder.build(current, target, 8)), [r.detail for r in residue]


@pytest.mark.parametrize("style", ["TITLE", "SUBTITLE"])
def test_a_title_survives_a_zero_edit_round_trip(style: str) -> None:
    """Markdown has no syntax for either, so the renderer emitted bare text.

    Bare text re-parses as NORMAL_TEXT, so the next push saw a style change it
    had not been asked for and emitted five requests that deleted the paragraph
    and reinserted it as body text — silently demoting the title, on a sync
    where the user changed nothing.
    """
    diffs, requests, residue = _round_trip(style)

    assert (diffs, requests) == (0, 0)
    assert residue == [style], "the lost distinction must still be reported"


def test_a_heading_is_untouched_and_produces_no_residue() -> None:
    """HEADING_1 already round-tripped; rule 2 must not add residue for it."""
    assert _round_trip("HEADING_1") == (0, 0, [])


def test_an_intentional_demotion_of_a_title_still_applies() -> None:
    """The capability is not surrendered — only the accidental demotion is.

    Markdown that says plain `My Doc` genuinely differs from a heading, and the
    user asked for that.
    """
    live = [DocsParagraphNode(style="TITLE", text="My Doc", start_index=1, end_index=8)]
    current, _ = project(live)
    target, _ = project(parser.parse("My Doc\n"))

    assert builder.build(current, target, 8), "a real demotion must still be written"


def test_projection_does_not_mutate_the_caller_s_nodes() -> None:
    """Rule 2 substitutes rather than removes, so it must copy.

    These nodes are also used for index arithmetic and for preview text, and the
    caller parsed them — rewriting a shared object's style in place would change
    what an unrelated consumer sees.
    """
    live = [DocsParagraphNode(style="TITLE", text="My Doc", start_index=1, end_index=8)]

    projected, _ = project(live)

    assert live[0].style == "TITLE", "the input must be left alone"
    assert projected[0].style == "HEADING_1"
    assert (projected[0].start_index, projected[0].end_index) == (1, 8)


def test_rule_2_is_idempotent() -> None:
    """HEADING_1 must not itself be a key of the map, or projecting twice drifts."""
    live = [
        DocsParagraphNode(style="TITLE", text="A", start_index=1, end_index=3),
        DocsParagraphNode(style="SUBTITLE", text="B", start_index=3, end_index=5),
    ]
    once, first = project(live)
    twice, second = project(once)

    assert [n.style for n in twice] == [n.style for n in once] == ["HEADING_1", "HEADING_2"]
    assert [r.detail for r in first] == ["TITLE", "SUBTITLE"]
    assert second == []


# ─────────────────────────────────────────────────────────────────────────────
# A restyle is an in-place edit, not a delete-and-retype
# ─────────────────────────────────────────────────────────────────────────────

def _restyle(live: List[DocsParagraphNode], markdown: str, doc_end: int):
    current, _ = project(live)
    target, _ = project(parser.parse(markdown))
    entries, unchanged = builder.diff_summary(current, target)
    requests = builder.build(current, target, doc_end)
    return entries, unchanged, requests, [next(iter(r)) for r in requests]


def test_a_heading_level_change_does_not_retype_the_paragraph() -> None:
    """`## Sec` -> `### Sec` used to delete the paragraph and type it again.

    Paragraph style was part of the diff key, so a restyle looked like a
    different paragraph: difflib said `replace`, build() answered
    delete-then-insert — 5 requests — and any comment anchored to that paragraph
    was destroyed along with the text. The preview said `change 'Sec' -> 'Sec'`,
    identical on both sides, which tells the reader nothing.
    """
    live = [DocsParagraphNode(style="HEADING_2", text="Sec", start_index=1, end_index=5)]

    entries, unchanged, requests, kinds = _restyle(live, "### Sec\n", 5)

    assert kinds == ["updateParagraphStyle"]
    assert requests[0]["updateParagraphStyle"]["paragraphStyle"] == {
        "namedStyleType": "HEADING_3"
    }
    # The point of the change: the text is never touched.
    assert not any("deleteContentRange" in r or "insertText" in r for r in requests)
    assert (len(entries), unchanged) == (1, 0), "still reported, just not as a rewrite"


def test_turning_a_paragraph_into_a_bullet_only_adds_bullets() -> None:
    live = [DocsParagraphNode(style="NORMAL_TEXT", text="item", start_index=1, end_index=6)]

    entries, unchanged, requests, kinds = _restyle(live, "- item\n", 6)

    assert kinds == ["createParagraphBullets"]
    assert not any("deleteContentRange" in r for r in requests)
    # Reported as well as written. Asserting only the request would let the
    # reporting predicate stop recognising a bullet change while push kept
    # emitting one — a mutant that ignored is_list_item survived until this line.
    assert (len(entries), unchanged) == (1, 0)


def test_turning_a_bullet_into_a_paragraph_only_removes_bullets() -> None:
    live = [
        DocsParagraphNode(
            style="NORMAL_TEXT", text="item", is_list_item=True, start_index=1, end_index=6
        )
    ]

    entries, unchanged, requests, kinds = _restyle(live, "item\n", 6)

    assert kinds == ["deleteParagraphBullets"]
    assert (len(entries), unchanged) == (1, 0)


def test_a_restyle_is_reported_rather_than_counted_as_unchanged() -> None:
    """The preview and the write must agree about whether anything happens.

    "equal" now means equal *text*, so a restyle arrives on an equal opcode. If
    diff_summary counted those as unchanged, `--dry-run` would say nothing is
    happening while push emitted updateParagraphStyle — the same
    preview-disagrees-with-write problem, in the opposite direction.
    """
    live = [DocsParagraphNode(style="NORMAL_TEXT", text="Sec", start_index=1, end_index=5)]

    entries, unchanged, requests, _kinds = _restyle(live, "## Sec\n", 5)

    assert len(entries) == 1 and entries[0].kind == "change"
    assert entries[0].style == "HEADING_1" or entries[0].style == "HEADING_2"
    assert unchanged == 0
    assert requests, "and it really is written"


def test_an_unchanged_paragraph_is_still_unchanged() -> None:
    """The other direction — text-only keys must not make everything a change."""
    live = [DocsParagraphNode(style="HEADING_2", text="Sec", start_index=1, end_index=5)]

    entries, unchanged, requests, _kinds = _restyle(live, "## Sec\n", 5)

    assert (entries, unchanged, requests) == ([], 1, [])


def test_a_nesting_only_difference_emits_nothing() -> None:
    """Documented gap, asserted so nobody "fixes" it with a no-op request.

    CreateParagraphBulletsRequest derives the level from leading tabs in the
    paragraph's *text*, not from a paragraph attribute, so re-issuing the preset
    cannot move a paragraph between levels. Emitting it here would be a request
    that silently does nothing — worse than the current gap, because it would
    look like the edit applied.
    """
    live = [
        DocsParagraphNode(
            style="NORMAL_TEXT", text="a", is_list_item=True, start_index=1, end_index=3
        ),
        DocsParagraphNode(
            style="NORMAL_TEXT", text="b", is_list_item=True, start_index=3, end_index=5
        ),
    ]

    entries, unchanged, requests, _kinds = _restyle(live, "- a\n  - b\n", 5)

    assert (entries, unchanged, requests) == ([], 2, [])


def test_a_text_change_still_goes_through_delete_and_insert() -> None:
    """Restyling in place must not swallow the case that genuinely needs a rewrite."""
    live = [DocsParagraphNode(style="NORMAL_TEXT", text="old", start_index=1, end_index=5)]

    _entries, _unchanged, requests, kinds = _restyle(live, "## new\n", 5)

    assert "insertText" in kinds and "deleteContentRange" in kinds


# ─────────────────────────────────────────────────────────────────────────────
# gdocs-sectioned-sync Epic 7, Story 7.1 / REQ-5: the fixpoint gate.
#
# Everything above this point exercises the parser/builder/model chain
# directly. These two tests instead drive the real `GoogleDocsBackend`
# entry points (`pull_sectioned` / `push_sectioned`) against a mocked
# `docs_service`, the same `make_backend`-fixture convention used throughout
# tests/test_google_docs_backend.py and tests/test_tabs.py — this is the
# "Integration" row validation.md's requirement -> test mapping calls for at
# this file+name, not a restyled unit test.
# ─────────────────────────────────────────────────────────────────────────────


def _heading_paragraph(text: str, heading_id: str, style: str = "HEADING_1") -> dict:
    return {
        "paragraph": {
            "paragraphStyle": {"namedStyleType": style, "headingId": heading_id},
            "elements": [{"textRun": {"content": text + "\n"}}],
        },
    }


def _body_paragraph(text: str) -> dict:
    return {
        "paragraph": {
            "paragraphStyle": {"namedStyleType": "NORMAL_TEXT"},
            "elements": [{"textRun": {"content": text + "\n"}}],
        },
    }


def _fixpoint_fixture_doc() -> dict:
    """Preamble + three `HEADING_1` sections -- plain text, an inline image,
    and a table -- matching Story 7.1 Task 7.1.1's literal fixture
    description ("multiple HEADING_1 sections, tables, images, and a
    preamble").

    The image is built with no `size` on its `embeddedObject`, so its parsed
    `width_pt`/`height_pt` are `None` on both sides of the pull/push round
    trip: `render_nodes_to_markdown` only emits `![alt](src)` (no dimension
    syntax), and `DocsRequestBuilder` treats width/height, not `src`, as an
    image's change-identity (test_gdocs_images.py's
    test_unchanged_image_with_rotated_src_is_not_reinserted /
    test_changing_alt_text_still_reinserts_the_image). A `size`-bearing
    fixture would desync (live width_pt=100.0 vs. markdown-round-tripped
    None) and spuriously fail the zero-diff assertion below on an image that
    never actually changed.
    """
    content: List[dict] = []
    offset = 1

    def _add_paragraph(p: dict) -> None:
        nonlocal offset
        text = p["paragraph"]["elements"][0]["textRun"]["content"]
        length = len(text)
        content.append({**p, "startIndex": offset, "endIndex": offset + length})
        offset += length

    _add_paragraph(_body_paragraph("Preamble content."))

    _add_paragraph(_heading_paragraph("Section One", heading_id="h.section1"))
    _add_paragraph(_body_paragraph("Body of section one."))

    _add_paragraph(_heading_paragraph("Section Two With Image", heading_id="h.section2"))
    # Inline image: an object-element paragraph (1 unit) followed by its own
    # trailing-newline paragraph (1 unit) -- the same shape
    # test_gdocs_images.py's _doc_with_inline_image() uses.
    content.append(
        {
            "startIndex": offset,
            "endIndex": offset + 1,
            "paragraph": {"elements": [{"inlineObjectElement": {"inlineObjectId": "kix.obj1"}}]},
        }
    )
    offset += 1
    content.append(
        {
            "startIndex": offset,
            "endIndex": offset + 1,
            "paragraph": {"elements": [{"textRun": {"content": "\n"}}]},
        }
    )
    offset += 1

    _add_paragraph(_heading_paragraph("Section Three With Table", heading_id="h.section3"))

    # A 2x2 table (header row + one data row), the same shape
    # test_gdocs_tables_and_styles.py's _populated_table_doc() uses --
    # already proven idempotent under an unchanged push/pull round trip
    # there (test_unchanged_table_is_idempotent).
    def _cell(idx: int, text: str) -> dict:
        return {
            "content": [
                {
                    "startIndex": idx,
                    "endIndex": idx + len(text) + 1,
                    "paragraph": {"elements": [{"textRun": {"content": text + "\n"}}]},
                }
            ]
        }

    table_start = offset
    cell_a = table_start + 3
    cell_b = cell_a + 4
    cell_1 = cell_b + 4
    cell_2 = cell_1 + 4
    table_end = cell_2 + 4
    content.append(
        {
            "startIndex": table_start,
            "endIndex": table_end,
            "table": {
                "rows": 2,
                "columns": 2,
                "tableRows": [
                    {"tableCells": [_cell(cell_a, "A"), _cell(cell_b, "B")]},
                    {"tableCells": [_cell(cell_1, "1"), _cell(cell_2, "2")]},
                ],
            },
        }
    )
    offset = table_end
    content.append(
        {
            "startIndex": offset,
            "endIndex": offset + 1,
            "paragraph": {"elements": [{"textRun": {"content": "\n"}}]},
        }
    )

    return {
        "revisionId": "rev-fixpoint",
        "body": {"content": content},
        "inlineObjects": {
            "kix.obj1": {
                "inlineObjectProperties": {
                    "embeddedObject": {
                        "contentUri": "https://docs.google.com/image-content-uri",
                        "description": "a diagram",
                    }
                }
            }
        },
    }


def test_sectioned_pull_then_push_with_no_edits_should_produce_zero_diff(
    tmp_path, make_backend: Callable[[], Tuple[GoogleDocsBackend, MagicMock]]
) -> None:  # type: ignore[no-untyped-def]
    """Story 7.1 / requirements.md's fixpoint success metric: `pull_sectioned`
    then `push_sectioned` with no edits in between must write nothing back.

    This drives the full chain end to end -- splitter -> manifest ->
    `render_nodes_to_markdown` -> filesystem -> re-parse ->
    `DocsRequestBuilder.build()` -- through the real `pull_sectioned`/
    `push_sectioned` backend methods against a single shared mocked
    `get_document` fixture, not a hand-assembled manifest+files pair.
    """
    backend, fake_client = make_backend()
    doc = _fixpoint_fixture_doc()
    fake_client.get_document.return_value = doc

    local_dir = tmp_path / "doc"
    pull_result = backend.pull_sectioned("doc-1", str(local_dir), split_level="HEADING_1")
    assert pull_result.status == "ok", pull_result.message

    written = sorted(p.name for p in local_dir.iterdir())
    assert written == [
        "00-preamble.md",
        "01-section-one.md",
        "02-section-two-with-image.md",
        "03-section-three-with-table.md",
        "_manifest.yaml",
    ]

    push_result = backend.push_sectioned(str(local_dir), "doc-1")

    assert push_result.status == "skipped", push_result.message
    fake_client.batch_update.assert_not_called()


def test_push_sectioned_should_produce_batch_update_matching_manifest_heading_order(
    tmp_path, make_backend: Callable[[], Tuple[GoogleDocsBackend, MagicMock]]
) -> None:  # type: ignore[no-untyped-def]
    """REQ-5: the reassembled `batchUpdate` request body's resulting content
    order matches manifest order end to end through
    `DocsRequestBuilder().build()`, not filesystem/glob order.

    A *pure* reorder (content otherwise identical) folds back to `equal`
    opcodes and writes nothing at all (ADR-002 / the `_repair` step in
    docs_request_builder.py) -- proven separately by
    test_push_sectioned_should_reassemble_sections_in_manifest_order_not_filesystem_order
    in test_google_docs_backend.py. So both section bodies are rewritten
    here to text that shares no matching run with the live document at all,
    forcing a genuine wholesale insert whose *content order* can be checked
    against manifest order rather than filename (01-/02-) order or the live
    document's own (still section-1-first) order.
    """
    backend, fake_client = make_backend()
    local_dir = tmp_path / "doc"
    local_dir.mkdir()
    (local_dir / "01-section-1.md").write_text(
        "# Section 1\n\nCompletely rewritten alpha content.\n"
    )
    (local_dir / "02-section-2.md").write_text(
        "# Section 2\n\nCompletely rewritten beta content.\n"
    )
    (local_dir / "_manifest.yaml").write_text(
        "entries:\n"
        "- heading_id: h.section2\n  slug: section-2\n  filename: 02-section-2.md\n"
        "- heading_id: h.section1\n  slug: section-1\n  filename: 01-section-1.md\n"
    )
    fake_client.get_document.return_value = {
        "revisionId": "rev-order-live",
        "body": {
            "content": [
                _heading_paragraph("Section 1", heading_id="h.section1"),
                _body_paragraph("Body of section 1."),
                _heading_paragraph("Section 2", heading_id="h.section2"),
                _body_paragraph("Body of section 2."),
            ]
        },
    }

    result = backend.push_sectioned(str(local_dir), "doc-1")

    assert result.status in ("ok", "warning"), result.message
    assert fake_client.batch_update.call_count >= 1
    args, _kwargs = fake_client.batch_update.call_args_list[0]
    requests = args[1]
    insert_texts = [r["insertText"]["text"] for r in requests if "insertText" in r]
    assert insert_texts, "expected the content edit to require at least one insert"
    joined = "".join(insert_texts)
    # Section 2's rewritten body must appear before section 1's in the
    # emitted insert sequence -- manifest order, not filename (01-/02-)
    # order or the live document's own (still section-1-first) order.
    assert "beta content" in joined and "alpha content" in joined
    assert joined.find("beta content") < joined.find("alpha content")
