"""A config file that still sets deleted settings installs."""

from __future__ import annotations

from typing import TYPE_CHECKING

from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.install.home import install_into

if TYPE_CHECKING:
    from pathlib import Path

    from fai_core import Frontend

_OLD_CONFIG = """
[afk]
max_work = 4
max_pending_asks = 2
[asks]
max_pending = 3
[claude]
mods = false
[context]
fold_shape = "result"
pace_minutes = "15 5"
[eta]
branch_types = "fix=fix feat=feature"
record_task_text = true
[forks]
max_live = 3
[maintenance]
dir = "~/maint"
enabled = true
[mcp]
full_schema_servers = ["memory"]
[memory]
watcher = true
[mods]
enabled = true
[output]
collapse_turns = true
no_yap = true
[session]
cache_compact_tokens = 0
compact_turns = 100
[tuning]
max_load_per_core = 2
[[watcher.custom]]
name = "demo"
[work]
afk_max_in_flight = 6
issue_sources = ["acme/app"]
max_discovered = 0
pin_user_approval = false
[projects."/p".work]
afk_max_in_flight = 5
"""


@pytest.mark.usefixtures("bare_tree")
@pytest.mark.parametrize("frontend", [ClaudeCode, Pi], ids=lambda f: f.name)
def test_install_ignores_deleted_settings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    isolated_config_dir: Path,
    frontend: type[Frontend],
) -> None:
    config = isolated_config_dir / "config.toml"
    config.write_text(_OLD_CONFIG, encoding="utf-8")
    home = tmp_path / "home"
    home.mkdir()

    install_into(tmp_path, monkeypatch, frontend, home, [])

    assert (home / frontend.base_path).is_dir()
    assert config.read_text(encoding="utf-8") == _OLD_CONFIG
