"""Theme loading and the generated application icon."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QIcon,
    QPainter,
    QPalette,
    QPixmap,
)
from PySide6.QtWidgets import QApplication

PROJECT_ROOT = Path(__file__).resolve().parents[1]
THEMES_DIR = PROJECT_ROOT / "themes"


def system_is_dark() -> bool:
    app = QGuiApplication.instance()
    if app is not None:
        hints = app.styleHints()
        scheme_getter = getattr(hints, "colorScheme", None)
        if callable(scheme_getter):
            scheme = scheme_getter()
            dark = getattr(Qt, "ColorScheme", None)
            if dark is not None:
                if scheme == dark.Dark:
                    return True
                if scheme == dark.Light:
                    return False
        window = app.palette().color(QPalette.ColorRole.Window)
        return window.lightness() < 128
    return False


def effective_theme(theme: str) -> str:
    normalized = str(theme or "system").lower()
    if normalized in ("light", "dark"):
        return normalized
    return "dark" if system_is_dark() else "light"


def apply_theme(app: QApplication, theme: str) -> str:
    """Apply a QSS theme and return the concrete light/dark name."""

    app.setStyle("Fusion")
    name = effective_theme(theme)
    path = THEMES_DIR / f"{name}.qss"
    try:
        stylesheet = path.read_text(encoding="utf-8")
    except OSError:
        stylesheet = ""
    app.setStyleSheet(stylesheet)
    return name


def make_app_icon(size: int = 64) -> QIcon:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setBrush(QColor("#2f6fed"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(
        QRectF(2, 2, size - 4, size - 4), size * 0.24, size * 0.24
    )
    font = QFont("DejaVu Sans", int(size * 0.38))
    font.setBold(True)
    painter.setFont(font)
    painter.setPen(QColor("#ffffff"))
    painter.drawText(
        QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, "BD"
    )
    painter.end()
    return QIcon(pixmap)
