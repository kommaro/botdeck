"""Bot-code token provider precedence and safety tests."""

from __future__ import annotations

import logging
import types
from types import SimpleNamespace

import pytest

import core.security as security

from core.bot_token import resolve_bot_token


def _logger() -> logging.Logger:
    return logging.getLogger("bot-token-test")


def test_provider_precedence() -> None:
    module = types.ModuleType("provider_bot")
    module.BOTDECK_TOKEN_PROVIDER = lambda: "explicit-token"
    module.get_token = lambda: "module-get"
    module.load_token = lambda: "module-load"
    module.config = SimpleNamespace(load_token=lambda: "config-token")

    first = resolve_bot_token(module, _logger())
    assert first is not None
    assert first.token == "explicit-token"
    assert first.source == "BOTDECK_TOKEN_PROVIDER"

    del module.BOTDECK_TOKEN_PROVIDER
    second = resolve_bot_token(module, _logger())
    assert second is not None and second.token == "module-get"
    assert second.source == "get_token()"

    del module.get_token
    third = resolve_bot_token(module, _logger())
    assert third is not None and third.token == "module-load"
    assert third.source == "load_token()"

    del module.load_token
    fourth = resolve_bot_token(module, _logger())
    assert fourth is not None and fourth.token == "config-token"
    assert fourth.source == "config.load_token()"


def test_skips_provider_that_requires_arguments(caplog: pytest.LogCaptureFixture) -> None:
    module = types.ModuleType("argument_bot")

    def get_token(required: str) -> str:
        return required

    module.get_token = get_token
    module.load_token = lambda: "fallback-token"

    with caplog.at_level(logging.WARNING, logger="bot-token-test"):
        result = resolve_bot_token(module, _logger())

    assert result is not None and result.token == "fallback-token"
    assert "must not require arguments" in caplog.text


def test_provider_exception_is_masked(caplog: pytest.LogCaptureFixture) -> None:
    secret = "tok-provider-secret-123"
    before = set(security._SECRETS)
    security.register_secret(secret)
    module = types.ModuleType("failing_bot")

    def get_token() -> str:
        raise RuntimeError(f"cannot read {secret}")

    module.get_token = get_token

    try:
        with caplog.at_level(logging.WARNING, logger="bot-token-test"):
            result = resolve_bot_token(module, _logger())
    finally:
        security._SECRETS.clear()
        security._SECRETS.update(before)

    assert result is None
    assert secret not in caplog.text
    assert "failed:" in caplog.text


def test_async_provider_is_rejected_and_closed(
    caplog: pytest.LogCaptureFixture,
) -> None:
    module = types.ModuleType("async_bot")

    async def get_token() -> str:
        return "never-used"

    module.get_token = get_token
    module.load_token = lambda: "sync-token"

    with caplog.at_level(logging.WARNING, logger="bot-token-test"):
        result = resolve_bot_token(module, _logger())

    assert result is not None and result.token == "sync-token"
    assert "returned an awaitable" in caplog.text


def test_accepts_bytes_and_ignores_empty_values() -> None:
    module = types.ModuleType("bytes_bot")
    module.get_token = lambda: b"  bytes-token  "
    module.load_token = lambda: "fallback"
    result = resolve_bot_token(module, _logger())
    assert result is not None and result.token == "bytes-token"

    module.get_token = lambda: "   "
    result = resolve_bot_token(module, _logger())
    assert result is not None and result.token == "fallback"


def test_non_string_value_is_skipped_with_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    module = types.ModuleType("wrong_type_bot")
    module.get_token = lambda: 12345
    module.load_token = lambda: "fallback"

    with caplog.at_level(logging.WARNING, logger="bot-token-test"):
        result = resolve_bot_token(module, _logger())

    assert result is not None and result.token == "fallback"
    assert "unusable value of type int" in caplog.text
    assert "12345" not in caplog.text


def test_missing_module_or_providers_returns_none() -> None:
    assert resolve_bot_token(None, _logger()) is None
    assert resolve_bot_token(types.ModuleType("empty_bot"), _logger()) is None
