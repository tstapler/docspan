"""Tests for config loading, validation, and Mapping constraints."""

from __future__ import annotations

import os

import pytest
import yaml

from docspan.config import (
    ConfigConflictError,
    ConfluenceConfig,
    GoogleDocsConfig,
    Mapping,
    MarkgateConfig,
    config_mtime,
    load_config,
    save_config,
)

# ─────────────────────────────────────────────────────────────────────────────
# Mapping.direction validation
# ─────────────────────────────────────────────────────────────────────────────

def test_mapping_direction_defaults_to_both() -> None:
    m = Mapping(local="a.md", backend="confluence", remote_id="123")
    assert m.direction == "both"


def test_mapping_remote_id_optional_defaults_to_none() -> None:
    m = Mapping(local="a.md", backend="google_docs")
    assert m.remote_id is None


@pytest.mark.parametrize("direction", ["push", "pull", "both"])
def test_mapping_direction_accepts_valid_values(direction: str) -> None:
    m = Mapping(local="a.md", backend="confluence", remote_id="123", direction=direction)
    assert m.direction == direction


def test_mapping_direction_rejects_invalid_value() -> None:
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        Mapping(local="a.md", backend="confluence", remote_id="123", direction="both-ways")


def test_mapping_direction_rejects_wrong_case() -> None:
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        Mapping(local="a.md", backend="confluence", remote_id="123", direction="Push")


# ─────────────────────────────────────────────────────────────────────────────
# load_config
# ─────────────────────────────────────────────────────────────────────────────

def test_load_config_returns_empty_defaults_when_no_file(tmp_path) -> None:  # type: ignore[no-untyped-def]
    cfg = load_config(str(tmp_path / "nonexistent.yaml"))
    assert isinstance(cfg, MarkgateConfig)
    assert cfg.mappings == []
    assert cfg.backends.confluence is None or cfg.backends.confluence.base_url is None


def test_load_config_parses_mappings(tmp_path) -> None:  # type: ignore[no-untyped-def]
    config_file = tmp_path / "markgate.yaml"
    config_file.write_text(
        yaml.dump({
            "mappings": [
                {"local": "docs/page.md", "backend": "confluence", "remote_id": "999", "direction": "push"},
            ]
        })
    )
    cfg = load_config(str(config_file))
    assert len(cfg.mappings) == 1
    assert cfg.mappings[0].local == "docs/page.md"
    assert cfg.mappings[0].direction == "push"


def test_load_config_env_var_overrides_confluence(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("CONFLUENCE_BASE_URL", "https://env.example.com")
    monkeypatch.setenv("ATLASSIAN_USER_NAME", "env_user")
    monkeypatch.setenv("CONFLUENCE_API_TOKEN", "env_token")

    cfg = load_config(str(tmp_path / "missing.yaml"))

    assert cfg.backends.confluence is not None
    assert cfg.backends.confluence.base_url == "https://env.example.com"
    assert cfg.backends.confluence.username == "env_user"
    assert cfg.backends.confluence.api_token == "env_token"


def test_load_config_yaml_takes_precedence_over_env(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("CONFLUENCE_BASE_URL", "https://env.example.com")
    config_file = tmp_path / "markgate.yaml"
    config_file.write_text(
        yaml.dump({
            "backends": {
                "confluence": {
                    "base_url": "https://yaml.example.com",
                    "username": "yaml_user",
                    "api_token": "yaml_token",
                }
            }
        })
    )
    cfg = load_config(str(config_file))
    # YAML value should win (setdefault doesn't overwrite existing values)
    assert cfg.backends.confluence.base_url == "https://yaml.example.com"


def test_load_config_no_sync_interval_field() -> None:
    """sync_interval was removed; ensure it doesn't appear on MarkgateConfig."""
    assert not hasattr(MarkgateConfig(), "sync_interval")


def test_load_config_mapping_without_remote_id(tmp_path) -> None:  # type: ignore[no-untyped-def]
    config_file = tmp_path / "markgate.yaml"
    config_file.write_text(
        yaml.dump({"mappings": [{"local": "docs/page.md", "backend": "google_docs"}]})
    )
    cfg = load_config(str(config_file))
    assert cfg.mappings[0].remote_id is None


# ─────────────────────────────────────────────────────────────────────────────
# docspan.yaml — alternate config filename (issue #96 migration ask)
# ─────────────────────────────────────────────────────────────────────────────

def test_load_config_falls_back_to_docspan_yaml_when_markgate_yaml_absent(
    tmp_path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.chdir(tmp_path)
    (tmp_path / "docspan.yaml").write_text(
        yaml.dump({"mappings": [{"local": "a.md", "backend": "confluence", "remote_id": "1"}]})
    )
    cfg = load_config()
    assert cfg.mappings[0].local == "a.md"


def test_load_config_prefers_markgate_yaml_when_both_exist(
    tmp_path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.chdir(tmp_path)
    (tmp_path / "markgate.yaml").write_text(
        yaml.dump({"mappings": [{"local": "markgate.md", "backend": "confluence", "remote_id": "1"}]})
    )
    (tmp_path / "docspan.yaml").write_text(
        yaml.dump({"mappings": [{"local": "docspan.md", "backend": "confluence", "remote_id": "1"}]})
    )
    cfg = load_config()
    assert cfg.mappings[0].local == "markgate.md"


def test_save_config_after_loading_docspan_yaml_writes_back_to_it(
    tmp_path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.chdir(tmp_path)
    (tmp_path / "docspan.yaml").write_text(yaml.dump({"mappings": []}))
    cfg = load_config()
    cfg.mappings.append(Mapping(local="a.md", backend="confluence", remote_id="1"))

    save_config(cfg)

    assert not (tmp_path / "markgate.yaml").exists()
    reloaded = load_config()
    assert reloaded.mappings[0].local == "a.md"


def test_config_mtime_reads_docspan_yaml_when_markgate_yaml_absent(
    tmp_path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.chdir(tmp_path)
    (tmp_path / "docspan.yaml").write_text(yaml.dump({"mappings": []}))
    assert config_mtime() is not None


def test_explicit_path_bypasses_docspan_yaml_fallback_even_when_it_exists(
    tmp_path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.chdir(tmp_path)
    (tmp_path / "docspan.yaml").write_text(
        yaml.dump({"mappings": [{"local": "cwd.md", "backend": "confluence", "remote_id": "1"}]})
    )
    explicit = tmp_path / "elsewhere" / "explicit.yaml"
    explicit.parent.mkdir()
    explicit.write_text(
        yaml.dump({"mappings": [{"local": "explicit.md", "backend": "confluence", "remote_id": "1"}]})
    )

    cfg = load_config(str(explicit))

    assert cfg.mappings[0].local == "explicit.md"


def test_load_config_warns_and_prefers_markgate_yaml_when_both_files_exist(
    tmp_path, monkeypatch, caplog
) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.chdir(tmp_path)
    (tmp_path / "markgate.yaml").write_text(
        yaml.dump({"mappings": [{"local": "markgate.md", "backend": "confluence", "remote_id": "1"}]})
    )
    (tmp_path / "docspan.yaml").write_text(
        yaml.dump({"mappings": [{"local": "docspan.md", "backend": "confluence", "remote_id": "1"}]})
    )

    with caplog.at_level("WARNING", logger="docspan.config"):
        cfg = load_config()

    assert cfg.mappings[0].local == "markgate.md"
    assert any("Both" in r.message and "markgate.yaml" in r.message for r in caplog.records)


# ─────────────────────────────────────────────────────────────────────────────
# Mapping.sectioned / split_level (gdocs-sectioned-sync Epic 1, Story 1.1)
# ─────────────────────────────────────────────────────────────────────────────

def test_load_config_parses_sectioned_mapping_with_split_level(tmp_path) -> None:  # type: ignore[no-untyped-def]
    config_file = tmp_path / "markgate.yaml"
    config_file.write_text(
        yaml.dump({
            "mappings": [
                {
                    "local": "docs/big-doc",
                    "backend": "google_docs",
                    "sectioned": True,
                    "split_level": "HEADING_1",
                },
            ]
        })
    )
    cfg = load_config(str(config_file))
    assert cfg.mappings[0].sectioned is True
    assert cfg.mappings[0].split_level == "HEADING_1"


def test_load_config_rejects_sectioned_true_without_split_level() -> None:
    from pydantic import ValidationError
    with pytest.raises(ValidationError, match="sectioned mappings require split_level"):
        Mapping(local="docs/big-doc", backend="google_docs", sectioned=True)


def test_load_config_rejects_split_level_without_sectioned() -> None:
    from pydantic import ValidationError
    with pytest.raises(ValidationError, match="split_level requires sectioned: true"):
        Mapping(local="docs/big-doc", backend="google_docs", split_level="HEADING_1")


def test_mapping_rejects_sectioned_true_with_unsupported_backend() -> None:
    """A backend that doesn't implement push_sectioned/pull_sectioned (e.g.
    confluence) must be rejected at config-load time — not left to crash
    with an AttributeError mid-sync when the orchestrator calls
    backend.push_sectioned()/pull_sectioned()."""
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="does not support sectioned sync"):
        Mapping(
            local="docs/big-doc", backend="confluence", remote_id="999",
            sectioned=True, split_level="HEADING_1",
        )


def test_load_config_rejects_sectioned_confluence_mapping_at_load_time(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Same rejection, exercised through load_config() end-to-end — a config
    with an unsupported backend + sectioned: true must fail fast at load,
    not at sync time."""
    config_file = tmp_path / "markgate.yaml"
    config_file.write_text(
        yaml.dump({
            "mappings": [
                {
                    "local": "docs/big-doc",
                    "backend": "confluence",
                    "remote_id": "999",
                    "sectioned": True,
                    "split_level": "HEADING_1",
                },
            ]
        })
    )
    with pytest.raises(Exception, match="does not support sectioned sync"):
        load_config(str(config_file))


def test_existing_mapping_unaffected_by_sectioned_fields(tmp_path) -> None:  # type: ignore[no-untyped-def]
    config_file = tmp_path / "markgate.yaml"
    config_file.write_text(
        yaml.dump({
            "mappings": [
                {"local": "docs/page.md", "backend": "confluence", "remote_id": "999"},
            ]
        })
    )
    cfg = load_config(str(config_file))
    assert cfg.mappings[0].sectioned is False
    assert cfg.mappings[0].split_level is None


# ─────────────────────────────────────────────────────────────────────────────
# save_config / config_mtime
# ─────────────────────────────────────────────────────────────────────────────

def test_save_config_writes_atomically_and_round_trips(tmp_path) -> None:  # type: ignore[no-untyped-def]
    config_file = tmp_path / "markgate.yaml"
    cfg = MarkgateConfig(mappings=[Mapping(local="a.md", backend="google_docs", remote_id="doc1")])
    save_config(cfg, str(config_file))

    assert config_file.exists()
    # no leftover temp files
    assert list(tmp_path.glob(".*.tmp")) == []
    reloaded = load_config(str(config_file))
    assert reloaded.mappings[0].remote_id == "doc1"


def test_save_config_omits_none_remote_id(tmp_path) -> None:  # type: ignore[no-untyped-def]
    config_file = tmp_path / "markgate.yaml"
    cfg = MarkgateConfig(mappings=[Mapping(local="a.md", backend="google_docs")])
    save_config(cfg, str(config_file))
    raw = yaml.safe_load(config_file.read_text())
    assert "remote_id" not in raw["mappings"][0]


def test_config_mtime_none_when_missing(tmp_path) -> None:  # type: ignore[no-untyped-def]
    assert config_mtime(str(tmp_path / "missing.yaml")) is None


def test_save_config_detects_concurrent_edit(tmp_path) -> None:  # type: ignore[no-untyped-def]
    import time

    config_file = tmp_path / "markgate.yaml"
    cfg = MarkgateConfig(mappings=[Mapping(local="a.md", backend="google_docs", remote_id="doc1")])
    save_config(cfg, str(config_file))
    mtime_before = config_mtime(str(config_file))

    # Simulate a concurrent edit by another process changing mtime.
    time.sleep(0.01)
    config_file.write_text(config_file.read_text() + "\n# edited concurrently\n")
    os.utime(config_file, (time.time() + 5, time.time() + 5))

    with pytest.raises(ConfigConflictError):
        save_config(cfg, str(config_file), expected_mtime=mtime_before)


def test_save_config_succeeds_when_mtime_matches(tmp_path) -> None:  # type: ignore[no-untyped-def]
    config_file = tmp_path / "markgate.yaml"
    cfg = MarkgateConfig(mappings=[Mapping(local="a.md", backend="google_docs", remote_id="doc1")])
    save_config(cfg, str(config_file))
    mtime_before = config_mtime(str(config_file))

    save_config(cfg, str(config_file), expected_mtime=mtime_before)  # must not raise


# ─────────────────────────────────────────────────────────────────────────────
# Backend validate_config
# ─────────────────────────────────────────────────────────────────────────────

def test_confluence_validate_config_raises_on_missing_creds(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("CONFLUENCE_BASE_URL", raising=False)
    monkeypatch.delenv("ATLASSIAN_USER_NAME", raising=False)
    monkeypatch.delenv("CONFLUENCE_API_TOKEN", raising=False)

    from docspan.backends.confluence.backend import ConfluenceBackend
    backend = ConfluenceBackend(ConfluenceConfig())
    with pytest.raises(ValueError, match="Missing Confluence config"):
        backend.validate_config()


def test_confluence_validate_config_passes_with_full_creds() -> None:
    from docspan.backends.confluence.backend import ConfluenceBackend
    cfg = ConfluenceConfig(
        base_url="https://x.atlassian.net",
        username="user@x.com",
        api_token="tok",
    )
    ConfluenceBackend(cfg).validate_config()  # must not raise


@pytest.mark.parametrize("missing_field,expected_fragment", [
    ("base_url", "base_url / CONFLUENCE_BASE_URL"),
    ("username", "username / ATLASSIAN_USER_NAME"),
    ("api_token", "api_token / CONFLUENCE_API_TOKEN"),
])
def test_confluence_validate_config_reports_each_missing_field(
    monkeypatch,  # type: ignore[no-untyped-def]
    missing_field: str,
    expected_fragment: str,
) -> None:
    monkeypatch.delenv("CONFLUENCE_BASE_URL", raising=False)
    monkeypatch.delenv("ATLASSIAN_USER_NAME", raising=False)
    monkeypatch.delenv("CONFLUENCE_API_TOKEN", raising=False)

    all_creds = {"base_url": "https://x.atlassian.net", "username": "user@x.com", "api_token": "tok"}
    del all_creds[missing_field]

    from docspan.backends.confluence.backend import ConfluenceBackend
    with pytest.raises(ValueError, match=expected_fragment):
        ConfluenceBackend(ConfluenceConfig(**all_creds)).validate_config()


def test_confluence_validate_config_passes_via_env_vars(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("CONFLUENCE_BASE_URL", "https://env.atlassian.net")
    monkeypatch.setenv("ATLASSIAN_USER_NAME", "env_user")
    monkeypatch.setenv("CONFLUENCE_API_TOKEN", "env_tok")

    from docspan.backends.confluence.backend import ConfluenceBackend
    ConfluenceBackend(ConfluenceConfig()).validate_config()  # must not raise


def test_google_docs_validate_config_raises_without_credentials(monkeypatch, tmp_path) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("ACCOUNT_A_CREDENTIALS_PATH", raising=False)
    monkeypatch.delenv("ACCOUNT_A_CREDENTIALS", raising=False)

    from docspan.backends.google_docs.backend import GoogleDocsBackend
    # Isolate from a real cached OAuth token that may exist at the default
    # XDG path on the machine running the tests (_has_any_credentials()
    # checks that file's existence, not just env vars).
    cfg = GoogleDocsConfig(token_path=str(tmp_path / "no_such_token.json"))
    backend = GoogleDocsBackend(cfg)
    with pytest.raises(ValueError, match="Missing Google Docs credentials"):
        backend.validate_config()


def test_google_docs_validate_config_passes_with_credentials_path() -> None:
    from docspan.backends.google_docs.backend import GoogleDocsBackend
    cfg = GoogleDocsConfig(credentials_path="/path/to/creds.json")
    GoogleDocsBackend(cfg).validate_config()  # must not raise


def test_google_docs_validate_config_passes_with_env_var_path(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("ACCOUNT_A_CREDENTIALS_PATH", "/env/path/to/creds.json")
    monkeypatch.delenv("ACCOUNT_A_CREDENTIALS", raising=False)

    from docspan.backends.google_docs.backend import GoogleDocsBackend
    GoogleDocsBackend(GoogleDocsConfig()).validate_config()  # must not raise


def test_google_docs_validate_config_passes_with_env_var_json(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.delenv("ACCOUNT_A_CREDENTIALS_PATH", raising=False)
    monkeypatch.setenv("ACCOUNT_A_CREDENTIALS", '{"type": "service_account"}')

    from docspan.backends.google_docs.backend import GoogleDocsBackend
    GoogleDocsBackend(GoogleDocsConfig()).validate_config()  # must not raise


# ─────────────────────────────────────────────────────────────────────────────
# Declarative creation: create / tab_in
# ─────────────────────────────────────────────────────────────────────────────

def _gd(local: str, **kw) -> Mapping:  # type: ignore[no-untyped-def]
    return Mapping(local=local, backend="google_docs", **kw)


def test_create_mapping_without_remote_id_loads() -> None:
    cfg = MarkgateConfig(mappings=[_gd("a.md", create=True, title="T")])
    assert cfg.mappings[0].remote_id is None and cfg.mappings[0].create


def test_create_true_with_remote_id_is_accepted() -> None:
    cfg = MarkgateConfig(mappings=[_gd("a.md", create=True, remote_id="doc1")])
    assert cfg.mappings[0].remote_id == "doc1"


def test_tab_in_unknown_target_rejected() -> None:
    with pytest.raises(ValueError, match="does not match"):
        MarkgateConfig(mappings=[_gd("b.md", create=True, tab_in="missing.md")])


def test_tab_in_on_non_google_docs_backend_rejected() -> None:
    with pytest.raises(ValueError, match="requires backend google_docs"):
        Mapping(local="b.md", backend="confluence", tab_in="a.md")


def test_tab_in_cycle_names_all_members() -> None:
    with pytest.raises(ValueError) as exc:
        MarkgateConfig(mappings=[
            _gd("a.md", tab_in="c.md"), _gd("b.md", tab_in="a.md"), _gd("c.md", tab_in="b.md"),
        ])
    msg = str(exc.value)
    assert all(name in msg for name in ("a.md", "b.md", "c.md"))


def test_tab_in_target_on_non_google_docs_backend_rejected() -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="must use backend google_docs"):
        MarkgateConfig(mappings=[
            Mapping(local="a.md", backend="confluence"), _gd("b.md", tab_in="a.md"),
        ])


def _gdoc(local: str, tab_id: "str | None" = None, remote_id: str = "doc1") -> Mapping:
    return Mapping(local=local, backend="google_docs", remote_id=remote_id, tab_id=tab_id)


def test_shared_remote_id_without_tab_id_is_rejected() -> None:
    """#192: a tab-less mapping on a shared Doc would silently target the first tab."""
    with pytest.raises(ValueError, match=r"docspan\.yaml") as exc:
        MarkgateConfig(mappings=[_gdoc("a.md"), _gdoc("b.md", tab_id="t.2")])
    assert "'a.md'" in str(exc.value)
    assert "markgate.yaml" not in str(exc.value)


def test_shared_remote_id_with_tab_ids_is_accepted() -> None:
    MarkgateConfig(mappings=[_gdoc("a.md", "t.1"), _gdoc("b.md", "t.2")])


def test_unshared_or_uncreated_mappings_without_tab_id_are_accepted() -> None:
    MarkgateConfig(mappings=[
        _gdoc("a.md"),
        _gdoc("b.md", remote_id="doc2"),
        Mapping(local="c.md", backend="google_docs"),
        Mapping(local="d.md", backend="google_docs"),
    ])
