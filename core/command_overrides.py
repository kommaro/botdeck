"""Normalisation and evaluation of per-bot command override documents.

Canonical format (version 2)::

    {
      "version": 2,
      "cogs": {"General": {"enabled": true, "commands": {"ping": false}}},
      "handlers": {"echo": true},
      "scopes": [
        {"id": "...", "cog": "General", "command": "ping",
         "guild_id": "123", "channel_id": "", "role_id": "",
         "user_id": "", "enabled": false, "note": ""}
      ],
      "chat_filters": [
        {"id": "...", "chat_id": "-100...", "enabled": false}
      ]
    }

A compact legacy document such as
{"123456": {"General": {"ping": false}}} is upgraded to scope rules by
normalize_overrides.
"""

from __future__ import annotations

import json
import os
import tempfile
import uuid
from pathlib import Path
from typing import Any, Mapping

SCOPE_KEYS = ("guild_id", "channel_id", "role_id", "user_id")
_FALSE_STRINGS = {"0", "false", "no", "off", "disabled"}


class SidecarError(RuntimeError):
    """Raised when an override file exists but cannot be read or parsed.

    A missing sidecar is not an error: bots without customised command
    settings simply have no file.  A corrupt or unreadable file must never be
    mistaken for ``no customisations yet``, otherwise saving the page would
    silently destroy the user's previous rules.
    """


def _as_bool(value: Any, default: bool = True) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() not in _FALSE_STRINGS
    return bool(value)


def _new_id() -> str:
    return uuid.uuid4().hex[:12]


def empty_overrides() -> dict[str, Any]:
    return {
        "version": 2,
        "cogs": {},
        "handlers": {},
        "scopes": [],
        "chat_filters": [],
    }


def _normalise_command_map(value: Any) -> dict[str, bool]:
    if not isinstance(value, Mapping):
        return {}
    result: dict[str, bool] = {}
    for command, enabled in value.items():
        if isinstance(enabled, Mapping):
            enabled = enabled.get("enabled", True)
        result[str(command)] = _as_bool(enabled, True)
    return result


def _normalise_scope(rule: Any) -> dict[str, Any] | None:
    if not isinstance(rule, Mapping):
        return None
    return {
        "id": str(rule.get("id") or _new_id()),
        "cog": str(rule.get("cog") or ""),
        "command": str(rule.get("command") or ""),
        "guild_id": str(rule.get("guild_id") or ""),
        "channel_id": str(rule.get("channel_id") or ""),
        "role_id": str(rule.get("role_id") or ""),
        "user_id": str(rule.get("user_id") or ""),
        "enabled": _as_bool(rule.get("enabled", False), False),
        "note": str(rule.get("note") or ""),
    }


def _normalise_chat_filter(rule: Any) -> dict[str, Any] | None:
    if not isinstance(rule, Mapping):
        return None
    return {
        "id": str(rule.get("id") or _new_id()),
        "chat_id": str(rule.get("chat_id") or ""),
        "enabled": _as_bool(rule.get("enabled", False), False),
        "note": str(rule.get("note") or ""),
    }


def _legacy_to_scopes(raw: Mapping[str, Any]) -> list[dict[str, Any]]:
    scopes: list[dict[str, Any]] = []
    for guild_id, cogs in raw.items():
        if not isinstance(cogs, Mapping):
            continue
        for cog, commands in cogs.items():
            if cog in ("cogs", "handlers", "scopes", "chat_filters", "version"):
                continue
            if isinstance(commands, Mapping):
                for command, payload in commands.items():
                    if command in ("enabled", "commands"):
                        if isinstance(payload, Mapping):
                            for nested_command, nested_value in payload.items():
                                scopes.append(
                                    {
                                        "guild_id": str(guild_id),
                                        "cog": str(cog),
                                        "command": str(nested_command),
                                        "enabled": _as_bool(nested_value, False),
                                    }
                                )
                        continue
                    if isinstance(payload, Mapping):
                        scope = {
                            "guild_id": str(guild_id),
                            "cog": str(cog),
                            "command": str(command),
                            "enabled": _as_bool(payload.get("enabled", False), False),
                        }
                        for key in SCOPE_KEYS[1:]:
                            if payload.get(key):
                                scope[key] = str(payload[key])
                        scopes.append(scope)
                    elif isinstance(payload, bool):
                        scopes.append(
                            {
                                "guild_id": str(guild_id),
                                "cog": str(cog),
                                "command": str(command),
                                "enabled": payload,
                            }
                        )
            elif isinstance(commands, bool):
                scopes.append(
                    {
                        "guild_id": str(guild_id),
                        "cog": str(cog),
                        "enabled": commands,
                    }
                )
    normalized: list[dict[str, Any]] = []
    for scope in scopes:
        item = _normalise_scope(scope)
        if item is not None:
            normalized.append(item)
    return normalized


def normalize_overrides(raw: Any) -> dict[str, Any]:
    """Return a validated copy of a canonical or legacy override document."""

    result = empty_overrides()
    if not isinstance(raw, Mapping) or not raw:
        return result

    canonical = any(
        key in raw for key in ("version", "cogs", "handlers", "scopes", "chat_filters")
    )
    if not canonical:
        result["scopes"] = _legacy_to_scopes(raw)
        return result

    cogs_raw = raw.get("cogs", {})
    if isinstance(cogs_raw, Mapping):
        for cog, payload in cogs_raw.items():
            if isinstance(payload, Mapping):
                enabled = _as_bool(payload.get("enabled", True), True)
                commands = _normalise_command_map(payload.get("commands", {}))
            else:
                enabled = _as_bool(payload, True)
                commands = {}
            result["cogs"][str(cog)] = {"enabled": enabled, "commands": commands}

    handlers_raw = raw.get("handlers", {})
    if isinstance(handlers_raw, Mapping):
        for handler, enabled in handlers_raw.items():
            if isinstance(enabled, Mapping):
                enabled = enabled.get("enabled", True)
            result["handlers"][str(handler)] = _as_bool(enabled, True)

    scopes_raw = raw.get("scopes", [])
    if isinstance(scopes_raw, list):
        for rule in scopes_raw:
            item = _normalise_scope(rule)
            if item is not None:
                result["scopes"].append(item)

    chats_raw = raw.get("chat_filters", [])
    if isinstance(chats_raw, list):
        for rule in chats_raw:
            item = _normalise_chat_filter(rule)
            if item is not None:
                result["chat_filters"].append(item)

    return result


def is_cog_enabled(overrides: Mapping[str, Any] | None, cog: str) -> bool:
    document = normalize_overrides(overrides or {})
    payload = document["cogs"].get(str(cog), {})
    return _as_bool(payload.get("enabled", True), True)


def _scope_matches(rule: Mapping[str, Any], scope: Mapping[str, Any] | None) -> bool:
    """Return True when a rule applies to a command invocation scope.

    A rule that names no guild/channel/role/user is global: it applies to
    every scope. Otherwise every identifier present in the rule must match.
    A scope may carry ``role_ids`` (an iterable of every role held by the
    caller); a role rule then matches when any of them is the configured one.
    """

    required_fields = [
        (key, str(rule.get(key) or "")) for key in SCOPE_KEYS
    ]
    required_fields = [(key, value) for key, value in required_fields if value]
    if not required_fields:
        return True
    if not scope:
        return False
    for key, value in required_fields:
        if key == "role_id" and scope.get("role_ids") is not None:
            role_ids = {str(item) for item in scope.get("role_ids") or ()}
            if value not in role_ids:
                return False
            continue
        if str(scope.get(key) or "") != value:
            return False
    return True


def is_command_enabled(
    overrides: Mapping[str, Any] | None,
    cog: str,
    command: str,
    scope: Mapping[str, Any] | None = None,
) -> bool:
    document = normalize_overrides(overrides or {})
    if not is_cog_enabled(document, cog):
        return False
    payload = document["cogs"].get(str(cog), {})
    enabled = _as_bool(payload.get("commands", {}).get(str(command), True), True)
    for rule in document["scopes"]:
        if rule.get("cog") and rule["cog"] != str(cog):
            continue
        if rule.get("command") and rule["command"] != str(command):
            continue
        if _scope_matches(rule, scope):
            enabled = _as_bool(rule.get("enabled", False), False)
    return enabled


def is_handler_enabled(
    overrides: Mapping[str, Any] | None,
    handler: str,
    chat_id: str | int | None = None,
) -> bool:
    document = normalize_overrides(overrides or {})
    enabled = _as_bool(document["handlers"].get(str(handler), True), True)
    if chat_id is None:
        return enabled
    for rule in document["chat_filters"]:
        if str(rule.get("chat_id") or "") == str(chat_id):
            enabled = _as_bool(rule.get("enabled", False), False)
    return enabled


def set_cog_enabled(
    overrides: Mapping[str, Any] | None, cog: str, enabled: bool
) -> dict[str, Any]:
    document = normalize_overrides(overrides or {})
    payload = document["cogs"].setdefault(str(cog), {"enabled": True, "commands": {}})
    payload["enabled"] = bool(enabled)
    return document


def set_command_enabled(
    overrides: Mapping[str, Any] | None, cog: str, command: str, enabled: bool
) -> dict[str, Any]:
    document = normalize_overrides(overrides or {})
    payload = document["cogs"].setdefault(str(cog), {"enabled": True, "commands": {}})
    payload.setdefault("commands", {})[str(command)] = bool(enabled)
    return document


def set_handler_enabled(
    overrides: Mapping[str, Any] | None, handler: str, enabled: bool
) -> dict[str, Any]:
    document = normalize_overrides(overrides or {})
    document["handlers"][str(handler)] = bool(enabled)
    return document


def add_scope_rule(
    overrides: Mapping[str, Any] | None,
    *,
    cog: str = "",
    command: str = "",
    guild_id: str = "",
    channel_id: str = "",
    role_id: str = "",
    user_id: str = "",
    enabled: bool = False,
    note: str = "",
) -> tuple[dict[str, Any], str]:
    document = normalize_overrides(overrides or {})
    rule = _normalise_scope(
        {
            "cog": cog,
            "command": command,
            "guild_id": guild_id,
            "channel_id": channel_id,
            "role_id": role_id,
            "user_id": user_id,
            "enabled": enabled,
            "note": note,
        }
    )
    assert rule is not None
    document["scopes"].append(rule)
    return document, rule["id"]


def remove_scope_rule(
    overrides: Mapping[str, Any] | None, rule_id: str
) -> dict[str, Any]:
    document = normalize_overrides(overrides or {})
    document["scopes"] = [
        rule for rule in document["scopes"] if rule.get("id") != str(rule_id)
    ]
    return document


def add_chat_filter(
    overrides: Mapping[str, Any] | None,
    chat_id: str,
    enabled: bool = False,
    note: str = "",
) -> tuple[dict[str, Any], str]:
    document = normalize_overrides(overrides or {})
    rule = _normalise_chat_filter(
        {"chat_id": chat_id, "enabled": enabled, "note": note}
    )
    assert rule is not None
    document["chat_filters"].append(rule)
    return document, rule["id"]


def remove_chat_filter(
    overrides: Mapping[str, Any] | None, rule_id: str
) -> dict[str, Any]:
    document = normalize_overrides(overrides or {})
    document["chat_filters"] = [
        rule for rule in document["chat_filters"] if rule.get("id") != str(rule_id)
    ]
    return document


def sidecar_path(bot_file: str | Path) -> Path:
    path = Path(bot_file)
    return path.with_suffix(".overrides.json")


def save_sidecar(bot_file: str | Path, overrides: Mapping[str, Any]) -> Path:
    """Mirror overrides into a JSON file next to the bot module."""

    path = sidecar_path(bot_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(
        normalize_overrides(overrides), ensure_ascii=False, indent=2
    ) + "\n"
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    temporary_path = Path(temporary)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary_path, 0o600)
        os.replace(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)
    return path


def load_sidecar(bot_file: str | Path) -> dict[str, Any] | None:
    """Load a bot's override sidecar.

    Returns ``None`` only when the file does not exist.  Any other failure is
    reported as :class:`SidecarError` so the UI can block a save that would
    overwrite rules it failed to display.
    """

    path = sidecar_path(bot_file)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise SidecarError(
            f"Could not read {path.name}: {exc}"
        ) from exc
    try:
        raw = json.loads(text)
        return normalize_overrides(raw)
    except (ValueError, TypeError) as exc:
        raise SidecarError(
            f"{path.name} is not a valid override document: {exc}"
        ) from exc


# Backwards-friendly alias for tests and integrations.
parse_command_overrides = normalize_overrides
