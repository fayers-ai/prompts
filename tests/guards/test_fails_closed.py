import pytest
from cline_hooks.core.plugin import HookResult, HooksPlugin, collect_hook_results

from llm_prompts.guards.artifact_text import ArtifactText
from llm_prompts.guards.commit_guard import CommitGuard, PrimaryCheckoutGuard


def _raise(*_args: object, **_kwargs: object) -> HookResult | None:
    raise ValueError("boom")


@pytest.mark.parametrize("guard", [CommitGuard, PrimaryCheckoutGuard, ArtifactText])
def test_a_guard_that_raises_blocks_the_shell_call(
    guard: type[HooksPlugin], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(guard, "on_hook", _raise)
    result = collect_hook_results([guard()], "PreShell", command="git commit -m x")
    assert result.block
    assert f"cline-hook plugins --disable {guard.__name__}" in result.block
