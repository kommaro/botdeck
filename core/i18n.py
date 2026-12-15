"""Small dependency-free translation catalog loader."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

LOGGER = logging.getLogger(__name__)


class Translator:
    """Load flat JSON dictionaries and translate keys with str.format.

    Missing keys fall back to English and then to the key itself, which keeps
    the UI usable while a catalogue is being extended.
    """

    def __init__(self, locale_dir: str | Path, language: str = "ru") -> None:
        self.locale_dir = Path(locale_dir)
        self._catalogs: dict[str, dict[str, str]] = {}
        self._language = "en"
        self._load_catalogs()
        self.set_language(language)

    @property
    def language(self) -> str:
        return self._language

    @property
    def available_languages(self) -> dict[str, str]:
        return {"ru": "Русский", "en": "English"}

    def _load_catalogs(self) -> None:
        for language in ("ru", "en"):
            path = self.locale_dir / f"{language}.json"
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(data, dict):
                    raise ValueError("catalogue must be a JSON object")
                self._catalogs[language] = {
                    str(key): str(value) for key, value in data.items()
                }
            except (OSError, ValueError, json.JSONDecodeError) as exc:
                LOGGER.warning("Could not load translation catalogue %s: %s", path, exc)
                self._catalogs[language] = {}

    def set_language(self, language: str) -> str:
        """Select a language, falling back to English for unknown locales."""

        normalized = str(language or "").strip().lower()
        if normalized not in ("ru", "en"):
            normalized = "en"
        self._language = normalized
        return self._language

    def tr(self, key: str, **kwargs: Any) -> str:
        template = (
            self._catalogs.get(self._language, {}).get(key)
            or self._catalogs.get("en", {}).get(key)
            or key
        )
        if not kwargs:
            return template
        try:
            return template.format(**kwargs)
        except (KeyError, ValueError):
            LOGGER.debug("Bad translation placeholders for %s", key)
            return template

    __call__ = tr
