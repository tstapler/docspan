"""Tests for push/pull orchestration logic using a fake backend."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from unittest.mock import patch

import pytest

import docspan.core.orchestrator as orchestrator_module
from docspan.backends.base import Backend, CreateResult, PullResult, PushResult
from docspan.backends.google_docs.manifest import (
    MANIFEST_FILENAME,
    ManifestStore,
    SectionManifestEntry,
)
from docspan.config import Mapping
from docspan.core.orchestrator import (
    _write_orig_backup,
    get_base_content,
    orchestrate_pull,
    orchestrate_push,
    preview_pull,
    save_base_content,
)
from docspan.core.state import MappingState, SyncState, sha256_of_content

# ─────────────────────────────────────────────────────────────────────────────
# Test double
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class FakeBackend(Backend):
    """In-memory backend for testing — no network, no credentials."""

    name: str = "fake"
    remote_version: str = "v1"
    remote_content: str = "remote content\n"
    push_status: str = "ok"
    pull_status: str = "ok"
    pushed: list = field(default_factory=list)
    pushed_sectioned: list = field(default_factory=list)
    pull_calls: list = field(default_factory=list)
    pull_kwargs: list = field(default_factory=list)
    pull_sectioned_calls: list = field(default_factory=list)
    # filename -> content, written into the temp dir by pull_sectioned()
    section_files: dict = field(default_factory=dict)
    sourceless_by_section: dict = field(default_factory=dict)

    def push(self, local_path: str, doc_id: str, **kwargs: object) -> PushResult:
        self.pushed.append((local_path, doc_id))
        return PushResult(status=self.push_status, doc_id=doc_id, url="https://example.com")  # type: ignore[arg-type]

    def push_sectioned(self, directory: str, doc_id: str, **kwargs: object) -> PushResult:
        self.pushed_sectioned.append((directory, doc_id))
        return PushResult(status=self.push_status, doc_id=doc_id, url="https://example.com")  # type: ignore[arg-type]

    def pull(self, doc_id: str, local_path: str, **kwargs: object) -> PullResult:
        self.pull_calls.append((doc_id, local_path))
        self.pull_kwargs.append(kwargs)
        if self.pull_status in ("ok", "warning"):
            with open(local_path, "w", encoding="utf-8") as fh:
                fh.write(self.remote_content)
        return PullResult(status=self.pull_status, doc_id=doc_id, local_path=local_path)  # type: ignore[arg-type]

    def pull_sectioned(
        self,
        doc_id: str,
        local_dir: str,
        split_level: str,
        tab_id: "str | None" = None,
        canonical_dir: "str | None" = None,
    ) -> PullResult:
        # Exact signature match to backend.py's real
        # `pull_sectioned(self, doc_id, local_dir, split_level, tab_id=None,
        # canonical_dir=None)` (Gap 4 regression guard) — a `**kwargs`-tolerant
        # fake would let a future signature drift between backend.py and
        # orchestrator.py's call site pass tests silently instead of failing
        # loudly.
        self.pull_sectioned_calls.append((doc_id, local_dir, split_level, tab_id, canonical_dir))
        if self.pull_status in ("ok", "warning"):
            for filename, content in self.section_files.items():
                with open(os.path.join(local_dir, filename), "w", encoding="utf-8") as fh:
                    fh.write(content)
        return PullResult(  # type: ignore[arg-type]
            status=self.pull_status, doc_id=doc_id, local_path=local_dir,
            sourceless_by_section=self.sourceless_by_section,
        )

    def get_remote_version(self, doc_id: str) -> str:
        return self.remote_version

    def create(self, title: str, **kwargs: object) -> CreateResult:
        return CreateResult(doc_id="new-doc-1", title=title, url="https://example.com/new-doc")

    def auth_setup(self) -> None:
        pass

    def validate_config(self) -> None:
        pass


def _mapping(local: str, remote_id: str = "doc-123") -> Mapping:
    return Mapping(local=local, backend="fake", remote_id=remote_id)


def _synced_state(
    tmp_path,  # type: ignore[no-untyped-def]
    local: str,
    content: str,
    remote_version: str = "v1",
) -> tuple[SyncState, str]:
    state = SyncState()
    state_path = str(tmp_path / ".markgate-state.json")
    base_hash = save_base_content(str(tmp_path), content)
    state.update(
        local,
        MappingState(
            doc_id="doc-123",
            backend="fake",
            last_synced_at="2024-01-01T00:00:00+00:00",
            base_hash=base_hash,
            remote_version=remote_version,
            local_hash=sha256_of_content(content),
        ),
    )
    return state, state_path


# ─────────────────────────────────────────────────────────────────────────────
# orchestrate_push
# ─────────────────────────────────────────────────────────────────────────────

class TestOrchestratePush:
    def test_push_ok_records_state(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        local = tmp_path / "doc.md"
        local.write_text("# Hello\n", encoding="utf-8")
        state = SyncState()
        state_path = str(tmp_path / ".markgate-state.json")

        outcome = orchestrate_push(
            _mapping(str(local)), FakeBackend(), state, str(tmp_path), state_path
        )

        assert outcome.result.status == "ok"
        assert outcome.state_saved
        entry = state.get(str(local))
        assert entry is not None
        assert entry.remote_version == "v1"
        assert entry.backend == "fake"

    def test_push_error_does_not_save_state(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        local = tmp_path / "doc.md"
        local.write_text("content\n", encoding="utf-8")
        state = SyncState()
        state_path = str(tmp_path / ".markgate-state.json")

        outcome = orchestrate_push(
            _mapping(str(local)),
            FakeBackend(push_status="error"),
            state,
            str(tmp_path),
            state_path,
        )

        assert outcome.result.status == "error"
        assert not outcome.state_saved
        assert state.get(str(local)) is None

    def test_push_warning_records_state(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        """Regression test: a push that succeeds with status='warning' (e.g. multi-tab
        doc without a configured tab_id) must still record sync state, otherwise the
        next pull sees stale state and does a spurious/lossy re-pull."""
        local = tmp_path / "doc.md"
        local.write_text("# Hello\n", encoding="utf-8")
        state = SyncState()
        state_path = str(tmp_path / ".markgate-state.json")

        outcome = orchestrate_push(
            _mapping(str(local)),
            FakeBackend(push_status="warning"),
            state,
            str(tmp_path),
            state_path,
        )

        assert outcome.result.status == "warning"
        assert outcome.state_saved
        entry = state.get(str(local))
        assert entry is not None
        assert entry.remote_version == "v1"

    def test_push_invokes_backend_with_correct_args(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        local = tmp_path / "doc.md"
        local.write_text("x\n", encoding="utf-8")
        backend = FakeBackend()
        state_path = str(tmp_path / ".markgate-state.json")

        orchestrate_push(_mapping(str(local), "doc-456"), backend, SyncState(), str(tmp_path), state_path)

        assert backend.pushed == [(str(local), "doc-456")]


# ─────────────────────────────────────────────────────────────────────────────
# orchestrate_pull
# ─────────────────────────────────────────────────────────────────────────────

class TestOrchestratePull:
    def test_first_sync_writes_file(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        local = tmp_path / "doc.md"
        state = SyncState()
        state_path = str(tmp_path / ".markgate-state.json")

        outcome = orchestrate_pull(
            _mapping(str(local)), FakeBackend(remote_content="hello\n"), state, str(tmp_path), state_path
        )

        assert outcome.action == "first-sync"
        assert local.read_text(encoding="utf-8") == "hello\n"
        assert state.get(str(local)) is not None

    def test_up_to_date_skips_pull(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        content = "unchanged\n"
        local = tmp_path / "doc.md"
        local.write_text(content, encoding="utf-8")
        state, state_path = _synced_state(tmp_path, str(local), content)
        backend = FakeBackend(remote_version="v1", remote_content="different\n")

        outcome = orchestrate_pull(_mapping(str(local)), backend, state, str(tmp_path), state_path)

        assert outcome.action == "up-to-date"
        assert local.read_text(encoding="utf-8") == content  # unchanged

    def test_fast_forward_updates_file(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        content = "old\n"
        local = tmp_path / "doc.md"
        local.write_text(content, encoding="utf-8")
        state, state_path = _synced_state(tmp_path, str(local), content, remote_version="v1")
        backend = FakeBackend(remote_version="v2", remote_content="new remote\n")

        outcome = orchestrate_pull(_mapping(str(local)), backend, state, str(tmp_path), state_path)

        assert outcome.action == "fast-forward"
        assert local.read_text(encoding="utf-8") == "new remote\n"
        assert state.get(str(local)).remote_version == "v2"  # type: ignore[union-attr]

    def test_fast_forward_backs_up_local_before_overwrite(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        """Regression test for #139: a fast-forward's local_hash comparison only
        catches edits docspan itself recorded — a local edit made outside a
        pull/push cycle can still be classified fast-forward, so the pre-overwrite
        content must be backed up unconditionally, the same guarantee _merge_pull
        already gives the three-way-merge path."""
        content = "old\n"
        local = tmp_path / "doc.md"
        local.write_text(content, encoding="utf-8")
        state, state_path = _synced_state(tmp_path, str(local), content, remote_version="v1")
        backend = FakeBackend(remote_version="v2", remote_content="new remote\n")

        outcome = orchestrate_pull(_mapping(str(local)), backend, state, str(tmp_path), state_path)

        assert outcome.action == "fast-forward"
        orig = local.with_name(local.name + ".orig")
        assert orig.read_text(encoding="utf-8") == "old\n"

    def test_consecutive_fast_forwards_do_not_clobber_earlier_orig_backup(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        """Regression test for #145: two fast-forward pulls in a row, with no
        local edit (and no `conflicts resolve`) in between, must not let the
        second .orig write silently overwrite the first — the first snapshot
        would otherwise be unrecoverable."""
        local = tmp_path / "doc.md"
        local.write_text("original\n", encoding="utf-8")
        state, state_path = _synced_state(tmp_path, str(local), "original\n", remote_version="v1")
        mapping = _mapping(str(local))

        backend_1 = FakeBackend(remote_version="v2", remote_content="remote v2\n")
        outcome_1 = orchestrate_pull(mapping, backend_1, state, str(tmp_path), state_path)
        assert outcome_1.action == "fast-forward"
        orig = local.with_name(local.name + ".orig")
        assert orig.read_text(encoding="utf-8") == "original\n"

        backend_2 = FakeBackend(remote_version="v3", remote_content="remote v3\n")
        outcome_2 = orchestrate_pull(mapping, backend_2, state, str(tmp_path), state_path)
        assert outcome_2.action == "fast-forward"
        # Still the first, still-unresolved backup — not clobbered by the second.
        assert orig.read_text(encoding="utf-8") == "original\n"
        assert local.read_text(encoding="utf-8") == "remote v3\n"

    def test_local_only_skips_pull(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        content = "synced\n"
        local = tmp_path / "doc.md"
        local.write_text("locally modified\n", encoding="utf-8")
        state, state_path = _synced_state(tmp_path, str(local), content, remote_version="v1")
        backend = FakeBackend(remote_version="v1")

        outcome = orchestrate_pull(_mapping(str(local)), backend, state, str(tmp_path), state_path)

        assert outcome.action == "local-only"
        assert local.read_text(encoding="utf-8") == "locally modified\n"

    def test_three_way_merge_clean(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        base = "line1\nline2\nline3\n"
        local_content = "line1\nlocal edit\nline3\n"
        remote_content = "line1\nline2\nline3\nremote addition\n"

        local = tmp_path / "doc.md"
        local.write_text(local_content, encoding="utf-8")
        state, state_path = _synced_state(tmp_path, str(local), base, remote_version="v1")
        backend = FakeBackend(remote_version="v2", remote_content=remote_content)

        outcome = orchestrate_pull(_mapping(str(local)), backend, state, str(tmp_path), state_path)

        assert outcome.action == "merged"
        assert not outcome.has_conflicts
        merged = local.read_text(encoding="utf-8")
        assert "local edit" in merged
        assert "remote addition" in merged

    def test_merge_pull_passes_real_path_for_sidecar_lookup(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        local = tmp_path / "doc.md"
        local.write_text("line1\nlocal edit\nline3\n", encoding="utf-8")
        state, state_path = _synced_state(tmp_path, str(local), "line1\nline2\nline3\n", remote_version="v1")
        backend = FakeBackend(remote_version="v2", remote_content="line1\nline2\nline3\nremote\n")

        orchestrate_pull(_mapping(str(local)), backend, state, str(tmp_path), state_path)

        assert backend.pull_kwargs[0]["sidecar_path"] == str(local)
        assert backend.pull_calls[0][1] != str(local)  # pulled into a temp file

    def test_three_way_merge_with_conflicts(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        base = "same line\n"
        local_content = "ours version\n"
        remote_content = "theirs version\n"

        local = tmp_path / "doc.md"
        local.write_text(local_content, encoding="utf-8")
        state, state_path = _synced_state(tmp_path, str(local), base, remote_version="v1")
        backend = FakeBackend(remote_version="v2", remote_content=remote_content)

        outcome = orchestrate_pull(_mapping(str(local)), backend, state, str(tmp_path), state_path)

        assert outcome.action == "merged"
        assert outcome.has_conflicts
        assert outcome.conflict_count == 1
        assert "<<<<<<< ours" in local.read_text(encoding="utf-8")

    def test_first_sync_warning_records_state(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        """Regression test: pull_status='warning' (ambiguous multi-tab doc) must still
        record sync state on first sync, not just 'ok'."""
        local = tmp_path / "doc.md"
        state = SyncState()
        state_path = str(tmp_path / ".markgate-state.json")

        outcome = orchestrate_pull(
            _mapping(str(local)),
            FakeBackend(remote_content="hello\n", pull_status="warning"),
            state,
            str(tmp_path),
            state_path,
        )

        assert outcome.action == "first-sync"
        assert outcome.result.status == "warning"
        assert local.read_text(encoding="utf-8") == "hello\n"
        assert state.get(str(local)) is not None

    def test_fast_forward_warning_records_state(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        """Regression test: pull_status='warning' during a fast-forward pull must still
        record sync state, otherwise the next pull re-does the same fast-forward."""
        content = "old\n"
        local = tmp_path / "doc.md"
        local.write_text(content, encoding="utf-8")
        state, state_path = _synced_state(tmp_path, str(local), content, remote_version="v1")
        backend = FakeBackend(remote_version="v2", remote_content="new remote\n", pull_status="warning")

        outcome = orchestrate_pull(_mapping(str(local)), backend, state, str(tmp_path), state_path)

        assert outcome.action == "fast-forward"
        assert outcome.result.status == "warning"
        assert local.read_text(encoding="utf-8") == "new remote\n"
        assert state.get(str(local)).remote_version == "v2"  # type: ignore[union-attr]

    def test_merge_pull_warning_completes_merge_not_error(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        """Regression test: a warning status on the 'theirs' pull inside a three-way
        merge must still complete the merge (treated like 'ok'), not fall through to
        the error branch."""
        base = "line1\nline2\nline3\n"
        local_content = "line1\nlocal edit\nline3\n"
        remote_content = "line1\nline2\nline3\nremote addition\n"

        local = tmp_path / "doc.md"
        local.write_text(local_content, encoding="utf-8")
        state, state_path = _synced_state(tmp_path, str(local), base, remote_version="v1")
        backend = FakeBackend(remote_version="v2", remote_content=remote_content, pull_status="warning")

        outcome = orchestrate_pull(_mapping(str(local)), backend, state, str(tmp_path), state_path)

        assert outcome.action == "merged"
        assert not outcome.has_conflicts
        merged = local.read_text(encoding="utf-8")
        assert "local edit" in merged
        assert "remote addition" in merged

    def _sourceless_backend(self, remote: str):  # type: ignore[no-untyped-def]
        class SourcelessBackend(FakeBackend):
            name = "fake"

            def pull(self, doc_id: str, local_path: str, **kwargs: object) -> PullResult:
                result = super().pull(doc_id, local_path, **kwargs)
                result.sourceless_image_ids = ["kix.a"]
                return result

        return SourcelessBackend(remote_version="v2", remote_content=remote)

    def test_merge_that_loses_a_fence_warns_and_backs_up(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        fence = "```mermaid\ngraph TD\n  A-->B\n```\n"
        base = f"intro\n\n{fence}\noutro\n"
        local = tmp_path / "doc.md"
        local_content = f"local intro\n\n{fence}\noutro\n"
        local.write_text(local_content, encoding="utf-8")
        state, state_path = _synced_state(tmp_path, str(local), base, remote_version="v1")
        backend = self._sourceless_backend("intro\n\n![]()\n\noutro\n")

        outcome = orchestrate_pull(_mapping(str(local)), backend, state, str(tmp_path), state_path)

        assert outcome.action == "merged" and not outcome.has_conflicts
        assert outcome.result is not None
        assert outcome.result.status == "warning" and outcome.result.lost_local_content
        assert "kix.a" in (outcome.result.message or "")
        assert (tmp_path / "doc.md.orig").read_text(encoding="utf-8") == local_content

    def test_conflict_in_one_fence_suppresses_the_warning_even_if_another_is_replaced(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        f1, f2 = "```mermaid\nA-->B\n```", "```mermaid\nC-->D\n```"
        base = f"{f1}\n\nmiddle\n\n{f2}\n"
        local = tmp_path / "doc.md"
        local.write_text(f"```mermaid\nA-->X\n```\n\nmiddle\n\n{f2}\n", encoding="utf-8")
        state, state_path = _synced_state(tmp_path, str(local), base, remote_version="v1")
        backend = self._sourceless_backend("![]()\n\nmiddle\n\n![]()\n")

        outcome = orchestrate_pull(_mapping(str(local)), backend, state, str(tmp_path), state_path)

        assert outcome.has_conflicts
        assert outcome.result is not None and not outcome.result.lost_local_content

    def test_fence_deleted_in_the_doc_plus_an_unrelated_sourceless_image_is_not_a_loss(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        fence = "```mermaid\ngraph TD\n  A-->B\n```\n"
        base = f"intro\n\nf1\n\nf2\n\n{fence}\nf3\n\nf4\n\n![](https://x/y.png)\n"
        local = tmp_path / "doc.md"
        local.write_text(base.replace("intro", "local intro", 1), encoding="utf-8")
        state, state_path = _synced_state(tmp_path, str(local), base, remote_version="v1")
        backend = self._sourceless_backend("intro\n\nf1\n\nf2\n\nf3\n\nf4\n\n![]()\n")

        outcome = orchestrate_pull(_mapping(str(local)), backend, state, str(tmp_path), state_path)

        assert outcome.action == "merged" and not outcome.has_conflicts
        assert outcome.result is not None and not outcome.result.lost_local_content
        assert not list(tmp_path.glob("doc.md.orig.*"))

    def test_merge_conflict_does_not_claim_a_lost_fence(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        base = "```mermaid\ngraph TD\n  A-->B\n```\n"
        local = tmp_path / "doc.md"
        local.write_text("```mermaid\ngraph TD\n  A-->C\n```\n", encoding="utf-8")
        state, state_path = _synced_state(tmp_path, str(local), base, remote_version="v1")
        backend = self._sourceless_backend("![]()\n")

        outcome = orchestrate_pull(_mapping(str(local)), backend, state, str(tmp_path), state_path)

        assert outcome.has_conflicts
        assert outcome.result is not None and not outcome.result.lost_local_content

    def test_orig_file_created_before_merge(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        base = "base\n"
        local_content = "local\n"

        local = tmp_path / "doc.md"
        local.write_text(local_content, encoding="utf-8")
        state, state_path = _synced_state(tmp_path, str(local), base, remote_version="v1")
        backend = FakeBackend(remote_version="v2", remote_content="remote\n")

        orchestrate_pull(_mapping(str(local)), backend, state, str(tmp_path), state_path)

        orig = tmp_path / "doc.md.orig"
        assert orig.exists()
        assert orig.read_text(encoding="utf-8") == local_content


# ─────────────────────────────────────────────────────────────────────────────
# .orig backup helper (#145)
# ─────────────────────────────────────────────────────────────────────────────

class TestWriteOrigBackup:
    def test_writes_when_no_existing_backup(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        orig = tmp_path / "doc.md.orig"
        _write_orig_backup(str(orig), "content\n")
        assert orig.read_text(encoding="utf-8") == "content\n"

    def test_does_not_clobber_differing_existing_backup(self, tmp_path, caplog) -> None:  # type: ignore[no-untyped-def]
        orig = tmp_path / "doc.md.orig"
        orig.write_text("first unresolved backup\n", encoding="utf-8")
        with caplog.at_level("WARNING"):
            _write_orig_backup(str(orig), "second, different content\n")
        assert orig.read_text(encoding="utf-8") == "first unresolved backup\n"
        assert "Not overwriting" in caplog.text

    def test_overwrites_matching_existing_backup(self, tmp_path, caplog) -> None:  # type: ignore[no-untyped-def]
        """Guards against the comparison being inverted (warn-when-equal
        instead of warn-when-different): asserts no warning fires when the
        existing backup already matches, which a flipped `!=` would break."""
        orig = tmp_path / "doc.md.orig"
        orig.write_text("same content\n", encoding="utf-8")
        with caplog.at_level("WARNING"):
            _write_orig_backup(str(orig), "same content\n")
        assert orig.read_text(encoding="utf-8") == "same content\n"
        assert caplog.text == ""


# ─────────────────────────────────────────────────────────────────────────────
# Base content store
# ─────────────────────────────────────────────────────────────────────────────

class TestBaseStore:
    def test_save_and_get_roundtrip(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        content = "some content\n"
        sha = save_base_content(str(tmp_path), content)
        assert get_base_content(str(tmp_path), sha) == content

    def test_save_is_idempotent(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        content = "idempotent\n"
        sha1 = save_base_content(str(tmp_path), content)
        sha2 = save_base_content(str(tmp_path), content)
        assert sha1 == sha2

    def test_get_missing_returns_empty(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        assert get_base_content(str(tmp_path), "deadbeef" * 8) == ""


# ─────────────────────────────────────────────────────────────────────────────
# Sectioned dispatch (gdocs-sectioned-sync Epic 5)
# ─────────────────────────────────────────────────────────────────────────────

def _sectioned_mapping(local: str, remote_id: str = "doc-123") -> Mapping:
    return Mapping(
        local=local, backend="fake", remote_id=remote_id,
        sectioned=True, split_level="HEADING_1",
    )


class TestOrchestrateSectioned:
    def test_orchestrate_pull_should_call_pull_sectioned_when_mapping_sectioned_is_true(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        directory = tmp_path / "big-doc"
        mapping = _sectioned_mapping(str(directory))
        backend = FakeBackend(section_files={"01-intro.md": "intro\n"})
        state = SyncState()
        state_path = str(tmp_path / ".markgate-state.json")

        outcome = orchestrate_pull(mapping, backend, state, str(tmp_path), state_path)

        assert len(backend.pull_sectioned_calls) == 1
        doc_id, local_dir, split_level, tab_id, canonical_dir = backend.pull_sectioned_calls[0]
        assert doc_id == "doc-123"
        assert split_level == "HEADING_1"
        assert canonical_dir == str(directory)
        assert not backend.pull_calls
        assert outcome.action == "first-sync"
        assert (directory / "01-intro.md").read_text(encoding="utf-8") == "intro\n"
        assert state.get(str(directory / "01-intro.md")) is not None

    def test_orchestrate_pull_should_call_pull_sectioned_with_correct_argument_order(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        # Gap 4 regression guard: the real `backend.pull_sectioned` signature
        # is `(self, doc_id, local_dir, split_level, tab_id=None)`. The
        # orchestrator once called it as
        # `backend.pull_sectioned(tmp_dir, mapping.remote_id, tab_id=...)`
        # — doc_id and local_dir swapped, and split_level never passed at
        # all. A Mock-based spy (unlike the tolerant `**kwargs` fake this
        # test used to rely on) fails loudly the moment the call-site
        # argument order or arity drifts again.
        from unittest.mock import MagicMock

        directory = tmp_path / "big-doc"
        mapping = _sectioned_mapping(str(directory), remote_id="doc-xyz")
        mapping.tab_id = "tab-1"
        backend = MagicMock(spec=FakeBackend)
        backend.pull_sectioned.return_value = PullResult(
            status="ok", doc_id="doc-xyz", local_path=str(directory)
        )
        backend.get_remote_version.return_value = "v1"
        state = SyncState()
        state_path = str(tmp_path / ".markgate-state.json")

        orchestrate_pull(mapping, backend, state, str(tmp_path), state_path)

        backend.pull_sectioned.assert_called_once()
        _, call_args, call_kwargs = backend.pull_sectioned.mock_calls[0]
        assert call_args[0] == "doc-xyz"  # doc_id
        assert call_args[1] != "doc-xyz"  # local_dir (a temp directory path)
        assert call_kwargs["split_level"] == "HEADING_1"
        assert call_kwargs["tab_id"] == "tab-1"
        assert call_kwargs["canonical_dir"] == str(directory)

    def test_orchestrate_pull_should_call_legacy_pull_when_mapping_sectioned_is_false(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        local = tmp_path / "doc.md"
        mapping = _mapping(str(local))
        backend = FakeBackend(remote_content="hello\n")
        state = SyncState()
        state_path = str(tmp_path / ".markgate-state.json")

        outcome = orchestrate_pull(mapping, backend, state, str(tmp_path), state_path)

        assert backend.pull_calls == [("doc-123", str(local))]
        assert not backend.pull_sectioned_calls
        assert outcome.action == "first-sync"
        assert local.read_text(encoding="utf-8") == "hello\n"

    def test_orchestrate_pull_should_merge_each_section_file_independently(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        directory = tmp_path / "big-doc"
        directory.mkdir()
        mapping = _sectioned_mapping(str(directory))
        state = SyncState()
        state_path = str(tmp_path / ".markgate-state.json")
        state_dir = str(tmp_path)

        # Section A: only the remote side changed -> fast-forward (silent overwrite).
        a_local_path = str(directory / "01-intro.md")
        (directory / "01-intro.md").write_text("unchanged\n", encoding="utf-8")
        a_base_hash = save_base_content(state_dir, "unchanged\n")
        state.update(a_local_path, MappingState(
            doc_id="doc-123", backend="fake", last_synced_at="2024-01-01T00:00:00+00:00",
            base_hash=a_base_hash, remote_version="v1",
            local_hash=sha256_of_content("unchanged\n"),
        ))

        # Section B: both sides changed -> clean three-way merge.
        base_b = "line1\nline2\nline3\n"
        local_b = "line1\nlocal edit\nline3\n"
        remote_b = "line1\nline2\nline3\nremote addition\n"
        b_local_path = str(directory / "02-body.md")
        (directory / "02-body.md").write_text(local_b, encoding="utf-8")
        b_base_hash = save_base_content(state_dir, base_b)
        state.update(b_local_path, MappingState(
            doc_id="doc-123", backend="fake", last_synced_at="2024-01-01T00:00:00+00:00",
            base_hash=b_base_hash, remote_version="v1",
            # local_hash records what was synced *last time* (the base), not the
            # current on-disk content — that mismatch is what marks this section
            # "locally changed" and triggers the three-way merge below.
            local_hash=sha256_of_content(base_b),
        ))

        backend = FakeBackend(
            section_files={"01-intro.md": "new remote A\n", "02-body.md": remote_b},
        )

        outcome = orchestrate_pull(mapping, backend, state, state_dir, state_path)

        assert outcome.action == "merged"
        assert not outcome.has_conflicts

        # Section A was fast-forwarded: a plain overwrite, no merge markers.
        content_a = (directory / "01-intro.md").read_text(encoding="utf-8")
        assert content_a == "new remote A\n"
        assert "<<<<<<<" not in content_a

        # Section B was actually merged: both edits present.
        content_b = (directory / "02-body.md").read_text(encoding="utf-8")
        assert "local edit" in content_b
        assert "remote addition" in content_b

    def test_sectioned_fast_forward_backs_up_local_before_overwrite(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        """Regression test for #139, sectioned-pull equivalent of
        test_fast_forward_backs_up_local_before_overwrite: a section's
        local_hash comparison only catches edits docspan itself recorded, so
        the pre-overwrite content must be backed up unconditionally before a
        per-section fast-forward, the same guarantee _merge_pull already
        gives the three-way-merge path."""
        directory = tmp_path / "big-doc"
        directory.mkdir()
        mapping = _sectioned_mapping(str(directory))
        state = SyncState()
        state_path = str(tmp_path / ".markgate-state.json")
        state_dir = str(tmp_path)

        local_path = str(directory / "01-intro.md")
        (directory / "01-intro.md").write_text("unchanged\n", encoding="utf-8")
        base_hash = save_base_content(state_dir, "unchanged\n")
        state.update(local_path, MappingState(
            doc_id="doc-123", backend="fake", last_synced_at="2024-01-01T00:00:00+00:00",
            base_hash=base_hash, remote_version="v1",
            local_hash=sha256_of_content("unchanged\n"),
        ))

        backend = FakeBackend(section_files={"01-intro.md": "new remote A\n"})

        orchestrate_pull(mapping, backend, state, state_dir, state_path)

        assert (directory / "01-intro.md").read_text(encoding="utf-8") == "new remote A\n"
        assert (directory / "01-intro.md.orig").read_text(encoding="utf-8") == "unchanged\n"

    _FENCE = "```mermaid\ngraph TD\n  A-->B\n```\n"

    def _fence_section_setup(self, tmp_path, local_text, base_text, *, with_state):  # type: ignore[no-untyped-def]
        directory = tmp_path / "big-doc"
        directory.mkdir()
        mapping = _sectioned_mapping(str(directory))
        state = SyncState()
        (directory / "01-intro.md").write_text(local_text, encoding="utf-8")
        if with_state:
            base_hash = save_base_content(str(tmp_path), base_text)
            state.update(str(directory / "01-intro.md"), MappingState(
                doc_id="doc-123", backend="fake", last_synced_at="2024-01-01T00:00:00+00:00",
                base_hash=base_hash, remote_version="v1",
                local_hash=sha256_of_content(base_text),
            ))
        return directory, mapping, state

    def test_sectioned_fence_deleted_in_the_doc_plus_unrelated_sourceless_image_is_not_a_loss(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        base = f"intro\n\nf1\n\nf2\n\n{self._FENCE}\nf3\n\nf4\n\n![](https://x/y.png)\n"
        directory, mapping, state = self._fence_section_setup(
            tmp_path, base.replace("intro", "local intro", 1), base, with_state=True
        )
        backend = FakeBackend(
            section_files={"01-intro.md": "intro\n\nf1\n\nf2\n\nf3\n\nf4\n\n![]()\n"},
            sourceless_by_section={"01-intro.md": ["kix.a"]},
        )

        outcome = orchestrate_pull(mapping, backend, state, str(tmp_path), str(tmp_path / "s.json"))

        assert outcome.result is not None and not outcome.result.lost_local_content

    def test_sectioned_fast_forward_fence_deleted_in_the_doc_is_not_a_loss(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        base = f"intro\n\nf1\n\n{self._FENCE}\nf2\n\n![](https://x/y.png)\n"
        directory, mapping, state = self._fence_section_setup(tmp_path, base, base, with_state=True)
        backend = FakeBackend(
            section_files={"01-intro.md": "intro\n\nf1\n\nf2\n\n![]()\n"},
            sourceless_by_section={"01-intro.md": ["kix.a"]},
        )

        outcome = orchestrate_pull(mapping, backend, state, str(tmp_path), str(tmp_path / "s.json"))

        assert outcome.result is not None and not outcome.result.lost_local_content
        assert (directory / "01-intro.md").read_text(encoding="utf-8") == "intro\n\nf1\n\nf2\n\n![]()\n"

    def test_sectioned_first_sync_loss_writes_and_names_orig(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        directory, mapping, state = self._fence_section_setup(
            tmp_path, self._FENCE, self._FENCE, with_state=False
        )
        backend = FakeBackend(
            section_files={"01-intro.md": "![]()\n"},
            sourceless_by_section={"01-intro.md": ["kix.a"]},
        )

        outcome = orchestrate_pull(mapping, backend, state, str(tmp_path), str(tmp_path / "s.json"))

        assert outcome.result is not None and outcome.result.lost_local_content
        assert str(directory / "01-intro.md.orig") in (outcome.result.message or "")
        assert (directory / "01-intro.md.orig").read_text(encoding="utf-8") == self._FENCE

    def test_sectioned_fast_forward_loss_names_the_orig(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        directory, mapping, state = self._fence_section_setup(
            tmp_path, self._FENCE, self._FENCE, with_state=True
        )
        backend = FakeBackend(
            section_files={"01-intro.md": "![]()\n"},
            sourceless_by_section={"01-intro.md": ["kix.a"]},
        )

        outcome = orchestrate_pull(mapping, backend, state, str(tmp_path), str(tmp_path / "s.json"))

        assert outcome.result is not None and outcome.result.lost_local_content
        assert str(directory / "01-intro.md.orig") in (outcome.result.message or "")
        assert "kix.a" in (outcome.result.message or "")

    def test_sectioned_clean_merge_loss_backs_up_pre_pull_local(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        fence = "```mermaid\ngraph TD\n  A-->B\n```"
        base = f"intro\n\nfiller\n\n{fence}\n"
        local_text = f"local intro\n\nfiller\n\n{fence}\n"
        directory, mapping, state = self._fence_section_setup(
            tmp_path, local_text, base, with_state=True
        )
        backend = FakeBackend(
            section_files={"01-intro.md": "intro\n\nfiller\n\n![]()\n"},
            sourceless_by_section={"01-intro.md": ["kix.a"]},
        )

        outcome = orchestrate_pull(mapping, backend, state, str(tmp_path), str(tmp_path / "s.json"))

        assert outcome.action == "merged" and not outcome.has_conflicts
        assert outcome.result is not None and outcome.result.lost_local_content
        orig = directory / "01-intro.md.orig"
        assert str(orig) in (outcome.result.message or "")
        assert orig.read_text(encoding="utf-8") == local_text

    def test_sectioned_conflict_does_not_claim_a_lost_fence(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        f1, f2 = "```mermaid\nA-->B\n```", "```mermaid\nC-->D\n```"
        directory, mapping, state = self._fence_section_setup(
            tmp_path, f"```mermaid\nA-->X\n```\n\nmiddle\n\n{f2}\n",
            f"{f1}\n\nmiddle\n\n{f2}\n", with_state=True,
        )
        backend = FakeBackend(
            section_files={"01-intro.md": "![]()\n\nmiddle\n\n![]()\n"},
            sourceless_by_section={"01-intro.md": ["kix.a"]},
        )

        outcome = orchestrate_pull(mapping, backend, state, str(tmp_path), str(tmp_path / "s.json"))

        assert outcome.has_conflicts
        assert outcome.result is not None and not outcome.result.lost_local_content

    def test_sectioned_consecutive_fast_forwards_do_not_clobber_earlier_orig_backup(
        self, tmp_path
    ) -> None:  # type: ignore[no-untyped-def]
        """Regression test for #145, sectioned-pull equivalent of
        test_consecutive_fast_forwards_do_not_clobber_earlier_orig_backup: the
        sectioned per-section fast-forward branch has its own .orig write site
        (distinct from the single-file _fast_forward_pull one) that must go
        through the same collision guard."""
        directory = tmp_path / "big-doc"
        directory.mkdir()
        mapping = _sectioned_mapping(str(directory))
        state = SyncState()
        state_path = str(tmp_path / ".markgate-state.json")
        state_dir = str(tmp_path)

        local_path = str(directory / "01-intro.md")
        (directory / "01-intro.md").write_text("original\n", encoding="utf-8")
        base_hash = save_base_content(state_dir, "original\n")
        state.update(local_path, MappingState(
            doc_id="doc-123", backend="fake", last_synced_at="2024-01-01T00:00:00+00:00",
            base_hash=base_hash, remote_version="v1",
            local_hash=sha256_of_content("original\n"),
        ))

        backend_1 = FakeBackend(section_files={"01-intro.md": "remote v2\n"})
        orchestrate_pull(mapping, backend_1, state, state_dir, state_path)
        orig = directory / "01-intro.md.orig"
        assert orig.read_text(encoding="utf-8") == "original\n"

        backend_2 = FakeBackend(section_files={"01-intro.md": "remote v3\n"})
        orchestrate_pull(mapping, backend_2, state, state_dir, state_path)
        # Still the first, still-unresolved backup — not clobbered by the second.
        assert orig.read_text(encoding="utf-8") == "original\n"
        assert (directory / "01-intro.md").read_text(encoding="utf-8") == "remote v3\n"

    def test_orchestrate_pull_sectioned_should_write_orig_backup_before_merge(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        """Mirrors TestOrchestratePull's test_orig_file_created_before_merge
        but for the sectioned per-file merge branch: without an .orig
        sidecar, `docspan conflicts resolve --accept local` has nothing but
        the merge base to restore, silently discarding the user's actual
        pre-merge edit (see _merge_pull's existing single-file behavior)."""
        directory = tmp_path / "big-doc"
        directory.mkdir()
        mapping = _sectioned_mapping(str(directory))
        state = SyncState()
        state_path = str(tmp_path / ".markgate-state.json")
        state_dir = str(tmp_path)

        base_content = "line1\nline2\nline3\n"
        local_content = "line1\nlocal edit\nline3\n"
        remote_content = "line1\nline2\nline3\nremote addition\n"
        local_section_path = str(directory / "01-body.md")
        (directory / "01-body.md").write_text(local_content, encoding="utf-8")
        base_hash = save_base_content(state_dir, base_content)
        state.update(local_section_path, MappingState(
            doc_id="doc-123", backend="fake", last_synced_at="2024-01-01T00:00:00+00:00",
            base_hash=base_hash, remote_version="v1",
            local_hash=sha256_of_content(base_content),
        ))

        backend = FakeBackend(section_files={"01-body.md": remote_content})

        outcome = orchestrate_pull(mapping, backend, state, state_dir, state_path)

        assert outcome.action == "merged"
        orig = directory / "01-body.md.orig"
        assert orig.exists()
        assert orig.read_text(encoding="utf-8") == local_content

    def test_orchestrate_pull_should_rekey_state_and_report_renumbering_only_rename(
        self, tmp_path
    ) -> None:  # type: ignore[no-untyped-def]
        # Gap 2 + Gap 3: section "h.2" (slug "body") is unchanged content, but
        # shifts from 02-body.md to 01-body.md purely because a sibling
        # section (h.1) was deleted upstream, not because "h.2" itself
        # changed. Its prior state entry must migrate to the new path (not
        # be orphaned, not be treated as a fresh first-sync), and the
        # renumbering must be reported separately from a content rename.
        directory = tmp_path / "big-doc"
        directory.mkdir()
        mapping = _sectioned_mapping(str(directory))
        state = SyncState()
        state_path = str(tmp_path / ".markgate-state.json")
        state_dir = str(tmp_path)

        body_content = "same body content\n"
        old_local_path = str(directory / "02-body.md")
        (directory / "02-body.md").write_text(body_content, encoding="utf-8")
        base_hash = save_base_content(state_dir, body_content)
        state.update(old_local_path, MappingState(
            doc_id="doc-123", backend="fake", last_synced_at="2024-01-01T00:00:00+00:00",
            base_hash=base_hash, remote_version="v1",
            local_hash=sha256_of_content(body_content),
        ))
        ManifestStore.save(
            str(directory / MANIFEST_FILENAME),
            [
                SectionManifestEntry(heading_id="h.1", slug="intro", filename="01-intro.md", title="Intro"),
                SectionManifestEntry(heading_id="h.2", slug="body", filename="02-body.md", title="Body"),
            ],
        )
        new_manifest_text = (tmp_path / "new_manifest_scratch.yaml")
        ManifestStore.save(
            str(new_manifest_text),
            [SectionManifestEntry(heading_id="h.2", slug="body", filename="01-body.md", title="Body")],
        )

        backend = FakeBackend(section_files={
            "01-body.md": body_content,
            MANIFEST_FILENAME: new_manifest_text.read_text(),
        })

        outcome = orchestrate_pull(mapping, backend, state, state_dir, state_path)

        # Old path's state entry is gone -- not orphaned.
        assert state.get(old_local_path) is None
        # New path's entry migrated with the *original* content's hash, not
        # a blank/fresh one.
        new_entry = state.get(str(directory / "01-body.md"))
        assert new_entry is not None
        assert new_entry.local_hash == sha256_of_content(body_content)
        # Section content/heading_id never changed -- recognized as
        # up-to-date, not rewritten as if it were a brand new file.
        assert outcome.action == "up-to-date"
        assert outcome.renumbered_only == [("02-body.md", "01-body.md")]
        assert outcome.content_renamed == []

    def test_orchestrate_pull_should_rekey_state_and_report_content_driven_rename(
        self, tmp_path
    ) -> None:  # type: ignore[no-untyped-def]
        # Gap 2 + Gap 3: same heading_id, but the heading text (and slug)
        # actually changed -- a content-driven rename, reported distinctly
        # from renumbering-only, per plan.md's Observability Plan.
        directory = tmp_path / "big-doc"
        directory.mkdir()
        mapping = _sectioned_mapping(str(directory))
        state = SyncState()
        state_path = str(tmp_path / ".markgate-state.json")
        state_dir = str(tmp_path)

        original_content = "original content\n"
        old_local_path = str(directory / "01-body.md")
        (directory / "01-body.md").write_text(original_content, encoding="utf-8")
        base_hash = save_base_content(state_dir, original_content)
        state.update(old_local_path, MappingState(
            doc_id="doc-123", backend="fake", last_synced_at="2024-01-01T00:00:00+00:00",
            base_hash=base_hash, remote_version="v1",
            local_hash=sha256_of_content(original_content),
        ))
        ManifestStore.save(
            str(directory / MANIFEST_FILENAME),
            [SectionManifestEntry(heading_id="h.1", slug="body", filename="01-body.md", title="Body")],
        )
        new_manifest_text = (tmp_path / "new_manifest_scratch.yaml")
        ManifestStore.save(
            str(new_manifest_text),
            [SectionManifestEntry(
                heading_id="h.1", slug="body-updated", filename="01-body-updated.md", title="Body Updated",
            )],
        )
        updated_content = "updated content\n"

        backend = FakeBackend(section_files={
            "01-body-updated.md": updated_content,
            MANIFEST_FILENAME: new_manifest_text.read_text(),
        })

        outcome = orchestrate_pull(mapping, backend, state, state_dir, state_path)

        assert state.get(old_local_path) is None
        new_entry = state.get(str(directory / "01-body-updated.md"))
        assert new_entry is not None
        assert outcome.renumbered_only == []
        assert outcome.content_renamed == [("01-body.md", "01-body-updated.md")]
        # The migrated section's content itself was also updated remotely --
        # rekey does not prevent the normal fast-forward from applying.
        assert (directory / "01-body-updated.md").read_text(encoding="utf-8") == updated_content

    def test_orchestrate_pull_sectioned_should_leave_target_directory_untouched_on_partial_failure(
        self, tmp_path, monkeypatch
    ) -> None:  # type: ignore[no-untyped-def]
        """Item 1 (pull atomicity): a crash partway through the per-section
        merge loop must not leave a mix of old/new section files in the real
        `mapping.local` directory. All per-section writes land in a staging
        copy first; only a fully successful loop gets atomically swapped in.
        """
        directory = tmp_path / "big-doc"
        directory.mkdir()
        mapping = _sectioned_mapping(str(directory))
        state = SyncState()
        state_path = str(tmp_path / ".markgate-state.json")
        state_dir = str(tmp_path)

        # Both sections require an actual three-way merge (local AND remote
        # changed), so section B's failure is only reached after section A
        # has already been written into the staging copy -- the scenario
        # that would leak a half-updated directory without atomic staging.
        base_a = "a1\na2\n"
        local_a = "a1\nlocal-a\n"
        remote_a = "a1\na2\nremote-a\n"
        a_path = str(directory / "01-a.md")
        (directory / "01-a.md").write_text(local_a, encoding="utf-8")
        a_base_hash = save_base_content(state_dir, base_a)
        state.update(a_path, MappingState(
            doc_id="doc-123", backend="fake", last_synced_at="2024-01-01T00:00:00+00:00",
            base_hash=a_base_hash, remote_version="v1", local_hash=sha256_of_content(base_a),
        ))

        base_b = "b1\nb2\n"
        local_b = "b1\nlocal-b\n"
        remote_b = "b1\nb2\nremote-b\n"
        b_path = str(directory / "02-b.md")
        (directory / "02-b.md").write_text(local_b, encoding="utf-8")
        b_base_hash = save_base_content(state_dir, base_b)
        state.update(b_path, MappingState(
            doc_id="doc-123", backend="fake", last_synced_at="2024-01-01T00:00:00+00:00",
            base_hash=b_base_hash, remote_version="v1", local_hash=sha256_of_content(base_b),
        ))

        backend = FakeBackend(section_files={"01-a.md": remote_a, "02-b.md": remote_b})

        real_three_way_merge = orchestrator_module.three_way_merge

        def flaky_three_way_merge(base, theirs, ours):  # type: ignore[no-untyped-def]
            if "remote-b" in theirs:
                raise RuntimeError("boom mid-loop")
            return real_three_way_merge(base, theirs, ours)

        monkeypatch.setattr(orchestrator_module, "three_way_merge", flaky_three_way_merge)

        with pytest.raises(RuntimeError, match="boom mid-loop"):
            orchestrate_pull(mapping, backend, state, state_dir, state_path)

        # The real target directory is left completely unchanged: original
        # local content for BOTH sections, including the one merged first.
        assert (directory / "01-a.md").read_text(encoding="utf-8") == local_a
        assert (directory / "02-b.md").read_text(encoding="utf-8") == local_b
        assert not (directory / "01-a.md.orig").exists()
        assert not (directory / "02-b.md.orig").exists()

        # No leftover staging directory next to the target.
        leftovers = [p.name for p in tmp_path.iterdir() if p.name.startswith(".big-doc.")]
        assert leftovers == []

        # State was never persisted mid-loop (save is deferred until after
        # the atomic swap succeeds).
        assert not os.path.exists(state_path)

    def test_orchestrate_pull_should_report_orphaned_section_as_conflict(
        self, tmp_path
    ) -> None:  # type: ignore[no-untyped-def]
        """Item 4 (orphan section): a section known locally (manifest +
        state entry) whose counterpart is absent from the freshly-pulled
        manifest must be surfaced as a conflict, never silently dropped."""
        directory = tmp_path / "big-doc"
        directory.mkdir()
        mapping = _sectioned_mapping(str(directory))
        state = SyncState()
        state_path = str(tmp_path / ".markgate-state.json")
        state_dir = str(tmp_path)

        intro_content = "intro\n"
        body_content = "body content\n"
        (directory / "01-intro.md").write_text(intro_content, encoding="utf-8")
        (directory / "02-body.md").write_text(body_content, encoding="utf-8")
        intro_base_hash = save_base_content(state_dir, intro_content)
        body_base_hash = save_base_content(state_dir, body_content)
        state.update(str(directory / "01-intro.md"), MappingState(
            doc_id="doc-123", backend="fake", last_synced_at="2024-01-01T00:00:00+00:00",
            base_hash=intro_base_hash, remote_version="v1",
            local_hash=sha256_of_content(intro_content),
        ))
        state.update(str(directory / "02-body.md"), MappingState(
            doc_id="doc-123", backend="fake", last_synced_at="2024-01-01T00:00:00+00:00",
            base_hash=body_base_hash, remote_version="v1",
            local_hash=sha256_of_content(body_content),
        ))
        ManifestStore.save(
            str(directory / MANIFEST_FILENAME),
            [
                SectionManifestEntry(heading_id="h.1", slug="intro", filename="01-intro.md", title="Intro"),
                SectionManifestEntry(heading_id="h.2", slug="body", filename="02-body.md", title="Body"),
            ],
        )
        # Freshly-pulled manifest no longer has "h.2" -- deleted upstream.
        new_manifest_text = tmp_path / "new_manifest_scratch.yaml"
        ManifestStore.save(
            str(new_manifest_text),
            [SectionManifestEntry(heading_id="h.1", slug="intro", filename="01-intro.md", title="Intro")],
        )

        backend = FakeBackend(section_files={
            "01-intro.md": intro_content,
            MANIFEST_FILENAME: new_manifest_text.read_text(),
        })

        outcome = orchestrate_pull(mapping, backend, state, state_dir, state_path)

        assert outcome.has_conflicts
        assert outcome.conflict_count >= 1
        assert outcome.action == "merged"
        assert outcome.orphaned_sections == ["02-body.md"]

        body_after = (directory / "02-body.md").read_text(encoding="utf-8")
        assert "<<<<<<< ours" in body_after
        assert body_content in body_after
        assert ">>>>>>> theirs (section removed upstream)" in body_after

        orig = directory / "02-body.md.orig"
        assert orig.exists()
        assert orig.read_text(encoding="utf-8") == body_content

    def test_orphan_conversion_does_not_clobber_orig_backup_from_earlier_fast_forward(
        self, tmp_path
    ) -> None:  # type: ignore[no-untyped-def]
        """Regression test for #145: a section fast-forwarded on one pull, then
        orphaned (heading removed upstream) on the next pull with no
        `conflicts resolve` in between, must not let the orphan-conversion
        branch's .orig write clobber the still-unresolved backup the earlier
        fast-forward already left behind — the two branches are different
        call sites sharing the same collision guard."""
        directory = tmp_path / "big-doc"
        directory.mkdir()
        mapping = _sectioned_mapping(str(directory))
        state = SyncState()
        state_path = str(tmp_path / ".markgate-state.json")
        state_dir = str(tmp_path)

        intro_content = "intro\n"
        original_body_content = "original body\n"
        (directory / "01-intro.md").write_text(intro_content, encoding="utf-8")
        (directory / "02-body.md").write_text(original_body_content, encoding="utf-8")
        intro_base_hash = save_base_content(state_dir, intro_content)
        body_base_hash = save_base_content(state_dir, original_body_content)
        state.update(str(directory / "01-intro.md"), MappingState(
            doc_id="doc-123", backend="fake", last_synced_at="2024-01-01T00:00:00+00:00",
            base_hash=intro_base_hash, remote_version="v1",
            local_hash=sha256_of_content(intro_content),
        ))
        state.update(str(directory / "02-body.md"), MappingState(
            doc_id="doc-123", backend="fake", last_synced_at="2024-01-01T00:00:00+00:00",
            base_hash=body_base_hash, remote_version="v1",
            local_hash=sha256_of_content(original_body_content),
        ))
        manifest_with_both = tmp_path / "manifest_both.yaml"
        ManifestStore.save(
            str(manifest_with_both),
            [
                SectionManifestEntry(heading_id="h.1", slug="intro", filename="01-intro.md", title="Intro"),
                SectionManifestEntry(heading_id="h.2", slug="body", filename="02-body.md", title="Body"),
            ],
        )
        ManifestStore.save(str(directory / MANIFEST_FILENAME), [
            SectionManifestEntry(heading_id="h.1", slug="intro", filename="01-intro.md", title="Intro"),
            SectionManifestEntry(heading_id="h.2", slug="body", filename="02-body.md", title="Body"),
        ])

        # Pull 1: section 2 fast-forwards (remote changed, local untouched) —
        # writes .orig = original_body_content via _merge_section_files's
        # fast-forward branch.
        backend_1 = FakeBackend(section_files={
            "01-intro.md": intro_content,
            "02-body.md": "remote v2 body\n",
            MANIFEST_FILENAME: manifest_with_both.read_text(),
        })
        orchestrate_pull(mapping, backend_1, state, state_dir, state_path)
        orig = directory / "02-body.md.orig"
        assert orig.read_text(encoding="utf-8") == original_body_content

        # Pull 2: heading "h.2" is now gone upstream, orphaning section 2 —
        # _convert_orphans_to_conflicts tries to back up the *current*
        # local content ("remote v2 body\n"), which differs from the
        # unresolved .orig left by pull 1.
        manifest_intro_only = tmp_path / "manifest_intro_only.yaml"
        ManifestStore.save(
            str(manifest_intro_only),
            [SectionManifestEntry(heading_id="h.1", slug="intro", filename="01-intro.md", title="Intro")],
        )
        backend_2 = FakeBackend(section_files={
            "01-intro.md": intro_content,
            MANIFEST_FILENAME: manifest_intro_only.read_text(),
        })
        outcome_2 = orchestrate_pull(mapping, backend_2, state, state_dir, state_path)

        assert outcome_2.orphaned_sections == ["02-body.md"]
        # Still pull 1's backup — not clobbered by the orphan-conversion write.
        assert orig.read_text(encoding="utf-8") == original_body_content

    def test_orchestrate_push_should_call_push_sectioned_when_mapping_sectioned_is_true(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        directory = tmp_path / "big-doc"
        directory.mkdir()
        (directory / "01-intro.md").write_text("intro\n", encoding="utf-8")
        (directory / "02-body.md").write_text("body\n", encoding="utf-8")
        mapping = _sectioned_mapping(str(directory))
        backend = FakeBackend()
        state = SyncState()
        state_path = str(tmp_path / ".markgate-state.json")

        outcome = orchestrate_push(mapping, backend, state, str(tmp_path), state_path)

        assert backend.pushed_sectioned == [(str(directory), "doc-123")]
        assert not backend.pushed
        assert outcome.state_saved
        assert state.get(str(directory / "01-intro.md")) is not None
        assert state.get(str(directory / "02-body.md")) is not None

    def test_orchestrate_push_should_call_legacy_push_when_mapping_sectioned_is_false(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        local = tmp_path / "doc.md"
        local.write_text("hello\n", encoding="utf-8")
        mapping = _mapping(str(local))
        backend = FakeBackend()
        state = SyncState()
        state_path = str(tmp_path / ".markgate-state.json")

        orchestrate_push(mapping, backend, state, str(tmp_path), state_path)

        assert backend.pushed == [(str(local), "doc-123")]
        assert not backend.pushed_sectioned


class TestBlankHeadingIdGuard:
    """Two+ sections missing a Docs-assigned heading_id must never collide.

    `section_splitter.py` falls back to `heading_id or ""` when the Docs API
    omits `headingId` for a heading. Without a guard, `_detect_section_renames`
    and `_detect_orphaned_sections`'s identity dict-comprehensions would key
    both such sections under the same `""` entry, silently clobbering one.
    """

    def test_detect_section_renames_does_not_collapse_two_blank_heading_ids(
        self, tmp_path
    ) -> None:  # type: ignore[no-untyped-def]
        old_dir = tmp_path / "old"
        new_dir = tmp_path / "new"
        old_dir.mkdir()
        new_dir.mkdir()
        ManifestStore.save(
            str(old_dir / MANIFEST_FILENAME),
            [
                SectionManifestEntry(heading_id="", slug="alpha", filename="01-alpha.md"),
                SectionManifestEntry(heading_id="", slug="beta", filename="02-beta.md"),
            ],
        )
        ManifestStore.save(
            str(new_dir / MANIFEST_FILENAME),
            [
                SectionManifestEntry(heading_id="", slug="alpha", filename="09-alpha.md"),
                SectionManifestEntry(heading_id="", slug="beta", filename="10-beta.md"),
            ],
        )

        renumbered_only, content_renamed = orchestrator_module._detect_section_renames(
            str(old_dir), str(new_dir)
        )

        # Blank-heading_id entries are never matched to each other, so
        # neither pair is (mis)reported as a rename.
        assert renumbered_only == []
        assert content_renamed == []

    def test_detect_orphaned_sections_treats_blank_heading_id_as_always_orphaned(
        self, tmp_path
    ) -> None:  # type: ignore[no-untyped-def]
        old_dir = tmp_path / "old"
        new_dir = tmp_path / "new"
        old_dir.mkdir()
        new_dir.mkdir()
        ManifestStore.save(
            str(old_dir / MANIFEST_FILENAME),
            [
                SectionManifestEntry(heading_id="", slug="alpha", filename="01-alpha.md"),
                SectionManifestEntry(heading_id="", slug="beta", filename="02-beta.md"),
            ],
        )
        # A blank-heading_id entry survives in the fresh manifest too, but
        # since identity can't be trusted for either, neither is spuriously
        # matched to "found" the other.
        ManifestStore.save(
            str(new_dir / MANIFEST_FILENAME),
            [
                SectionManifestEntry(heading_id="", slug="alpha", filename="01-alpha.md"),
            ],
        )

        orphans = orchestrator_module._detect_orphaned_sections(str(old_dir), str(new_dir))

        assert {e.filename for e in orphans} == {"01-alpha.md", "02-beta.md"}


class TestRekeyRenamedSectionsCollision:
    """A rename-target collision must be visible, not silently swallowed."""

    def test_logs_warning_and_leaves_old_file_when_new_physical_path_exists(
        self, tmp_path, caplog
    ) -> None:  # type: ignore[no-untyped-def]
        physical_dir = tmp_path / "physical"
        physical_dir.mkdir()
        (physical_dir / "01-old.md").write_text("old content\n", encoding="utf-8")
        (physical_dir / "02-new.md").write_text("colliding content\n", encoding="utf-8")

        state = SyncState()

        with caplog.at_level("WARNING", logger=orchestrator_module.logger.name):
            orchestrator_module._rekey_renamed_sections(
                str(physical_dir), str(physical_dir), state, [("01-old.md", "02-new.md")]
            )

        # Neither file was clobbered.
        assert (physical_dir / "01-old.md").read_text(encoding="utf-8") == "old content\n"
        assert (physical_dir / "02-new.md").read_text(encoding="utf-8") == "colliding content\n"
        assert any(
            "01-old.md" in record.getMessage() and "02-new.md" in record.getMessage()
            for record in caplog.records
        )


class TestAtomicReplaceDirDoubleFailure:
    """A failed swap-in whose restore-on-failure also fails must not go silent."""

    def test_logs_both_failures_and_raises_restore_exception(
        self, tmp_path, monkeypatch, caplog
    ) -> None:  # type: ignore[no-untyped-def]
        target_dir = tmp_path / "target"
        target_dir.mkdir()
        (target_dir / "existing.md").write_text("existing\n", encoding="utf-8")
        tmp_dir = tmp_path / "staging"
        tmp_dir.mkdir()
        (tmp_dir / "fresh.md").write_text("fresh\n", encoding="utf-8")

        real_replace = os.replace
        call_count = {"n": 0}

        def _flaky_replace(src, dst):  # type: ignore[no-untyped-def]
            call_count["n"] += 1
            if call_count["n"] == 1:
                # First call: real move of target_dir aside to old_dir --
                # let it succeed so the function reaches the swap-in.
                return real_replace(src, dst)
            # All subsequent os.replace calls fail: the swap-in of tmp_dir
            # into target_dir, and then the restore-on-failure attempt.
            raise OSError("simulated failure")

        monkeypatch.setattr(orchestrator_module.os, "replace", _flaky_replace)

        with caplog.at_level("ERROR", logger=orchestrator_module.logger.name):
            with pytest.raises(OSError):
                orchestrator_module._atomic_replace_dir(str(tmp_dir), str(target_dir))

        messages = [record.getMessage() for record in caplog.records]
        assert any("Failed to swap" in m for m in messages)
        assert any("also failed" in m for m in messages)


# ─────────────────────────────────────────────────────────────────────────────
# preview_pull (issue #130: pull --dry-run must actually classify remote state)
# ─────────────────────────────────────────────────────────────────────────────

class TestPreviewPull:
    def test_reports_up_to_date_and_writes_nothing(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        local = tmp_path / "doc.md"
        local.write_text("hello\n", encoding="utf-8")
        state, state_path = _synced_state(tmp_path, str(local), "hello\n")
        backend = FakeBackend(remote_content="hello\n")

        preview = preview_pull(_mapping(str(local)), backend, state, str(tmp_path))

        assert preview.action == "up-to-date"
        assert not backend.pull_calls  # up-to-date never needs the merge fetch
        assert local.read_text(encoding="utf-8") == "hello\n"
        assert not os.path.exists(state_path)

    def test_reports_would_fast_forward_when_only_remote_changed(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        local = tmp_path / "doc.md"
        local.write_text("hello\n", encoding="utf-8")
        state, state_path = _synced_state(tmp_path, str(local), "hello\n")
        backend = FakeBackend(remote_version="v2", remote_content="hello v2\n")

        preview = preview_pull(_mapping(str(local)), backend, state, str(tmp_path))

        assert preview.action == "would-fast-forward"
        assert local.read_text(encoding="utf-8") == "hello\n"
        assert not os.path.exists(state_path)

    def test_reports_local_only_when_only_local_changed(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        local = tmp_path / "doc.md"
        state, state_path = _synced_state(tmp_path, str(local), "hello\n")
        local.write_text("edited locally\n", encoding="utf-8")
        backend = FakeBackend(remote_content="hello\n")

        preview = preview_pull(_mapping(str(local)), backend, state, str(tmp_path))

        assert preview.action == "local-only"
        assert not os.path.exists(state_path)

    def test_reports_would_first_sync_when_no_state_entry(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        local = tmp_path / "doc.md"
        preview = preview_pull(_mapping(str(local)), FakeBackend(), SyncState(), str(tmp_path))
        assert preview.action == "would-first-sync"
        assert not local.exists()

    def test_reports_error_when_remote_version_fetch_fails(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        local = tmp_path / "doc.md"
        local.write_text("hello\n", encoding="utf-8")
        state, _ = _synced_state(tmp_path, str(local), "hello\n")
        backend = FakeBackend()

        with patch.object(backend, "get_remote_version", side_effect=RuntimeError("network down")):
            preview = preview_pull(_mapping(str(local)), backend, state, str(tmp_path))

        assert preview.action == "error"
        assert "network down" in (preview.message or "")

    def test_sectioned_reports_fast_forward_not_merge_when_only_remote_changed(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        """Regression guard for the bug this replaced: comparing the whole
        document's remote_version (shared by every section) used to
        misclassify ANY remote change to ANY section as "would-merge (0
        conflicts)" for every section, even ones nothing touched. The fix
        classifies each section from its own content hash instead.
        """
        directory = tmp_path / "big-doc"
        directory.mkdir()
        section_path = directory / "01-intro.md"
        section_path.write_text("intro\n", encoding="utf-8")
        mapping = _sectioned_mapping(str(directory))
        state = SyncState()
        state_path = str(tmp_path / ".markgate-state.json")
        base_hash = save_base_content(str(tmp_path), "intro\n")
        state.update(
            str(section_path),
            MappingState(
                doc_id="doc-123", backend="fake", last_synced_at="2024-01-01T00:00:00+00:00",
                base_hash=base_hash, remote_version="v0", local_hash=sha256_of_content("intro\n"),
            ),
        )
        # Doc-level remote_version ("v1") differs from the section's stored
        # remote_version ("v0") — exactly what used to trigger the bug —
        # but the section's own content is a clean, conflict-free change.
        backend = FakeBackend(remote_version="v1", section_files={"01-intro.md": "intro v2\n"})

        preview = preview_pull(mapping, backend, state, str(tmp_path))

        assert preview.action == "would-fast-forward"
        assert preview.conflict_count == 0
        assert section_path.read_text(encoding="utf-8") == "intro\n"
        assert not os.path.exists(state_path)

    def test_sectioned_reports_real_conflict_count_when_both_sides_changed(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        directory = tmp_path / "big-doc"
        directory.mkdir()
        section_path = directory / "01-intro.md"
        section_path.write_text("local edit\n", encoding="utf-8")
        mapping = _sectioned_mapping(str(directory))
        state = SyncState()
        state_path = str(tmp_path / ".markgate-state.json")
        base_hash = save_base_content(str(tmp_path), "intro\n")
        state.update(
            str(section_path),
            MappingState(
                doc_id="doc-123", backend="fake", last_synced_at="2024-01-01T00:00:00+00:00",
                base_hash=base_hash, remote_version="v1", local_hash=sha256_of_content("intro\n"),
            ),
        )
        backend = FakeBackend(remote_version="v2", section_files={"01-intro.md": "remote edit\n"})

        preview = preview_pull(mapping, backend, state, str(tmp_path))

        assert preview.action == "would-merge"
        assert preview.conflict_count == 1
        assert section_path.read_text(encoding="utf-8") == "local edit\n"
        assert not os.path.exists(state_path)

    def test_sectioned_reports_would_first_sync_when_no_state_entry(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        directory = tmp_path / "big-doc"
        mapping = _sectioned_mapping(str(directory))
        backend = FakeBackend(section_files={"01-intro.md": "intro\n"})

        preview = preview_pull(mapping, backend, SyncState(), str(tmp_path))

        assert preview.action == "would-first-sync"
        assert not (directory / "01-intro.md").exists()


class TestFastForwardPreservesLocalStyle:
    """Regression tests for #191: sync must not restyle markdown the remote did not change."""

    LOCAL = (
        "# Title\n\n"
        "See [the guide][g] for more.\n\n"
        "|a|b|\n|---|---|\n|1|2|\n\n"
        "1. one\n2. two\n3. three\n\n"
        "[g]: docs/guide.md\n"
    )
    ROUND_TRIPPED = (
        "# Title\n\n"
        "See [the guide](docs/guide.md) for more.\n\n"
        "| a | b |\n| --- | --- |\n| 1 | 2 |\n\n"
        "- one\n\n- two\n\n- three\n"
    )

    def _run(self, tmp_path, remote_content):  # type: ignore[no-untyped-def]
        local = tmp_path / "doc.md"
        local.write_text(self.LOCAL, encoding="utf-8")
        state, state_path = _synced_state(tmp_path, str(local), self.LOCAL, remote_version="v1")
        backend = FakeBackend(remote_version="v2", remote_content=remote_content)
        outcome = orchestrate_pull(_mapping(str(local)), backend, state, str(tmp_path), state_path)
        return local, state, outcome

    def test_unchanged_remote_text_leaves_file_byte_identical(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        local, state, outcome = self._run(tmp_path, self.ROUND_TRIPPED)

        assert local.read_bytes() == self.LOCAL.encode()
        assert outcome.action == "up-to-date"
        assert not local.with_name("doc.md.orig").exists()
        assert state.get(str(local)).remote_version == "v2"  # type: ignore[union-attr]

    def test_real_remote_edit_keeps_local_style(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        edited = self.ROUND_TRIPPED.replace("- two", "- TWO EDITED")
        local, _, outcome = self._run(tmp_path, edited)

        assert outcome.action == "fast-forward"
        text = local.read_text(encoding="utf-8")
        assert "[the guide][g]" in text and "[g]: docs/guide.md" in text
        assert "|---|---|" in text
        assert "1. one" in text and "3. three" in text
        assert "1. one\n2. TWO EDITED\n3. three" in text


class TestRestyledUnchangedRemoteIsNotAMerge:
    """Regression tests for #185: a version bump whose remote text only restyles the base
    must classify as local-only, not as a merge with style-only conflicts."""

    LOCAL = TestFastForwardPreservesLocalStyle.LOCAL
    ROUND_TRIPPED = TestFastForwardPreservesLocalStyle.ROUND_TRIPPED
    EDITED = LOCAL.replace("2. two", "2. two (edited)").replace("for more.", "for more, locally.")

    def _setup(self, tmp_path, remote_content):  # type: ignore[no-untyped-def]
        local = tmp_path / "doc.md"
        state, state_path = _synced_state(tmp_path, str(local), self.LOCAL, remote_version="v1")
        local.write_text(self.EDITED, encoding="utf-8")
        return local, state, state_path, FakeBackend(remote_version="v2", remote_content=remote_content)

    def test_preview_reports_local_only(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        local, state, state_path, backend = self._setup(tmp_path, self.ROUND_TRIPPED)

        preview = preview_pull(_mapping(str(local)), backend, state, str(tmp_path))

        assert preview.action == "local-only"
        assert preview.conflict_count == 0
        assert not os.path.exists(state_path)

    def test_pull_leaves_local_edits_alone_and_records_new_version(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        local, state, state_path, backend = self._setup(tmp_path, self.ROUND_TRIPPED)

        outcome = orchestrate_pull(_mapping(str(local)), backend, state, str(tmp_path), state_path)

        assert outcome.action == "local-only"
        assert local.read_text(encoding="utf-8") == self.EDITED
        assert not local.with_name("doc.md.orig").exists()
        entry = state.get(str(local))
        assert entry is not None and entry.remote_version == "v2"
        assert entry.local_hash == sha256_of_content(self.LOCAL)
        reloaded = SyncState.load(state_path).get(str(local))
        assert reloaded is not None and reloaded.remote_version == "v2"
        assert reloaded.local_hash == sha256_of_content(self.LOCAL)

    def test_pull_warning_does_not_take_the_shortcut(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        local, state, state_path, backend = self._setup(tmp_path, self.ROUND_TRIPPED)
        backend.pull_status = "warning"

        outcome = orchestrate_pull(_mapping(str(local)), backend, state, str(tmp_path), state_path)

        assert outcome.action != "local-only"
        assert outcome.result is not None and outcome.result.status == "warning"

    def test_preview_and_pull_agree_on_a_warning_pull(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        local, state, state_path, backend = self._setup(tmp_path, self.ROUND_TRIPPED)
        backend.pull_status = "warning"

        preview = preview_pull(_mapping(str(local)), backend, state, str(tmp_path))
        outcome = orchestrate_pull(_mapping(str(local)), backend, state, str(tmp_path), state_path)

        assert preview.action == "would-merge"
        assert outcome.action == "merged"

    def test_state_save_failure_is_logged_not_raised(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        local, state, state_path, backend = self._setup(tmp_path, self.ROUND_TRIPPED)

        with patch.object(SyncState, "save", side_effect=OSError("disk full")):
            outcome = orchestrate_pull(_mapping(str(local)), backend, state, str(tmp_path), state_path)

        assert outcome.action == "local-only"

    def test_real_remote_edit_still_merges(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        remote = self.ROUND_TRIPPED.replace("# Title", "# Title edited remotely")
        local, state, state_path, backend = self._setup(tmp_path, remote)

        preview = preview_pull(_mapping(str(local)), backend, state, str(tmp_path))

        assert preview.action == "would-merge"


class TestSectionedRestyledUnchangedRemoteIsNotAMerge:
    """Regression tests for #205: per-section version of #185's restyled-remote shortcut."""

    LOCAL = TestFastForwardPreservesLocalStyle.LOCAL
    ROUND_TRIPPED = TestFastForwardPreservesLocalStyle.ROUND_TRIPPED
    EDITED = TestRestyledUnchangedRemoteIsNotAMerge.EDITED

    def _setup(self, tmp_path, remote_content, status="ok"):  # type: ignore[no-untyped-def]
        directory = tmp_path / "big-doc"
        directory.mkdir()
        section = directory / "01-intro.md"
        section.write_text(self.EDITED, encoding="utf-8")
        state = SyncState()
        state.update(str(section), MappingState(
            doc_id="doc-123", backend="fake", last_synced_at="2024-01-01T00:00:00+00:00",
            base_hash=save_base_content(str(tmp_path), self.LOCAL), remote_version="v1",
            local_hash=sha256_of_content(self.LOCAL),
        ))
        backend = FakeBackend(
            remote_version="v2", section_files={"01-intro.md": remote_content}, pull_status=status,
        )
        return directory, section, state, str(tmp_path / ".markgate-state.json"), backend

    def test_preview_reports_up_to_date(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        directory, section, state, state_path, backend = self._setup(tmp_path, self.ROUND_TRIPPED)

        preview = preview_pull(_sectioned_mapping(str(directory)), backend, state, str(tmp_path))

        assert preview.action == "up-to-date"
        assert preview.conflict_count == 0
        assert not os.path.exists(state_path)

    def test_pull_keeps_local_edits_without_conflict_and_records_version_only(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        directory, section, state, state_path, backend = self._setup(tmp_path, self.ROUND_TRIPPED)

        outcome = orchestrate_pull(_sectioned_mapping(str(directory)), backend, state, str(tmp_path), state_path)

        assert outcome.action == "up-to-date"
        assert not outcome.has_conflicts
        assert section.read_text(encoding="utf-8") == self.EDITED
        assert not (directory / "01-intro.md.orig").exists()
        entry = SyncState.load(state_path).get(str(section))
        assert entry is not None and entry.remote_version == "v2"
        assert entry.local_hash == sha256_of_content(self.LOCAL)

    def test_real_remote_edit_still_merges_and_preview_agrees(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        remote = self.ROUND_TRIPPED.replace("# Title", "# Title edited remotely")
        directory, section, state, state_path, backend = self._setup(tmp_path, remote)

        preview = preview_pull(_sectioned_mapping(str(directory)), backend, state, str(tmp_path))
        outcome = orchestrate_pull(_sectioned_mapping(str(directory)), backend, state, str(tmp_path), state_path)

        assert preview.action == "would-merge"
        assert outcome.action == "merged"

    def test_warning_status_takes_no_shortcut_and_preview_agrees(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        directory, section, state, state_path, backend = self._setup(tmp_path, self.ROUND_TRIPPED, "warning")

        preview = preview_pull(_sectioned_mapping(str(directory)), backend, state, str(tmp_path))
        outcome = orchestrate_pull(_sectioned_mapping(str(directory)), backend, state, str(tmp_path), state_path)

        assert preview.action == "would-merge"
        assert outcome.action == "merged"
        assert outcome.result is not None and outcome.result.status == "warning"


class TestPreserveLocalStyleNeverDropsRemoteEdits:
    """A style-insensitive key must not hide a real remote edit (review of #194)."""

    @staticmethod
    def _pull(tmp_path, local_text, remote_text, status="ok"):  # type: ignore[no-untyped-def]
        local = tmp_path / "doc.md"
        local.write_text(local_text, encoding="utf-8")
        state, state_path = _synced_state(tmp_path, str(local), local_text, remote_version="v1")
        backend = FakeBackend(remote_version="v2", remote_content=remote_text, pull_status=status)
        outcome = orchestrate_pull(_mapping(str(local)), backend, state, str(tmp_path), state_path)
        return local.read_text(encoding="utf-8"), outcome

    @pytest.mark.parametrize(
        ("local_text", "remote_text"),
        [
            ("Intro\n\n2023. Revenue grew.\n", "Intro\n\n2024. Revenue grew.\n"),
            ("```diff\n- old line\n```\n", "```diff\n+ old line\n```\n"),
            ("```python\ndef f():\n    return 1\n```\n", "```python\ndef f():\n        return 1\n```\n"),
            ("```\na\nb\n```\n", "```\na\n\nb\n```\n"),
            ("```\n1. step\n```\n", "```\n- step\n```\n"),
            ("- a\n- b\n", "- a\n  - b\n"),
            ("line one\nline two\n", "line one\n\nline two\n"),
            ("a\nb\n", "a  \nb\n"),
            ("Para.\n", "Para.\n\n[Note]: please review the budget.\n"),
            ("|a|b|\n|---|---|\n|1|2|\n", "| a | b | c |\n| --- | --- | --- |\n| 1 | 2 | 3 |\n"),
            ("| a | b |\n|---|---|\n", "| a | b |\n| :-- | --: |\n"),
        ],
    )
    def test_remote_edit_is_not_dropped(self, tmp_path, local_text, remote_text) -> None:  # type: ignore[no-untyped-def]
        text, outcome = self._pull(tmp_path, local_text, remote_text)

        assert text == remote_text
        assert outcome.action == "fast-forward"

    def test_definition_shaped_line_in_code_fence_stays_in_place(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        local_text = "Intro.\n\n```markdown\nSee [docs][1].\n\n[1]: https://example.com\n```\n\nEnd.\n"
        text, _ = self._pull(tmp_path, local_text, local_text.replace("End.", "End edited."))

        assert text == local_text.replace("End.", "End edited.")

    def test_shortcut_reference_and_titled_definition_leave_file_untouched(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        local_text = 'See [guide] and [g][t].\n\n[guide]: https://x.y\n[t]: https://z.y "Title"\n'
        remote_text = 'See [guide](https://x.y) and [g](https://z.y "Title").\n'
        text, outcome = self._pull(tmp_path, local_text, remote_text)

        assert text == local_text
        assert outcome.action == "up-to-date"

    def test_backend_warning_is_not_swallowed_when_text_is_unchanged(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        local_text = "See [a][1].\n\n[1]: https://x.y\n"
        text, outcome = self._pull(tmp_path, local_text, "See [a](https://x.y).\n", status="warning")

        assert text == local_text
        assert outcome.action == "fast-forward"
        assert outcome.result.status == "warning"

    def test_crlf_file_takes_remote_text(self, tmp_path) -> None:  # type: ignore[no-untyped-def]
        local = tmp_path / "doc.md"
        local.write_bytes(b"one\r\ntwo\r\n")
        # orchestrate_pull hashes the text-mode (LF-normalized) read.
        state, state_path = _synced_state(tmp_path, str(local), "one\ntwo\n", remote_version="v1")
        backend = FakeBackend(remote_version="v2", remote_content="one\ntwo changed\n")

        outcome = orchestrate_pull(_mapping(str(local)), backend, state, str(tmp_path), state_path)

        assert outcome.action == "fast-forward"
        assert local.read_bytes() == b"one\ntwo changed\n"
