"""Read a bot token from the imported bot code.

A bot configured with token_source = "bot" lets its own code supply the
credential instead of BotDeck's per-bot token field.  The worker imports the
entry module first and then asks this module for a token.  Supported providers,
in order:

* BOTDECK_TOKEN_PROVIDER -- an explicit callable, recommended;
* get_token() or load_token() in the entry module;
* get_token() or load_token() on the entry module's config object.

Providers must be synchronous and take no required arguments.  BotDeck never
logs the returned value and never guesses a token file name: a plain token.txt
is only read if the bot's own loader reads it.
"""

from __future__ import annotations

import inspect
import logging
from collections.abc import Iterator
from dataclasses import dataclass
from types import ModuleType
from typing import Any, Callable

from .security import mask_text

LOGGER = logging.getLogger(__name__)

_PROVIDER_NAMES = ("get_token", "load_token")


@dataclass(frozen=True)
class TokenResolution:
    """A token obtained from imported bot code and the provider that returned it."""

    token: str
    source: str


def _accepts_no_arguments(provider: Callable[..., Any]) -> bool:
    try:
        signature = inspect.signature(provider)
    except (TypeError, ValueError):
        # Some builtins/C callables have no introspectable signature.  Calling
        # them is the only way to find out, and TypeErrors are handled below.
        return True
    for parameter in signature.parameters.values():
        if parameter.kind in {
            inspect.Parameter.POSITIONAL_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            inspect.Parameter.KEYWORD_ONLY,
        } and parameter.default is inspect.Parameter.empty:
            return False
    return True


def _coerce_token(value: Any) -> str:
    if isinstance(value, bytes):
        try:
            value = value.decode("utf-8")
        except UnicodeDecodeError:
            return ""
    if not isinstance(value, str):
        return ""
    return value.strip()


def _iter_providers(module: Any, logger: logging.Logger) -> Iterator[tuple[Any, str]]:
    if module is None:
        return
    explicit = getattr(module, "BOTDECK_TOKEN_PROVIDER", None)
    if explicit is not None:
        if callable(explicit):
            yield explicit, "BOTDECK_TOKEN_PROVIDER"
        else:
            logger.warning(
                "BOTDECK_TOKEN_PROVIDER in %s is not callable; ignoring it",
                getattr(module, "__name__", module),
            )
    for name in _PROVIDER_NAMES:
        provider = getattr(module, name, None)
        if callable(provider):
            yield provider, f"{name}()"
    config_object = getattr(module, "config", None)
    if config_object is None:
        return
    for name in _PROVIDER_NAMES:
        provider = getattr(config_object, name, None)
        if callable(provider):
            yield provider, f"config.{name}()"


def resolve_bot_token(
    module: ModuleType | Any,
    logger: logging.Logger | None = None,
) -> TokenResolution | None:
    """Return the first non-empty token exposed by imported bot code.

    Provider failures are logged without the token value and do not prevent
    later providers from being tried.  None means the bot did not expose a
    usable token; the caller decides whether that is an error.
    """

    log = logger or LOGGER
    seen: set[int] = set()
    for provider, source in _iter_providers(module, log):
        marker = id(provider)
        if marker in seen:
            continue
        seen.add(marker)
        if not _accepts_no_arguments(provider):
            log.warning(
                "Token provider %s must not require arguments; skipping it", source
            )
            continue
        try:
            value = provider()
        except Exception as exc:
            log.warning(
                "Token provider %s failed: %s", source, mask_text(str(exc))
            )
            continue
        if inspect.isawaitable(value):
            # An async provider cannot be awaited here without hijacking the
            # bot's event loop.  Close a coroutine to avoid a pending warning.
            close = getattr(value, "close", None)
            if callable(close):
                close()
            log.warning(
                "Token provider %s returned an awaitable; use a synchronous provider",
                source,
            )
            continue
        token = _coerce_token(value)
        if not token:
            if value is None or (
                isinstance(value, (str, bytes)) and not value.strip()
            ):
                continue
            log.warning(
                "Token provider %s returned an unusable value of type %s; "
                "expected a non-empty string",
                source,
                type(value).__name__,
            )
            continue
        log.info("Bot token was provided by %s", source)
        return TokenResolution(token=token, source=source)
    return None
