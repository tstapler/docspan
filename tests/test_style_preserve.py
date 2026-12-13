"""Safety property of style_preserve: a real remote edit is never classified as style."""

from __future__ import annotations

import pytest

from docspan.core.style_preserve import preserve_local_style, same_rendering

STYLE_ONLY = [
    ("See [g][1].\n\n[1]: docs/g.md\n", "See [g](docs/g.md).\n"),
    ("|a|b|\n|---|---|\n|1|2|\n", "| a | b |\n| --- | --- |\n| 1 | 2 |\n"),
    ("1. one\n2. two\n", "- one\n\n- two\n"),
]

# Pairs that differ in rendering, taken from reviews of the first two versions.
REAL_EDITS = [
    ("a\n\nb\n", "a\nb\n"),
    ("- a\n\nb\n", "- a\nb\n"),
    ("[a][id]\n\n[id]: http://first\n[id]: http://second\n", "[a](http://second)\n"),
    ("[id]: http://x\n\n[a][id]\n\nold\n", "[a](http://x)\n\nnew\n"),
    ("- item\n\n    ```\n    * a\n    ```\n", "- item\n\n    ```\n    - a\n    ```\n"),
    ("- item\n\n    ```\n    a\n\n    b\n    ```\n", "- item\n\n    ```\n    a\n    b\n    ```\n"),
    ("foo\n[id]: http://x\n\n[a][id]\n", "foo\n\n[a](http://x)\n"),
    ("    [a][id]\n\n[id]: http://x\n", "    [a](http://x)\n"),
    ("    a\n\n\n    b\n", "    a\n\n    b\n"),
    ("- item\n\n  | a | b |\n  |---|---|\n", "- item\n\n| a | b |\n|---|---|\n"),
    ("* * *\n", "- * *\n"),
    ("Intro\n\n2023. Revenue grew.\n", "Intro\n\n2024. Revenue grew.\n"),
    ("a\nb\n", "a  \nb\n"),
    ("<pre>\n<b>a</b>\n\n<b>b</b>\n</pre>\n", "<pre>\n<b>a</b>\n<b>b</b>\n</pre>\n"),
    ("~~~\n", "~~~\n\n"),
    ("<pre>\n<div>\n\n<b>x</b>\n</pre>\n", "<pre>\n<div>\n<b>x</b>\n</pre>\n"),
    ("<pre>\n\n\n<b>a</b>\n</pre>\n", "<pre>\n<b>a</b>\n</pre>\n"),
    ("- <pre>\n  <b>x</b>\n  </pre>\n", "- <pre>\n\n  <b>x</b>\n  </pre>\n"),
]


@pytest.mark.parametrize(("local", "remote"), STYLE_ONLY)
def test_style_only_difference_keeps_local_text(local: str, remote: str) -> None:
    assert preserve_local_style(local, remote) == local


@pytest.mark.parametrize(("local", "remote"), REAL_EDITS)
def test_real_edit_never_hidden(local: str, remote: str) -> None:
    """The render gate, not the line heuristics, is what protects these; see the module docstring."""
    assert not same_rendering(local, remote), "fixture must be a rendering difference"
    result = preserve_local_style(local, remote)
    assert result != local
    assert same_rendering(result, remote)


def test_unrenderable_text_falls_back_to_remote(monkeypatch: pytest.MonkeyPatch) -> None:
    from docspan.core import style_preserve

    def boom(_: str) -> str:
        raise RuntimeError("renderer failed")

    monkeypatch.setattr(style_preserve, "_markdown", boom)

    assert preserve_local_style("See [g][1].\n\n[1]: x\n", "See [g](x).\n") == "See [g](x).\n"
