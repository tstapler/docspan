"""Detect and back up a local mermaid fence that a pull replaced with an empty image (#155)."""

from __future__ import annotations

import difflib
import itertools
import os
import re
import time
from typing import List, Optional

from docspan.core.paths import ORIG_SUFFIX

_MERMAID_FENCE = re.compile(r"^[ \t]*(?:`{3,}|~{3,})[ \t]*mermaid\b", re.MULTILINE)
_EMPTY_SRC_IMAGE = re.compile(r"!\[[^\]]*\]\(\)")


def read_exact(path: str) -> str:
    """File text with newlines untouched; "" when unreadable."""
    try:
        with open(path, encoding="utf-8", newline="") as fh:
            return fh.read()
    except (OSError, UnicodeDecodeError):
        return ""


def fence_replaced_by_empty_image(pre_pull: str, pulled: str) -> bool:
    """True when the pulled text has fewer mermaid fences than before and an empty-src image.

    Heuristic: a fence deleted in the Doc plus an unrelated empty image also matches.
    """
    return (
        len(_MERMAID_FENCE.findall(pre_pull)) > len(_MERMAID_FENCE.findall(pulled))
        and _EMPTY_SRC_IMAGE.search(pulled) is not None
    )


def remote_replaced_fence(base: str, theirs: str) -> bool:
    """False when the Doc itself deleted a fence (in `base`, gone from `theirs`) with no
    empty image in its place; True when it swapped one for an empty image, or `base` is unknown.
    """
    if not base:
        return True
    base_lines = base.splitlines()
    theirs_lines = theirs.splitlines()
    matcher = difflib.SequenceMatcher(None, base_lines, theirs_lines, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag != "replace":
            continue
        if _MERMAID_FENCE.search("\n".join(base_lines[i1:i2])) and _EMPTY_SRC_IMAGE.search(
            "\n".join(theirs_lines[j1:j2])
        ):
            return True
    return False


def backup_pre_pull(path: str, content: str) -> Optional[str]:
    """Write `content` byte-exact to `<path>.orig`, or a unique sibling if that holds
    other content. Returns the backup path, or None if it could not be written."""
    backup = path + ORIG_SUFFIX
    try:
        if os.path.exists(backup) and read_exact(backup) != content:
            stamp = time.strftime("%Y%m%dT%H%M%S")
            for n in itertools.count():
                backup = f"{path}{ORIG_SUFFIX}.{stamp}.{n}"
                if not os.path.exists(backup):
                    break
        with open(backup, "w", encoding="utf-8", newline="") as fh:
            fh.write(content)
    except OSError:
        return None
    return backup


def describe_lost_fence(
    ids: List[str], location: str, backup: Optional[str], backup_attempted: bool = True
) -> str:
    named = ", ".join(ids) if ids else "unknown id"
    git_hint = f"restore the fence from git history (`git checkout -- {location}`)"
    if backup:
        restore = f"the pre-pull file is saved at {backup}; copy the fence back from it"
    elif backup_attempted:
        restore = f"no backup could be written, so {git_hint}"
    else:
        restore = git_hint
    return (
        f"⚠ pulled image(s) with no contentUri as `![]()` in {location} (Doc image id: "
        f"{named}); a local mermaid fence there is gone from the pulled file. To restore: {restore}"
    )
