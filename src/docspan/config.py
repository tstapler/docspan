"""markgate.yaml loader and config model."""

from __future__ import annotations

import logging
import os
import pathlib
import tempfile
from typing import Literal, Optional

import yaml
from pydantic import BaseModel, model_validator
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap

logger = logging.getLogger(__name__)

CONFIG_FILENAME = "markgate.yaml"
# Alternate config filename, matching the project's own name (docspan). Checked
# in the cwd whenever CONFIG_FILENAME isn't present there, so a project can
# rename markgate.yaml -> docspan.yaml at its own pace instead of a flag-day
# migration -- both names are otherwise handled identically.
ALT_CONFIG_FILENAME = "docspan.yaml"


def _resolve_config_path(path: Optional[str]) -> pathlib.Path:
    """Resolve which config file `load_config`/`config_mtime`/`save_config` use.

    An explicit `path` always wins verbatim, even when it doesn't exist yet —
    callers like `docspan map` rely on being able to point at a config file
    that will be created on first save. Otherwise: CONFIG_FILENAME
    (markgate.yaml) if it exists in the cwd, else ALT_CONFIG_FILENAME
    (docspan.yaml) if *that* exists, else CONFIG_FILENAME as the default for
    a brand-new project (unchanged from before ALT_CONFIG_FILENAME existed).

    If *both* files exist, markgate.yaml wins and a warning is logged —
    silently ignoring one of two present config files (e.g. a stale
    markgate.yaml left over from a docspan.yaml migration) would otherwise
    discard edits with no signal at all.
    """
    if path:
        return pathlib.Path(path)
    default = pathlib.Path(CONFIG_FILENAME)
    alt = pathlib.Path(ALT_CONFIG_FILENAME)
    if default.exists():
        if alt.exists():
            logger.warning(
                "Both %s and %s exist in %s — using %s. Remove the unused one "
                "to avoid confusion about which config is active.",
                CONFIG_FILENAME, ALT_CONFIG_FILENAME, pathlib.Path.cwd(), CONFIG_FILENAME,
            )
        return default
    if alt.exists():
        return alt
    return default

# Round-trip YAML: preserves comments/formatting across load→mutate→save so
# save_config() doesn't have to blow away a hand-annotated markgate.yaml just
# to persist one changed field (e.g. a newly-created remote_id).
_ryaml = YAML()
_ryaml.indent(mapping=2, sequence=4, offset=2)
_ryaml.preserve_quotes = True


def _merge_into(raw: object, new: object) -> object:
    """Recursively apply ``new`` onto ``raw`` in place, preserving ``raw``'s
    comments/order for keys and list items that are unchanged."""
    if isinstance(new, dict):
        if not isinstance(raw, dict):
            return new
        for key in list(raw.keys()):
            if key not in new:
                del raw[key]
        for key, value in new.items():
            raw[key] = _merge_into(raw[key], value) if key in raw else value
        return raw
    if isinstance(new, list):
        if not isinstance(raw, list):
            return new
        for i, value in enumerate(new):
            if i < len(raw):
                raw[i] = _merge_into(raw[i], value)
            else:
                raw.append(value)
        del raw[len(new):]
        return raw
    return new


class ConfigConflictError(Exception):
    """Raised when markgate.yaml changed on disk since it was loaded."""


class GoogleDocsConfig(BaseModel):
    # Service-account auth (app / non-user).
    credentials_path: Optional[str] = None
    # Per-user OAuth auth: path to an OAuth client secret JSON (Desktop app).
    oauth_client_secret_path: Optional[str] = None
    # Where the cached OAuth user token is stored/refreshed.
    # None → XDG default ($XDG_CONFIG_HOME/docspan/google_token.json), kept out of the repo.
    token_path: Optional[str] = None
    # On pull, also write a {file}.comments.md sidecar of the doc's comments.
    pull_comments: bool = True


class ConfluenceConfig(BaseModel):
    base_url: Optional[str] = None
    username: Optional[str] = None
    api_token: Optional[str] = None
    space_key: Optional[str] = None


class BackendsConfig(BaseModel):
    google_docs: Optional[GoogleDocsConfig] = None
    confluence: Optional[ConfluenceConfig] = None


_VALID_SPLIT_LEVELS = {f"HEADING_{i}" for i in range(1, 7)}

# Registered backend names that do NOT support sectioned sync (no
# push_sectioned/pull_sectioned implementation) — currently only
# "confluence"; "google_docs" is the sole sectioned-capable backend.
# Deliberately a blocklist of *known* backend names, not an allowlist:
# test doubles construct Mapping with arbitrary backend names (e.g. "fake")
# that are never registered in docspan.backends.BACKENDS, and those must
# stay unaffected. Kept as a plain set here rather than sourced from
# docspan.backends.BACKENDS: confluence/backend.py already imports from
# this module at load time, so importing the backend registry back into
# config.py would be circular.
_SECTIONED_UNSUPPORTED_BACKENDS = {"confluence"}


class Mapping(BaseModel):
    local: str       # relative path to local markdown file
    backend: str     # "google_docs" or "confluence"
    # Google Doc ID or Confluence page ID. None means "not yet created" —
    # push treats this as a request to create the remote doc (interactively only).
    remote_id: Optional[str] = None
    direction: Literal["push", "pull", "both"] = "both"
    # Google Docs tab id (e.g. "t.moqlkhpwn82e") to target on a multi-tab doc.
    # None (default) targets the doc's first/default tab — preserves pre-tabs
    # behavior. Ignored by backends that don't support tabs (e.g. Confluence).
    tab_id: Optional[str] = None
    # Which pull code path to use for google_docs. "auto" (default) preserves
    # today's behavior: tab_id decides (None -> Drive HTML export, set ->
    # tab-scoped structural render). "structural" forces the tab-scoped
    # structural render even with tab_id=None, targeting the doc's first/
    # default tab via resolve_document_tab(doc, None) same as "auto" would
    # for tab selection, but through the cleaner renderer instead of Drive's
    # lossy HTML export. Ignored by backends that don't have two pull paths
    # (e.g. Confluence).
    pull_strategy: Literal["auto", "structural"] = "auto"
    # Sectioned sync (gdocs-sectioned-sync): when True, `local` names a
    # directory of `NN-slug.md` section files + `_manifest.yaml` instead of a
    # single markdown file. Requires `split_level` to be set (see validator
    # below). Default False/absent preserves today's single-file behavior
    # completely unchanged.
    sectioned: bool = False
    # Heading style at which a sectioned pull partitions the document into
    # sections (e.g. "HEADING_1"). Only meaningful when `sectioned` is True.
    split_level: Optional[str] = None
    # Google Docs "pageless" format toggle (documentStyle.documentFormat.
    # documentMode = PAGELESS vs PAGES). None (default) leaves the doc's
    # current mode untouched — docspan never sets this unless asked.
    # Reconciled against the live document on every push, the same way
    # content is. Ignored by backends that have no such notion (e.g.
    # Confluence).
    pageless: Optional[bool] = None
    # Declarative creation: `push` creates the remote doc (or tab, with
    # `tab_in`) for a mapping with no remote_id, then writes the IDs back.
    create: bool = False
    # `local` of another google_docs mapping whose doc gets a new tab for
    # this file. Implies creation when remote_id is unset.
    tab_in: Optional[str] = None
    # Title for the created doc/tab; default is the file's first H1 / basename.
    title: Optional[str] = None

    @model_validator(mode="after")
    def _validate_sectioned_split_level(self) -> "Mapping":
        """Enforce sectioned <-> split_level coupling at load time.

        A silently-ignored `split_level` (set but `sectioned` false/absent) is
        indistinguishable from a typo (e.g. `sectioned` misspelled) to the
        user, so both directions of the mismatch are rejected here rather
        than surfacing confusingly deep inside pull_sectioned/split_nodes.
        """
        if self.split_level is not None and self.split_level not in _VALID_SPLIT_LEVELS:
            raise ValueError(
                f"mapping {self.local!r}: split_level {self.split_level!r} is invalid; "
                f"must be one of HEADING_1..HEADING_6"
            )
        if self.sectioned and self.split_level is None:
            raise ValueError(
                f"mapping {self.local!r}: sectioned mappings require split_level"
            )
        if not self.sectioned and self.split_level is not None:
            raise ValueError(
                f"mapping {self.local!r}: split_level requires sectioned: true"
            )
        if self.sectioned and self.backend in _SECTIONED_UNSUPPORTED_BACKENDS:
            raise ValueError(
                f"mapping {self.local!r}: backend {self.backend!r} does not support "
                "sectioned sync; either set sectioned: false or switch to a backend "
                "that supports it (e.g. google_docs)"
            )
        if self.tab_in is not None and self.backend != "google_docs":
            raise ValueError(
                f"mapping {self.local!r}: tab_in requires backend google_docs "
                f"(got {self.backend!r})"
            )
        return self


def find_tab_in_cycle(mappings: "list[Mapping]") -> Optional[list[str]]:
    """Return the `local` paths of one tab_in cycle, or None if there is none."""
    parent = {m.local: m.tab_in for m in mappings if m.tab_in}
    for start in parent:
        seen: list[str] = []
        node: Optional[str] = start
        while node is not None and node not in seen:
            seen.append(node)
            node = parent.get(node)
        if node is not None:
            return seen[seen.index(node):]
    return None


class MarkgateConfig(BaseModel):
    backends: BackendsConfig = BackendsConfig()
    mappings: list[Mapping] = []

    @model_validator(mode="after")
    def _validate_tab_in(self) -> "MarkgateConfig":
        by_local = {m.local: m for m in self.mappings}
        for m in self.mappings:
            if m.tab_in is None:
                continue
            target = by_local.get(m.tab_in)
            if target is None:
                raise ValueError(
                    f"mapping {m.local!r}: tab_in {m.tab_in!r} does not match the "
                    "`local` of any mapping in this config"
                )
            if target.backend != "google_docs":
                raise ValueError(
                    f"mapping {m.local!r}: tab_in target {m.tab_in!r} must use backend "
                    f"google_docs, not {target.backend!r}"
                )
        cycle = find_tab_in_cycle(self.mappings)
        if cycle:
            raise ValueError(
                "tab_in cycle detected among mappings: " + " -> ".join(cycle + [cycle[0]])
            )
        return self

    @model_validator(mode="after")
    def _validate_shared_remote_id_has_tab_id(self) -> "MarkgateConfig":
        """A Doc shared by several mappings needs a tab_id on each, else a
        tab-less mapping silently writes to the first tab (#192)."""
        by_doc: dict[str, list[Mapping]] = {}
        for m in self.mappings:
            if m.backend == "google_docs" and m.remote_id:
                by_doc.setdefault(m.remote_id, []).append(m)
        for remote_id, group in by_doc.items():
            missing = [m.local for m in group if m.tab_id is None]
            if len(group) > 1 and missing:
                raise ValueError(
                    f"remote_id {remote_id!r} is shared by {len(group)} mappings, but "
                    f"{', '.join(repr(f) for f in missing)} has no tab_id and would "
                    "default to the first tab. Set 'tab_id' on every mapping that "
                    "shares this Doc in docspan.yaml."
                )
        return self


def load_config(path: Optional[str] = None) -> MarkgateConfig:
    """Load markgate.yaml (or docspan.yaml), falling back to env vars for credentials."""
    config_path = _resolve_config_path(path)

    raw: dict = {}
    if config_path.exists():
        with open(config_path) as f:
            raw = yaml.safe_load(f) or {}

    # Env var overrides for Confluence (backwards compat with markdown-confluence)
    if "backends" not in raw:
        raw["backends"] = {}
    if "confluence" not in raw["backends"]:
        raw["backends"]["confluence"] = {}
    cf = raw["backends"]["confluence"]
    cf.setdefault("base_url", os.getenv("CONFLUENCE_BASE_URL"))
    cf.setdefault("username", os.getenv("ATLASSIAN_USER_NAME"))
    cf.setdefault("api_token", os.getenv("CONFLUENCE_API_TOKEN"))

    return MarkgateConfig(**raw)


def config_mtime(path: Optional[str] = None) -> Optional[float]:
    """Return the resolved config file's current mtime, or None if it doesn't exist yet."""
    config_path = _resolve_config_path(path)
    if not config_path.exists():
        return None
    return config_path.stat().st_mtime


def save_config(
    config: MarkgateConfig,
    path: Optional[str] = None,
    expected_mtime: Optional[float] = None,
) -> None:
    """Atomically write the resolved config file (temp file + os.replace).

    If ``expected_mtime`` is given, aborts with ConfigConflictError when the
    file's mtime no longer matches — i.e. it was edited since it was loaded —
    rather than silently clobbering a concurrent edit.
    """
    config_path = _resolve_config_path(path)

    if expected_mtime is not None and config_path.exists():
        current_mtime = config_path.stat().st_mtime
        if current_mtime != expected_mtime:
            raise ConfigConflictError(
                f"{config_path} was modified since it was loaded — reload and retry "
                "to avoid overwriting a concurrent edit."
            )

    new_raw = config.model_dump(exclude_none=True)

    doc: object = CommentedMap()
    if config_path.exists():
        with open(config_path) as f:
            loaded = _ryaml.load(f)
        if loaded is not None:
            doc = loaded
    doc = _merge_into(doc, new_raw)

    config_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(
        dir=str(config_path.parent), prefix=f".{config_path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w") as f:
            _ryaml.dump(doc, f)
        os.replace(tmp_path, config_path)
    except Exception:
        os.unlink(tmp_path)
        raise


# ─────────────────────────────────────────────────────────────────────────────
# Central config — registry of projects by prefix, stored under XDG config home.
# ─────────────────────────────────────────────────────────────────────────────

class ProjectEntry(BaseModel):
    markgate: str  # path to this project's markgate.yaml (may contain ~)


class CentralConfig(BaseModel):
    default_prefix: Optional[str] = None
    projects: dict[str, ProjectEntry] = {}


def load_central_config() -> CentralConfig:
    """Load the central config from $XDG_CONFIG_HOME/docspan/config.yaml (empty if absent)."""
    from docspan.core.xdg import central_config_path

    path = central_config_path()
    if not path.exists():
        return CentralConfig()
    return CentralConfig(**(yaml.safe_load(path.read_text()) or {}))


def resolve_active_project(
    prefix: Optional[str] = None,
    config_path: Optional[str] = None,
    cwd: Optional[str] = None,
) -> tuple[Optional[str], Optional[str]]:
    """
    Resolve which markgate.yaml is active and its storage prefix.

    Returns ``(markgate_path, prefix)``:
    - An explicit ``--config`` path wins → legacy mode ``(config_path, None)`` (storage stays
      beside the file, back-compat).
    - Otherwise consult the central config, selecting a prefix by precedence:
      explicit ``prefix`` → ``DOCSPAN_PREFIX`` env → cwd inside a registered project → ``default_prefix``.
    - ``(None, None)`` means "no central config match" — caller falls back to a local ./markgate.yaml.
    """
    if config_path:
        return (config_path, None)

    central = load_central_config()
    name = prefix or os.getenv("DOCSPAN_PREFIX")

    if not name:
        here = os.path.abspath(cwd or os.getcwd())
        for pname, entry in central.projects.items():
            proj_dir = os.path.dirname(os.path.abspath(os.path.expanduser(entry.markgate)))
            if here == proj_dir or here.startswith(proj_dir + os.sep):
                name = pname
                break

    if not name:
        name = central.default_prefix

    if name and name in central.projects:
        return (os.path.expanduser(central.projects[name].markgate), name)
    return (None, name)
