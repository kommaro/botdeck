"""Regression tests for the response pipe used by worker processes."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QCoreApplication

from core.bot_manager import BotManager, _Pending, _Runtime
from core.config import ConfigManager


class FakeResponsePipe:
    """Small stand-in for a multiprocessing connection."""

    def __init__(self, messages):
        self.messages = list(messages)
        self.closed = False

    def poll(self, timeout=0):
        return bool(self.messages)

    def recv(self):
        return self.messages.pop(0)

    def close(self):
        self.closed = True


@pytest.fixture(scope="module")
def qapp():
    app = QCoreApplication.instance() or QCoreApplication([])
    yield app


def test_control_responses_are_read_from_their_own_pipe(qapp, tmp_path):
    config = ConfigManager(tmp_path)
    config.load()
    manager = BotManager(config)
    try:
        runtime = _Runtime(
            bot_id="bot-1",
            bot_name="Bot",
            run_id="run-1",
            process=None,
            event_queue=None,
            request_send=None,
            response_recv=FakeResponsePipe(
                [
                    {
                        "type": "response",
                        "id": "request-1",
                        "ok": True,
                        "data": {"guilds": [{"id": "1"}]},
                        "error": "",
                        "run_id": "run-1",
                    }
                ]
            ),
            stop_timeout=5.0,
        )
        runtime.pending["request-1"] = _Pending(action="guilds", deadline=0.0)
        manager._runtimes["bot-1"] = runtime
        finished = []
        manager.operation_finished.connect(
            lambda *args: finished.append(args)
        )

        manager._drain_responses(runtime)

        assert finished == [
            ("bot-1", "guilds", True, {"guilds": [{"id": "1"}]}, "")
        ]
        assert runtime.pending == {}
    finally:
        manager._pump_timer.stop()
        manager._health_timer.stop()
