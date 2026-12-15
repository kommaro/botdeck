"""Read a bot module's command catalog in a short-lived subprocess."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from .security import mask_text

_SENTINEL = "__BOTDECK_DESCRIPTION__"
_SCRIPT = r"""
import json
import logging
import sys

base_dir, bot_file = sys.argv[1], sys.argv[2]
sys.path.insert(0, base_dir)
from core.bot_loader import load_bot_class

logger = logging.getLogger("botdeck.introspect")
logger.addHandler(logging.NullHandler())
loaded = load_bot_class(bot_file, base_dir)
bot = loaded.bot_class({}, logger)
print("__BOTDECK_DESCRIPTION__" + json.dumps(bot.describe(), ensure_ascii=False))
"""


def describe_bot_file(
    file_path: str | Path, base_dir: str | Path, timeout: float = 10.0
) -> dict[str, Any]:
    """Return {"ok": True, "data": ...} or {"ok": False, "error": ...}."""

    path = Path(file_path)
    if not path.is_absolute():
        path = Path(base_dir) / path
    path = path.resolve()
    bot_dir = path.parent
    if not bot_dir.is_dir():
        return {"ok": False, "error": f"Bot folder not found: {bot_dir}"}
    base_path = Path(base_dir).resolve()
    env = os.environ.copy()
    current = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(base_path) + (os.pathsep + current if current else "")
    try:
        completed = subprocess.run(
            [sys.executable, "-c", _SCRIPT, str(base_path), str(path)],
            cwd=str(bot_dir),
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "Bot metadata import timed out"}
    except OSError as exc:
        return {"ok": False, "error": mask_text(f"Could not start Python: {exc}")}

    for line in reversed(completed.stdout.splitlines()):
        if line.startswith(_SENTINEL):
            try:
                data = json.loads(line[len(_SENTINEL) :])
            except json.JSONDecodeError as exc:
                return {"ok": False, "error": f"Invalid description: {exc}"}
            if not isinstance(data, dict):
                return {"ok": False, "error": "Description is not a JSON object"}
            return {"ok": True, "data": data}
    details = (completed.stderr or completed.stdout or "").strip().splitlines()
    tail = " | ".join(details[-3:]) if details else "no output"
    return {
        "ok": False,
        "error": mask_text(f"Could not import bot metadata: {tail}"),
    }
