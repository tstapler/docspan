"""Unit tests for push_preview.py — find_high_risk_paragraphs(), render_high_risk(),
PushPreview.render(), and GoogleDocsClient.list_comments() (Epic 1.2, Story 1.2.2).

Shared `make_client`/`make_http_error` factory fixtures live in tests/conftest.py
(also used by tests/test_google_docs_backend.py).
"""
from __future__ import annotations

from typing import Callable

import pytest
from googleapiclient.errors import HttpError

from docspan.backends.google_docs.client import GoogleDocsClient
from docspan.backends.google_docs.docs_request_builder import DiffEntry, DocsRequestBuilder
from docspan.backends.google_docs.docs_structure_parser import DocsParagraphNode, TextSpan
from docspan.backends.google_docs.push_preview import (
    AtRiskComment,
    HighRiskParagraph,
    PushPreview,
    find_churn_pairs,
    find_high_risk_paragraphs,
    render_churn_note,
    render_high_risk,
)


def _para(text: str, style: str = "NORMAL_TEXT", is_list_item: bool = False) -> DocsParagraphNode:
    return DocsParagraphNode(
        style=style, text=text, start_index=1, end_index=10, is_list_item=is_list_item
    )


# ─────────────────────────────────────────────────────────────────────────────
# GoogleDocsClient.list_comments()
# ─────────────────────────────────────────────────────────────────────────────

class TestListComments:
    def test_list_comments_excludes_resolved_comments(
        self, make_client: Callable[[], GoogleDocsClient]
    ) -> None:
        client = make_client()
        execute_mock = client.drive_service.comments.return_value.list.return_value.execute
        execute_mock.return_value = {
            "comments": [
                {
                    "id": "c1",
                    "content": "check this",
                    "quotedFileContent": {"value": "inner"},
                    "resolved": False,
                    "author": {"displayName": "Nora Sullivan"},
                },
                {
                    "id": "c2",
                    "content": "old, resolved",
                    "quotedFileContent": {"value": "whatever"},
                    "resolved": True,
                    "author": {"displayName": "Bekah"},
                },
            ]
        }

        comments = client.list_comments("doc-1")

        assert len(comments) == 1
        assert comments[0]["id"] == "c1"

    def test_list_comments_paginates_past_the_first_page(
        self, make_client: Callable[[], GoogleDocsClient]
    ) -> None:
        client = make_client()
        execute_mock = client.drive_service.comments.return_value.list.return_value.execute
        page1 = [{"id": f"c{i}", "resolved": False} for i in range(20)]
        page2 = [
            {"id": "anchored", "quotedFileContent": {"value": "A note"}, "resolved": False},
            {"id": "done", "resolved": True},
        ]
        execute_mock.side_effect = [
            {"comments": page1, "nextPageToken": "tok2"},
            {"comments": page2},
        ]

        comments = client.list_comments("doc-1")

        assert [c["id"] for c in comments] == [f"c{i}" for i in range(20)] + ["anchored"]
        list_mock = client.drive_service.comments.return_value.list
        assert [c.kwargs["pageToken"] for c in list_mock.call_args_list] == [None, "tok2"]

    def test_list_comments_returns_open_comment_for_scratch_doc(
        self, make_client: Callable[[], GoogleDocsClient]
    ) -> None:
        """Mirrors Story 1.2.2's acceptance criterion — one open comment with
        quotedFileContent.value == "inner", one resolved comment excluded."""
        client = make_client()
        execute_mock = client.drive_service.comments.return_value.list.return_value.execute
        execute_mock.return_value = {
            "comments": [
                {
                    "id": "open-1",
                    "quotedFileContent": {"value": "inner"},
                    "resolved": False,
                    "author": {"displayName": "Nora Sullivan"},
                },
                {
                    "id": "resolved-1",
                    "quotedFileContent": {"value": "outer"},
                    "resolved": True,
                    "author": {"displayName": "Nora Sullivan"},
                },
            ]
        }

        comments = client.list_comments("scratch-doc-1")

        assert len(comments) == 1
        assert comments[0]["quotedFileContent"]["value"] == "inner"

    def test_list_comments_propagates_http_error_from_drive_service(
        self,
        make_client: Callable[[], GoogleDocsClient],
        make_http_error: Callable[[int, str], HttpError],
    ) -> None:
        """A 403 scope-denial HttpError must not be swallowed silently — it
        must surface so push()'s outer except Exception can turn it into
        PushResult(status="error", ...) rather than a false 'no comments'."""
        client = make_client()
        client.drive_service.comments.return_value.list.return_value.execute.side_effect = (
            make_http_error(403, "The user does not have sufficient permissions")
        )

        with pytest.raises(HttpError):
            client.list_comments("doc-1")

    def test_list_comments_returns_empty_list_when_no_comments(
        self, make_client: Callable[[], GoogleDocsClient]
    ) -> None:
        client = make_client()
        client.drive_service.comments.return_value.list.return_value.execute.return_value = {}
        assert client.list_comments("doc-1") == []


# ─────────────────────────────────────────────────────────────────────────────
# find_high_risk_paragraphs() — CommentCrossReference
# ─────────────────────────────────────────────────────────────────────────────

def test_find_high_risk_paragraphs_flags_changed_paragraph_with_open_comment() -> None:
    entries = [
        DiffEntry(
            kind="change",
            current_text="Casual gathering for dinner at 6:30pm Friday",
            target_text="Casual dinner at 6:30pm Friday",
            style="NORMAL_TEXT",
        )
    ]
    comments = [{"id": "c1", "quotedFileContent": {"value": "inner"}, "author": {"displayName": "Nora Sullivan"}}]

    result = find_high_risk_paragraphs(entries, comments)

    assert result == [
        HighRiskParagraph(
            paragraph_text="Casual gathering for dinner at 6:30pm Friday",
            reasons=["comment"],
            comments=[AtRiskComment(id="c1", quoted_text="inner", author="Nora Sullivan")],
        )
    ]


def test_find_high_risk_paragraphs_ignores_unchanged_paragraphs() -> None:
    """An open comment whose paragraph never appears as a remove/change
    DiffEntry (unchanged, or belongs to an unrelated paragraph) produces []."""
    entries = [
        DiffEntry(
            kind="change",
            current_text="An unrelated paragraph entirely",
            target_text="An unrelated paragraph, edited",
            style="NORMAL_TEXT",
        )
    ]
    comments = [{"quotedFileContent": {"value": "inner"}, "author": {"displayName": "Nora Sullivan"}}]

    assert find_high_risk_paragraphs(entries, comments) == []


def test_find_high_risk_paragraphs_flags_native_checkbox_glyph_paragraph_even_without_comment() -> None:
    entries = [
        DiffEntry(
            kind="change",
            current_text="[ ] Whatsapp group",
            target_text="[x] Whatsapp group",
            style="NORMAL_TEXT",
            current_is_native_checkbox=True,
        )
    ]

    result = find_high_risk_paragraphs(entries, comments=[])

    assert result == [
        HighRiskParagraph(
            paragraph_text="[ ] Whatsapp group",
            reasons=["native_glyph"],
        )
    ]


def test_find_high_risk_paragraphs_does_not_flag_unchanged_native_checkbox_after_zero_edit_round_trip() -> None:
    """End-to-end AC: a native checkbox paragraph that round-trips unedited
    through pull's `- [ ] text` rendering and back must not reach
    find_high_risk_paragraphs at all — DocsRequestBuilder.diff_summary()
    folds it back to unchanged before it ever becomes a DiffEntry (issue #17).
    """
    from docspan.backends.google_docs.docs_request_builder import DocsRequestBuilder
    from docspan.backends.google_docs.docs_structure_parser import DocsParagraphNode

    current = [
        DocsParagraphNode(
            style="NORMAL_TEXT", text="Buy milk", start_index=1, end_index=10,
            is_list_item=True, is_native_checkbox=True,
        )
    ]
    target = [
        DocsParagraphNode(
            style="NORMAL_TEXT", text="[ ] Buy milk", start_index=1, end_index=10,
            is_list_item=True, is_native_checkbox=False,
        )
    ]
    entries, unchanged_count = DocsRequestBuilder().diff_summary(current, target)

    assert entries == []
    assert unchanged_count == 1
    assert find_high_risk_paragraphs(entries, comments=[]) == []


def test_find_high_risk_paragraphs_does_not_flag_ordinary_literal_checklist_paragraph() -> None:
    entries = [
        DiffEntry(
            kind="change",
            current_text="[ ] Whatsapp group",
            target_text="[x] Whatsapp group",
            style="NORMAL_TEXT",
            current_is_native_checkbox=False,
        )
    ]

    assert find_high_risk_paragraphs(entries, comments=[]) == []


def test_find_high_risk_paragraphs_combines_both_reasons_when_paragraph_has_open_comment_and_is_native_glyph() -> None:
    entries = [
        DiffEntry(
            kind="change",
            current_text="[ ] Whatsapp group discussion",
            target_text="[x] Whatsapp group discussion",
            style="NORMAL_TEXT",
            current_is_native_checkbox=True,
        )
    ]
    comments = [{"id": "c1", "quotedFileContent": {"value": "group"}, "author": {"displayName": "Bekah"}}]

    result = find_high_risk_paragraphs(entries, comments)

    assert len(result) == 1
    assert set(result[0].reasons) == {"comment", "native_glyph"}
    assert result[0].comments == [AtRiskComment(id="c1", quoted_text="group", author="Bekah")]


def test_find_high_risk_paragraphs_matches_comment_quote_ignoring_whitespace_runs() -> None:
    """A quote with doubled spaces still anchors to a legacy '> ' paragraph."""
    entries = [
        DiffEntry(kind="remove", current_text="> alpha beta", target_text="", style="NORMAL_TEXT")
    ]
    comments = [{"id": "c1", "quotedFileContent": {"value": "alpha  beta"}, "author": {"displayName": "Bekah"}}]

    result = find_high_risk_paragraphs(entries, comments)

    assert len(result) == 1
    assert result[0].reasons == ["comment"]


def test_find_high_risk_paragraphs_only_considers_remove_and_change_kinds() -> None:
    entries = [
        DiffEntry(kind="add", current_text=None, target_text="[ ] New item", style="NORMAL_TEXT"),
        DiffEntry(
            kind="unchanged",
            current_text="[ ] New item",
            target_text="[ ] New item",
            style="NORMAL_TEXT",
        ),
    ]
    comments = [{"quotedFileContent": {"value": "New item"}, "author": {"displayName": "Tyler"}}]
    assert find_high_risk_paragraphs(entries, comments) == []


def test_find_high_risk_paragraphs_ignores_comment_with_empty_quoted_content() -> None:
    entries = [
        DiffEntry(kind="remove", current_text="Anything at all", target_text=None, style="NORMAL_TEXT")
    ]
    comments = [{"quotedFileContent": {"value": ""}, "author": {"displayName": "Tyler"}}]
    assert find_high_risk_paragraphs(entries, comments) == []


def test_find_high_risk_paragraphs_collects_every_matching_comment_not_just_the_first() -> None:
    """Regression test: find_high_risk_paragraphs() must not stop at the first
    open comment that matches a paragraph — a paragraph can carry more than
    one open comment, and dropping the rest silently hid them from the
    warn-before-force message."""
    entries = [
        DiffEntry(
            kind="change",
            current_text="Casual gathering for dinner at 6:30pm Friday",
            target_text="Casual dinner at 6:30pm Friday",
            style="NORMAL_TEXT",
        )
    ]
    comments = [
        {"id": "c1", "quotedFileContent": {"value": "gathering"}, "author": {"displayName": "Nora Sullivan"}},
        {"id": "c2", "quotedFileContent": {"value": "6:30pm"}, "author": {"displayName": "Bekah"}},
    ]

    result = find_high_risk_paragraphs(entries, comments)

    assert len(result) == 1
    assert result[0].comments == [
        AtRiskComment(id="c1", quoted_text="gathering", author="Nora Sullivan"),
        AtRiskComment(id="c2", quoted_text="6:30pm", author="Bekah"),
    ]


# ─────────────────────────────────────────────────────────────────────────────
# render_high_risk()
# ─────────────────────────────────────────────────────────────────────────────

def test_render_high_risk_includes_comment_block_with_author_and_quoted_text() -> None:
    high_risk = [
        HighRiskParagraph(
            paragraph_text="Casual gathering for dinner",
            reasons=["comment"],
            comments=[AtRiskComment(id="c1", quoted_text="inner", author="Nora Sullivan")],
        )
    ]
    rendered = render_high_risk(high_risk)
    assert "⚠ COMMENT AT RISK" in rendered
    assert "Nora Sullivan" in rendered
    assert "inner" in rendered
    assert "c1" in rendered
    assert "--force" in rendered


def test_render_high_risk_lists_every_at_risk_comment_not_just_the_first() -> None:
    high_risk = [
        HighRiskParagraph(
            paragraph_text="Casual gathering for dinner",
            reasons=["comment"],
            comments=[
                AtRiskComment(id="c1", quoted_text="gathering", author="Nora Sullivan"),
                AtRiskComment(id="c2", quoted_text="dinner", author="Bekah"),
            ],
        )
    ]
    rendered = render_high_risk(high_risk)
    assert "Nora Sullivan" in rendered
    assert "Bekah" in rendered
    assert "c1" in rendered
    assert "c2" in rendered
    assert "gathering" in rendered
    assert "dinner" in rendered


def test_render_high_risk_includes_native_glyph_block() -> None:
    high_risk = [
        HighRiskParagraph(paragraph_text="[ ] Whatsapp group", reasons=["native_glyph"])
    ]
    rendered = render_high_risk(high_risk)
    assert "⚠ NATIVE CHECKBOX GLYPH" in rendered
    assert "[ ] Whatsapp group" in rendered
    assert "--force" in rendered


def test_render_high_risk_renders_both_blocks_for_combined_reasons() -> None:
    high_risk = [
        HighRiskParagraph(
            paragraph_text="[ ] Whatsapp group",
            reasons=["comment", "native_glyph"],
            comments=[AtRiskComment(id="c1", quoted_text="group", author="Bekah")],
        )
    ]
    rendered = render_high_risk(high_risk)
    assert "⚠ COMMENT AT RISK" in rendered
    assert "⚠ NATIVE CHECKBOX GLYPH" in rendered


# ─────────────────────────────────────────────────────────────────────────────
# PushPreview.render()
# ─────────────────────────────────────────────────────────────────────────────

def test_push_preview_render_shows_checklist_toggle() -> None:
    entries = [
        DiffEntry(
            kind="change",
            current_text="[ ] Splitwise",
            target_text="[x] Splitwise",
            style="NORMAL_TEXT",
        )
    ]
    preview = PushPreview(entries=entries, unchanged_count=12, high_risk=[], request_count=3)
    rendered = preview.render()
    assert "~ [ ] Splitwise → [x] Splitwise" in rendered
    assert "12 unchanged" in rendered


def test_push_preview_render_includes_high_risk_warning() -> None:
    entries = [
        DiffEntry(
            kind="change",
            current_text="Casual gathering for dinner",
            target_text="Casual dinner",
            style="NORMAL_TEXT",
        )
    ]
    high_risk = [
        HighRiskParagraph(
            paragraph_text="Casual gathering for dinner",
            reasons=["comment"],
            comments=[AtRiskComment(id="c1", quoted_text="inner", author="Nora Sullivan")],
        )
    ]
    preview = PushPreview(entries=entries, unchanged_count=0, high_risk=high_risk, request_count=2)
    rendered = preview.render()
    assert "⚠ COMMENT AT RISK" in rendered


def test_push_preview_render_notes_mixed_checklist_and_other_edits() -> None:
    entries = [
        DiffEntry(kind="change", current_text="[ ] Splitwise", target_text="[x] Splitwise", style="NORMAL_TEXT"),
        DiffEntry(
            kind="change",
            current_text="Friday 6:30pm: rehearsal dinner",
            target_text="Friday 7pm: rehearsal dinner",
            style="NORMAL_TEXT",
        ),
    ]
    preview = PushPreview(entries=entries, unchanged_count=0, high_risk=[], request_count=4)
    rendered = preview.render()
    assert "mixes 1 checklist toggle(s) with 1 other edit(s)" in rendered


def test_push_preview_render_checklist_mix_note_counts_churn_pair_once() -> None:
    """A churned checklist-marker rewrite (delete+reinsert of identical text)
    must count as one edit toward n_checklist, not two — the pair renders as a
    single `~ rewritten` line, so double-counting it would misreport the mix."""
    remove = DiffEntry(
        kind="remove", current_text="[ ] Splitwise", target_text=None, style="NORMAL_TEXT", edit_group=0
    )
    add = DiffEntry(
        kind="add", current_text=None, target_text="[ ] Splitwise", style="NORMAL_TEXT", edit_group=0
    )
    other = DiffEntry(
        kind="change",
        current_text="Friday 6:30pm: rehearsal dinner",
        target_text="Friday 7pm: rehearsal dinner",
        style="NORMAL_TEXT",
    )
    preview = PushPreview(entries=[remove, add, other], unchanged_count=0, high_risk=[], request_count=4)
    rendered = preview.render()
    assert "mixes 1 checklist toggle(s) with 1 other edit(s)" in rendered


def test_push_preview_render_no_mixed_note_when_all_checklist() -> None:
    entries = [
        DiffEntry(kind="change", current_text="[ ] Splitwise", target_text="[x] Splitwise", style="NORMAL_TEXT"),
    ]
    preview = PushPreview(entries=entries, unchanged_count=0, high_risk=[], request_count=2)
    rendered = preview.render()
    assert "mixes" not in rendered


# ─────────────────────────────────────────────────────────────────────────────
# find_churn_pairs() / render_churn_note()
# ─────────────────────────────────────────────────────────────────────────────

def test_find_churn_pairs_matches_identical_text_from_same_run() -> None:
    remove = DiffEntry(
        kind="remove", current_text="Same paragraph", target_text=None, style="NORMAL_TEXT", edit_group=0
    )
    add = DiffEntry(
        kind="add", current_text=None, target_text="Same paragraph", style="NORMAL_TEXT", edit_group=0
    )
    entries = [remove, add]

    pairs = find_churn_pairs(entries)

    assert pairs == [(remove, add)]


def test_find_churn_pairs_ignores_unrelated_non_adjacent_entries() -> None:
    """Mirrors the `_node_key`/`Config`-heading-collision failure mode
    (docs_request_builder.py:112-150) — identical short text from two
    unrelated opcode runs (different `edit_group`) must never be paired."""
    remove = DiffEntry(
        kind="remove", current_text="TODO", target_text=None, style="NORMAL_TEXT", edit_group=0
    )
    unrelated_change = DiffEntry(
        kind="change", current_text="Friday", target_text="Saturday", style="NORMAL_TEXT", edit_group=1
    )
    add = DiffEntry(
        kind="add", current_text=None, target_text="TODO", style="NORMAL_TEXT", edit_group=2
    )
    entries = [remove, unrelated_change, add]

    pairs = find_churn_pairs(entries)

    assert pairs == []


def test_find_churn_pairs_ignores_adjacent_entries_from_different_edit_groups() -> None:
    """`_prefer_structural_pairing` (docs_request_builder.py) can carve one
    "replace" run into a winning "equal" plus a same-text-elsewhere
    "delete"/"insert" pair with no "equal" opcode between them, so two
    genuinely unrelated remove/add entries can sit directly adjacent in the
    flat `entries` list. Scoping by `edit_group` (not adjacency) must still
    keep them apart even though nothing else separates them positionally."""
    remove = DiffEntry(
        kind="remove", current_text="TODO", target_text=None, style="NORMAL_TEXT", edit_group=0
    )
    add = DiffEntry(
        kind="add", current_text=None, target_text="TODO", style="NORMAL_TEXT", edit_group=1
    )
    entries = [remove, add]

    pairs = find_churn_pairs(entries)

    assert pairs == []


def test_find_churn_pairs_ignores_a_real_structural_split_with_no_hand_built_entries() -> None:
    """End-to-end version of the test above: drive an actual
    `DocsRequestBuilder.diff_summary()` call through the real repair
    pipeline, instead of hand-constructing `DiffEntry` objects with the
    `edit_group`s we want to see.

    A live "TODO" heading is genuinely deleted; an unrelated "TODO" bullet is
    genuinely inserted elsewhere (AC6 — `_structural_score` is 0: style,
    heading-ness, and list-item-ness all differ), so neither
    `_prefer_structural_pairing` nor its target-side sibling (issue #71) will
    fold them into an in-place restyle. They come from different
    `_opcodes()` iterations (different `edit_group`s) and land directly
    adjacent in `entries` with identical text — pairing them as churn would
    be a real false positive from naive text+adjacency matching.

    (An earlier version of this fixture relied on a duplicate-content-key
    gap that issue #71's target-side fix closes — `_prefer_structural_pairing`
    now correctly resolves it as a restyle-in-place instead of a same-text
    remove/add pair, so it no longer exercises this scoping at all.)
    """
    current = [
        _para("TODO", style="HEADING_2"),
        _para("ANCHOR"),
    ]
    target = [
        _para("ANCHOR"),
        _para("TODO", style="BULLET", is_list_item=True),
    ]

    entries, _unchanged = DocsRequestBuilder().diff_summary(current, target)

    adds = [e for e in entries if e.kind == "add" and e.target_text == "TODO"]
    removes = [e for e in entries if e.kind == "remove" and e.current_text == "TODO"]
    assert adds and removes, (
        "fixture no longer produces the adjacent same-text remove/add split "
        "this test depends on — re-derive it against the current "
        "_prefer_structural_pairing behavior"
    )
    assert adds[0].edit_group != removes[0].edit_group

    assert find_churn_pairs(entries) == []


def test_find_churn_pairs_excludes_table_rows() -> None:
    remove = DiffEntry(kind="remove", current_text="Row A", target_text=None, style="TABLE", edit_group=0)
    add = DiffEntry(kind="add", current_text=None, target_text="Row A", style="TABLE", edit_group=0)

    pairs = find_churn_pairs([remove, add])

    assert pairs == []


def test_find_churn_pairs_1to1_matches_duplicate_text_without_double_counting() -> None:
    remove_a = DiffEntry(
        kind="remove", current_text="", target_text=None, style="NORMAL_TEXT", edit_group=0
    )
    remove_b = DiffEntry(
        kind="remove", current_text="", target_text=None, style="NORMAL_TEXT", edit_group=0
    )
    add_a = DiffEntry(kind="add", current_text=None, target_text="", style="NORMAL_TEXT", edit_group=0)
    entries = [remove_a, remove_b, add_a]

    pairs = find_churn_pairs(entries)

    assert len(pairs) == 1
    assert pairs[0][1] is add_a


def test_find_churn_pairs_empty_entries_returns_no_pairs() -> None:
    assert find_churn_pairs([]) == []


def test_render_churn_note_mentions_comment_and_identity_loss() -> None:
    remove = DiffEntry(
        kind="remove", current_text="Same paragraph", target_text=None, style="NORMAL_TEXT", edit_group=0
    )
    add = DiffEntry(
        kind="add", current_text=None, target_text="Same paragraph", style="NORMAL_TEXT", edit_group=0
    )

    note = render_churn_note([(remove, add)])

    assert "comment" in note.lower()
    assert "lost" in note.lower()


def test_push_preview_render_reports_churn_pair_as_rewritten_not_removal() -> None:
    remove = DiffEntry(
        kind="remove", current_text="Same paragraph", target_text=None, style="NORMAL_TEXT", edit_group=0
    )
    add = DiffEntry(
        kind="add", current_text=None, target_text="Same paragraph", style="NORMAL_TEXT", edit_group=0
    )
    preview = PushPreview(entries=[remove, add], unchanged_count=0, high_risk=[], request_count=2)

    rendered = preview.render()

    assert "~ rewritten (no text change)" in rendered
    assert "- Same paragraph" not in rendered
    assert "0 removal(s)" in rendered
    assert "1 rewritten (no text change)" in rendered


def test_push_preview_render_still_shows_comment_at_risk_for_churned_paragraph() -> None:
    remove = DiffEntry(
        kind="remove", current_text="Same paragraph", target_text=None, style="NORMAL_TEXT", edit_group=0
    )
    add = DiffEntry(
        kind="add", current_text=None, target_text="Same paragraph", style="NORMAL_TEXT", edit_group=0
    )
    high_risk = [
        HighRiskParagraph(
            paragraph_text="Same paragraph",
            reasons=["comment"],
            comments=[AtRiskComment(id=None, quoted_text="Same paragraph", author="Nora Sullivan")],
        )
    ]
    preview = PushPreview(entries=[remove, add], unchanged_count=0, high_risk=high_risk, request_count=2)

    rendered = preview.render()

    assert "⚠ COMMENT AT RISK" in rendered
    assert "~ rewritten (no text change)" in rendered


def test_push_preview_render_distinguishes_churn_from_ordinary_entries_in_mixed_batch() -> None:
    """`render()`'s `id()`-based `churned_removes`/`churned_adds` filtering has
    only ever been exercised against entries=[remove, add] (just the churn
    pair itself). Feed it a mix of a churned pair and unrelated plain
    add/remove entries to confirm the id()-based lookup correctly leaves the
    unrelated entries alone instead of e.g. filtering by text or position."""
    churn_remove = DiffEntry(
        kind="remove", current_text="Same paragraph", target_text=None, style="NORMAL_TEXT", edit_group=0
    )
    churn_add = DiffEntry(
        kind="add", current_text=None, target_text="Same paragraph", style="NORMAL_TEXT", edit_group=0
    )
    unrelated_remove = DiffEntry(
        kind="remove", current_text="Other text", target_text=None, style="NORMAL_TEXT", edit_group=1
    )
    unrelated_add = DiffEntry(
        kind="add", current_text=None, target_text="Other text", style="NORMAL_TEXT", edit_group=2
    )
    entries = [churn_remove, churn_add, unrelated_remove, unrelated_add]
    preview = PushPreview(entries=entries, unchanged_count=0, high_risk=[], request_count=4)

    rendered = preview.render()

    lines = rendered.splitlines()
    rewritten_lines = [line for line in lines if "~ rewritten (no text change)" in line]
    remove_lines = [line for line in lines if line.strip().startswith("- ")]
    add_lines = [line for line in lines if line.strip().startswith("+ ")]

    assert len(rewritten_lines) == 1
    assert remove_lines == ["  - Other text"]
    assert add_lines == ["  + Other text"]
    assert "1 removal(s)" in rendered
    assert "1 addition(s)" in rendered
    assert "1 rewritten (no text change)" in rendered


def test_find_churn_pairs_1to1_matches_two_full_pairs_without_double_claiming() -> None:
    """Extends the duplicate-text coverage above (2 removes + 1 add, one pair
    plus a leftover) to 2 removes + 2 adds with identical text, all in the
    same edit_group — every add must be claimed by exactly one remove, with
    no double-claiming and no add left unpaired."""
    remove_a = DiffEntry(
        kind="remove", current_text="Same paragraph", target_text=None, style="NORMAL_TEXT", edit_group=0
    )
    remove_b = DiffEntry(
        kind="remove", current_text="Same paragraph", target_text=None, style="NORMAL_TEXT", edit_group=0
    )
    add_a = DiffEntry(
        kind="add", current_text=None, target_text="Same paragraph", style="NORMAL_TEXT", edit_group=0
    )
    add_b = DiffEntry(
        kind="add", current_text=None, target_text="Same paragraph", style="NORMAL_TEXT", edit_group=0
    )
    entries = [remove_a, remove_b, add_a, add_b]

    pairs = find_churn_pairs(entries)

    assert len(pairs) == 2
    claimed_adds = [pair[1] for pair in pairs]
    assert add_a in claimed_adds
    assert add_b in claimed_adds
    assert claimed_adds[0] is not claimed_adds[1]
    claimed_removes = [pair[0] for pair in pairs]
    assert remove_a in claimed_removes
    assert remove_b in claimed_removes
    assert claimed_removes[0] is not claimed_removes[1]


# ─────────────────────────────────────────────────────────────────────────────
# Epic 4 (gdocs-native-blockquotes): style_upgrade detection/rendering
# ─────────────────────────────────────────────────────────────────────────────


def test_HighRiskParagraph_reasons_should_IncludeStyleUpgrade_When_LegacyBlockquoteRewrittenWithSameText() -> None:
    """A legacy '> text' paragraph rewritten to native blockquote styling with
    no author-visible text change (current_text minus its '> ' prefix equals
    target_text) is a "change" DiffEntry — the one-time migration case."""
    entries = [
        DiffEntry(
            kind="change",
            current_text="> A note worth calling out",
            target_text="A note worth calling out",
            style="NORMAL_TEXT",
        )
    ]

    result = find_high_risk_paragraphs(entries, comments=[])

    assert result == [
        HighRiskParagraph(
            paragraph_text="> A note worth calling out",
            reasons=["style_upgrade"],
        )
    ]


def test_find_high_risk_paragraphs_should_NotTagStyleUpgrade_When_TextActuallyChanged() -> None:
    """A legacy blockquote whose text the author also edited (not just the
    marker prefix stripped) must NOT be tagged style_upgrade — that's a real
    content edit, not a no-op rendering-rule upgrade."""
    entries = [
        DiffEntry(
            kind="change",
            current_text="> A note worth calling out",
            target_text="A completely different note",
            style="NORMAL_TEXT",
        )
    ]

    result = find_high_risk_paragraphs(entries, comments=[])

    assert result == []


def test_render_high_risk_should_EmitDistinctWording_When_OnlyReasonIsStyleUpgrade() -> None:
    high_risk = [
        HighRiskParagraph(paragraph_text="> A note worth calling out", reasons=["style_upgrade"])
    ]

    rendered = render_high_risk(high_risk)

    assert "native blockquote styling" in rendered
    assert "one-time upgrade" in rendered
    assert "lost" in rendered.lower()
    # Distinct from the other two reasons' wording.
    assert "COMMENT AT RISK" not in rendered
    assert "NATIVE CHECKBOX GLYPH" not in rendered


def test_render_high_risk_should_SummarizeCount_When_FiveOrMoreStyleUpgradeParagraphsPresent() -> None:
    high_risk = [
        HighRiskParagraph(paragraph_text=f"> Note {i}", reasons=["style_upgrade"])
        for i in range(5)
    ]

    rendered = render_high_risk(high_risk)

    assert "5 paragraphs rewritten to add native blockquote styling" in rendered
    # Collapsed into one summarized block, not one per paragraph.
    assert rendered.count("native blockquote styling") == 1
    for i in range(5):
        assert f"> Note {i}" not in rendered


def test_render_churn_note_should_UseStyleUpgradeWording_When_PairReasonIsStyleUpgrade() -> None:
    remove = DiffEntry(
        kind="remove", current_text="A note worth calling out", target_text=None,
        style="NORMAL_TEXT", edit_group=0,
    )
    add = DiffEntry(
        kind="add", current_text=None, target_text="A note worth calling out",
        style="NORMAL_TEXT", edit_group=0,
    )
    high_risk = [
        HighRiskParagraph(paragraph_text="A note worth calling out", reasons=["style_upgrade"])
    ]

    note = render_churn_note([(remove, add)], high_risk)

    assert note == (
        "⚠ 1 paragraph rewritten to add native blockquote styling (one-time upgrade) "
        "— comment on it is lost."
    )


def test_render_churn_note_should_UseGenericWording_When_PairHasNoStyleUpgradeReason() -> None:
    remove = DiffEntry(
        kind="remove", current_text="Same paragraph", target_text=None, style="NORMAL_TEXT", edit_group=0
    )
    add = DiffEntry(
        kind="add", current_text=None, target_text="Same paragraph", style="NORMAL_TEXT", edit_group=0
    )

    note = render_churn_note([(remove, add)], high_risk=[])

    assert "comment" in note.lower()
    assert "lost" in note.lower()
    assert "one-time upgrade" not in note


def _spanned(*spans) -> DocsParagraphNode:
    return DocsParagraphNode(
        style="NORMAL_TEXT",
        text="".join(s.text for s in spans),
        start_index=1,
        end_index=10,
        spans=list(spans),
    )


def _render(entries, unchanged=0) -> str:
    return PushPreview(
        entries=entries, unchanged_count=unchanged, high_risk=[], request_count=1
    ).render()


def test_diff_summary_reports_link_target_only_change_and_render_shows_urls() -> None:
    current = [_spanned(TextSpan("see "), TextSpan("docs", link="https://old.example.com"))]
    target = [_spanned(TextSpan("see "), TextSpan("docs", link="https://new.example.com"))]

    entries, unchanged = DocsRequestBuilder().diff_summary(current, target)

    assert unchanged == 0
    assert len(entries) == 1 and entries[0].span_changes
    assert entries[0].span_changes[0].text == "docs"
    out = _render(entries, unchanged)
    assert "1 change(s)" in out
    assert "https://old.example.com → https://new.example.com" in out


def test_restyled_paragraph_still_reports_its_link_target_change() -> None:
    current = [_spanned(TextSpan("docs", link="https://old.example.com"))]
    heading = _spanned(TextSpan("docs", link="https://new.example.com"))
    heading.style = "HEADING_2"

    entries, unchanged = DocsRequestBuilder().diff_summary(current, [heading])

    assert unchanged == 0 and len(entries) == 1
    assert [c.new_link for c in entries[0].span_changes] == ["https://new.example.com"]
    assert "https://old.example.com → https://new.example.com" in _render(entries, unchanged)


def test_restyled_and_link_changed_paragraph_is_labelled_restyle_plus_inline() -> None:
    current = [_spanned(TextSpan("docs", link="https://old.example.com"))]
    heading = _spanned(TextSpan("docs", link="https://new.example.com"))
    heading.style = "HEADING_2"
    entries, unchanged = DocsRequestBuilder().diff_summary(current, [heading])
    assert entries[0].restyled is True
    assert "(restyle + inline formatting)" in _render(entries, unchanged)

    plain, plain_unchanged = DocsRequestBuilder().diff_summary(
        [_spanned(TextSpan("hello"))], [_spanned(TextSpan("hel"), TextSpan("lo", bold=True))]
    )
    assert plain[0].restyled is False
    assert "(restyle" not in _render(plain, plain_unchanged)


def test_diff_summary_identical_spans_not_flagged() -> None:
    def node():
        return [_spanned(TextSpan("a "), TextSpan("b", link="https://x.example.com"))]

    entries, unchanged = DocsRequestBuilder().diff_summary(node(), node())
    assert entries == [] and unchanged == 1


def test_span_changes_aligns_differently_split_spans_and_reports_bold() -> None:
    current = _spanned(TextSpan("Visit the new docs", link="https://old.example.com"))
    target = _spanned(TextSpan("Visit the "), TextSpan("new docs", link="https://new.example.com"))
    changes = DocsRequestBuilder._span_changes(current, target)
    assert [c.text for c in changes] == ["new docs"]

    bold = DocsRequestBuilder._span_changes(_spanned(TextSpan("x")), _spanned(TextSpan("x", bold=True)))
    assert len(bold) == 1 and bold[0].new_bold and not bold[0].old_bold


def test_multiple_links_in_one_paragraph_render_each() -> None:
    current = [_spanned(TextSpan("a", link="https://o1.example.com"), TextSpan(" and "),
                        TextSpan("b", link="https://o2.example.com"))]
    target = [_spanned(TextSpan("a", link="https://n1.example.com"), TextSpan(" and "),
                       TextSpan("b", link="https://n2.example.com"))]
    entries, unchanged = DocsRequestBuilder().diff_summary(current, target)
    assert len(entries) == 1 and [c.text for c in entries[0].span_changes] == ["a", "b"]
    out = _render(entries, unchanged)
    assert 'link "a": https://o1.example.com → https://n1.example.com' in out
    assert 'link "b": https://o2.example.com → https://n2.example.com' in out


def test_style_only_change_renders_inline_formatting_and_bold_on() -> None:
    entries, unchanged = DocsRequestBuilder().diff_summary(
        [_spanned(TextSpan("hello"))], [_spanned(TextSpan("hel"), TextSpan("lo", bold=True))]
    )
    out = _render(entries, unchanged)
    assert "(inline formatting)" in out
    assert '↳ bold "lo": on' in out


@pytest.mark.parametrize("attr", ["italic", "monospace"])
def test_span_changes_reports_italic_and_monospace_added(attr: str) -> None:
    changes = DocsRequestBuilder._span_changes(
        _spanned(TextSpan("x")), _spanned(TextSpan("x", **{attr: True}))
    )
    assert len(changes) == 1 and getattr(changes[0], f"new_{attr}")
    entries, unchanged = DocsRequestBuilder().diff_summary(
        [_spanned(TextSpan("x"))], [_spanned(TextSpan("x", **{attr: True}))]
    )
    assert f'↳ {attr} "x": on' in _render(entries, unchanged)


def test_link_added_where_live_has_none_is_reported() -> None:
    entries, unchanged = DocsRequestBuilder().diff_summary(
        [_spanned(TextSpan("docs"))], [_spanned(TextSpan("docs", link="https://new.example.com"))]
    )
    assert len(entries) == 1
    assert 'link "docs": (no link) → https://new.example.com' in _render(entries, unchanged)


def test_removals_push_never_writes_are_not_flagged() -> None:
    live = [_spanned(TextSpan("a "), TextSpan("b", bold=True, italic=True, monospace=True,
                                              link="https://x.example.com"))]
    for target in ([_spanned(TextSpan("a b"))], [_spanned(TextSpan("a "), TextSpan("b"))]):
        entries, unchanged = DocsRequestBuilder().diff_summary(live, target)
        assert entries == [] and unchanged == 1


def test_resolved_cross_doc_link_not_flagged_but_real_change_is() -> None:
    from docspan.backends.google_docs.cross_doc_links import CrossDocLinkResolver
    from docspan.config import Mapping

    resolver = CrossDocLinkResolver(
        [Mapping(local="docs/other.md", backend="google_docs", remote_id="ABC")],
        lambda d, t: [],
    )
    url = "https://docs.google.com/document/d/ABC/edit"
    builder = DocsRequestBuilder()
    entries, unchanged = builder.diff_summary(
        [_spanned(TextSpan("see", link=url))],
        [_spanned(TextSpan("see", link="other.md"))],
        resolver, "docs/source.md",
    )
    assert entries == [] and unchanged == 1

    entries, _ = builder.diff_summary(
        [_spanned(TextSpan("see", link="https://stale.example.com"))],
        [_spanned(TextSpan("see", link="other.md"))],
        resolver, "docs/source.md",
    )
    assert len(entries) == 1 and entries[0].span_changes[0].new_link == url


def test_unresolved_anchor_and_unresolvable_relative_link_not_flagged() -> None:
    entries, unchanged = DocsRequestBuilder().diff_summary(
        [_spanned(TextSpan("a", link="https://x.example.com"))],
        [_spanned(TextSpan("a", link="#nosuch"))],
    )
    assert entries == [] and unchanged == 1
    entries, unchanged = DocsRequestBuilder().diff_summary(
        [_spanned(TextSpan("a"))], [_spanned(TextSpan("a", link="other.md"))]
    )
    assert entries == [] and unchanged == 1


def _upgrade_entry(text: str = "A note") -> DiffEntry:
    return DiffEntry(
        kind="change", current_text=f"> {text}", target_text=text, style="NORMAL_TEXT"
    )


@pytest.mark.parametrize(
    "quoted",
    [
        "first paragraph\nA note",  # quote spans paragraphs, ends in the blockquote
        "A note\nnext paragraph",  # quote starts in the blockquote
        "A note &amp; more",  # HTML-escaped text; unescapes to contain "A note"
        "> A note",
    ],
)
def test_find_high_risk_paragraphs_should_TreatOverlappingQuoteAsAnchored(quoted: str) -> None:
    comments = [{"id": "c1", "quotedFileContent": {"value": quoted}}]

    result = find_high_risk_paragraphs([_upgrade_entry()], comments)

    assert [hr.reasons for hr in result] == [["comment", "style_upgrade"]]


def test_find_high_risk_paragraphs_should_MatchEscapedParagraphText() -> None:
    entry = _upgrade_entry("Fish & chips")
    comments = [{"id": "c1", "quotedFileContent": {"value": "Fish &amp; chips"}}]

    result = find_high_risk_paragraphs([entry], comments)

    assert [hr.reasons for hr in result] == [["comment", "style_upgrade"]]


def test_find_high_risk_paragraphs_should_IgnoreQuoteOnUnrelatedParagraphs() -> None:
    comments = [{"id": "c1", "quotedFileContent": {"value": "elsewhere\nanother place"}}]

    result = find_high_risk_paragraphs([_upgrade_entry()], comments)

    assert [hr.reasons for hr in result] == [["style_upgrade"]]


# ─────────────────────────────────────────────────────────────────────────────
# Issue #208: word-boundary matching and zero-width characters
# ─────────────────────────────────────────────────────────────────────────────

def _flagged(current: str, quote: str) -> bool:
    entries = [DiffEntry(kind="change", current_text=current, target_text="x", style="NORMAL_TEXT")]
    comments = [{"id": "c1", "quotedFileContent": {"value": quote}, "author": {"displayName": "R"}}]
    return bool(find_high_risk_paragraphs(entries, comments))


def test_short_paragraph_does_not_match_quote_containing_it_mid_word() -> None:
    assert not _flagged("note", "Footnote about things")
    assert not _flagged("> note", "Footnote about things")


def test_short_paragraph_still_matches_quote_containing_it_as_a_whole_word() -> None:
    assert _flagged("Note", "A Note about things")
    assert _flagged("> Note", "Note")
    assert _flagged("Note", "Note, about things")


def test_quote_inside_longer_paragraph_still_matches_mid_word() -> None:
    """A real anchor can start or end mid-word, so this direction stays substring."""
    assert _flagged("Footnote about things", "note about")


def test_whole_word_match_on_one_line_of_a_multi_line_quote() -> None:
    assert _flagged("Second line", "First line\nSecond line\nThird")
    assert not _flagged("Second", "First line\nSecondary line\nThird")


def test_whole_word_match_with_escaped_quote_and_whitespace_runs() -> None:
    assert _flagged('say  "hi"', "he did say &quot;hi&quot; loudly")
    assert _flagged("Say   hi", "Then Say hi there")


def test_paragraph_with_punctuation_edges_matches_at_boundaries() -> None:
    assert _flagged("(done)", "all (done) now")
    assert not _flagged("done", "undone")


def test_zero_width_characters_are_ignored_when_comparing() -> None:
    assert _flagged("alpha beta", "alpha\u200b beta")
    assert _flagged("al\u200bpha beta", "alpha beta")
    assert _flagged("\ufeffNote", "A Note here")
    assert _flagged("Note", "A No\u200cte\u200d here")
    assert not _flagged("Note", "Foo\u200bnote")


@pytest.mark.parametrize(
    "quote,paragraph",
    [
        ("我喜欢苹果和香蕉", "苹果"),
        ("我喜欢苹果。你呢", "我喜欢苹果。"),
        ("私は猫が好きです", "猫が好き"),
        ("ฉันชอบแมว", "ชอบ"),
        ("snake_case", "snake"),
        ("my_snake", "snake"),
        ("v1.2.3 release", "1.2"),
        ("abc123", "123"),
    ],
)
def test_non_latin_and_non_letter_edges_stay_substring_matches(quote: str, paragraph: str) -> None:
    assert _flagged(paragraph, quote)
