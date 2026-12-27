"""Texts and icons are complete in every language."""

from __future__ import annotations

import json
from pathlib import Path
import re

import pytest

INTEGRATION = Path(__file__).parent.parent / "custom_components" / "toniebox"
STRINGS = json.loads((INTEGRATION / "strings.json").read_text())


def _flat(node: dict, path: tuple[str, ...] = ()) -> dict[tuple[str, ...], str]:
    """Return every text with its path."""
    texts: dict[tuple[str, ...], str] = {}
    for key, value in node.items():
        if isinstance(value, dict):
            texts.update(_flat(value, (*path, key)))
        else:
            texts[(*path, key)] = value
    return texts


@pytest.mark.parametrize("language", ["en", "de", "es", "fr", "it"])
def test_languages(language: str) -> None:
    """Every language has the same texts with the same placeholders."""
    own = _flat(json.loads((INTEGRATION / "translations" / f"{language}.json").read_text()))
    source = _flat(STRINGS)
    assert own.keys() == source.keys()
    for path, text in source.items():
        assert own[path].strip()
        assert sorted(re.findall(r"{\w+}", own[path])) == sorted(re.findall(r"{\w+}", text)), path
    if language == "en":
        assert own == source


def test_icons_belong_to_texts() -> None:
    """An icon with a mistyped key would never be shown."""
    icons = json.loads((INTEGRATION / "icons.json").read_text())
    for domain, entities in icons["entity"].items():
        assert entities.keys() <= STRINGS["entity"][domain].keys() | {"_"}, domain
    assert icons["services"].keys() == STRINGS["services"].keys()
