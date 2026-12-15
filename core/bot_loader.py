"""Load bot modules by path without importing them into the GUI process."""

from __future__ import annotations

import importlib.util
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

from .base_bot import BaseBot
from .external_bot import is_external_discord_bot, wrap_external_bot


class BotLoadError(RuntimeError):
    """The bot module is missing, invalid or does not expose a bot class."""


@dataclass(frozen=True)
class LoadedBot:
    path: Path
    module: ModuleType
    bot_class: type[BaseBot]
    external: bool = False


def _candidate_classes(module: ModuleType) -> list[type[BaseBot]]:
    candidates: list[type[BaseBot]] = []
    explicit = getattr(module, "BOT_CLASS", None)
    if isinstance(explicit, type) and issubclass(explicit, BaseBot):
        return [explicit]
    for value in vars(module).values():
        if (
            isinstance(value, type)
            and issubclass(value, BaseBot)
            and value is not BaseBot
            and getattr(value, "__module__", "") == module.__name__
            and value not in candidates
        ):
            candidates.append(value)
    return candidates


def _external_candidate(module: ModuleType, source: str) -> type[Any] | None:
    """Find a conventional discord.py/disnake client defined by the module."""

    explicit = getattr(module, "BOT_CLASS", None)
    if is_external_discord_bot(explicit):
        return explicit
    candidates: list[type[Any]] = []
    for value in vars(module).values():
        if (
            is_external_discord_bot(value)
            and getattr(value, "__module__", "") == module.__name__
            and value not in candidates
        ):
            candidates.append(value)
    if len(candidates) > 1:
        raise BotLoadError(
            f"{source} defines several bot classes; export one as BOT_CLASS"
        )
    return candidates[0] if candidates else None


def resolve_bot_path(file_path: str | Path, base_dir: str | Path) -> Path:
    """Resolve a bot entry file against the BotDeck project directory."""

    path = Path(file_path).expanduser()
    if not path.is_absolute():
        path = Path(base_dir) / path
    return path.resolve()


def bot_directory(file_path: str | Path, base_dir: str | Path) -> Path:
    """Return the folder that owns the bot entry file."""

    directory = resolve_bot_path(file_path, base_dir).parent
    if not directory.is_dir():
        raise BotLoadError(f"Bot folder not found: {directory}")
    return directory


def _activate_bot_directory(directory: Path) -> None:
    """Make a bot folder the first place Python looks for sibling modules."""

    text = str(directory)
    try:
        sys.path.remove(text)
    except ValueError:
        pass
    sys.path.insert(0, text)


def _merge_local_packages(directory: Path) -> None:
    """Make bot-local packages reachable when BotDeck already imported one.

    A worker imports BotDeck's own core package before it loads the user's
    entry module.  Inserting the bot folder into sys.path therefore cannot make
    a bot-local core package win: the name is already bound.  Appending the
    local package directory to the existing package search path lets imports
    such as core.voice resolve to the bot while preserving BotDeck modules
    such as core.base_bot.  This is intentionally limited to existing top-level
    packages and is idempotent.
    """

    try:
        entries = sorted(directory.iterdir(), key=lambda item: item.name)
    except OSError:
        return
    for child in entries:
        try:
            is_package = child.is_dir() and (child / "__init__.py").is_file()
        except OSError:
            continue
        if not is_package or not child.name.isidentifier():
            continue
        module = sys.modules.get(child.name)
        if module is None:
            continue
        package_path = getattr(module, "__path__", None)
        if package_path is None:
            continue
        text = str(child)
        if text in list(package_path):
            continue
        try:
            package_path.append(text)
        except AttributeError:
            module.__path__ = [*package_path, text]  # type: ignore[attr-defined]


def prepare_bot_environment(file_path: str | Path, base_dir: str | Path) -> Path:
    """Use the bot folder for imports and relative files in a worker process.

    Bots often consist of an entry module plus helper modules, templates or
    data files that live next to it. Changing the worker's working directory
    makes ordinary relative paths behave exactly as they do when the entry file
    is run directly. The folder is also prepended to sys.path so "import
    helper" and "from package.module import name" resolve from the bot folder
    before BotDeck's own modules.
    """

    directory = bot_directory(file_path, base_dir)
    try:
        os.chdir(directory)
    except OSError as exc:
        raise BotLoadError(f"Could not use bot folder {directory}: {exc}") from exc
    _activate_bot_directory(directory)
    _merge_local_packages(directory)
    return directory


def load_bot_class(file_path: str | Path, base_dir: str | Path) -> LoadedBot:
    path = resolve_bot_path(file_path, base_dir)
    if not path.is_file():
        raise BotLoadError(f"Bot file not found: {path}")
    if path.suffix != ".py":
        raise BotLoadError(f"Bot file must be a .py module: {path}")
    _activate_bot_directory(path.parent)
    _merge_local_packages(path.parent)

    module_name = f"botdeck_user_bot_{path.stem}_{abs(hash(str(path))) & 0xFFFFFF:x}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise BotLoadError(f"Could not create an import spec for {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(module_name, None)
        raise

    candidates = _candidate_classes(module)
    if len(candidates) > 1:
        raise BotLoadError(
            f"{path.name} defines several bot classes; export one as BOT_CLASS"
        )
    if candidates:
        return LoadedBot(path=path, module=module, bot_class=candidates[0])

    external = _external_candidate(module, path.name)
    if external is not None:
        return LoadedBot(
            path=path,
            module=module,
            bot_class=wrap_external_bot(external),
            external=True,
        )
    raise BotLoadError(
        f"{path.name} does not define a BaseBot subclass, BOT_CLASS, "
        "or a standard discord.py/disnake client"
    )
