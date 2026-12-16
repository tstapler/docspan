"""remote_replaced_fence: only a fence the Doc swapped for an empty image counts as lost."""
from __future__ import annotations

from docspan.core.fence_loss import remote_replaced_fence

FENCE = "```mermaid\ngraph TD\n  A-->B\n```\n"


def test_fence_swapped_for_an_empty_image_in_place_is_a_loss() -> None:
    assert remote_replaced_fence(f"intro\n\n{FENCE}\nouter\n", "intro\n\n![]()\n\nouter\n") is True


def test_unknown_base_cannot_rule_out_a_loss() -> None:
    assert remote_replaced_fence("", "![]()\n") is True


def test_fence_deleted_and_an_empty_image_added_elsewhere_is_not_reported() -> None:
    """Documented limitation: separate delete and insert opcodes are not linked."""
    base = f"intro\n\n{FENCE}\nf1\n\nf2\n\nf3\n\nf4\n"
    theirs = "intro\n\nf1\n\nf2\n\nf3\n\nf4\n\n![]()\n"
    assert remote_replaced_fence(base, theirs) is False


def test_fence_replaced_by_text_beside_an_unrelated_empty_image_is_not_a_loss() -> None:
    base = f"{FENCE}![]()\n"
    theirs = "some prose\n![]()\n"
    assert remote_replaced_fence(base, theirs) is False
