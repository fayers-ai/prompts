"""Tests for the settings command."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from conftest import FakeSubprocess, run_capturing_exit
from support.git_repo import git

from llm_prompts import telemetry_core
from llm_prompts.cli import main
from llm_prompts.config import tool_settings
from llm_prompts.config.settings import SETTINGS, configured, parse_value


@pytest.fixture(autouse=True)
def _no_tool_exports(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tool_settings, "load_tools", list)


def _run(monkeypatch: pytest.MonkeyPatch, *args: str) -> int | str | None:
    monkeypatch.setattr(sys, "argv", ["fai-prompts", "settings", *args])
    return run_capturing_exit(main)


def _write_config(config_dir: Path, text: str) -> None:
    (config_dir / "config.toml").write_text(text, encoding="utf-8")


def test_check_prints_values_with_defaults(
    isolated_config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _write_config(
        isolated_config_dir,
        '[[tools]]\nname = "llm-prompts"\nsource = "https://github.com/example/a.git"\n'
        '[update]\nauto = false\n[reviews.repos]\n"example/a" = 2\n'
        '[pi]\nruntime = "node"\n[work.repos]\n"example/b" = 9\n',
    )

    assert _run(monkeypatch, "--check") in (None, 0)

    out = capsys.readouterr().out
    assert out == (
        f"Config: {isolated_config_dir / 'config.toml'}\n"
        "\n"
        "Tools:\n"
        "  llm-prompts  https://github.com/example/a.git\n"
        "Plugins: none\n"
        "\n"
        "update.auto = false\n"
        "update.channel = latest (default)\n"
        "telemetry.enabled = true (default)\n"
        "reviews.max_in_flight = 5 (default)\n"
        "reviews.repos.example/a = 2\n"
        "reviews.require_local_review = true (default)\n"
        "contribute.keep_up_to_date = false (default)\n"
        "contribute.issue_branch_pattern = (?:^|/)issue-(\\d+)(?:$|[-/]) (default)\n"
        "reviews.max_in_flight_total = 0 (default)\n"
        "reviews.total_repos = [] (default)\n"
        "reviews.max_queued = 0 (default)\n"
        "benchmark.jobs = 4 (default)\n"
        "output.no_yap = false (default)\n"
        "design.adr_review = false (default)\n"
        "quality.enabled = false (default)\n"
        "quality.agent_gate = false (default)\n"
        "quality.max_file_lines = 400 (default)\n"
        "quality.max_function_size = 50 (default)\n"
        "quality.max_complexity = 10 (default)\n"
        "quality.max_test_ratio = 3 (default)\n"
        "quality.min_test_ratio_lines = 10 (default)\n"
        "forks.max_readers = 10 (default)\n"
        "forks.require_tier = true (default)\n"
        "forks.own_base = pushed (default)\n"
        "forks.workspace_marker =  (default)\n"
        "forks.workspace_create =  (default)\n"
        "forks.workspace_remove =  (default)\n"
        "asks.max_pending = 10 (default)\n"
        "work.pin_user_approval = true (default)\n"
        "work.max_in_flight = 3 (default)\n"
        "work.own_repos = [] (default)\n"
        "work.issue_sources = [] (default)\n"
        'eta.branch_types = ["fix=fix", "bugfix=fix", "feat=feature", '
        '"feature=feature", "refactor=refactor", "docs=docs", "test=test", '
        '"chore=chore"] (default)\n'
        "eta.record_task_text = false (default)\n"
        "work.own_repos_guard = false (default)\n"
        "work.comment_prefix =  (default)\n"
        "work.comment_prefix_repos = [] (default)\n"
        "work.eyes_reaction = false (default)\n"
        "mcp.full_schema_servers = [] (default)\n"
        "scope.managed = [] (default)\n"
        "afk.limit_factor = 1.0 (default)\n"
        "afk.max_work = 10 (default)\n"
        "afk.max_pending_asks = 5 (default)\n"
        "context.ceiling_tokens = 160000 (default)\n"
        "context.nudge_tokens = 25000 (default)\n"
        "context.pace_minutes = [15, 5] (default)\n"
        "context.fold_shape = message (default)\n"
        "tuning.warm_fork_max_tokens = 60000 (default)\n"
        "tuning.resume_rewind_tokens = 48000 (default)\n"
        "tuning.trim_step_tokens = 20000 (default)\n"
        "tuning.max_load_per_core = 1.5 (default)\n"
        "tuning.afk_target_forks = 10 (default)\n"
        "tuning.cache_miss_tokens = 20000 (default)\n"
        "tuning.shell_dirs = [] (default)\n"
        "maintenance.enabled = false (default)\n"
        "maintenance.dir =  (default)\n"
        "watcher.maintenance = false (default)\n"
        "watcher.maintenance_model =  (default)\n"
        "watcher.maintenance_budget_usd = 0.0 (default)\n"
        "watcher.frustration = false (default)\n"
        "watcher.frustration_model =  (default)\n"
        "watcher.frustration_budget_usd = 0.0 (default)\n"
        "watcher.memory = false (default)\n"
        "watcher.memory_model =  (default)\n"
        "watcher.claude_model = haiku (default)\n"
        "watcher.memory_budget_usd = 0.0 (default)\n"
        "watcher.distill = false (default)\n"
        "watcher.distill_budget_usd = 0.0 (default)\n"
        "watcher.work = false (default)\n"
        "watcher.work_model =  (default)\n"
        "watcher.work_budget_usd = 0.0 (default)\n"
        "watcher.work_dry_run = false (default)\n"
        "watcher.agreeability = false (default)\n"
        "watcher.agreeability_model =  (default)\n"
        "watcher.agreeability_budget_usd = 0.0 (default)\n"
        "watcher.yappiness = false (default)\n"
        "watcher.yappiness_model =  (default)\n"
        "watcher.yappiness_budget_usd = 0.0 (default)\n"
        "watcher.yappiness_block = false (default)\n"
        "session.compact_turns = 300 (default)\n"
        "session.compact_minutes = 120 (default)\n"
        "session.compact_tokens = 300000 (default)\n"
        "session.cache_compact_tokens = 150000 (default)\n"
        "session.cache_compact_minutes = 0 (default)\n"
        "watcher.extensions = [] (default)\n"
        "pi.claude_plugin_skills = true (default)\n"
        "pi.collapse_turns = false (default)\n"
        "claude.mods = true (default)\n"
        "claude.code_mode = false (default)\n"
        "\n"
        "Telemetry install id: none\n"
        "\nNo leftover files at old paths.\n"
    )


def test_check_prints_each_tools_settings_after_its_own(
    isolated_config_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _write_config(isolated_config_dir, "[update]\nauto = true\n")
    tool_file = tmp_path / "config.toml"
    tool_file.write_text("port = 9000\n", encoding="utf-8")
    schema = {"properties": {"port": {"default": 8000, "type": "integer"}}}
    monkeypatch.setattr(
        tool_settings,
        "load_tools",
        lambda: [
            tool_settings.Tool(
                "mcp-memory", tool_file, tool_settings.scalar_settings(schema)
            ),
            "cline-hooks: update it to show its settings",
        ],
    )

    _run(monkeypatch, "--check")

    assert capsys.readouterr().out.endswith(
        "\nTelemetry install id: none\n"
        f"\nmcp-memory: {tool_file}\n  port = 9000\n"
        "\ncline-hooks: update it to show its settings\n"
        "\nNo leftover files at old paths.\n"
    )


def test_check_prints_the_telemetry_install_id(
    isolated_config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _write_config(isolated_config_dir, "[update]\nauto = true\n")
    telemetry_core.update_state(install_id="example-install-id")

    _run(monkeypatch, "--check")

    assert capsys.readouterr().out.endswith(
        "\nTelemetry install id: example-install-id\n"
        "\nNo leftover files at old paths.\n"
    )


def test_id_prints_only_the_telemetry_install_id(
    isolated_config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    telemetry_core.update_state(install_id="example-install-id")

    assert _run(monkeypatch, "--id") is None

    assert capsys.readouterr().out == "example-install-id\n"


def test_id_prints_nothing_and_exits_nonzero_without_an_install_id(
    isolated_config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert _run(monkeypatch, "--id") == 1

    captured = capsys.readouterr()
    assert (captured.out, captured.err) == ("", "")


def test_check_lists_errors_and_exits_nonzero(
    isolated_config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _write_config(isolated_config_dir, "[update]\nauto = true\n")

    assert _run(monkeypatch, "--check") == 1

    captured = capsys.readouterr()
    assert "Tools: none\n" in captured.out
    assert captured.err == "Config must contain at least one [[tools]] entry.\n"


def test_check_reports_a_missing_config(
    isolated_config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert _run(monkeypatch, "--check") == 1

    assert capsys.readouterr().err == (
        "Config must contain at least one [[tools]] entry.\n"
    )


def test_check_reports_invalid_toml(
    isolated_config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _write_config(isolated_config_dir, "[tools")

    result = _run(monkeypatch, "--check")

    assert isinstance(result, str)
    assert "is not valid TOML" in result
    assert "No leftover files at old paths." in capsys.readouterr().out


def test_without_a_terminal_it_prints_the_report(
    isolated_config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _write_config(isolated_config_dir, "[update]\nauto = true\n")

    assert _run(monkeypatch) == 1

    assert capsys.readouterr().out.startswith("Config: ")


def test_check_redacts_credentials_in_sources_and_errors(
    isolated_config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _write_config(
        isolated_config_dir,
        '[[tools]]\nname = "a"\nsource = "https://user:hunter2@example.com/a.git"\n'
        '[[tools]]\nname = "b"\nsource = "ssh://git@example.com/b.git"\n'
        '[[tools]]\nname = "c"\nsource = "https://example.com/c.git?access_token=s3cret"\n'
        '[[plugins]]\nname = "p"\nsource = "ftp://tok3n@example.com/p"\n',
    )

    assert _run(monkeypatch, "--check") == 1

    captured = capsys.readouterr()
    assert "  a  https://<redacted>@example.com/a.git\n" in captured.out
    assert "  b  ssh://git@example.com/b.git\n" in captured.out
    assert "hunter2" not in captured.out + captured.err
    assert "tok3n" not in captured.out + captured.err
    assert "  c  https://example.com/c.git?<redacted>\n" in captured.out
    assert "s3cret" not in captured.out + captured.err
    assert "ftp://<redacted>@example.com/p" in captured.err


def test_check_rejects_a_benchmark_value_that_is_not_a_table(
    isolated_config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _write_config(
        isolated_config_dir,
        "benchmark = false\n"
        '[[tools]]\nname = "a"\nsource = "https://github.com/example/a.git"\n',
    )

    assert _run(monkeypatch, "--check") == 1

    assert "[benchmark] must be a table" in capsys.readouterr().err


@pytest.mark.parametrize(
    "name", ["benchmark.jobs", "work.max_in_flight", "afk.max_work"]
)
@pytest.mark.parametrize("value", ["0", "-1", '"4"', "true"])
def test_check_rejects_a_count_below_one(
    isolated_config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    name: str,
    value: str,
) -> None:
    table, key = name.split(".")
    _write_config(
        isolated_config_dir,
        '[[tools]]\nname = "a"\nsource = "https://github.com/example/a.git"\n'
        f"[{table}]\n{key} = {value}\n",
    )

    assert _run(monkeypatch, "--check") == 1

    assert f"{name} must be at least 1, got" in capsys.readouterr().err


@pytest.mark.parametrize("value", ["0", "-0.5", '"2"', "true"])
def test_check_rejects_an_afk_factor_that_is_not_above_zero(
    isolated_config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    value: str,
) -> None:
    _write_config(
        isolated_config_dir,
        '[[tools]]\nname = "a"\nsource = "https://github.com/example/a.git"\n'
        f"[afk]\nlimit_factor = {value}\n",
    )

    assert _run(monkeypatch, "--check") == 1

    assert "afk.limit_factor must be a number above 0" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("line", "error"),
    [
        ('[context]\npace_minutes = "15 0"', "context.pace_minutes must be"),
        ("[context]\npace_minutes = 15", "context.pace_minutes must be"),
        ('[context]\npace_minutes = ["15"]', "context.pace_minutes must be"),
        ("[context]\npace_minutes = [15, 0]", "context.pace_minutes must be"),
        ('[context]\nfold_shape = "x"', "context.fold_shape must be one of"),
        ("[context]\nceiling_tokens = 0", "context.ceiling_tokens must be at least 1"),
        ("[tuning]\nmax_load_per_core = 0", "tuning.max_load_per_core must be"),
    ],
)
def test_check_rejects_a_bad_pi_setting(
    isolated_config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    line: str,
    error: str,
) -> None:
    _write_config(
        isolated_config_dir,
        f'[[tools]]\nname = "a"\nsource = "https://github.com/example/a.git"\n{line}\n',
    )

    assert _run(monkeypatch, "--check") == 1

    assert error in capsys.readouterr().err


def test_in_a_terminal_it_opens_the_editor(
    isolated_config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from llm_prompts.config.settings_app import SettingsApp

    opened: list[tuple[SettingsApp, bool]] = []
    monkeypatch.setattr("llm_prompts.config.settings._has_terminal", lambda: True)
    monkeypatch.setattr(
        SettingsApp, "run", lambda app, inline=False: opened.append((app, inline))
    )

    assert _run(monkeypatch) in (None, 0)

    assert [inline for _, inline in opened] == [False]
    assert capsys.readouterr().out == ""


def test_in_a_terminal_invalid_toml_exits_without_the_editor(
    isolated_config_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_config(isolated_config_dir, "[tools")
    monkeypatch.setattr("llm_prompts.config.settings._has_terminal", lambda: True)

    result = _run(monkeypatch)

    assert isinstance(result, str)
    assert "is not valid TOML" in result


@pytest.mark.parametrize(
    ("changed", "commands"),
    [
        ({"tools"}, [["fai-prompts", "setup"], ["fai-prompts", "update"]]),
        ({"plugins"}, [["fai-prompts", "update"]]),
        ({"tools", "plugins"}, [["fai-prompts", "setup"], ["fai-prompts", "update"]]),
    ],
)
def test_saving_changed_tools_or_plugins_installs_them(
    isolated_config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    fake_subprocess: FakeSubprocess,
    changed: set[str],
    commands: list[list[str]],
) -> None:
    from llm_prompts.config.settings_app import SettingsApp

    def saved(app: SettingsApp, inline: bool = False) -> bool:
        app.changed_tables = changed
        return True

    monkeypatch.setattr("llm_prompts.config.settings._has_terminal", lambda: True)
    monkeypatch.setattr(SettingsApp, "run", saved)

    assert _run(monkeypatch) in (None, 0)

    assert fake_subprocess.commands == commands
    assert capsys.readouterr().out == "".join(
        f"Ran `fai-prompts {argv[1]}`.\n" for argv in commands
    )


def test_a_failed_install_after_saving_exits_with_an_error(
    isolated_config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    fake_subprocess: FakeSubprocess,
) -> None:
    from llm_prompts.config.settings_app import SettingsApp

    def saved(app: SettingsApp, inline: bool = False) -> bool:
        app.changed_tables = {"tools", "plugins"}
        return True

    monkeypatch.setattr("llm_prompts.config.settings._has_terminal", lambda: True)
    monkeypatch.setattr(SettingsApp, "run", saved)
    fake_subprocess.on("fai-prompts", "setup", returncode=1)

    result = _run(monkeypatch)

    assert isinstance(result, str)
    assert "`fai-prompts setup` failed" in result
    assert fake_subprocess.commands == [["fai-prompts", "setup"]]


@pytest.mark.real_io
def test_configured_uses_the_longest_project_key_holding_a_path_or_its_worktree(
    isolated_config_dir: Path, tmp_path: Path
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "commit", "-q", "--allow-empty", "-m", "base")
    worktree = tmp_path / "wt"
    git(repo, "worktree", "add", "-q", str(worktree))
    _write_config(
        isolated_config_dir,
        f'[work]\nmax_in_flight = 2\n[projects."{tmp_path}".work]\nmax_in_flight = 4\n'
        f'[projects."{repo / "sub"}".work]\nmax_in_flight = 7\n',
    )

    assert configured("work.max_in_flight", worktree / "sub" / "new.py") == 7
    assert configured("work.max_in_flight", repo / "other") == 4
    assert configured("work.max_in_flight", tmp_path.parent) == 2
    assert configured("work.max_in_flight") == 2


def test_check_lists_project_overrides_and_rejects_bad_ones(
    isolated_config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _write_config(
        isolated_config_dir,
        '[[tools]]\nname = "a"\nsource = "https://github.com/example/a.git"\n'
        '[projects."~/git/a".work]\nmax_in_flight = 5\n'
        '[projects."~/git/b".work]\nmax_in_flight = 0\n'
        '[projects."~/git/b".forks]\nmax_readers = 2\n'
        '[projects."git/c".quality]\nenabled = true\n',
    )

    assert _run(monkeypatch, "--check") == 1

    captured = capsys.readouterr()
    assert 'projects."~/git/a".work.max_in_flight = 5\n' in captured.out
    assert captured.err.splitlines() == [
        'projects."~/git/b".work.max_in_flight must be at least 1, got 0',
        'projects."~/git/b".forks.max_readers is not a per-project setting',
        'projects."git/c" must be an absolute path or start with ~',
    ]


def test_check_shows_a_list_setting_as_a_toml_list(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    isolated_config_dir: Path,
) -> None:
    _write_config(
        isolated_config_dir,
        '[[tools]]\nname = "a"\nsource = "https://github.com/example/a.git"\n'
        '[mcp]\nfull_schema_servers = ["memory", "docs"]\n',
    )

    assert _run(monkeypatch, "--check") in (None, 0)

    assert 'mcp.full_schema_servers = ["memory", "docs"]\n' in capsys.readouterr().out


@pytest.mark.parametrize("key", ["full_schema_servers", "own_repos"])
@pytest.mark.parametrize("value", ["[1]", "3", '["memory", 2]'])
def test_check_rejects_a_list_setting_that_is_not_names(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    isolated_config_dir: Path,
    key: str,
    value: str,
) -> None:
    table = "mcp" if key == "full_schema_servers" else "work"
    _write_config(
        isolated_config_dir,
        '[[tools]]\nname = "a"\nsource = "https://github.com/example/a.git"\n'
        f"[{table}]\n{key} = {value}\n",
    )

    assert _run(monkeypatch, "--check") == 1

    error = capsys.readouterr().err
    assert f"{table}.{key} must be a list of strings" in error


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('["memory", "docs"]', ["memory", "docs"]),
        ("memory, docs", ["memory", "docs"]),
        ("memory docs", ["memory", "docs"]),
    ],
)
def test_parse_value_reads_a_list_as_a_toml_array_or_separated_names(
    text: str, expected: list[str]
) -> None:
    setting = next(s for s in SETTINGS if s.key == "full_schema_servers")

    assert parse_value(setting, text) == expected


@pytest.mark.parametrize("text", ["[1]", "[oops"])
def test_parse_value_rejects_a_list_that_is_not_names(text: str) -> None:
    setting = next(s for s in SETTINGS if s.key == "full_schema_servers")

    with pytest.raises(ValueError, match="must be a list of strings"):
        parse_value(setting, text)


@pytest.mark.parametrize(
    ("text", "expected"), [("[20, 10]", [20, 10]), ("20 10", [20, 10])]
)
def test_parse_value_reads_a_list_of_whole_numbers(
    text: str, expected: list[int]
) -> None:
    setting = next(s for s in SETTINGS if s.key == "pace_minutes")

    assert parse_value(setting, text) == expected


@pytest.mark.parametrize("text", ["[1, 0]", '["a"]', "a b"])
def test_parse_value_rejects_a_list_that_is_not_whole_numbers(text: str) -> None:
    setting = next(s for s in SETTINGS if s.key == "pace_minutes")

    with pytest.raises(ValueError, match=r"context\.pace_minutes must be"):
        parse_value(setting, text)


def test_get_prints_default_and_configured_value(
    isolated_config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert _run(monkeypatch, "get", "telemetry.enabled") in (None, 0)
    assert capsys.readouterr().out == "true\n"

    _write_config(isolated_config_dir, "[telemetry]\nenabled = false\n")
    assert _run(monkeypatch, "get", "telemetry.enabled") in (None, 0)
    assert capsys.readouterr().out == "false\n"


def test_set_writes_value_and_keeps_other_content(
    isolated_config_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_config(
        isolated_config_dir,
        "# my notes\n[update]\nauto = false  # keep\n[telemetry]\nenabled = true\n",
    )

    assert _run(monkeypatch, "set", "telemetry.enabled=false") in (None, 0)

    assert (isolated_config_dir / "config.toml").read_text(encoding="utf-8") == (
        "# my notes\n[update]\nauto = false  # keep\n[telemetry]\nenabled = false\n"
    )


def test_set_creates_missing_table_and_file(
    isolated_config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert _run(monkeypatch, "set", "reviews.max_in_flight=7") in (None, 0)

    assert (isolated_config_dir / "config.toml").read_text(encoding="utf-8") == (
        "[reviews]\nmax_in_flight = 7\n"
    )
    assert _run(monkeypatch, "get", "reviews.max_in_flight") in (None, 0)
    assert capsys.readouterr().out.endswith("7\n")


@pytest.mark.parametrize(
    "assignment",
    [
        "telemetry.nope=1",
        "nope.enabled=true",
        "telemetry.enabled",
        "telemetry.enabled=maybe",
        "reviews.max_in_flight=many",
    ],
)
def test_set_rejects_bad_input_and_leaves_file(
    isolated_config_dir: Path, monkeypatch: pytest.MonkeyPatch, assignment: str
) -> None:
    _write_config(isolated_config_dir, "[update]\nauto = false\n")

    assert _run(monkeypatch, "set", assignment) not in (None, 0)

    assert (isolated_config_dir / "config.toml").read_text(encoding="utf-8") == (
        "[update]\nauto = false\n"
    )


def test_get_rejects_unknown_key(
    isolated_config_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _run(monkeypatch, "get", "telemetry.nope") not in (None, 0)


def test_old_memory_watcher_keys_still_load(isolated_config_dir: Path) -> None:
    _write_config(
        isolated_config_dir,
        '[memory]\nwatcher = true\nwatcher_model = "p/old"\nwatcher_budget_usd = 2\n'
        "distill = true\ndistill_budget_usd = 3\n",
    )

    assert configured("watcher.memory") is True
    assert configured("watcher.memory_model") == "p/old"
    assert configured("watcher.memory_budget_usd") == 2
    assert configured("watcher.distill") is True
    assert configured("watcher.distill_budget_usd") == 3


def test_new_watcher_key_wins_over_the_old_one(isolated_config_dir: Path) -> None:
    _write_config(
        isolated_config_dir,
        '[memory]\nwatcher_model = "p/old"\n[watcher]\nmemory_model = "p/new"\n',
    )

    assert configured("watcher.memory_model") == "p/new"
