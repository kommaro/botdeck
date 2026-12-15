#!/usr/bin/env python3
"""BotDeck application entry point."""

from __future__ import annotations

import multiprocessing
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from core.config import ConfigError, ConfigManager
from core.i18n import Translator
from core.logging_setup import setup_logging
from ui.log_bridge import LogBridge
from ui.main_window import MainWindow
from ui.theme import apply_theme, make_app_icon


def main() -> int:
    multiprocessing.freeze_support()

    app = QApplication(sys.argv)
    app.setApplicationName("BotDeck")
    app.setApplicationDisplayName("BotDeck")
    app.setApplicationVersion("1.0.0")
    app.setOrganizationName("BotDeck")
    app.setDesktopFileName("botdeck")
    app.setWindowIcon(make_app_icon())

    translator = Translator(PROJECT_ROOT / "i18n", language="ru")

    config = ConfigManager(PROJECT_ROOT)
    try:
        config.load()
    except ConfigError as exc:
        QMessageBox.critical(None, "BotDeck", str(exc))
        return 1

    language = str(config.app.get("language") or "ru")
    translator.set_language(language)

    log_bridge = LogBridge()
    try:
        log_controller = setup_logging(
            PROJECT_ROOT,
            config.logs_path(),
            str(config.app.get("log_level") or "INFO"),
            log_bridge.publish,
        )
    except (OSError, ValueError) as exc:
        QMessageBox.critical(
            None,
            translator("dialog.error.title"),
            translator("settings.logs_error", error=str(exc)),
        )
        return 1

    apply_theme(app, str(config.app.get("theme") or "system"))

    window = MainWindow(config, translator, log_controller, log_bridge)
    window.show()

    if config.last_warning:
        QTimer.singleShot(
            0,
            lambda: QMessageBox.warning(
                window,
                translator("dialog.warning.title"),
                config.last_warning,
            ),
        )

    QTimer.singleShot(500, window.start_autostart_bots)

    try:
        return app.exec()
    finally:
        try:
            log_controller.close()
        except Exception:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
