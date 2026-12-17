"""Tests for the note a running session gets after an install changed its files."""

from __future__ import annotations

import threading
from types import SimpleNamespace

from cline_hooks.frontends.pi import PiProtocol
import pytest

from llm_prompts import install
from llm_prompts.hooks.reinstall import AutoReinstallPlugin, _ReinstallDebouncer
from llm_prompts.hooks.update import notice
from llm_prompts.hooks.update.pending import PendingChecks

_PI_SPEC = PiProtocol.frontend_spec
assert _PI_SPEC is not None, "PiProtocol.frontend_spec must be set"
_SESSION_FRONTEND = _PI_SPEC.name


@pytest.fixture
def plugin(monkeypatch: pytest.MonkeyPatch) -> AutoReinstallPlugin:
    """A main-session plugin with no install changes and no TaskStart update check."""
    monkeypatch.delenv("CLAUDE_CODE_ENTRYPOINT", raising=False)
    monkeypatch.delenv("PI_CONTEXT_CHILD", raising=False)
    monkeypatch.delenv("PI_CONTEXT_HEADLESS", raising=False)
    monkeypatch.setattr(install, "_changes", {})
    monkeypatch.setattr(
        "llm_prompts.hooks.reinstall.AutoReinstallPlugin._on_task_start",
        lambda *_args, **_kwargs: None,
    )
    return AutoReinstallPlugin()


def _frontend(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setattr(
        "llm_prompts.hooks.reinstall.get_protocol",
        lambda: SimpleNamespace(frontend_spec=SimpleNamespace(name=name)),
    )


def _install(*changes: tuple[str, str, str, str]) -> None:
    """Write the marker of an install that made each (target, action, group, name)."""
    for target, action, group, name in changes:
        with install._target_scope(target):
            install._record_change(action, group, name)
    install._log_changes(tell_sessions=True)


def _tool_call(plugin: AutoReinstallPlugin, **kwargs: str) -> list[str]:
    result = plugin.on_hook(
        "PostToolUse", tool_name="read_file", parameters={}, task_id="t1", **kwargs
    )
    return result.notes if result else []


def _start(plugin: AutoReinstallPlugin, **kwargs: str) -> None:
    plugin.on_hook("TaskStart", task_id="t1", workspace_roots=[], **kwargs)


def test_a_running_pi_session_gets_one_note_on_its_next_tool_call(
    plugin: AutoReinstallPlugin, monkeypatch: pytest.MonkeyPatch
) -> None:
    _frontend(monkeypatch, _SESSION_FRONTEND)
    _start(plugin)
    _install(
        ("pi", "Updated", "rules", "git"),
        ("pi", "Installed", "skills", "tdd"),
        ("claude-code", "Updated", "rules", "only-claude"),
    )

    [note] = _tool_call(plugin)
    assert "rules (git)" in note
    assert "skills (tdd)" in note
    assert "only-claude" not in note
    assert "reload_now" in note
    assert "Only a session already running needs a reload" in note
    assert _tool_call(plugin) == []


def test_a_claude_code_session_is_told_to_start_a_new_session(
    plugin: AutoReinstallPlugin, monkeypatch: pytest.MonkeyPatch
) -> None:
    _frontend(monkeypatch, "claude-code")
    _start(plugin)
    _install(("claude-code", "Updated", "skills", "tdd"))

    [note] = _tool_call(AutoReinstallPlugin())
    assert "skills (tdd)" in note
    assert "new session" in note


def test_the_update_a_session_started_on_is_not_reported(
    plugin: AutoReinstallPlugin, monkeypatch: pytest.MonkeyPatch
) -> None:
    _frontend(monkeypatch, "pi")
    _install(("pi", "Updated", "rules", "git"))
    _start(plugin)

    assert _tool_call(plugin) == []


def _update_seen_by_session(monkeypatch: pytest.MonkeyPatch, change_name: str) -> None:
    """Make the session's frontend the target of an install that updated one rule."""
    _frontend(monkeypatch, _SESSION_FRONTEND)
    _install((_SESSION_FRONTEND, "Updated", "rules", change_name))


def test_a_new_session_after_an_auto_update_is_not_told_about_it(
    plugin: AutoReinstallPlugin, monkeypatch: pytest.MonkeyPatch
) -> None:
    _ReinstallDebouncer().store_notice([], "fingerprint")
    _update_seen_by_session(monkeypatch, "rule-0")
    _start(plugin)

    assert _tool_call(plugin) == []


def test_an_update_installed_after_this_sessions_own_check_started_is_reported(
    plugin: AutoReinstallPlugin, monkeypatch: pytest.MonkeyPatch
) -> None:
    PendingChecks().arm("t1", "fingerprint")
    _update_seen_by_session(monkeypatch, "rule-0")
    _start(plugin, source="resume")

    [note] = _tool_call(plugin)
    assert "rules (rule-0)" in note


def test_an_update_that_left_this_frontend_alone_is_not_reported(
    plugin: AutoReinstallPlugin, monkeypatch: pytest.MonkeyPatch
) -> None:
    _frontend(monkeypatch, "pi")
    _start(plugin)
    _install(("claude-code", "Updated", "rules", "git"))

    assert _tool_call(plugin) == []


def test_a_subagent_gets_no_note(
    plugin: AutoReinstallPlugin, monkeypatch: pytest.MonkeyPatch
) -> None:
    _frontend(monkeypatch, "pi")
    _start(plugin)
    _install(("pi", "Updated", "rules", "git"))

    assert _tool_call(plugin, agent_type="worker") == []


def test_a_pi_delegate_gets_no_note(
    plugin: AutoReinstallPlugin, monkeypatch: pytest.MonkeyPatch
) -> None:
    _frontend(monkeypatch, "pi")
    monkeypatch.setenv("PI_CONTEXT_CHILD", "1")
    _start(plugin)
    _install(("pi", "Updated", "rules", "git"))

    assert _tool_call(plugin) == []


def test_a_session_the_hooks_library_calls_a_subagent_gets_no_note(
    plugin: AutoReinstallPlugin, monkeypatch: pytest.MonkeyPatch
) -> None:
    _frontend(monkeypatch, "pi")
    monkeypatch.setattr(notice, "_hooks_is_subagent", lambda _kwargs: True)
    _start(plugin)
    _install(("pi", "Updated", "rules", "git"))

    assert _tool_call(plugin) == []


def test_the_next_user_prompt_gets_the_note_when_no_tool_runs(
    plugin: AutoReinstallPlugin, monkeypatch: pytest.MonkeyPatch
) -> None:
    _frontend(monkeypatch, "pi")
    _start(plugin)
    _install(("pi", "Updated", "rules", "git"))

    result = plugin.on_hook("UserPromptSubmit", task_id="t1", prompt="hi")
    assert result is not None
    assert "rules (git)" in result.notes[0]
    assert _tool_call(plugin) == []


def test_two_installs_before_the_next_tool_call_are_both_reported(
    plugin: AutoReinstallPlugin, monkeypatch: pytest.MonkeyPatch
) -> None:
    _frontend(monkeypatch, "pi")
    _start(plugin)
    _install(("pi", "Updated", "rules", "git"))
    _install(("claude-code", "Updated", "rules", "only-claude"))

    [note] = _tool_call(plugin)
    assert "rules (git)" in note
    assert "only-claude" not in note


def test_parallel_hook_workers_give_one_note(
    plugin: AutoReinstallPlugin, monkeypatch: pytest.MonkeyPatch
) -> None:
    _frontend(monkeypatch, "pi")
    _start(plugin)
    _install(("pi", "Updated", "rules", "git"))
    workers = [AutoReinstallPlugin() for _ in range(8)]
    barrier = threading.Barrier(len(workers))
    notes: list[str] = []

    def run(worker: AutoReinstallPlugin) -> None:
        barrier.wait()
        notes.extend(_tool_call(worker))

    threads = [threading.Thread(target=run, args=(w,)) for w in workers]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(notes) == 1


def test_a_session_cursor_never_moves_back(
    plugin: AutoReinstallPlugin, monkeypatch: pytest.MonkeyPatch
) -> None:
    _frontend(monkeypatch, "pi")
    _start(plugin)
    _install(("pi", "Updated", "rules", "git"))
    seen = notice._seen_path("t1")
    seen.write_text("99", encoding="utf-8")

    assert _tool_call(plugin) == []
    assert seen.read_text(encoding="utf-8").split()[0] == "99"


def test_a_pi_headless_run_gets_no_note(
    plugin: AutoReinstallPlugin, monkeypatch: pytest.MonkeyPatch
) -> None:
    _frontend(monkeypatch, "pi")
    monkeypatch.setenv("PI_CONTEXT_HEADLESS", "1")
    _start(plugin)
    _install(("pi", "Updated", "rules", "git"))

    assert _tool_call(plugin) == []


@pytest.mark.parametrize("source", ["compact", "resume"])
def test_a_compact_or_resume_start_keeps_an_unseen_update(
    plugin: AutoReinstallPlugin, monkeypatch: pytest.MonkeyPatch, source: str
) -> None:
    _frontend(monkeypatch, "pi")
    _start(plugin)
    _install(("pi", "Updated", "rules", "git"))
    _start(AutoReinstallPlugin(), source=source)

    [note] = _tool_call(AutoReinstallPlugin())
    assert "rules (git)" in note


def test_a_main_session_subagent_stop_drops_its_record(
    plugin: AutoReinstallPlugin, monkeypatch: pytest.MonkeyPatch
) -> None:
    _frontend(monkeypatch, "pi")
    _start(plugin)
    seen = notice._seen_path("t1")
    assert seen.exists()

    plugin.on_hook("SubagentStop", task_id="t1", agent_id="a1")
    assert seen.exists()
    plugin.on_hook("SubagentStop", task_id="t1")
    assert not seen.exists()


def test_an_idle_session_behind_the_kept_updates_is_told_to_reload(
    plugin: AutoReinstallPlugin, monkeypatch: pytest.MonkeyPatch
) -> None:
    _frontend(monkeypatch, "pi")
    _start(plugin)
    for index in range(notice._KEPT_UPDATES + 2):
        _install(("pi", "Updated", "rules", f"rule-{index}"))

    [note] = _tool_call(AutoReinstallPlugin())
    assert "more updates" in note
    assert "reload_now" in note


def test_a_caught_up_session_reads_no_marker_in_a_fresh_worker(
    plugin: AutoReinstallPlugin, monkeypatch: pytest.MonkeyPatch
) -> None:
    _frontend(monkeypatch, "pi")
    _start(plugin)
    _install(("pi", "Updated", "rules", "git"))
    assert _tool_call(AutoReinstallPlugin())

    def fail(*_args: object) -> None:
        raise AssertionError("the caught-up check took the slow path")

    monkeypatch.setattr(notice, "_updates", fail)
    monkeypatch.setattr(notice, "_locked", fail)
    assert _tool_call(AutoReinstallPlugin()) == []


def test_the_user_sees_each_version_change_with_its_changelog_link(
    plugin: AutoReinstallPlugin, monkeypatch: pytest.MonkeyPatch
) -> None:
    from llm_prompts.hooks.reinstall import _ReinstallDebouncer

    _frontend(monkeypatch, "pi")
    _start(plugin)
    _ReinstallDebouncer().store_notice(
        [
            (
                "[llm-prompts] update available (v1.0.0 -> v1.1.0):\n"
                "Changelog: https://example.test/CHANGELOG.md\n- feat: a thing"
            ),
            "Summarize these changes for the user.",
        ]
    )
    _install(("pi", "Updated", "rules", "git"))

    result = plugin.on_hook(
        "PostToolUse", tool_name="read_file", parameters={}, task_id="t1"
    )

    assert result
    [note] = result.notes
    assert "feat: a thing" not in note
    [user_note] = result.user_notes
    assert "llm-prompts" in user_note.user_text
    assert "v1.0.0 -> v1.1.0" in user_note.user_text
    assert "Changelog: https://example.test/CHANGELOG.md" in user_note.user_text
    assert "feat: a thing" not in user_note.user_text
