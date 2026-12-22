"""Raise a frontend's doc size limit in its config for an oversized rules file."""

from __future__ import annotations

import tomllib
from typing import TYPE_CHECKING

from llm_prompts.common.console import log
from llm_prompts.render.template import _read_text

if TYPE_CHECKING:
    from pathlib import Path


def ensure_doc_limit(config_path: Path, rules_path: Path, limit: int) -> None:
    """Raise project_doc_max_bytes when the joined rules file would be truncated.

    A frontend truncates its rules file at ``project_doc_max_bytes`` (default
    ``limit``). When the generated rules file exceeds that and the config does not
    already set the key, insert the next power of two above the file size before the
    first table header so the full file is loaded.

    Args:
        config_path: Path to the frontend's config file.
        rules_path: Path to the generated joined rules file.
        limit: The size at which the frontend truncates the rules file.
    """
    if not rules_path.exists() or not config_path.exists():
        return
    size = rules_path.stat().st_size
    if size <= limit:
        return
    raised = 1 << size.bit_length()

    text = _read_text(config_path)
    try:
        if "project_doc_max_bytes" in tomllib.loads(text):
            return
    except tomllib.TOMLDecodeError:
        log("warn", f"Could not parse {config_path}; skipping doc-limit update.")
        return

    lines = text.splitlines(keepends=True)
    new_line = f"project_doc_max_bytes = {raised}\n"
    insert_at = next(
        (i for i, line in enumerate(lines) if line.lstrip().startswith("[")),
        len(lines),
    )
    lines.insert(insert_at, new_line)
    config_path.write_text("".join(lines), encoding="utf-8")
    log("success", f"Set project_doc_max_bytes = {raised} in config.")
