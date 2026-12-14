from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from llm_prompts.config.claude.env import try_set_claude_code_env
from llm_prompts.install import (
    _disallow_update_claude_code,
    _remove_claude_permissions,
    try_allow_update_claude_code,
)
from llm_prompts.install.claude_statusline import (
    install_claude_statusline,
    remove_claude_statusline,
)
from llm_prompts.install.permissions import _seed_claude_permissions

if TYPE_CHECKING:
    from collections.abc import Callable


def _install_statusline() -> None:
    script = Path.home() / "statusline.js"
    script.write_text("x", encoding="utf-8")
    install_claude_statusline(script)


def _seed() -> None:
    _seed_claude_permissions([], None)


def _remove_permissions() -> None:
    path = str((Path.home() / ".claude" / "settings.json").resolve())
    _remove_claude_permissions({path: {"owned": {"allow": ["x"]}, "pending": {}}})


_PERMISSIONS = ['{"permissions": []}', '{"permissions": {"allow": "x"}}']
_ENV = ['{"env": []}']
_CASES = [
    (writer, text)
    for writer, specific in [
        (try_allow_update_claude_code, _PERMISSIONS),
        (_disallow_update_claude_code, _PERMISSIONS),
        (_seed, _PERMISSIONS),
        (_remove_permissions, _PERMISSIONS),
        (try_set_claude_code_env, _ENV),
        (_install_statusline, []),
        (remove_claude_statusline, []),
    ]
    for text in ["{not json", "[]", *specific]
]


@pytest.mark.parametrize(
    ("writer", "text"), _CASES, ids=lambda v: getattr(v, "__name__", v)
)
def test_writer_leaves_unusable_settings_alone(
    isolated_home: Path, writer: Callable[[], object], text: str
) -> None:
    path = isolated_home / ".claude" / "settings.json"
    path.parent.mkdir(parents=True)
    path.write_text(text, "utf-8")

    writer()

    assert path.read_text("utf-8") == text
