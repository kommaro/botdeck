"""Application logging: rotating file, optional callback and token masking."""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Callable

from .security import mask_text

LOGGER_NAME = "botdeck"
FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"


class SafeFormatter(logging.Formatter):
    """Format a record and mask anything that looks like a credential."""

    def format(self, record: logging.LogRecord) -> str:
        return mask_text(super().format(record))


class CallbackHandler(logging.Handler):
    def __init__(
        self,
        callback: Callable[[str, str, str, float], None],
        level: int = logging.NOTSET,
    ) -> None:
        super().__init__(level)
        self.callback = callback
        self.setFormatter(SafeFormatter(FORMAT))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message = mask_text(record.getMessage())
            self.callback(record.levelname, record.name, message, record.created)
        except Exception:
            self.handleError(record)


class LogController:
    def __init__(
        self,
        path: Path,
        file_handler: RotatingFileHandler | None,
        callback_handler: CallbackHandler | None,
        stream_handler: logging.Handler | None,
    ) -> None:
        self.path = path
        self.file_handler = file_handler
        self.callback_handler = callback_handler
        self.stream_handler = stream_handler
        self.logger = logging.getLogger(LOGGER_NAME)

    def set_level(self, level: str) -> None:
        numeric = logging.getLevelName(str(level).upper())
        if not isinstance(numeric, int):
            numeric = logging.INFO
        self.logger.setLevel(numeric)
        for handler in (
            self.file_handler,
            self.callback_handler,
            self.stream_handler,
        ):
            if handler is not None:
                handler.setLevel(numeric)

    def close(self) -> None:
        for handler in (
            self.file_handler,
            self.callback_handler,
            self.stream_handler,
        ):
            if handler is None:
                continue
            self.logger.removeHandler(handler)
            try:
                handler.close()
            except Exception:
                pass
        self.file_handler = None
        self.callback_handler = None
        self.stream_handler = None


def setup_logging(
    base_dir: Path,
    logs_dir: Path,
    level: str = "INFO",
    callback: Callable[[str, str, str, float], None] | None = None,
    max_bytes: int = 1_000_000,
    backups: int = 3,
) -> LogController:
    """Install application logging once and return its controller."""

    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / "botdeck.log"
    logger = logging.getLogger(LOGGER_NAME)
    numeric = logging.getLevelName(str(level).upper())
    if not isinstance(numeric, int):
        numeric = logging.INFO
    logger.setLevel(numeric)
    logger.propagate = False

    for existing in list(logger.handlers):
        if getattr(existing, "_botdeck_handler", False):
            logger.removeHandler(existing)
            try:
                existing.close()
            except Exception:
                pass

    file_handler = RotatingFileHandler(
        log_path,
        maxBytes=max_bytes,
        backupCount=backups,
        encoding="utf-8",
        delay=True,
    )
    file_handler.setFormatter(SafeFormatter(FORMAT))
    file_handler.setLevel(numeric)
    setattr(file_handler, "_botdeck_handler", True)
    logger.addHandler(file_handler)

    callback_handler = None
    if callback is not None:
        callback_handler = CallbackHandler(callback, numeric)
        setattr(callback_handler, "_botdeck_handler", True)
        logger.addHandler(callback_handler)

    stream_handler = None
    if sys.stderr is not None and sys.stderr.isatty():
        stream_handler = logging.StreamHandler(sys.stderr)
        stream_handler.setFormatter(SafeFormatter(FORMAT))
        stream_handler.setLevel(numeric)
        setattr(stream_handler, "_botdeck_handler", True)
        logger.addHandler(stream_handler)

    logger.debug("Logging initialised at %s", log_path)
    return LogController(log_path, file_handler, callback_handler, stream_handler)
