"""Translation catalogue shape, fallback and formatting tests."""

from __future__ import annotations

import json
from pathlib import Path

from core.i18n import Translator


def test_shipped_catalogues_have_identical_keys(project_root: Path) -> None:
    ru = json.loads((project_root / "i18n" / "ru.json").read_text(encoding="utf-8"))
    en = json.loads((project_root / "i18n" / "en.json").read_text(encoding="utf-8"))
    assert isinstance(ru, dict) and isinstance(en, dict)
    assert set(ru) == set(en)
    assert all(isinstance(value, str) for value in ru.values())
    assert all(isinstance(value, str) for value in en.values())
    for key in ("window.title", "action.add_bot", "status.running", "platform.found"):
        assert key in ru and key in en


def test_translation_and_formatting(project_root: Path) -> None:
    translator = Translator(project_root / "i18n", "ru")
    assert translator.language == "ru"
    text = translator("platform.found", count=3)
    assert "3" in text
    assert translator("does.not.exist") == "does.not.exist"
    translator.set_language("de")
    assert translator.language == "en"


def test_missing_key_falls_back_to_english(tmp_path: Path) -> None:
    (tmp_path / "en.json").write_text(
        json.dumps({"hello": "Hello {name}", "only_en": "English"}),
        encoding="utf-8",
    )
    (tmp_path / "ru.json").write_text(
        json.dumps({"hello": "Привет, {name}"}), encoding="utf-8"
    )
    translator = Translator(tmp_path, "ru")
    assert translator("hello", name="Ada") == "Привет, Ada"
    assert translator("only_en") == "English"


def test_bad_placeholder_does_not_crash(tmp_path: Path) -> None:
    (tmp_path / "en.json").write_text(json.dumps({"x": "Value {missing}"}), encoding="utf-8")
    translator = Translator(tmp_path, "en")
    assert translator("x", other=1) == "Value {missing}"


def test_broken_catalogue_is_ignored(tmp_path: Path) -> None:
    (tmp_path / "en.json").write_text("{broken", encoding="utf-8")
    (tmp_path / "ru.json").write_text(json.dumps({"x": "Икс"}), encoding="utf-8")
    translator = Translator(tmp_path, "ru")
    assert translator("x") == "Икс"
    translator.set_language("en")
    assert translator("x") == "x"
