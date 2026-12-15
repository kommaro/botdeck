"""Secret masking helpers.

The application never writes bot tokens to logs. Tokens are registered when a
configuration is loaded/spawned and every log formatter passes text through
mask_text.
"""

from __future__ import annotations

import re
from typing import Iterable

_SECRETS: set[str] = set()

# Telegram Bot API tokens and common Discord bot token shapes. The patterns
# are intentionally conservative so that ordinary identifiers are not masked.
_TOKEN_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b\d{7,12}:[A-Za-z0-9_-]{30,}\b"),
    re.compile(r"\b(?:mfa\.[A-Za-z0-9_-]{20,}|[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{20,})\b"),
)


def register_secret(value: str | None) -> None:
    """Remember a secret so that it can be removed from future log records."""

    if not value:
        return
    value = str(value).strip()
    if len(value) >= 6:
        _SECRETS.add(value)


def register_secrets(values: Iterable[str | None]) -> None:
    """Register several secrets at once."""

    for value in values:
        register_secret(value)


def mask_value(value: str | None) -> str:
    """Return a short, non-reversible representation of a secret."""

    if not value:
        return ""
    value = str(value)
    if len(value) <= 8:
        return "*" * len(value)
    return f"{value[:4]}...{value[-4:]}"


def mask_text(text: object) -> str:
    """Mask registered secrets and likely token shapes in arbitrary text."""

    result = str(text)
    # Longest first prevents a shorter secret from being replaced inside a
    # longer one and leaving a recognisable suffix behind.
    for secret in sorted(_SECRETS, key=len, reverse=True):
        if secret and secret in result:
            result = result.replace(secret, mask_value(secret))
    for pattern in _TOKEN_PATTERNS:
        result = pattern.sub(lambda match: mask_value(match.group(0)), result)
    return result


def clear_secrets() -> None:
    """Clear the process-local registry (used by tests)."""

    _SECRETS.clear()
