from __future__ import annotations

from typing import TYPE_CHECKING

from variant_repack.commands.build import format_dict
from variant_repack.config import Metadata

if TYPE_CHECKING:
    import pathlib


def test_format_dict(tmp_path: pathlib.Path) -> None:
    input_dict = {"b": 2, "a": 1.23, "c": "x"}
    formatted = format_dict(input_dict, prefix="", postfix=";")
    assert formatted.splitlines() == [
        "- a: 1.2;",
        "- b: 2;",
        "- c: x;",
    ]


def test_replacement_name_uses_normalized_spelling_and_precedence():
    options = Metadata(normalize_package_name=True)
    assert options.replacement_name("Mixed.Name-Cu12", {}) == "mixed-name"
    assert (
        options.replacement_name("Mixed.Name-Cu12", {"mixed-name-cu12": "mapped"})
        == "mapped"
    )
    assert (
        Metadata(rename_package_to="explicit").replacement_name("A", {"a": "other"})
        == "explicit"
    )
    assert Metadata().replacement_name("Mixed.Name-Cu12", {}) is None
