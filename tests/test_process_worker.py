"""End-to-end worker bootstrap tests for bots outside the project folder."""

from __future__ import annotations

import multiprocessing
import queue
import time
from pathlib import Path

from core.process_worker import worker_main


def _wait_for_ready(events, process, timeout: float = 20.0) -> dict:
    deadline = time.monotonic() + timeout
    seen: list[dict] = []
    while time.monotonic() < deadline:
        try:
            event = events.get(timeout=0.5)
        except queue.Empty:
            if not process.is_alive():
                break
            continue
        seen.append(event)
        if event.get("type") == "ready":
            return event
        if event.get("type") == "status" and event.get("status") == "crashed":
            break
    raise AssertionError(f"worker did not become ready; events={seen!r}")


def test_worker_runs_bot_from_its_own_folder(tmp_path: Path, project_root: Path) -> None:
    helper_name = f"botdeck_worker_helper_{tmp_path.name.replace('-', '_')}"
    (tmp_path / f"{helper_name}.py").write_text(
        "VALUE = 'worker-ok'\n", encoding="utf-8"
    )
    (tmp_path / "payload.txt").write_text("worker-payload", encoding="utf-8")
    path = tmp_path / "main.py"
    path.write_text(
        "import asyncio\n"
        "from pathlib import Path\n"
        f"from {helper_name} import VALUE\n"
        "from core.base_bot import BaseBot\n\n"
        "class FolderBot(BaseBot):\n"
        "    platform = 'discord'\n"
        "    requires_token = False\n\n"
        "    async def run(self):\n"
        "        await asyncio.Event().wait()\n\n"
        "    def describe(self):\n"
        "        return {\n"
        "            'cwd': str(Path.cwd()),\n"
        "            'helper': VALUE,\n"
        "            'payload': Path('payload.txt').read_text(encoding='utf-8'),\n"
        "        }\n",
        encoding="utf-8",
    )

    ctx = multiprocessing.get_context("spawn")
    events = ctx.Queue()
    request_recv, request_send = ctx.Pipe(duplex=False)
    response_recv, response_send = ctx.Pipe(duplex=False)
    process = ctx.Process(
        target=worker_main,
        args=(
            {"name": "FolderBot", "token": "", "stop_timeout": 2},
            str(path),
            str(project_root),
            "worker-folder-test",
            events,
            request_recv,
            response_send,
            "INFO",
        ),
        name="botdeck-worker-folder-test",
        daemon=True,
    )
    process.start()
    response_recv.close()

    try:
        ready = _wait_for_ready(events, process)
        assert ready["description"] == {
            "cwd": str(tmp_path.resolve()),
            "helper": "worker-ok",
            "payload": "worker-payload",
        }

        request_send.send({"type": "stop"})
        process.join(10)
        assert not process.is_alive(), "worker did not stop after a stop request"
        assert process.exitcode == 0
    finally:
        request_send.close()
        request_recv.close()
        response_send.close()
        response_recv.close()
        if process.is_alive():
            process.terminate()
            process.join(5)
        if process.is_alive():
            process.kill()
            process.join(5)
        events.close()
        events.join_thread()


def test_worker_uses_token_provided_by_bot_code(
    tmp_path: Path, project_root: Path
) -> None:
    path = tmp_path / "self_token.py"
    path.write_text(
        "import asyncio\n"
        "from core.base_bot import BaseBot\n\n"
        "def load_token():\n"
        "    return 'bot-code-token'\n\n"
        "class SelfTokenBot(BaseBot):\n"
        "    platform = 'discord'\n"
        "    requires_token = True\n\n"
        "    async def run(self):\n"
        "        await asyncio.Event().wait()\n\n"
        "    def describe(self):\n"
        "        return {'token_from_bot': self.token == 'bot-code-token'}\n",
        encoding="utf-8",
    )

    ctx = multiprocessing.get_context("spawn")
    events = ctx.Queue()
    request_recv, request_send = ctx.Pipe(duplex=False)
    response_recv, response_send = ctx.Pipe(duplex=False)
    process = ctx.Process(
        target=worker_main,
        args=(
            {
                "name": "SelfTokenBot",
                "token": "ignored-stored-token",
                "token_env": "IGNORED_TOKEN_ENV",
                "token_source": "bot",
                "stop_timeout": 2,
            },
            str(path),
            str(project_root),
            "worker-bot-token-test",
            events,
            request_recv,
            response_send,
            "INFO",
        ),
        name="botdeck-worker-bot-token-test",
        daemon=True,
    )
    process.start()
    response_recv.close()

    try:
        ready = _wait_for_ready(events, process)
        assert ready["description"] == {"token_from_bot": True}

        request_send.send({"type": "stop"})
        process.join(10)
        assert not process.is_alive(), "worker did not stop after a stop request"
        assert process.exitcode == 0
    finally:
        request_send.close()
        request_recv.close()
        response_send.close()
        response_recv.close()
        if process.is_alive():
            process.terminate()
            process.join(5)
        if process.is_alive():
            process.kill()
            process.join(5)
        events.close()
        events.join_thread()
