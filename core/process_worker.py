"""Worker process entry point.

One operating-system process hosts exactly one bot. The GUI communicates with
it through a multiprocessing.Queue (events and logs) and two simplex Pipes
(control requests and responses). Nothing in this module imports Qt.
"""

from __future__ import annotations

import asyncio
import logging
import multiprocessing
import os
import queue as queue_module
import signal
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Mapping

from .bot_loader import (
    BotLoadError,
    load_bot_class,
    prepare_bot_environment,
)
from .bot_token import resolve_bot_token
from .security import mask_text, register_secret

LOGGER_NAME = "botdeck.worker"


class _QueueLogHandler(logging.Handler):
    def __init__(self, emit_log) -> None:
        super().__init__()
        self._emit_log = emit_log
        self.setFormatter(logging.Formatter("%(message)s"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message = self.format(record)
        except Exception:
            message = record.getMessage()
        self._emit_log(record.levelname, record.name, mask_text(message), record.created)


def _auth_error(exc: BaseException) -> bool:
    text = f"{type(exc).__name__}: {exc}".lower()
    markers = (
        "loginfailure",
        "impropertoken",
        "invalid token",
        "invalid_token",
        "unauthorized",
        "authentication failed",
        "401 unauthorized",
    )
    return any(marker in text for marker in markers)


def worker_main(
    bot_config: Mapping[str, Any],
    bot_file: str,
    base_dir: str,
    run_id: str,
    event_queue,
    request_conn,
    response_conn,
    log_level: str = "INFO",
) -> None:
    """Process target. All arguments must be picklable."""

    base_path = Path(base_dir).resolve()
    if str(base_path) not in sys.path:
        sys.path.insert(0, str(base_path))

    response_lock = threading.Lock()

    def send(payload: dict[str, Any]) -> None:
        payload["run_id"] = run_id
        try:
            event_queue.put_nowait(payload)
        except queue_module.Full:
            if payload.get("type") != "log":
                try:
                    event_queue.put(payload, timeout=0.25)
                except (queue_module.Full, OSError, ValueError):
                    pass
        except (OSError, ValueError):
            pass

    def emit_log(level: str, logger_name: str, message: str, created: float) -> None:
        send(
            {
                "type": "log",
                "level": level,
                "logger": logger_name,
                "message": mask_text(message),
                "time": created,
            }
        )

    def emit_status(status: str, detail: str = "", fatal: bool = False) -> None:
        send(
            {
                "type": "status",
                "status": status,
                "detail": mask_text(detail),
                "fatal": bool(fatal),
                "time": time.time(),
            }
        )

    def emit_event(event: str, data: Mapping[str, Any]) -> None:
        send({"type": "event", "event": str(event), "data": dict(data)})

    handler = _QueueLogHandler(emit_log)
    root = logging.getLogger()
    numeric_level = logging.getLevelName(str(log_level).upper())
    root.setLevel(numeric_level if isinstance(numeric_level, int) else logging.INFO)
    # The asyncio selector logs a DEBUG line for every event loop; it is an
    # implementation detail, not a bot event, and would flood the console.
    logging.getLogger("asyncio").setLevel(logging.WARNING)
    for existing in list(root.handlers):
        root.removeHandler(existing)
    root.addHandler(handler)

    logger = logging.getLogger(f"{LOGGER_NAME}.{str(bot_config.get('name') or 'bot')}")

    emit_status("starting")

    try:
        asyncio.run(
            _serve(
                bot_config=bot_config,
                bot_file=bot_file,
                base_dir=base_dir,
                run_id=run_id,
                request_conn=request_conn,
                response_conn=response_conn,
                send=send,
                emit_status=emit_status,
                emit_event=emit_event,
                response_lock=response_lock,
                logger=logger,
            )
        )
    except BaseException as exc:  # noqa: BLE001 - process boundary
        text = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        logger.error("Worker crashed: %s", mask_text(text))
        emit_status("crashed", mask_text(f"{type(exc).__name__}: {exc}"), True)
    finally:
        try:
            event_queue.close()
            event_queue.join_thread()
        except Exception:
            pass
        try:
            response_conn.close()
        except Exception:
            pass


async def _serve(
    *,
    bot_config: Mapping[str, Any],
    bot_file: str,
    base_dir: str,
    run_id: str,
    request_conn,
    response_conn,
    send,
    emit_status,
    emit_event,
    response_lock,
    logger: logging.Logger,
) -> None:
    base_path = Path(base_dir).resolve()
    loop = asyncio.get_running_loop()
    control: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
    closed = threading.Event()

    def reader() -> None:
        while not closed.is_set():
            try:
                message = request_conn.recv()
            except (EOFError, OSError):
                break
            except Exception:
                break
            if not isinstance(message, dict):
                continue
            loop.call_soon_threadsafe(control.put_nowait, message)
        try:
            loop.call_soon_threadsafe(control.put_nowait, {"type": "eof"})
        except RuntimeError:
            pass

    thread = threading.Thread(target=reader, name="botdeck-control-reader", daemon=True)
    thread.start()

    def on_signal(signum, _frame) -> None:
        try:
            loop.call_soon_threadsafe(
                control.put_nowait, {"type": "signal", "signal": int(signum)}
            )
        except RuntimeError:
            pass

    previous_handlers: dict[int, Any] = {}
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            previous_handlers[sig] = signal.getsignal(sig)
            signal.signal(sig, on_signal)
        except (ValueError, OSError):
            pass

    def send_response(request_id: str, ok: bool, data=None, error: str = "") -> None:
        payload = {
            "type": "response",
            "id": request_id,
            "ok": bool(ok),
            "data": data,
            "error": mask_text(error),
            "run_id": run_id,
        }
        with response_lock:
            try:
                response_conn.send(payload)
            except (OSError, ValueError):
                pass

    bot = None
    try:
        config = dict(bot_config)
        token_source = str(config.get("token_source") or "settings").strip().lower()
        if token_source not in ("settings", "bot"):
            token_source = "settings"
        token_env = str(config.get("token_env") or "")
        token = ""
        if token_source == "settings":
            token = str(config.get("token") or "")
            if not token and token_env:
                token = os.environ.get(token_env, "")
            register_secret(token)

        bot_dir = prepare_bot_environment(bot_file, base_path)
        logger.info("Bot working directory: %s", bot_dir)
        loaded = load_bot_class(bot_file, str(base_path))
        bot_class = loaded.bot_class

        if token_source == "bot":
            # The checkbox disables BotDeck's token field.  Import the bot first,
            # then let its own code provide the credential.  In particular, do
            # not fall back to a token that is still stored in config.json: the
            # per-bot choice must stay predictable.
            resolution = resolve_bot_token(loaded.module, logger)
            if resolution is not None:
                token = resolution.token
                register_secret(token)
            else:
                logger.info(
                    "Bot code did not provide a token; the bot must load it itself"
                )
        elif bot_class.requires_token and not token:
            emit_status(
                "crashed",
                "Token is not configured. Add a token in the bot settings, "
                f"export {token_env or 'the expected environment variable'}, "
                "or enable the bot-code token source.",
                True,
            )
            return

        # Never hand the raw token to user code through the config mapping.
        # BaseBot exposes it deliberately as the `token` attribute instead.
        safe_config = dict(config)
        safe_config["token"] = ""
        try:
            bot = bot_class(
                safe_config,
                logger,
                emit_event,
                token=token or None,
            )
        except TypeError:
            # Support simple bots that implement the original three-argument
            # constructor. They still receive the token through bot.token.
            bot = bot_class(safe_config, logger, emit_event)
            if token and not getattr(bot, "token", ""):
                try:
                    bot.token = token
                except (AttributeError, TypeError):
                    pass
        logger.info("Bot process started (run %s)", run_id)
        description = bot.describe() if hasattr(bot, "describe") else {}
        send(
            {
                "type": "ready",
                "run_id": run_id,
                "description": description,
                "time": time.time(),
            }
        )
        emit_status("running")
    except (BotLoadError, ImportError, SyntaxError) as exc:
        logger.error("Bot could not be imported: %s", mask_text(str(exc)))
        emit_status("crashed", f"{type(exc).__name__}: {exc}", True)
        return
    except BaseException as exc:  # noqa: BLE001
        text = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        logger.error("Bot could not be constructed: %s", mask_text(text))
        emit_status("crashed", f"{type(exc).__name__}: {exc}", True)
        return

    stop_timeout = 8.0
    try:
        configured_timeout = float(config.get("stop_timeout") or 8)
        stop_timeout = max(2.0, min(30.0, configured_timeout))
    except (TypeError, ValueError):
        pass

    async def control_loop() -> str:
        while True:
            message = await control.get()
            kind = str(message.get("type") or "")
            if kind in ("stop", "signal", "eof"):
                return kind
            if kind != "request":
                continue
            request_id = str(message.get("id") or "")
            action = str(message.get("action") or "")
            payload = message.get("payload") or {}
            if not request_id:
                continue
            try:
                result = await bot.handle_control(action, payload)
                if not isinstance(result, dict):
                    result = {"ok": True, "data": result}
                send_response(
                    request_id,
                    bool(result.get("ok", True)),
                    result.get("data"),
                    str(result.get("error") or ""),
                )
            except BaseException as exc:  # noqa: BLE001 - request boundary
                logger.exception("Control request %s failed", action)
                send_response(
                    request_id, False, None, f"{type(exc).__name__}: {exc}"
                )

    async def stop_bot() -> None:
        emit_status("stopping")
        try:
            await asyncio.wait_for(bot.shutdown(), timeout=stop_timeout)
        except asyncio.TimeoutError:
            logger.warning("Bot shutdown exceeded %.1f seconds", stop_timeout)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Bot shutdown failed")

    control_task = asyncio.create_task(control_loop(), name="control")
    run_task = asyncio.create_task(bot.run(), name="bot-run")
    try:
        done, _pending = await asyncio.wait(
            {run_task, control_task}, return_when=asyncio.FIRST_COMPLETED
        )
        if control_task in done:
            reason = control_task.result()
            logger.info("Stopping bot (%s)", reason)
            await stop_bot()
            if not run_task.done():
                run_task.cancel()
            try:
                await asyncio.wait_for(run_task, timeout=3.0)
            except (asyncio.CancelledError, asyncio.TimeoutError):
                pass
            except Exception:
                logger.exception("Bot run task failed during shutdown")
            emit_status("stopped")
        else:
            control_task.cancel()
            try:
                await control_task
            except (asyncio.CancelledError, Exception):
                pass
            exception = run_task.exception()
            if exception is not None:
                text = "".join(
                    traceback.format_exception(
                        type(exception), exception, exception.__traceback__
                    )
                )
                logger.error("Bot stopped with an error: %s", mask_text(text))
                emit_status(
                    "crashed",
                    f"{type(exception).__name__}: {exception}",
                    _auth_error(exception),
                )
            else:
                await stop_bot()
                emit_status("stopped")
    finally:
        closed.set()
        try:
            request_conn.close()
        except Exception:
            pass
        for sig, previous in previous_handlers.items():
            try:
                signal.signal(sig, previous)
            except (ValueError, OSError):
                pass
        if not run_task.done():
            run_task.cancel()
        if not control_task.done():
            control_task.cancel()


def bootstrap() -> None:
    """Compatibility no-op for multiprocessing.spawn."""

    multiprocessing.freeze_support()
