"""Shared pytest setup for the BotDeck test suite."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


@pytest.fixture(scope="session", autouse=True)
def qt_application():
    """Create one QApplication for the whole suite.

    Several modules need an application object. Qt permits only one instance
    per process, so the session fixture creates a QApplication (a QCoreApplication
    subclass) before any test asks for a bare QCoreApplication. This also keeps
    widget tests independent of module execution order.
    """

    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.setdefault("XDG_RUNTIME_DIR", "/tmp")

    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


@pytest.fixture(scope="session")
def qt_app(qt_application):
    """Expose the session QApplication to widget tests."""

    return qt_application


@pytest.fixture()
def project_root() -> Path:
    return PROJECT_ROOT
