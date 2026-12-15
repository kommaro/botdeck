"""Metadata introspection must use the entry file's own folder."""

from __future__ import annotations

from pathlib import Path

from core.introspection import describe_bot_file


def test_describe_uses_bot_folder_for_imports_and_files(
    tmp_path: Path, project_root: Path
) -> None:
    helper_name = f"botdeck_meta_helper_{tmp_path.name.replace('-', '_')}"
    (tmp_path / f"{helper_name}.py").write_text(
        "VALUE = 'metadata-ok'\n", encoding="utf-8"
    )
    (tmp_path / "payload.txt").write_text("payload-ok", encoding="utf-8")
    path = tmp_path / "main.py"
    path.write_text(
        f"from pathlib import Path\n"
        f"from {helper_name} import VALUE\n"
        "from core.base_bot import BaseBot\n\n"
        "PAYLOAD = Path('payload.txt').read_text(encoding='utf-8')\n\n"
        "class FolderBot(BaseBot):\n"
        "    platform = 'discord'\n"
        "    requires_token = False\n\n"
        "    async def run(self):\n"
        "        return None\n\n"
        "    def describe(self):\n"
        "        return {'sibling': VALUE, 'payload': PAYLOAD}\n",
        encoding="utf-8",
    )

    result = describe_bot_file(path, project_root)

    assert result["ok"] is True, result
    assert result["data"] == {"sibling": "metadata-ok", "payload": "payload-ok"}
