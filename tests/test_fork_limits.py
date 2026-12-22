"""Tests for the pi-context forks.json content."""

import json
from pathlib import Path
import re

from cline_hooks.quality.file_length import TEST_PATH
from conftest import DEFAULT_BRANCH_TYPES, PI_FORK_DEFAULTS
import pytest

from llm_prompts.common.exit_reason import ExitReason
from llm_prompts.pi.fork_limits import (
    FINDINGS_ERROR,
    claude_watchers_json,
    fork_limits_json,
    migrate_checkpoint_settings,
    watcher_errors,
)
from llm_prompts.pi.watchers.migrate import migrate_watcher_settings
from llm_prompts.size.limits import BYTES_PER_TOKEN
from llm_prompts.tools.repos import OWNER, REPO_NAMES

ISSUE_REPOS = [f"{OWNER}/{name}" for name in REPO_NAMES]
CONTRIBUTE = {
    "repos": ISSUE_REPOS,
    "ready": "fai-prompts contribute ready --repo {repo} --tier <tier> {number}",
}


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        (
            "[maintenance]\nenabled = true\n",
            {
                "maxReaders": 10,
                "maxLive": 10,
                "pinUserApproval": True,
                "requireTier": True,
                "ownBase": "pushed",
                "workspaceMarker": "",
                "workspaceCreate": "",
                "workspaceRemove": "",
                "maxWork": 3,
                "maxDiscovered": 5,
                "maxFileLines": 400,
                "maintenance": True,
            },
        ),
        (
            (
                '[watcher]\nmaintenance = true\nmaintenance_model = "cheap/small"\n'
                "maintenance_budget_usd = 2.5\n[memory]\nwatcher = true\n"
                'watcher_model = "cheap/tiny"\nwatcher_budget_usd = 1.5\n'
            ),
            {
                "maxReaders": 10,
                "maxLive": 10,
                "pinUserApproval": True,
                "requireTier": True,
                "ownBase": "pushed",
                "workspaceMarker": "",
                "workspaceCreate": "",
                "workspaceRemove": "",
                "maxWork": 3,
                "maxDiscovered": 5,
                "maxFileLines": 400,
                "maintenanceWatcher": True,
                "watcherModel": "cheap/small",
                "watcherBudgetUsd": 2.5,
                "memoryWatcher": True,
                "memoryWatcherModel": "cheap/tiny",
                "memoryWatcherBudgetUsd": 1.5,
            },
        ),
        (
            (
                '[watcher]\nagreeability = true\nagreeability_model = "cheap/small"\n'
                "agreeability_budget_usd = 0.5\n"
            ),
            {
                "maxReaders": 10,
                "maxLive": 10,
                "pinUserApproval": True,
                "requireTier": True,
                "ownBase": "pushed",
                "workspaceMarker": "",
                "workspaceCreate": "",
                "workspaceRemove": "",
                "maxWork": 3,
                "maxDiscovered": 5,
                "maxFileLines": 400,
                "agreeabilityWatcher": True,
                "agreeabilityWatcherModel": "cheap/small",
                "agreeabilityWatcherBudgetUsd": 0.5,
            },
        ),
        (
            (
                '[watcher]\nyappiness = true\nyappiness_model = "cheap/small"\n'
                "yappiness_budget_usd = 0.5\n"
            ),
            {
                "maxReaders": 10,
                "maxLive": 10,
                "pinUserApproval": True,
                "requireTier": True,
                "ownBase": "pushed",
                "workspaceMarker": "",
                "workspaceCreate": "",
                "workspaceRemove": "",
                "maxWork": 3,
                "maxDiscovered": 5,
                "maxFileLines": 400,
                "yappinessWatcher": True,
                "yappinessWatcherModel": "cheap/small",
                "yappinessWatcherBudgetUsd": 0.5,
            },
        ),
        (
            (
                '[watcher]\nwork = true\nwork_model = "cheap/small"\n'
                "work_budget_usd = 0.5\nwork_dry_run = true\n"
                '[[watcher.custom]]\nname = "w"\n'
                'dry_run = true\n[watcher.custom.flags]\na = "b"\n'
            ),
            {
                "maxReaders": 10,
                "maxLive": 10,
                "pinUserApproval": True,
                "requireTier": True,
                "ownBase": "pushed",
                "workspaceMarker": "",
                "workspaceCreate": "",
                "workspaceRemove": "",
                "maxWork": 3,
                "maxDiscovered": 5,
                "maxFileLines": 400,
                "workWatcher": True,
                "workWatcherModel": "cheap/small",
                "workWatcherBudgetUsd": 0.5,
                "workWatcherDryRun": True,
                "watchers": [
                    {
                        "name": "w",
                        "label": "w watcher",
                        "flags": {"a": "b"},
                        "model": "",
                        "budgetUsd": 0,
                        "scope": "lead",
                        "trigger": "turn",
                        "enabled": True,
                        "sessionEntry": "",
                        "context": [],
                        "isolate": False,
                        "dryRun": True,
                    }
                ],
            },
        ),
        (
            (
                '[watcher]\nmaintenance_model = "cheap/small"\n'
                "maintenance_budget_usd = 2.5\n[memory]\nwatcher = true\n"
                'watcher_model = "cheap/small"\nwatcher_budget_usd = 2.5\n'
            ),
            {
                "maxReaders": 10,
                "maxLive": 10,
                "pinUserApproval": True,
                "requireTier": True,
                "ownBase": "pushed",
                "workspaceMarker": "",
                "workspaceCreate": "",
                "workspaceRemove": "",
                "maxWork": 3,
                "maxDiscovered": 5,
                "maxFileLines": 400,
                "watcherModel": "cheap/small",
                "watcherBudgetUsd": 2.5,
                "memoryWatcher": True,
                "memoryWatcherModel": "cheap/small",
                "memoryWatcherBudgetUsd": 2.5,
            },
        ),
        (
            (
                "[watcher]\nmaintenance_budget_usd = 2.5\n"
                "[memory]\nwatcher = true\nwatcher_budget_usd = 0\n"
            ),
            {
                "maxReaders": 10,
                "maxLive": 10,
                "pinUserApproval": True,
                "requireTier": True,
                "ownBase": "pushed",
                "workspaceMarker": "",
                "workspaceCreate": "",
                "workspaceRemove": "",
                "maxWork": 3,
                "maxDiscovered": 5,
                "maxFileLines": 400,
                "watcherBudgetUsd": 2.5,
                "memoryWatcher": True,
            },
        ),
        (
            (
                '[watcher]\nmaintenance_model = "cheap/small"\n'
                "[memory]\nwatcher = false\n"
            ),
            {
                "maxReaders": 10,
                "maxLive": 10,
                "pinUserApproval": True,
                "requireTier": True,
                "ownBase": "pushed",
                "workspaceMarker": "",
                "workspaceCreate": "",
                "workspaceRemove": "",
                "maxWork": 3,
                "maxDiscovered": 5,
                "maxFileLines": 400,
                "watcherModel": "cheap/small",
            },
        ),
        (
            (
                '[[watcher.custom]]\nname = "forgetting"\n'
                'label = "Forgetting watcher"\n'
                'model = "cheap/small"\nbudget_usd = 0.5\nscope = "maintenance"\n'
                'session_entry = "forgetting-findings"\n'
                "[watcher.custom.flags]\n"
                'forgot_instruction = "ignored an instruction."\n'
                ""
            ),
            {
                "maxReaders": 10,
                "maxLive": 10,
                "pinUserApproval": True,
                "requireTier": True,
                "ownBase": "pushed",
                "workspaceMarker": "",
                "workspaceCreate": "",
                "workspaceRemove": "",
                "maxWork": 3,
                "maxDiscovered": 5,
                "maxFileLines": 400,
                "watchers": [
                    {
                        "name": "forgetting",
                        "label": "Forgetting watcher",
                        "flags": {"forgot_instruction": "ignored an instruction."},
                        "model": "cheap/small",
                        "budgetUsd": 0.5,
                        "scope": "maintenance",
                        "trigger": "turn",
                        "enabled": True,
                        "sessionEntry": "forgetting-findings",
                        "context": [],
                        "isolate": False,
                    }
                ],
            },
        ),
        (
            (
                "[memory]\ndistill = true\ndistill_budget_usd = 0.5\n"
                '[watcher]\nextensions = ["~/provider.ts"]\n'
                '[[watcher.custom]]\nname = "linker"\n'
                'after = "memory"\ntask = "Link each."\n'
                'tools = ["mcp__memory__search_nodes"]\n'
                '[watcher.custom.flags]\nlinked = "each link it made."\n'
            ),
            {
                "maxReaders": 10,
                "maxLive": 10,
                "pinUserApproval": True,
                "requireTier": True,
                "ownBase": "pushed",
                "workspaceMarker": "",
                "workspaceCreate": "",
                "workspaceRemove": "",
                "maxWork": 3,
                "maxDiscovered": 5,
                "maxFileLines": 400,
                "memoryDistill": True,
                "memoryDistillBudgetUsd": 0.5,
                "watcherExtensions": ["~/provider.ts"],
                "watchers": [
                    {
                        "name": "linker",
                        "label": "linker watcher",
                        "flags": {"linked": "each link it made."},
                        "model": "",
                        "budgetUsd": 0,
                        "scope": "lead",
                        "trigger": "turn",
                        "enabled": True,
                        "sessionEntry": "",
                        "tools": ["mcp__memory__search_nodes"],
                        "after": "memory",
                        "task": "Link each.",
                        "context": [],
                        "isolate": False,
                    }
                ],
            },
        ),
        (
            '[maintenance]\ndir = "~/maint"\n',
            {
                "maxReaders": 10,
                "maxLive": 10,
                "pinUserApproval": True,
                "requireTier": True,
                "ownBase": "pushed",
                "workspaceMarker": "",
                "workspaceCreate": "",
                "workspaceRemove": "",
                "maxWork": 3,
                "maxDiscovered": 5,
                "maxFileLines": 400,
                "maintenanceDir": "~",
            },
        ),
        (
            "[forks]\nmax_live = 2\nmax_readers = 4\n[work]\nmax_in_flight = 6\n",
            {
                "maxLive": 2,
                "maxReaders": 4,
                "pinUserApproval": True,
                "requireTier": True,
                "ownBase": "pushed",
                "workspaceMarker": "",
                "workspaceCreate": "",
                "workspaceRemove": "",
                "maxWork": 6,
                "maxDiscovered": 5,
                "maxFileLines": 400,
            },
        ),
    ],
)
def test_fork_limits_hold_only_the_values_that_are_set(
    isolated_config_dir: Path, config: str, expected: dict[str, object]
) -> None:
    (isolated_config_dir / "config.toml").write_text(config, encoding="utf-8")

    if "maintenanceDir" in expected:
        expected["maintenanceDir"] = str((Path.home() / "maint").resolve())
    assert json.loads(fork_limits_json()) == expected | {
        "afkFactor": 1.0,
        "afkMaxWork": 10,
        "maxPendingAsks": 10,
        "afkMaxPendingAsks": 5,
        "testPath": TEST_PATH.pattern,
        "maxGrownFileLines": 440,
        "contribute": CONTRIBUTE,
        "branchTypes": DEFAULT_BRANCH_TYPES,
        **PI_FORK_DEFAULTS,
    }


@pytest.mark.parametrize(
    ("pace", "expected"),
    [
        ('"20 10 2"', [20, 10, 2]),
        ('"5 0"', None),
        ("[20, 10, 2]", [20, 10, 2]),
        ("[5, 0]", None),
    ],
)
def test_fork_limits_hold_the_context_settings(
    isolated_config_dir: Path, pace: str, expected: list[int] | None
) -> None:
    (isolated_config_dir / "config.toml").write_text(
        "[context]\nceiling_tokens = 90000\nnudge_tokens = 5000\n"
        f'pace_minutes = {pace}\nfold_shape = "result"\n',
        encoding="utf-8",
    )

    limits = json.loads(fork_limits_json())
    assert (
        limits["ceilingTokens"],
        limits["nudgeTokens"],
        limits.get("paceMinutes"),
        limits["foldShape"],
    ) == (90000, 5000, expected, "result")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ('"a/b  c/d"', ["a/b", "c/d"]),
        ('""', None),
        ('["a/b", "c/d"]', ["a/b", "c/d"]),
        ("[]", None),
    ],
)
def test_fork_limits_hold_the_own_repos_setting(
    isolated_config_dir: Path, value: str, expected: list[str] | None
) -> None:
    (isolated_config_dir / "config.toml").write_text(
        f"[work]\nown_repos = {value}\n", encoding="utf-8"
    )

    assert json.loads(fork_limits_json()).get("ownRepos") == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ('["memory", "docs"]', ["memory", "docs"]),
        ("[]", None),
        ('"memory  docs"', ["memory", "docs"]),
        ('"memory, docs"', ["memory", "docs"]),
        ('""', None),
    ],
)
def test_fork_limits_hold_the_full_schema_servers_setting(
    isolated_config_dir: Path, value: str, expected: list[str] | None
) -> None:
    (isolated_config_dir / "config.toml").write_text(
        f"[mcp]\nfull_schema_servers = {value}\n", encoding="utf-8"
    )

    assert json.loads(fork_limits_json()).get("mcpFullSchemaServers") == expected


def test_fork_limits_hold_each_project_keys_pi_limits(
    isolated_config_dir: Path,
) -> None:
    (isolated_config_dir / "config.toml").write_text(
        '[projects."~/git/a".work]\nmax_in_flight = 5\n'
        '[projects."~/git/a".quality]\nmax_file_lines = 100\nenabled = true\n'
        '[projects."~/git/b".reviews]\nmax_in_flight = 1\n',
        encoding="utf-8",
    )

    assert json.loads(fork_limits_json())["projects"] == {
        str((Path.home() / "git" / "a").resolve()): {
            "maxWork": 5,
            "maxFileLines": 100,
            "maxGrownFileLines": 110,
        }
    }


def test_install_moves_pi_checkpoint_settings_only_into_unset_context_keys(
    isolated_config_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = isolated_config_dir / "config.toml"
    config.write_text("[context]\nnudge_tokens = 9000\n", encoding="utf-8")
    settings = tmp_path / "settings.json"
    settings.write_text("{not json", encoding="utf-8")
    assert migrate_checkpoint_settings(settings) == []

    old = {"ceilingTokens": 140000, "nudgeTokens": 1000, "paceMinutes": [10, 2]}
    settings.write_text(json.dumps({"llmPrompts": {"checkpoint": old}}), "utf-8")
    original = settings.read_text(encoding="utf-8")

    def changed(*_: object) -> None:
        raise ExitReason("config_changed")

    with monkeypatch.context() as patch:
        patch.setattr("llm_prompts.config.edit.save_doc", changed)
        assert "Rerun install" in migrate_checkpoint_settings(settings)[0]
    notes = migrate_checkpoint_settings(settings)

    assert [note.split(" Delete")[0] for note in notes] == [
        "Moved settings.json ceilingTokens to context.ceiling_tokens.",
        "settings.json nudgeTokens ignored, config.toml context.nudge_tokens wins.",
        "Moved settings.json paceMinutes to context.pace_minutes.",
    ]
    limits = json.loads(fork_limits_json())
    assert (limits["ceilingTokens"], limits["nudgeTokens"], limits["paceMinutes"]) == (
        140000,
        9000,
        [10, 2],
    )
    assert "pace_minutes = [10, 2]\n" in config.read_text(encoding="utf-8")
    assert settings.read_text(encoding="utf-8") == original


def test_watcher_errors_name_each_malformed_watchers_entry() -> None:
    config = {
        "watcher": {
            "custom": [
                {"flags": {"a": "b"}},
                {"name": "x", "flags": {}, "scope": "everywhere", "session_entry": ""},
                {"name": "ok", "flags": {"a": "b"}},
                {"name": "ok", "flags": {"a": "b"}},
                {"name": "z", "flags": {"a": "b"}, "context": "issues", "isolate": 1},
                {"name": "distill", "flags": {"a": "b"}},
                {
                    "name": "t",
                    "flags": {"a": "b"},
                    "tools": "x",
                    "after": "t",
                    "task": 1,
                },
                {
                    "name": "u",
                    "flags": {"a": "b"},
                    "tools": ["bash"],
                    "after": "memory",
                },
                {
                    "name": "v",
                    "flags": {"a": "b"},
                    "tools": ["mcp__memory__search_nodes"],
                },
                {
                    "name": "w",
                    "flags": {"a": "b"},
                    "tools": ["mcp__m"],
                    "after": "distill",
                },
                {"name": "y", "flags": {"a": "b"}, "tools": ["mcp__m"], "after": ["m"]},
                {"name": "s", "flags": {"a": "b"}, "after": "memory"},
                {
                    "name": "i",
                    "flags": {"a": "b"},
                    "tools": ["mcp__m"],
                    "after": "memory",
                    "isolate": True,
                },
                {"name": "work", "flags": {"a": "b"}, "dry_run": "yes"},
                {"name": "frustration", "flags": {"a": "b"}, "trigger": "always"},
            ]
        }
    }
    assert watcher_errors(config) == [
        "[[watcher.custom]] entry 1 needs a name",
        f"[[watcher.custom]] entry 2 {FINDINGS_ERROR}",
        "[[watcher.custom]] entry 2 scope must be one of lead, maintenance",
        "[[watcher.custom]] entry 2 session_entry must be a non-empty string",
        "[[watcher.custom]] entry 4 name ok is already taken",
        "[[watcher.custom]] entry 5 context must be a list of source names",
        "[[watcher.custom]] entry 5 isolate must be true or false",
        "[[watcher.custom]] entry 6 name distill is already taken",
        "[[watcher.custom]] entry 7 tools must be a list of MCP tool names",
        "[[watcher.custom]] entry 7 after must name a built-in or earlier watcher",
        "[[watcher.custom]] entry 7 task must be a string",
        "[[watcher.custom]] entry 8 tools must be a list of MCP tool names",
        "[[watcher.custom]] entry 9 after must name the watcher it runs after",
        "[[watcher.custom]] entry 10 after must not name a tool watcher",
        "[[watcher.custom]] entry 11 after must be a string",
        "[[watcher.custom]] entry 12 after needs tools",
        "[[watcher.custom]] entry 13 isolate does not apply to a tool watcher",
        "[[watcher.custom]] entry 14 name work is already taken",
        "[[watcher.custom]] entry 14 dry_run must be true or false",
        "[[watcher.custom]] entry 15 name frustration is already taken",
        "[[watcher.custom]] entry 15 trigger must be one of turn, user_message",
    ]


def test_watcher_findings_tables_reach_pi_as_flags(isolated_config_dir: Path) -> None:
    (isolated_config_dir / "config.toml").write_text(
        '[[watcher.custom]]\nname = "forgetting"\n'
        '[[watcher.custom.findings]]\nname = "forgot_instruction"\n'
        'look_for = "ignored an instruction."\n'
        "[[watcher.custom.findings]]\n"
        'name = "repeated_ask"\nlook_for = "asked twice."\n',
        encoding="utf-8",
    )
    assert json.loads(fork_limits_json())["watchers"][0]["flags"] == {
        "forgot_instruction": "ignored an instruction.",
        "repeated_ask": "asked twice.",
    }


def test_watcher_trigger_reaches_pi(isolated_config_dir: Path) -> None:
    (isolated_config_dir / "config.toml").write_text(
        '[[watcher.custom]]\nname = "tone"\ntrigger = "user_message"\n'
        '[watcher.custom.flags]\nangry = "the user is angry."\n'
        '[[watcher.custom]]\nname = "plain"\n[watcher.custom.flags]\nx = "y."\n',
        encoding="utf-8",
    )
    watchers = json.loads(fork_limits_json())["watchers"]
    assert [w["trigger"] for w in watchers] == ["user_message", "turn"]


def test_watcher_errors_name_a_malformed_findings_list() -> None:
    config = {
        "watcher": {
            "custom": [
                {"name": "a", "findings": [{"name": "x"}]},
                {
                    "name": "b",
                    "findings": [{"name": "x", "look_for": "y"}],
                    "flags": {},
                },
                {"name": "c", "findings": []},
            ]
        }
    }
    assert watcher_errors(config) == [
        f"[[watcher.custom]] entry {n} {FINDINGS_ERROR}" for n in (1, 2, 3)
    ]


EXTENSIONS = Path(__file__).parents[1] / "src/llm_prompts/prompts/pi/extensions"
TOKENS_TS = EXTENSIONS / "pi-context/tokens.ts"
OWN_RATIO = re.compile(
    r"(?i)(chars|bytes)_?per_?token\s*=|(0\)|\.length\)?|chars|bytes)\s*/\s*\d"
    r"|tokens\s*\*\s*\d"
)


@pytest.mark.parametrize(
    "line",
    [
        "const CHARS_PER_TOKEN = 4;",
        "const charsPerToken = 4;",
        "Math.ceil(task.length / 4)",
        "Math.ceil((a.length + b.length) / 4)",
        "reduce((sum, c) => sum + c, 0) / 4",
        "refreshChars: refreshTokens * 4",
        "Math.ceil(bytes / 3)",
    ],
)
def test_bytes_per_token_guard_flags_a_hardcoded_ratio(line: str) -> None:
    assert OWN_RATIO.search(line)


@pytest.mark.parametrize(
    "line", ["bytesToTokens(utf8Bytes(text))", "(read / tokens) * 100", "width / 2"]
)
def test_bytes_per_token_guard_passes_other_arithmetic(line: str) -> None:
    assert not OWN_RATIO.search(line)


def test_pi_extensions_take_the_bytes_per_token_ratio_from_one_source() -> None:
    """The TS fallback equals Python's ratio, and no other extension sets its own."""
    fallback = re.search(
        r"export const BYTES_PER_TOKEN = ([\d.]+);", TOKENS_TS.read_text()
    )
    hardcoded = [
        f"{path.relative_to(EXTENSIONS)}:{number}"
        for path in EXTENSIONS.rglob("*.ts")
        if path != TOKENS_TS and not path.name.endswith(".test.ts")
        for number, line in enumerate(path.read_text().splitlines(), 1)
        if OWN_RATIO.search(line)
    ]
    assert fallback
    assert float(fallback[1]) == BYTES_PER_TOKEN
    assert not hardcoded


def test_an_overlay_adds_action_watchers_that_the_user_config_overrides(
    isolated_config_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    overlay = tmp_path / "overlay"
    overlay.mkdir()
    entry = (
        '[[watchers]]\nname = "{0}"\nbefore = ["bash"]\n[watchers.flags]\na = "{0}"\n'
    )
    (overlay / "watchers.toml").write_text(
        entry.format("x") + entry.format("y"), "utf-8"
    )
    (isolated_config_dir / "config.toml").write_text(
        entry.format("y")
        .replace("bash", "web_search")
        .replace("[[watchers]]", "[[watcher.custom]]")
        .replace("[watchers.flags]", "[watcher.custom.flags]"),
        "utf-8",
    )
    monkeypatch.setattr(
        "llm_prompts.install._discover_overlay_paths", lambda **_: [overlay]
    )

    watchers = json.loads(fork_limits_json())["watchers"]

    assert [(each["name"], each["before"]) for each in watchers] == [
        ("x", ["bash"]),
        ("y", ["web_search"]),
    ]
    assert watcher_errors(
        {"watcher": {"custom": [{"name": "b", "flags": {"a": "b"}, "before": "bash"}]}}
    ) == ["[[watcher.custom]] entry 1 before must be a list of tool names"]


def test_an_overlay_tool_watcher_may_run_after_an_earlier_overlay_watcher(
    isolated_config_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    overlay = tmp_path / "overlay"
    overlay.mkdir()
    (overlay / "watchers.toml").write_text(
        '[[watchers]]\nname = "x"\n[watchers.flags]\na = "x"\n'
        '[[watchers]]\nname = "y"\nafter = "x"\ntools = ["mcp__s__t"]\n'
        '[watchers.flags]\na = "y"\n',
        "utf-8",
    )
    monkeypatch.setattr(
        "llm_prompts.install._discover_overlay_paths", lambda **_: [overlay]
    )

    watchers = json.loads(fork_limits_json())["watchers"]

    assert [each["name"] for each in watchers] == ["x", "y"]


def test_old_flat_watcher_settings_move_under_watcher(
    isolated_config_dir: Path,
) -> None:
    config = isolated_config_dir / "config.toml"
    config.write_text(
        '[maintenance]\nwatcher = true\nwatcher_model = "cheap/small"\n'
        'watcher_budget_usd = 2.5\nwatcher_memories = "suggest"\n'
        '[work]\nwatcher_dry_run = false\n[pi]\nwatcher_extensions = ["~/p.ts"]\n'
        '[memory]\nwatcher_claude_model = "sonnet"\n'
        '[[watchers]]\nname = "w"\n[watchers.flags]\na = "b"\n',
        "utf-8",
    )

    notes = migrate_watcher_settings()

    import tomllib

    moved = tomllib.loads(config.read_text("utf-8"))
    assert moved == {
        "maintenance": {"watcher_memories": "suggest"},
        "work": {},
        "pi": {},
        "memory": {},
        "watcher": {
            "memory": True,
            "memory_model": "cheap/small",
            "memory_budget_usd": 2.5,
            "maintenance": True,
            "maintenance_model": "cheap/small",
            "maintenance_budget_usd": 2.5,
            "work_dry_run": False,
            "extensions": ["~/p.ts"],
            "claude_model": "sonnet",
            "custom": [{"name": "w", "flags": {"a": "b"}}],
        },
    }
    assert "Moved maintenance.watcher_model to watcher.maintenance_model." in notes
    assert "Moved [[watchers]] to [[watcher.custom]]." in notes
    assert migrate_watcher_settings() == []


def test_a_set_watcher_key_wins_over_the_old_key(isolated_config_dir: Path) -> None:
    (isolated_config_dir / "config.toml").write_text(
        "[maintenance]\nwatcher = true\n[watcher]\nmaintenance = false\n", "utf-8"
    )

    assert migrate_watcher_settings() == [
        "maintenance.watcher ignored, config.toml watcher.maintenance wins."
    ]


def test_a_custom_watcher_keeps_its_own_claude_model(
    isolated_config_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    overlay = tmp_path / "overlay"
    overlay.mkdir()
    (overlay / "watchers.toml").write_text(
        '[[watchers]]\nname = "bad"\n'
        '[[watchers]]\nname = "a"\nclaude_model = "opus"\n[watchers.flags]\nx = "y."\n',
        "utf-8",
    )
    (isolated_config_dir / "config.toml").write_text(
        '[watcher]\nclaude_model = "haiku"\n'
        '[[watcher.custom]]\nname = "b"\n[watcher.custom.flags]\nx = "y."\n',
        "utf-8",
    )
    monkeypatch.setattr(
        "llm_prompts.install._discover_overlay_paths", lambda **_: [overlay]
    )

    watchers = json.loads(claude_watchers_json())["watchers"]

    assert [(each["name"], each["model"]) for each in watchers] == [
        ("a", "opus"),
        ("b", "haiku"),
    ]
    assert "claude_model" not in json.loads(fork_limits_json())["watchers"][0]


def test_claude_watchers_json_keeps_the_tool_watchers(
    isolated_config_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("llm_prompts.install._discover_overlay_paths", lambda **_: [])
    (isolated_config_dir / "config.toml").write_text(
        '[watcher]\nmemory = true\ndistill = true\nclaude_model = "haiku"\n'
        '[[watcher.custom]]\nname = "filer"\nafter = "memory"\ntask = "file it"\n'
        'tools = ["mcp__memory__search_nodes"]\n[watcher.custom.flags]\nx = "y."\n',
        "utf-8",
    )

    data = json.loads(claude_watchers_json())

    assert (data["memoryDistill"], data["memoryWatcherModel"]) == (True, "haiku")
    [custom] = data["watchers"]
    keys = ("name", "tools", "after", "task", "model")
    assert {key: custom[key] for key in keys} == {
        "name": "filer",
        "tools": ["mcp__memory__search_nodes"],
        "after": "memory",
        "task": "file it",
        "model": "haiku",
    }


def test_claude_watchers_json_holds_the_frustration_and_maintenance_watchers(
    isolated_config_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("llm_prompts.install._discover_overlay_paths", lambda **_: [])
    (isolated_config_dir / "config.toml").write_text(
        '[watcher]\nfrustration = true\nmaintenance = true\nclaude_model = "haiku"\n',
        "utf-8",
    )

    data = json.loads(claude_watchers_json())

    assert (data["frustrationWatcher"], data["frustrationWatcherModel"]) == (
        True,
        "haiku",
    )
    assert (data["maintenanceWatcher"], data["watcherModel"]) == (True, "haiku")


def test_claude_watchers_json_names_the_maintenance_dir_and_pi_queue_file(
    isolated_config_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PI_CODING_AGENT_DIR", raising=False)
    (isolated_config_dir / "config.toml").write_text(
        '[maintenance]\nenabled = true\ndir = "~/maint"\n', "utf-8"
    )

    data = json.loads(claude_watchers_json())

    assert data["maintenanceDir"] == str((Path.home() / "maint").resolve())
    queue = Path.home() / ".pi/agent/pi-context/maintenance-queue.jsonl"
    assert Path(data["maintenanceQueue"]).resolve() == queue.resolve()


def test_fork_limits_hold_the_eta_branch_types_setting(
    isolated_config_dir: Path,
) -> None:
    assert "fix=fix" in json.loads(fork_limits_json())["branchTypes"]
    (isolated_config_dir / "config.toml").write_text(
        '[eta]\nbranch_types = ["wip=chore"]\n', encoding="utf-8"
    )

    assert json.loads(fork_limits_json())["branchTypes"] == ["wip=chore"]


def test_watcher_extensions_default_to_the_provider_extensions(
    isolated_config_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent = tmp_path / "agent"
    provider = agent / "extensions" / "prov.ts"
    provider.parent.mkdir(parents=True)
    provider.write_text("pi.registerProvider(x)\n", encoding="utf-8")
    (agent / "extensions" / "other.ts").write_text("export {}\n", encoding="utf-8")
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(agent))

    assert json.loads(fork_limits_json())["watcherExtensions"] == [str(provider)]


def test_configured_watcher_extensions_replace_the_provider_default(
    isolated_config_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent = tmp_path / "agent"
    (agent / "extensions").mkdir(parents=True)
    (agent / "extensions" / "prov.ts").write_text("pi.registerProvider(x)\n")
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(agent))
    (isolated_config_dir / "config.toml").write_text(
        '[watcher]\nextensions = ["~/mine.ts"]\n', "utf-8"
    )

    assert json.loads(fork_limits_json())["watcherExtensions"] == ["~/mine.ts"]
