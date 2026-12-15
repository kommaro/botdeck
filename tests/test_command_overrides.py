"""Command override normalisation, precedence and sidecar tests."""

from __future__ import annotations

import os
import stat
from pathlib import Path

from core.command_overrides import (
    SidecarError,
    add_chat_filter,
    add_scope_rule,
    empty_overrides,
    is_cog_enabled,
    is_command_enabled,
    is_handler_enabled,
    load_sidecar,
    normalize_overrides,
    remove_chat_filter,
    remove_scope_rule,
    save_sidecar,
    set_cog_enabled,
    set_command_enabled,
    set_handler_enabled,
    sidecar_path,
)


def test_empty_document_shape() -> None:
    document = empty_overrides()
    assert document == {
        "version": 2,
        "cogs": {},
        "handlers": {},
        "scopes": [],
        "chat_filters": [],
    }


def test_legacy_document_is_upgraded_to_scopes() -> None:
    legacy = {"123": {"General": {"ping": False}}, "456": {"Music": False}}
    document = normalize_overrides(legacy)
    assert document["version"] == 2
    assert len(document["scopes"]) == 2
    ping = next(rule for rule in document["scopes"] if rule["command"] == "ping")
    assert ping["guild_id"] == "123"
    assert ping["cog"] == "General"
    assert ping["enabled"] is False
    music = next(rule for rule in document["scopes"] if rule["cog"] == "Music")
    assert music["guild_id"] == "456"
    assert music["enabled"] is False


def test_cog_and_command_switches() -> None:
    document = empty_overrides()
    assert is_command_enabled(document, "General", "ping")
    document = set_command_enabled(document, "General", "ping", False)
    assert not is_command_enabled(document, "General", "ping")
    assert is_command_enabled(document, "General", "help")
    document = set_cog_enabled(document, "General", False)
    assert not is_cog_enabled(document, "General")
    assert not is_command_enabled(document, "General", "help")


def test_scope_rules_apply_in_order_and_only_when_matching() -> None:
    document = empty_overrides()
    document, first = add_scope_rule(
        document, cog="Moderation", command="ban", guild_id="10", enabled=False
    )
    document, second = add_scope_rule(
        document,
        cog="Moderation",
        command="ban",
        guild_id="10",
        channel_id="99",
        enabled=True,
    )
    guild_scope = {"guild_id": "10", "channel_id": "55"}
    channel_scope = {"guild_id": "10", "channel_id": "99"}
    assert not is_command_enabled(document, "Moderation", "ban", guild_scope)
    assert is_command_enabled(document, "Moderation", "ban", channel_scope)
    assert is_command_enabled(document, "Moderation", "ban", {"guild_id": "11"})
    document = remove_scope_rule(document, second)
    assert not is_command_enabled(document, "Moderation", "ban", channel_scope)
    document = remove_scope_rule(document, first)
    assert is_command_enabled(document, "Moderation", "ban", channel_scope)


def test_scope_without_ids_is_global() -> None:
    document, _rule = add_scope_rule(
        empty_overrides(), cog="General", command="help", enabled=False
    )
    assert not is_command_enabled(document, "General", "help")
    assert not is_command_enabled(document, "General", "help", {"guild_id": "1"})


def test_handler_chat_filters_last_match_wins() -> None:
    document = empty_overrides()
    assert is_handler_enabled(document, "on_message", "-100")
    document, first = add_chat_filter(document, "-100", enabled=False)
    assert not is_handler_enabled(document, "on_message", "-100")
    assert is_handler_enabled(document, "on_message", "-200")
    document, second = add_chat_filter(document, "-100", enabled=True)
    assert is_handler_enabled(document, "on_message", "-100")
    document = remove_chat_filter(document, second)
    assert not is_handler_enabled(document, "on_message", "-100")
    document = remove_chat_filter(document, first)
    assert is_handler_enabled(document, "on_message", "-100")


def test_handler_global_switch() -> None:
    document = set_handler_enabled(empty_overrides(), "message", False)
    assert not is_handler_enabled(document, "message")
    assert is_handler_enabled(document, "callback_query")


def test_sidecar_roundtrip_and_permissions(tmp_path: Path) -> None:
    bot_file = tmp_path / "bots" / "mybot.py"
    bot_file.parent.mkdir()
    bot_file.write_text("# bot\n", encoding="utf-8")
    document, rule_id = add_scope_rule(
        empty_overrides(),
        cog="General",
        command="ping",
        guild_id="123",
        enabled=False,
        note="main guild",
    )
    path = save_sidecar(bot_file, document)
    assert path == sidecar_path(bot_file)
    assert path.name == "mybot.overrides.json"
    loaded = load_sidecar(bot_file)
    assert loaded["scopes"][0]["id"] == rule_id
    assert loaded["scopes"][0]["note"] == "main guild"
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert load_sidecar(tmp_path / "missing.py") is None


def test_corrupt_sidecar_is_reported_not_ignored(tmp_path: Path) -> None:
    bot_file = tmp_path / "mybot.py"
    bot_file.write_text("# bot\n", encoding="utf-8")
    sidecar = sidecar_path(bot_file)
    sidecar.write_text("{not json", encoding="utf-8")
    try:
        load_sidecar(bot_file)
    except SidecarError as exc:
        assert sidecar.name in str(exc)
    else:
        raise AssertionError("a corrupt sidecar must raise SidecarError")


def test_role_scope_matches_any_held_role() -> None:
    document, _rule_id = add_scope_rule(
        empty_overrides(),
        cog="General",
        command="ping",
        role_id="555",
        enabled=False,
    )
    assert not is_command_enabled(
        document, "General", "ping", {"role_ids": ("111", "555")}
    )
    assert is_command_enabled(
        document, "General", "ping", {"role_ids": ("111", "222")}
    )


def test_malformed_values_are_normalised() -> None:
    document = normalize_overrides(
        {
            "version": "2",
            "cogs": {"General": {"enabled": "false", "commands": {"ping": {"enabled": 0}}}},
            "handlers": {"message": "off"},
            "scopes": [None, 42, {"cog": "General", "command": "ban"}],
            "chat_filters": [{"chat_id": -100, "enabled": 0}],
        }
    )
    assert not is_cog_enabled(document, "General")
    assert not is_command_enabled(document, "General", "ping")
    assert not is_handler_enabled(document, "message")
    assert document["scopes"][0]["command"] == "ban"
    assert document["chat_filters"][0]["chat_id"] == "-100"
