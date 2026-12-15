"""Lifecycle manager for isolated bot processes.

The manager owns multiprocessing handles and exposes Qt signals. It never
blocks the GUI thread while a bot runs; a timer drains queues and pipes.
"""

from __future__ import annotations

import logging
import multiprocessing
import queue as queue_module
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from PySide6.QtCore import QCoreApplication, QObject, QTimer, Signal

from .config import ConfigError, ConfigManager
from .process_worker import worker_main
from .security import mask_text

LOGGER = logging.getLogger(__name__)


@dataclass
class _Pending:
    action: str
    deadline: float


@dataclass
class _Runtime:
    bot_id: str
    bot_name: str
    run_id: str
    process: Any
    event_queue: Any
    request_send: Any
    response_recv: Any
    stop_timeout: float
    started_at: float = 0.0
    stop_requested: bool = False
    restart_after_stop: bool = False
    stop_deadline: float = 0.0
    terminate_sent: bool = False
    kill_deadline: float = 0.0
    exit_detected_at: float = 0.0
    terminal_status: str = ""
    terminal_detail: str = ""
    fatal: bool = False
    finalized: bool = False
    description: dict[str, Any] = field(default_factory=dict)
    pending: dict[str, _Pending] = field(default_factory=dict)


class BotManager(QObject):
    """Start, stop, restart and query bot worker processes."""

    status_changed = Signal(str, str, str)
    log_message = Signal(str, str, str, str, float)
    operation_finished = Signal(str, str, bool, object, str)
    description_ready = Signal(str, object)
    bot_event = Signal(str, str, object)
    bot_removed = Signal(str)
    restart_scheduled = Signal(str, int)

    STATUSES = (
        "stopped",
        "starting",
        "running",
        "stopping",
        "restarting",
        "crashed",
    )

    def __init__(self, config: ConfigManager, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.config = config
        self._runtimes: dict[str, _Runtime] = {}
        self._statuses: dict[str, str] = {}
        self._details: dict[str, str] = {}
        self._restart_attempts: dict[str, int] = {}
        self._restart_timers: dict[str, QTimer] = {}
        self._shutting_down = False
        for bot in config.bots:
            self._statuses[bot["id"]] = "stopped"

        self._pump_timer = QTimer(self)
        self._pump_timer.setInterval(100)
        self._pump_timer.timeout.connect(self._pump_once)

        self._health_timer = QTimer(self)
        interval = max(1, int(config.app.get("health_check_interval", 2)))
        self._health_timer.setInterval(interval * 1000)
        self._health_timer.timeout.connect(self._health_check)
        self._pump_timer.start()
        self._health_timer.start()

    def apply_app_config(self) -> None:
        """Re-apply runtime settings without rebuilding the manager."""

        interval = max(1, int(self.config.app.get("health_check_interval", 2)))
        millis = interval * 1000
        if self._health_timer.interval() != millis:
            self._health_timer.setInterval(millis)
        timeout = max(1, int(self.config.app.get("stop_timeout", 5)))
        for runtime in self._runtimes.values():
            runtime.stop_timeout = float(timeout)

    # --------------------------------------------------------------- helpers
    @property
    def shutting_down(self) -> bool:
        return self._shutting_down

    def status_of(self, bot_id: str) -> str:
        return self._statuses.get(bot_id, "stopped")

    def detail_of(self, bot_id: str) -> str:
        return self._details.get(bot_id, "")

    def is_active(self, bot_id: str) -> bool:
        runtime = self._runtimes.get(bot_id)
        if runtime is None:
            return False
        try:
            return bool(runtime.process.is_alive())
        except (ValueError, OSError):
            return False

    def description_of(self, bot_id: str) -> dict[str, Any] | None:
        runtime = self._runtimes.get(bot_id)
        if runtime is not None and runtime.description:
            return dict(runtime.description)
        return None

    def sync_bots(self) -> None:
        """Synchronise status keys after the configuration changed."""

        known = {bot["id"] for bot in self.config.bots}
        for bot in self.config.bots:
            self._statuses.setdefault(bot["id"], "stopped")
        for bot_id in list(self._statuses):
            if bot_id not in known and bot_id not in self._runtimes:
                self._statuses.pop(bot_id, None)
                self._details.pop(bot_id, None)
                self._restart_attempts.pop(bot_id, None)
                timer = self._restart_timers.pop(bot_id, None)
                if timer is not None:
                    timer.stop()
                    timer.deleteLater()

    def _set_status(self, bot_id: str, status: str, detail: str = "") -> None:
        previous = self._statuses.get(bot_id)
        previous_detail = self._details.get(bot_id, "")
        self._statuses[bot_id] = status
        self._details[bot_id] = detail
        if previous != status or previous_detail != detail:
            self.status_changed.emit(bot_id, status, detail)

    # ----------------------------------------------------------------- start
    def start_bot(self, bot_id: str, reset_attempts: bool = True) -> bool:
        if self._shutting_down:
            return False
        bot = self.config.get_bot(bot_id)
        if bot is None:
            self.operation_finished.emit(
                bot_id, "start", False, None, "Bot is not configured"
            )
            return False
        if reset_attempts:
            self._restart_attempts.pop(bot_id, None)

        existing = self._runtimes.get(bot_id)
        if existing is not None:
            if self.is_active(bot_id):
                self.operation_finished.emit(
                    bot_id, "start", False, None, "Bot is already running"
                )
                return False
            self._finalize_runtime(
                existing,
                existing.terminal_status or "stopped",
                existing.terminal_detail,
                existing.fatal,
                allow_restart=False,
            )

        timer = self._restart_timers.pop(bot_id, None)
        if timer is not None:
            timer.stop()
            timer.deleteLater()

        bot_file = self.config.resolve_bot_file(bot)
        if not bot_file.is_file():
            message = f"Bot file not found: {bot_file}"
            self._set_status(bot_id, "crashed", message)
            self.operation_finished.emit(bot_id, "start", False, None, message)
            return False

        ctx = multiprocessing.get_context("spawn")
        event_queue = ctx.Queue(maxsize=5000)
        request_recv, request_send = ctx.Pipe(duplex=False)
        response_recv, response_send = ctx.Pipe(duplex=False)
        run_id = uuid.uuid4().hex
        bot_config = dict(bot)
        bot_config["stop_timeout"] = int(self.config.app.get("stop_timeout", 5))
        process = ctx.Process(
            target=worker_main,
            args=(
                bot_config,
                str(bot_file),
                str(self.config.base_dir),
                run_id,
                event_queue,
                request_recv,
                response_send,
                str(self.config.app.get("log_level") or "INFO"),
            ),
            name=f"botdeck-{bot['name'][:24]}",
            daemon=True,
        )
        runtime = _Runtime(
            bot_id=bot_id,
            bot_name=bot["name"],
            run_id=run_id,
            process=process,
            event_queue=event_queue,
            request_send=request_send,
            response_recv=response_recv,
            stop_timeout=float(self.config.app.get("stop_timeout", 5)),
        )
        self._runtimes[bot_id] = runtime
        self._set_status(bot_id, "starting")
        try:
            process.start()
        except (OSError, RuntimeError, ValueError) as exc:
            self._runtimes.pop(bot_id, None)
            self._close_runtime_handles(runtime)
            message = mask_text(f"Could not start bot process: {exc}")
            self._set_status(bot_id, "crashed", message)
            self.operation_finished.emit(bot_id, "start", False, None, message)
            return False
        finally:
            request_recv.close()
            response_send.close()

        LOGGER.info("Started bot process for %s (%s)", bot["name"], run_id)
        return True

    # ------------------------------------------------------------------ stop
    def stop_bot(self, bot_id: str, manual: bool = True) -> None:
        timer = self._restart_timers.pop(bot_id, None)
        if timer is not None:
            timer.stop()
            timer.deleteLater()
        runtime = self._runtimes.get(bot_id)
        if runtime is None:
            if self.config.get_bot(bot_id) is None:
                self._statuses.pop(bot_id, None)
                self._details.pop(bot_id, None)
            else:
                self._set_status(bot_id, "stopped")
            return
        if not self.is_active(bot_id):
            self._finalize_runtime(
                runtime,
                runtime.terminal_status or "stopped",
                runtime.terminal_detail,
                runtime.fatal,
                allow_restart=False,
            )
            return
        if runtime.stop_requested:
            return
        runtime.stop_requested = True
        runtime.restart_after_stop = False
        runtime.stop_deadline = time.monotonic() + runtime.stop_timeout + 2.0
        self._set_status(bot_id, "stopping")
        try:
            runtime.request_send.send({"type": "stop", "time": time.time()})
        except (OSError, ValueError, EOFError):
            runtime.stop_deadline = time.monotonic()
        if manual:
            self._fail_pending(runtime, "Bot is stopping")

    def restart_bot(self, bot_id: str) -> None:
        if self._shutting_down:
            return
        self._restart_attempts.pop(bot_id, None)
        timer = self._restart_timers.pop(bot_id, None)
        if timer is not None:
            timer.stop()
            timer.deleteLater()
        runtime = self._runtimes.get(bot_id)
        if runtime is not None and self.is_active(bot_id):
            runtime.restart_after_stop = True
            if not runtime.stop_requested:
                runtime.stop_requested = True
                runtime.stop_deadline = (
                    time.monotonic() + runtime.stop_timeout + 2.0
                )
                self._set_status(bot_id, "stopping", "Restart requested")
                try:
                    runtime.request_send.send({"type": "stop"})
                except (OSError, ValueError, EOFError):
                    runtime.stop_deadline = time.monotonic()
                self._fail_pending(runtime, "Bot is restarting")
            return
        if runtime is not None:
            self._finalize_runtime(
                runtime,
                runtime.terminal_status or "stopped",
                runtime.terminal_detail,
                runtime.fatal,
                allow_restart=False,
            )
        self.start_bot(bot_id, reset_attempts=True)

    # --------------------------------------------------------------- requests
    def request(
        self,
        bot_id: str,
        action: str,
        payload: Mapping[str, Any] | None = None,
        timeout: float = 10.0,
    ) -> str | None:
        runtime = self._runtimes.get(bot_id)
        if runtime is None or not self.is_active(bot_id):
            self.operation_finished.emit(
                bot_id, action, False, None, "Bot is not running"
            )
            return None
        if runtime.stop_requested:
            self.operation_finished.emit(
                bot_id, action, False, None, "Bot is stopping"
            )
            return None
        request_id = uuid.uuid4().hex
        runtime.pending[request_id] = _Pending(
            action=action, deadline=time.monotonic() + max(1.0, timeout)
        )
        try:
            runtime.request_send.send(
                {
                    "type": "request",
                    "id": request_id,
                    "action": action,
                    "payload": dict(payload or {}),
                }
            )
        except (OSError, ValueError, EOFError) as exc:
            runtime.pending.pop(request_id, None)
            self.operation_finished.emit(
                bot_id,
                action,
                False,
                None,
                mask_text(f"Could not send request: {exc}"),
            )
            return None
        return request_id

    # ------------------------------------------------------------- config API
    def remove_bot(self, bot_id: str) -> bool:
        timer = self._restart_timers.pop(bot_id, None)
        if timer is not None:
            timer.stop()
            timer.deleteLater()
        self._restart_attempts.pop(bot_id, None)
        runtime = self._runtimes.get(bot_id)
        if runtime is not None:
            runtime.restart_after_stop = False
            if self.is_active(bot_id) and not runtime.stop_requested:
                runtime.stop_requested = True
                runtime.stop_deadline = (
                    time.monotonic() + runtime.stop_timeout + 2.0
                )
                try:
                    runtime.request_send.send({"type": "stop"})
                except (OSError, ValueError, EOFError):
                    runtime.stop_deadline = time.monotonic()
        try:
            removed = self.config.remove_bot(bot_id)
        except ConfigError as exc:
            self.operation_finished.emit(bot_id, "delete", False, None, str(exc))
            return False
        if removed:
            self._statuses.pop(bot_id, None)
            self._details.pop(bot_id, None)
            self.bot_removed.emit(bot_id)
        return removed

    # ----------------------------------------------------------------- pump
    def _pump_once(self) -> None:
        if self._shutting_down:
            return
        now = time.monotonic()
        for runtime in list(self._runtimes.values()):
            self._drain_runtime(runtime)
            self._check_pending(runtime, now)
            self._check_stop_deadlines(runtime, now)

    def _drain_runtime(self, runtime: _Runtime) -> None:
        processed = 0
        while processed < 300:
            try:
                message = runtime.event_queue.get_nowait()
            except queue_module.Empty:
                break
            except (OSError, ValueError, EOFError):
                break
            processed += 1
            if not isinstance(message, dict):
                continue
            if str(message.get("run_id") or "") != runtime.run_id:
                continue
            self._handle_message(runtime, message)
        self._drain_responses(runtime)

    def _drain_responses(self, runtime: _Runtime) -> None:
        """Drain the control response pipe without ever blocking the GUI."""

        processed = 0
        while processed < 200:
            try:
                if not runtime.response_recv.poll(0):
                    break
                message = runtime.response_recv.recv()
            except (EOFError, OSError, ValueError):
                break
            except Exception:
                break
            processed += 1
            if not isinstance(message, dict):
                continue
            if str(message.get("run_id") or "") != runtime.run_id:
                continue
            self._handle_message(runtime, message)

    def _handle_message(self, runtime: _Runtime, message: dict[str, Any]) -> None:
        kind = str(message.get("type") or "")
        if kind == "log":
            self._handle_log(runtime, message)
        elif kind == "status":
            status = str(message.get("status") or "")
            detail = str(message.get("detail") or "")
            fatal = bool(message.get("fatal"))
            if status == "running":
                runtime.started_at = time.monotonic()
                self._set_status(runtime.bot_id, "running", detail)
            elif status == "starting":
                self._set_status(runtime.bot_id, "starting", detail)
            elif status == "stopping":
                self._set_status(runtime.bot_id, "stopping", detail)
            elif status in ("stopped", "crashed"):
                runtime.terminal_status = status
                runtime.terminal_detail = detail
                runtime.fatal = fatal
                if status == "stopped":
                    runtime.started_at = 0.0
                self._set_status(runtime.bot_id, status, detail)
        elif kind == "ready":
            description = message.get("description")
            if isinstance(description, dict):
                runtime.description = description
                self.description_ready.emit(runtime.bot_id, description)
        elif kind == "event":
            event = str(message.get("event") or "")
            data = message.get("data")
            if event:
                self.bot_event.emit(runtime.bot_id, event, data)
        elif kind == "response":
            request_id = str(message.get("id") or "")
            pending = runtime.pending.pop(request_id, None)
            if pending is None:
                return
            error = mask_text(str(message.get("error") or ""))
            self.operation_finished.emit(
                runtime.bot_id,
                pending.action,
                bool(message.get("ok")),
                message.get("data"),
                error,
            )

    def _handle_log(self, runtime: _Runtime, message: dict[str, Any]) -> None:
        level_name = str(message.get("level") or "INFO").upper()
        level = logging.getLevelName(level_name)
        if not isinstance(level, int):
            level = logging.INFO
        text = mask_text(str(message.get("message") or ""))
        try:
            created = float(message.get("time") or time.time())
        except (TypeError, ValueError):
            created = time.time()
        logging.getLogger(f"botdeck.bot.{runtime.bot_name}").log(level, text)
        self.log_message.emit(
            runtime.bot_id, runtime.bot_name, level_name, text, created
        )

    def _check_pending(self, runtime: _Runtime, now: float) -> None:
        expired = [
            (request_id, pending)
            for request_id, pending in runtime.pending.items()
            if pending.deadline <= now
        ]
        for request_id, pending in expired:
            runtime.pending.pop(request_id, None)
            self.operation_finished.emit(
                runtime.bot_id,
                pending.action,
                False,
                None,
                "The bot did not answer in time",
            )

    def _fail_pending(self, runtime: _Runtime, reason: str) -> None:
        pending = list(runtime.pending.values())
        runtime.pending.clear()
        for item in pending:
            self.operation_finished.emit(
                runtime.bot_id, item.action, False, None, reason
            )

    def _check_stop_deadlines(self, runtime: _Runtime, now: float) -> None:
        if runtime.finalized or not self.is_active(runtime.bot_id):
            return
        if not runtime.stop_requested:
            return
        if not runtime.terminate_sent and now >= runtime.stop_deadline:
            LOGGER.warning("Terminating unresponsive bot %s", runtime.bot_name)
            try:
                runtime.process.terminate()
            except (OSError, ValueError):
                pass
            runtime.terminate_sent = True
            runtime.kill_deadline = now + 2.0
        elif runtime.terminate_sent and now >= runtime.kill_deadline:
            try:
                runtime.process.kill()
            except (OSError, ValueError):
                pass
            runtime.kill_deadline = now + 5.0

    # --------------------------------------------------------------- health
    def _health_check(self) -> None:
        if self._shutting_down:
            return
        now = time.monotonic()
        for runtime in list(self._runtimes.values()):
            self._drain_runtime(runtime)
            if runtime.finalized:
                continue
            if runtime.terminal_status and runtime.started_at == 0.0:
                runtime.started_at = 0.0
            if runtime.started_at and now - runtime.started_at >= 60.0:
                self._restart_attempts.pop(runtime.bot_id, None)
            active = self.is_active(runtime.bot_id)
            if active:
                runtime.exit_detected_at = 0.0
                continue

            if runtime.terminal_status:
                self._finalize_runtime(
                    runtime,
                    runtime.terminal_status,
                    runtime.terminal_detail,
                    runtime.fatal,
                )
                continue

            if runtime.exit_detected_at == 0.0:
                runtime.exit_detected_at = now
                continue
            if now - runtime.exit_detected_at < 0.4:
                continue
            self._drain_runtime(runtime)
            if runtime.terminal_status:
                self._finalize_runtime(
                    runtime,
                    runtime.terminal_status,
                    runtime.terminal_detail,
                    runtime.fatal,
                )
                continue

            code = None
            try:
                code = runtime.process.exitcode
            except (ValueError, OSError):
                pass
            if runtime.stop_requested:
                self._finalize_runtime(
                    runtime,
                    "stopped",
                    runtime.terminal_detail,
                    False,
                    allow_restart=False,
                )
            else:
                message = f"Bot process exited unexpectedly (code {code})"
                LOGGER.error("%s: %s", runtime.bot_name, message)
                self._finalize_runtime(runtime, "crashed", message, False)

    def _finalize_runtime(
        self,
        runtime: _Runtime,
        status: str,
        detail: str,
        fatal: bool,
        allow_restart: bool = True,
    ) -> None:
        if runtime.finalized:
            return
        runtime.finalized = True
        if self._runtimes.get(runtime.bot_id) is runtime:
            self._runtimes.pop(runtime.bot_id, None)
        try:
            runtime.process.join(timeout=0.3)
        except (ValueError, OSError, AssertionError):
            pass
        self._close_runtime_handles(runtime)
        self._fail_pending(runtime, "Bot process ended")

        if self.config.get_bot(runtime.bot_id) is None:
            # The bot was deleted while its process was shutting down.  Do not
            # resurrect a status entry for a card that no longer exists.
            self._statuses.pop(runtime.bot_id, None)
            self._details.pop(runtime.bot_id, None)
        elif status == "crashed":
            self._set_status(runtime.bot_id, "crashed", detail or "Bot crashed")
        else:
            self._set_status(runtime.bot_id, "stopped", detail)

        if runtime.restart_after_stop and not self._shutting_down:
            QTimer.singleShot(
                250, lambda bot_id=runtime.bot_id: self.start_bot(bot_id, True)
            )
            return
        if runtime.stop_requested or not allow_restart or self._shutting_down:
            return
        if status != "crashed":
            return
        bot = self.config.get_bot(runtime.bot_id)
        if bot is None or not bot.get("auto_restart", True):
            return
        if fatal:
            self._set_status(
                runtime.bot_id,
                "crashed",
                detail or "Fatal error; automatic restart is disabled",
            )
            return
        attempts = self._restart_attempts.get(runtime.bot_id, 0)
        maximum = int(self.config.app.get("max_restart_attempts", 3))
        if attempts >= maximum:
            self._set_status(
                runtime.bot_id,
                "crashed",
                (detail + " " if detail else "")
                + f"Automatic restart limit reached ({maximum}).",
            )
            return
        attempts += 1
        self._restart_attempts[runtime.bot_id] = attempts
        base = float(self.config.app.get("restart_base_delay", 5) or 5)
        delays = (base, base * 2, base * 6, 60.0)
        delay = int(max(1.0, min(60.0, delays[min(attempts - 1, len(delays) - 1)])))
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(
            lambda bot_id=runtime.bot_id: self._auto_restart(bot_id)
        )
        self._restart_timers[runtime.bot_id] = timer
        timer.start(delay * 1000)
        self._set_status(
            runtime.bot_id,
            "restarting",
            f"Restart attempt {attempts}/{maximum} in {delay}s",
        )
        self.restart_scheduled.emit(runtime.bot_id, delay)

    def _auto_restart(self, bot_id: str) -> None:
        timer = self._restart_timers.pop(bot_id, None)
        if timer is not None:
            timer.deleteLater()
        if self._shutting_down:
            return
        bot = self.config.get_bot(bot_id)
        if bot is None:
            self._statuses.pop(bot_id, None)
            self._details.pop(bot_id, None)
            return
        if not bot.get("auto_restart", True):
            # The user switched automatic restarts off while the timer was
            # pending; never leave the card stuck on "restarting".
            if bot_id not in self._runtimes:
                self._set_status(
                    bot_id, "crashed", "Automatic restart is disabled for this bot."
                )
            return
        if bot_id in self._runtimes:
            return
        self.start_bot(bot_id, reset_attempts=False)

    def _close_runtime_handles(self, runtime: _Runtime) -> None:
        for name in ("event_queue", "request_send", "response_recv"):
            handle = getattr(runtime, name, None)
            if handle is None:
                continue
            try:
                handle.close()
            except (OSError, ValueError):
                pass

    # -------------------------------------------------------------- shutdown
    def shutdown_all(self, timeout: float | None = None) -> None:
        """Stop every worker and wait, bounded by timeout, before exit."""

        if self._shutting_down:
            return
        self._shutting_down = True
        self._pump_timer.stop()
        self._health_timer.stop()
        for timer in self._restart_timers.values():
            timer.stop()
            timer.deleteLater()
        self._restart_timers.clear()

        bounded = float(
            timeout
            if timeout is not None
            else self.config.app.get("stop_timeout", 5)
        )
        deadline = time.monotonic() + max(1.0, bounded) + 2.0
        for runtime in list(self._runtimes.values()):
            if not self.is_active(runtime.bot_id):
                continue
            runtime.stop_requested = True
            runtime.restart_after_stop = False
            try:
                runtime.request_send.send({"type": "stop"})
            except (OSError, ValueError, EOFError):
                pass

        while time.monotonic() < deadline:
            self._drain_all()
            alive = [
                runtime
                for runtime in self._runtimes.values()
                if self.is_active(runtime.bot_id)
            ]
            if not alive:
                break
            QCoreApplication.processEvents()
            time.sleep(0.05)

        for runtime in list(self._runtimes.values()):
            if self.is_active(runtime.bot_id):
                try:
                    runtime.process.terminate()
                except (OSError, ValueError):
                    pass
        time.sleep(0.2)
        for runtime in list(self._runtimes.values()):
            if self.is_active(runtime.bot_id):
                try:
                    runtime.process.kill()
                except (OSError, ValueError):
                    pass
            try:
                runtime.process.join(timeout=0.5)
            except (ValueError, OSError, AssertionError):
                pass
            self._close_runtime_handles(runtime)
            runtime.finalized = True
        self._runtimes.clear()

    def _drain_all(self) -> None:
        for runtime in list(self._runtimes.values()):
            self._drain_runtime(runtime)
