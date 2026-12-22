"""Tests for the memory unit staleness check and its use on update."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

from fai_core.definitions.ai.frontends.pi import Pi
import pytest

from llm_prompts.cli import main
from llm_prompts.commands.constants import _AGENTS
from llm_prompts.install import try_install_memory_for
from llm_prompts.tools.services import Services
from llm_prompts.tools.unit.stale import (
    mark_rerendered,
    refresh_memory_unit,
    rendered_unit,
    reset_checked,
    unit_is_stale,
    unit_needs_update,
    unit_rerendered,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from contextlib import AbstractContextManager
    from pathlib import Path

AGENT = next(a for a in _AGENTS if a.startswith("p"))
NEW_UNIT = "[Service]\nTimeoutStopSec=15\n"


@pytest.fixture(autouse=True)
def _fresh_check() -> Iterator[None]:
    reset_checked()
    yield
    reset_checked()


@pytest.fixture
def fake_binary(tmp_path: Path) -> str:
    """A setup-service that pipes NEW_UNIT through sudo tee, like the real one."""
    script = tmp_path / "memory-bin"
    script.write_text(
        f"#!/bin/sh\nprintf '{NEW_UNIT}' | sudo tee /etc/systemd/system/x.service\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    return str(script)


@pytest.fixture
def path_binary(tmp_path: Path) -> str:
    """A setup-service that writes the PATH it sees into the unit, like mcp-memory."""
    script = tmp_path / "memory-path-bin"
    script.write_text(
        "#!/bin/sh\nprintf '[Service]\\nEnvironment=PATH=%s\\n' \"$PATH\""
        " | sudo tee /etc/systemd/system/x.service\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    return str(script)


def _unit(tmp_path: Path, text: str) -> AbstractContextManager[object]:
    unit = tmp_path / "memory.service"
    unit.write_text(text, encoding="utf-8")
    return patch(
        "llm_prompts.tools.unit.stale.services",
        return_value=Services(unit, tmp_path / "memory.db"),
    )


@pytest.mark.real_io
def test_a_unit_missing_a_new_field_is_stale(tmp_path: Path, fake_binary: str) -> None:
    with _unit(tmp_path, "[Service]\n"):
        assert unit_is_stale(fake_binary)


@pytest.mark.real_io
def test_a_matching_unit_is_left_alone(tmp_path: Path, fake_binary: str) -> None:
    with _unit(tmp_path, NEW_UNIT):
        assert not unit_is_stale(fake_binary)


@pytest.mark.real_io
def test_the_stand_in_sudo_folder_is_not_in_the_rendered_path(
    tmp_path: Path, path_binary: str
) -> None:
    import os

    installed = f"[Service]\nEnvironment=PATH={os.environ.get('PATH', '')}\n"
    with _unit(tmp_path, installed):
        assert not unit_is_stale(path_binary)


@pytest.mark.real_io
def test_a_different_path_alone_is_not_stale(tmp_path: Path, path_binary: str) -> None:
    installed = "[Service]\nEnvironment=PATH=/somewhere/else\n"
    with _unit(tmp_path, installed):
        assert not unit_is_stale(path_binary)


@pytest.mark.real_io
def test_a_different_exec_start_is_stale(tmp_path: Path, path_binary: str) -> None:
    import os

    installed = (
        f"[Service]\nExecStart=/old\nEnvironment=PATH={os.environ.get('PATH', '')}\n"
    )
    with _unit(tmp_path, installed):
        assert unit_is_stale(path_binary)


def test_update_reruns_setup_service_for_a_stale_unit() -> None:
    with (
        patch("llm_prompts.install.memory_binary", return_value="mem"),
        patch("llm_prompts.install._run_tool", return_value=0) as run,
        patch("llm_prompts.install._memory_service_exists", return_value=True),
        patch("llm_prompts.tools.unit.stale.serves_another_home", return_value=False),
        patch("llm_prompts.tools.unit.stale.unit_needs_update", return_value=True),
        patch("llm_prompts.render.manifest.record_memory"),
    ):
        try_install_memory_for(Pi)
    assert ["mem", "setup-service"] in [c.args[0] for c in run.call_args_list]


def test_update_warns_when_the_stale_unit_cannot_be_updated() -> None:
    def run(args: list[str], *a: object, **k: object) -> int:
        return 1 if args[1] == "setup-service" else 0

    with (
        patch("llm_prompts.install.memory_binary", return_value="mem"),
        patch("llm_prompts.install._run_tool", side_effect=run),
        patch("llm_prompts.install._memory_service_exists", return_value=True),
        patch("llm_prompts.tools.unit.stale.serves_another_home", return_value=False),
        patch("llm_prompts.tools.unit.stale.unit_needs_update", return_value=True),
        patch("llm_prompts.tools.unit.stale.log") as log,
        patch("llm_prompts.render.manifest.record_memory"),
    ):
        try_install_memory_for(Pi)
    assert any(
        c.args[0] == "warn" and "service unit" in c.args[1] for c in log.call_args_list
    )


def test_update_leaves_a_matching_unit_alone() -> None:
    with (
        patch("llm_prompts.install.memory_binary", return_value="mem"),
        patch("llm_prompts.install._run_tool", return_value=0) as run,
        patch("llm_prompts.install._memory_service_exists", return_value=True),
        patch("llm_prompts.tools.unit.stale.serves_another_home", return_value=False),
        patch("llm_prompts.tools.unit.stale.unit_needs_update", return_value=False),
        patch("llm_prompts.render.manifest.record_memory"),
    ):
        try_install_memory_for(Pi)
    assert ["mem", "setup-service"] not in [c.args[0] for c in run.call_args_list]


def test_update_skips_the_rerun_for_a_service_serving_another_home() -> None:
    with (
        patch("llm_prompts.install.memory_binary", return_value="mem"),
        patch("llm_prompts.install._run_tool", return_value=0) as run,
        patch("llm_prompts.install._memory_service_exists", return_value=True),
        patch("llm_prompts.tools.unit.stale.serves_another_home", return_value=True),
        patch("llm_prompts.tools.unit.stale.unit_needs_update", return_value=True),
        patch("llm_prompts.render.manifest.record_memory"),
    ):
        try_install_memory_for(Pi)
    assert ["mem", "setup-service"] not in [c.args[0] for c in run.call_args_list]


def test_the_stale_check_runs_once_per_process() -> None:
    reset_checked()
    with patch("llm_prompts.tools.unit.stale.unit_is_stale", return_value=True) as chk:
        assert unit_needs_update("mem")
        assert not unit_needs_update("mem")
    assert chk.call_count == 1


def test_the_another_home_skip_is_checked_once_per_process() -> None:
    reset_checked()
    with (
        patch("llm_prompts.install._memory_service_exists", return_value=True),
        patch(
            "llm_prompts.tools.unit.stale.serves_another_home", return_value=True
        ) as serves,
    ):
        refresh_memory_unit("mem")
        refresh_memory_unit("mem")
    assert serves.call_count == 1


def test_a_successful_re_render_marks_the_service_for_restart() -> None:
    with (
        patch("llm_prompts.install.memory_binary", return_value="mem"),
        patch("llm_prompts.install._run_tool", return_value=0),
        patch("llm_prompts.install._memory_service_exists", return_value=True),
        patch("llm_prompts.tools.unit.stale.serves_another_home", return_value=False),
        patch("llm_prompts.tools.unit.stale.unit_needs_update", return_value=True),
        patch("llm_prompts.render.manifest.record_memory"),
    ):
        try_install_memory_for(Pi)
    assert unit_rerendered()


def test_update_restarts_the_memory_service_after_a_unit_re_render() -> None:
    with (
        patch("sys.argv", ["llm-prompts", "update"]),
        patch(
            "llm_prompts.render.manifest.read_manifest",
            return_value={"demo": {"files": []}},
        ),
        patch("llm_prompts.cli._pull_local_sources", return_value=set()),
        patch("llm_prompts.tools.setup.config_path") as mock_config,
        patch("llm_prompts.install.main", return_value=frozenset()),
        patch("llm_prompts.commands.update_cmd.unit_rerendered", return_value=True),
        patch(
            "llm_prompts.commands.update_cmd.serves_another_home",
            return_value=False,
        ),
        patch("llm_prompts.cli._flush_memory_telemetry"),
        patch("llm_prompts.cli._auto_migrate_memory_db", return_value={}),
        patch("llm_prompts.cli._restart_memory_service") as restart,
        patch("llm_prompts.tools.plugins.pull_plugin_sources"),
        patch("llm_prompts.size.guard.snapshot_sources", return_value={}),
    ):
        mock_config.return_value.exists.return_value = False
        main()

    restart.assert_called_once()


def _update_with_unchanged_memory_source(*, stale: bool) -> tuple[MagicMock, MagicMock]:
    with (
        patch("sys.argv", ["prog", "update"]),
        patch(
            "llm_prompts.render.manifest.read_manifest",
            return_value={"demo": {"files": []}},
        ),
        patch("llm_prompts.cli._pull_local_sources", return_value=set()),
        patch("llm_prompts.tools.setup.config_path") as mock_config,
        patch("llm_prompts.install.main", return_value=frozenset()),
        patch("llm_prompts.install.memory_binary", return_value="mem"),
        patch("llm_prompts.install._run_tool", return_value=0) as run,
        patch("llm_prompts.install._memory_service_exists", return_value=True),
        patch("llm_prompts.tools.unit.stale.serves_another_home", return_value=False),
        patch("llm_prompts.tools.unit.stale.unit_needs_update", return_value=stale),
        patch(
            "llm_prompts.commands.update_cmd.serves_another_home",
            return_value=False,
        ),
        patch("llm_prompts.commands.update_cmd.memory_binary", return_value="mem"),
        patch("llm_prompts.commands.update_cmd.old_memory_source", return_value=None),
        patch("llm_prompts.cli._flush_memory_telemetry"),
        patch("llm_prompts.cli._auto_migrate_memory_db", return_value={}),
        patch("llm_prompts.cli._restart_memory_service") as restart,
        patch("llm_prompts.tools.plugins.pull_plugin_sources"),
        patch("llm_prompts.size.guard.snapshot_sources", return_value={}),
    ):
        mock_config.return_value.exists.return_value = False
        main()
    return run, restart


def test_update_with_an_unchanged_source_re_renders_a_stale_unit_and_restarts() -> None:
    run, restart = _update_with_unchanged_memory_source(stale=True)
    assert ["mem", "setup-service"] in [c.args[0] for c in run.call_args_list]
    restart.assert_called_once()


def test_update_with_an_unchanged_source_leaves_a_matching_unit_alone() -> None:
    run, restart = _update_with_unchanged_memory_source(stale=False)
    assert ["mem", "setup-service"] not in [c.args[0] for c in run.call_args_list]
    restart.assert_not_called()


def test_the_service_is_not_checked_when_it_serves_another_home() -> None:
    with (
        patch("llm_prompts.install.memory_binary", return_value="mem"),
        patch("llm_prompts.install._run_tool", return_value=0),
        patch("llm_prompts.install._memory_service_exists", return_value=True),
        patch("llm_prompts.tools.unit.stale.serves_another_home", return_value=True),
        patch("llm_prompts.tools.unit.stale.unit_needs_update") as needs,
        patch("llm_prompts.render.manifest.record_memory"),
    ):
        try_install_memory_for(Pi)
    needs.assert_not_called()


def test_install_restarts_the_memory_service_after_a_unit_re_render() -> None:
    def rerender(*a: object, **k: object) -> None:
        mark_rerendered()

    with (
        patch("sys.argv", ["prog", "install", AGENT, "--no-update"]),
        patch("llm_prompts.install.main", return_value=frozenset()),
        patch("llm_prompts.install.try_install_memory_for", side_effect=rerender),
        patch(
            "llm_prompts.tools.services.serves_another_home",
            return_value=False,
        ),
        patch("llm_prompts.cli._restart_memory_service") as restart,
    ):
        main()
    restart.assert_called_once()


CUSTOM_DB = "/data/custom/memory.db"


def _installed_with_db(path: str) -> str:
    return f"[Service]\nExecStart=/old\nEnvironment=MCP_MEMORY_DB_PATH={path}\n"


@pytest.mark.real_io
def test_stale_check_renders_with_the_installed_db_path(tmp_path: Path) -> None:
    script = tmp_path / "memory-args-bin"
    script.write_text(
        "#!/bin/sh\nprintf '[Service]\\nExecStart=%s\\n' \"$*\""
        " | sudo tee /etc/systemd/system/x.service\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    with _unit(tmp_path, _installed_with_db(CUSTOM_DB)):
        assert unit_is_stale(str(script))
        rendered = rendered_unit(str(script), CUSTOM_DB)
    assert rendered is not None
    assert f"--db-path {CUSTOM_DB}" in rendered


def test_refresh_keeps_a_custom_db_path(tmp_path: Path) -> None:
    with (
        _unit(tmp_path, _installed_with_db(CUSTOM_DB)),
        patch("llm_prompts.install._run_tool", return_value=0) as run,
        patch("llm_prompts.install._memory_service_exists", return_value=True),
        patch("llm_prompts.tools.unit.stale.serves_another_home", return_value=False),
        patch("llm_prompts.tools.unit.stale.rendered_unit", return_value="x") as dry,
    ):
        refresh_memory_unit("mem")
    assert dry.call_args.args[1] == CUSTOM_DB
    assert ["mem", "setup-service", "--db-path", CUSTOM_DB] in [
        c.args[0] for c in run.call_args_list
    ]
