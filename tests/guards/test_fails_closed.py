import fcntl
import sys

from cline_hooks.core.plugin import HookResult, HooksPlugin, collect_hook_results
import pytest

from llm_prompts.guards.artifact_text import ArtifactText
from llm_prompts.guards.commit_guard import CommitGuard
from llm_prompts.guards.full_read import FullReadGuard
from llm_prompts.guards.gate import GatePlugin
from llm_prompts.guards.managed_scope import ManagedScopeGuard
from llm_prompts.guards.pr.contribute import ContributeGuard
from llm_prompts.guards.primary_checkout import PrimaryCheckoutGuard
from llm_prompts.guards.review_limit import ReviewLimitGuard
from llm_prompts.guards.shell_rules import ShellRules
from llm_prompts.hooks.peer_sessions import PeerSessionsBlock
from llm_prompts.hooks.reinstall import AutoReinstallPlugin
from llm_prompts.hooks.removed_agents_notice import RemovedAgentsNotice
from llm_prompts.tools import auto_update

pytestmark = pytest.mark.platform_specific

GUARDS = [
    CommitGuard,
    PrimaryCheckoutGuard,
    ArtifactText,
    ShellRules,
    ReviewLimitGuard,
    ContributeGuard,
    FullReadGuard,
    ManagedScopeGuard,
]


def _raise(*_args: object, **_kwargs: object) -> HookResult | None:
    raise ValueError("boom")


@pytest.mark.parametrize("guard", GUARDS)
def test_a_guard_that_raises_blocks_the_shell_call(
    guard: type[HooksPlugin], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(guard, "on_hook", _raise)
    result = collect_hook_results([guard()], "PreShell", command="git commit -m x")
    assert result.block
    assert f"cline-hook plugins --disable {guard.__name__}" in result.block


class _HalfInstalled(GatePlugin):
    def on_hook(self, hook_name: str, **kwargs: object) -> HookResult | None:
        raise ImportError("cannot import name 'agent_levels' from 'llm_prompts.render'")


def test_a_guard_import_error_skips_the_guard_only_while_an_update_runs() -> None:
    auto_update.state_dir().mkdir(parents=True, exist_ok=True)
    with auto_update.lock_path().open("a") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        during = collect_hook_results([_HalfInstalled()], "PreShell", command="ls")
    after = collect_hook_results([_HalfInstalled()], "PreShell", command="ls")
    assert (bool(during.block), bool(after.block)) == (False, True)


def test_a_guard_import_error_skips_while_an_update_removed_the_update_module(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    auto_update.state_dir().mkdir(parents=True, exist_ok=True)
    with auto_update.lock_path().open("a") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        monkeypatch.setitem(sys.modules, "llm_prompts.tools.auto_update", None)
        result = collect_hook_results([_HalfInstalled()], "PreShell", command="ls")
    assert result.block is None


@pytest.mark.parametrize("guard", GUARDS)
def test_a_guard_checks_a_case_inside_a_loop_without_raising(
    guard: type[HooksPlugin],
) -> None:
    line = """while read f; do case "$f" in *'*'*) ;; esac; done"""
    result = collect_hook_results([guard()], "PreShell", command=line)
    assert (result.block, result.notes) == (None, [])


@pytest.mark.parametrize(
    ("plugin", "hook_name", "removed_module"),
    [
        (AutoReinstallPlugin, "Stop", "llm_prompts.common.session"),
        (PeerSessionsBlock, "TaskStart", "llm_prompts.hooks.update.notice"),
        (RemovedAgentsNotice, "TaskStart", "llm_prompts.install"),
    ],
)
def test_a_plugin_import_error_skips_the_plugin_quietly_only_while_an_update_runs(
    plugin: type[HooksPlugin],
    hook_name: str,
    removed_module: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, removed_module, None)
    auto_update.state_dir().mkdir(parents=True, exist_ok=True)
    with auto_update.lock_path().open("a") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        during = collect_hook_results([plugin()], hook_name, task_id="t1")
    after = collect_hook_results([plugin()], hook_name, task_id="t1")
    failed = f"{plugin.__name__} failed on {hook_name}"
    assert [failed in str(r.notes) for r in (during, after)] == [False, True]
