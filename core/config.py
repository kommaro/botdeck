"""JSON configuration storage with validation and atomic writes."""

from __future__ import annotations

import copy
import json
import logging
import os
import tempfile
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping

from .command_overrides import normalize_overrides
from .security import register_secret

LOGGER = logging.getLogger(__name__)

CONFIG_VERSION = 1
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
LANGUAGES = ("ru", "en")
THEMES = ("system", "light", "dark")
PLATFORMS = ("discord", "telegram")
TOKEN_SOURCES = ("settings", "bot")

DEFAULT_APP: dict[str, Any] = {
    "language": "ru",
    "theme": "system",
    "close_to_tray": True,
    "autostart_gui": False,
    "autostart_bots": True,
    "log_level": "INFO",
    "logs_dir": "logs",
    "health_check_interval": 2,
    "stop_timeout": 5,
    "max_restart_attempts": 3,
    "restart_base_delay": 5,
}

DEFAULT_CONFIG: dict[str, Any] = {
    "version": CONFIG_VERSION,
    "app": copy.deepcopy(DEFAULT_APP),
    "bots": [],
}


class ConfigError(RuntimeError):
    """Configuration cannot be read or validated."""


def _as_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on", "enabled"}
    return bool(value)


def _as_int(value: Any, default: int, minimum: int, maximum: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, number))


def _normalize_app(raw: Any) -> dict[str, Any]:
    if raw is None:
        raw = {}
    if not isinstance(raw, Mapping):
        raise ConfigError("'app' must be a JSON object")
    app = copy.deepcopy(DEFAULT_APP)
    app.update(dict(raw))
    language = str(app.get("language", "ru")).lower()
    app["language"] = language if language in LANGUAGES else "ru"
    theme = str(app.get("theme", "system")).lower()
    app["theme"] = theme if theme in THEMES else "system"
    level = str(app.get("log_level", "INFO")).upper()
    app["log_level"] = level if level in LOG_LEVELS else "INFO"
    logs_dir = str(app.get("logs_dir") or "logs").strip()
    app["logs_dir"] = logs_dir or "logs"
    app["close_to_tray"] = _as_bool(app.get("close_to_tray"), True)
    app["autostart_gui"] = _as_bool(app.get("autostart_gui"), False)
    app["autostart_bots"] = _as_bool(app.get("autostart_bots"), True)
    app["health_check_interval"] = _as_int(
        app.get("health_check_interval"), 2, 1, 300
    )
    app["stop_timeout"] = _as_int(app.get("stop_timeout"), 5, 1, 120)
    app["max_restart_attempts"] = _as_int(
        app.get("max_restart_attempts"), 3, 0, 50
    )
    app["restart_base_delay"] = _as_int(
        app.get("restart_base_delay"), 5, 1, 60
    )
    return app


def _normalize_bot(raw: Any, index: int) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise ConfigError(f"bot entry #{index + 1} must be a JSON object")
    bot = copy.deepcopy(dict(raw))
    name = str(bot.get("name") or "").strip()
    if not name:
        raise ConfigError(f"bot entry #{index + 1} has no name")
    platform = str(bot.get("platform") or "").strip().lower()
    if platform not in PLATFORMS:
        raise ConfigError(f"bot '{name}' has unsupported platform '{platform}'")
    bot_id = str(bot.get("id") or "").strip() or uuid.uuid4().hex
    file_value = str(bot.get("file") or "").strip()
    token = bot.get("token") or ""
    if not isinstance(token, str):
        raise ConfigError(f"bot '{name}' token must be a string")
    default_env = "DISCORD_BOT_TOKEN" if platform == "discord" else "TELEGRAM_BOT_TOKEN"
    token_env = str(bot.get("token_env") or default_env).strip()
    token_source = str(bot.get("token_source") or "settings").strip().lower()
    if token_source not in TOKEN_SOURCES:
        token_source = "settings"
    bot.update(
        {
            "id": bot_id,
            "name": name,
            "platform": platform,
            "file": file_value,
            "token": token.strip(),
            "token_env": token_env,
            "token_source": token_source,
            "pinned": _as_bool(bot.get("pinned"), False),
            "autostart": _as_bool(bot.get("autostart"), False),
            "auto_restart": _as_bool(bot.get("auto_restart"), True),
            "command_overrides": normalize_overrides(bot.get("command_overrides")),
        }
    )
    register_secret(token)
    return bot


def _normalize_config(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise ConfigError("configuration root must be a JSON object")
    document = copy.deepcopy(dict(raw))
    document["version"] = CONFIG_VERSION
    document["app"] = _normalize_app(document.get("app", {}))
    bots_raw = document.get("bots", [])
    if not isinstance(bots_raw, list):
        raise ConfigError("'bots' must be a JSON array")
    bots: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, item in enumerate(bots_raw):
        bot = _normalize_bot(item, index)
        if bot["id"] in seen:
            raise ConfigError(f"duplicate bot id '{bot['id']}'")
        seen.add(bot["id"])
        bots.append(bot)
    document["bots"] = bots
    return document


class ConfigManager:
    """Own config.json and expose small dict-oriented mutation helpers.

    Unknown top-level fields and unknown per-bot fields are preserved so a
    future version of the application can add data without destroying it.
    """

    def __init__(
        self, base_dir: str | Path, config_path: str | Path | None = None
    ) -> None:
        self.base_dir = Path(base_dir).resolve()
        self.config_path = (
            Path(config_path).expanduser().resolve()
            if config_path is not None
            else self.base_dir / "config.json"
        )
        self.backup_path = Path(str(self.config_path) + ".bak")
        self.data: dict[str, Any] = copy.deepcopy(DEFAULT_CONFIG)
        self.last_warning = ""

    # ------------------------------------------------------------------ load
    def load(self) -> dict[str, Any]:
        self.last_warning = ""
        if not self.config_path.exists():
            self.data = _normalize_config(copy.deepcopy(DEFAULT_CONFIG))
            self.save()
            return copy.deepcopy(self.data)

        try:
            raw = self._read_json(self.config_path)
            self.data = _normalize_config(raw)
        except (OSError, ValueError, json.JSONDecodeError, ConfigError) as exc:
            self.last_warning = self._recover(str(exc))
        return copy.deepcopy(self.data)

    def _read_json(self, path: Path) -> Any:
        return json.loads(path.read_text(encoding="utf-8"))

    def _recover(self, reason: str) -> str:
        LOGGER.error("Configuration is invalid: %s", reason)
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        quarantine = self.config_path.with_name(
            f"{self.config_path.name}.corrupt-{timestamp}"
        )
        try:
            if self.config_path.exists():
                os.replace(self.config_path, quarantine)
        except OSError as exc:
            LOGGER.error("Could not move broken config aside: %s", exc)

        if self.backup_path.exists():
            try:
                self.data = _normalize_config(self._read_json(self.backup_path))
                self.save()
                return (
                    "Configuration was corrupted and has been restored from "
                    f"backup. Reason: {reason}"
                )
            except (OSError, ValueError, json.JSONDecodeError, ConfigError) as exc:
                LOGGER.error("Backup configuration is invalid too: %s", exc)

        self.data = _normalize_config(copy.deepcopy(DEFAULT_CONFIG))
        try:
            self.save()
        except ConfigError as exc:
            LOGGER.error("Could not write a fresh configuration: %s", exc)
        return f"Configuration was reset to defaults. Reason: {reason}"

    # ------------------------------------------------------------------ save
    def save(self, document: Mapping[str, Any] | None = None) -> None:
        payload = _normalize_config(document if document is not None else self.data)
        self.data = payload
        try:
            if self.config_path.exists():
                try:
                    previous = self.config_path.read_bytes()
                    self._atomic_write(self.backup_path, previous, 0o600)
                except OSError as exc:
                    LOGGER.warning("Could not refresh config backup: %s", exc)
            encoded = (
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
            ).encode("utf-8")
            self._atomic_write(self.config_path, encoded, 0o600)
        except OSError as exc:
            raise ConfigError(f"Could not save configuration: {exc}") from exc

    def _atomic_write(self, path: Path, payload: bytes, mode: int) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(
            prefix=f".{path.name}.", dir=str(path.parent)
        )
        temporary_path = Path(temporary)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temporary_path, mode)
            os.replace(temporary_path, path)
            try:
                directory_fd = os.open(path.parent, os.O_RDONLY)
                try:
                    os.fsync(directory_fd)
                finally:
                    os.close(directory_fd)
            except OSError:
                pass
        finally:
            temporary_path.unlink(missing_ok=True)

    # --------------------------------------------------------------- queries
    @property
    def app(self) -> dict[str, Any]:
        return self.data["app"]

    @property
    def bots(self) -> list[dict[str, Any]]:
        return self.data["bots"]

    def snapshot(self) -> dict[str, Any]:
        return copy.deepcopy(self.data)

    def get_bot(self, bot_id: str) -> dict[str, Any] | None:
        for bot in self.bots:
            if bot["id"] == bot_id:
                return copy.deepcopy(bot)
        return None

    def resolve_path(self, value: str | Path) -> Path:
        path = Path(value).expanduser()
        if not path.is_absolute():
            path = self.base_dir / path
        return path.resolve()

    def resolve_bot_file(self, bot: Mapping[str, Any]) -> Path:
        return self.resolve_path(str(bot.get("file") or ""))

    def logs_path(self) -> Path:
        return self.resolve_path(self.app["logs_dir"])

    # -------------------------------------------------------------- mutations
    def update_app(self, **values: Any) -> dict[str, Any]:
        app = copy.deepcopy(self.app)
        app.update(values)
        updated = _normalize_app(app)
        document = self.snapshot()
        document["app"] = updated
        self.save(document)
        return copy.deepcopy(updated)

    def add_bot(self, bot: Mapping[str, Any]) -> dict[str, Any]:
        item = copy.deepcopy(dict(bot))
        item.setdefault("id", uuid.uuid4().hex)
        if any(existing["id"] == item["id"] for existing in self.bots):
            item["id"] = uuid.uuid4().hex
        normalized = _normalize_bot(item, len(self.bots))
        document = self.snapshot()
        document["bots"].append(normalized)
        self.save(document)
        return copy.deepcopy(normalized)

    def update_bot(self, bot_id: str, **values: Any) -> dict[str, Any]:
        document = self.snapshot()
        for index, existing in enumerate(document["bots"]):
            if existing["id"] == bot_id:
                merged = copy.deepcopy(existing)
                merged.update(values)
                document["bots"][index] = _normalize_bot(merged, index)
                self.save(document)
                return copy.deepcopy(document["bots"][index])
        raise ConfigError(f"Unknown bot id: {bot_id}")

    def remove_bot(self, bot_id: str) -> bool:
        document = self.snapshot()
        filtered = [bot for bot in document["bots"] if bot["id"] != bot_id]
        if len(filtered) == len(document["bots"]):
            return False
        document["bots"] = filtered
        self.save(document)
        return True
