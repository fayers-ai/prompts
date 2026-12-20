"""Each push and PR gate denies the agent's call through the hook binary."""

from __future__ import annotations

import os
import sys
from typing import TYPE_CHECKING

from cline_hooks.state.files.disabled_plugins import disable
import pytest
from support.git_repo import git
from support.hooks.agent_call import (
    assert_blocked,
    record_review,
    shell_call,
    use_fresh_home,
)

from llm_prompts.guards.quality_scope import SINCE_FILE

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = [pytest.mark.real_io, pytest.mark.usefixtures("session")]

CREATE = "gh pr create --draft --repo acme/widgets --fill"
FAKE_GH = """\
#!{python}
import sys
print("me" if " user " in f" {{' '.join(sys.argv[1:])}} " else "")
"""


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the hook a fresh home, a `gh` listing no PRs and no skill gate."""
    use_fresh_home(tmp_path, monkeypatch)
    monkeypatch.delenv("PI_CONTEXT_TEST_CMD", raising=False)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(FAKE_GH.format(python=sys.executable))
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    disable("SkillGuardPlugin")


@pytest.fixture
def config(tmp_path: Path) -> Path:
    """Return the llm-prompts config dir the hook reads."""
    path = tmp_path / "config" / "llm-prompts"
    path.mkdir(parents=True)
    return path


@pytest.fixture
def branch(tmp_path: Path) -> Path:
    """Return a repo on a branch with one commit beyond `origin/HEAD`."""
    path = tmp_path / "repo"
    path.mkdir()
    git(path, "init", "-q", "-b", "main")
    git(path, "remote", "add", "origin", "git@github.com:someone/project.git")
    (path / "a.txt").write_text("a\n")
    git(path, "add", "-A")
    git(path, "commit", "-qm", "base")
    git(path, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(path, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    git(path, "checkout", "-qb", "feature")
    (path / "a.txt").write_text("b\n")
    git(path, "commit", "-qam", "change")
    return path


@pytest.fixture
def reviewed(branch: Path) -> Path:
    """Return the branch repo with both pr-review receipts for its diff."""
    record_review(branch)
    return branch


def test_push_needs_the_review_receipts(branch: Path) -> None:
    run = shell_call("git push origin feature", branch)
    assert_blocked(run, "MUST run the pr-review skill")


def test_push_with_a_listed_name_is_blocked(branch: Path, config: Path) -> None:
    (config / "internal-names.txt").write_text("acme-tool\n")
    (branch / "a.txt").write_text("uses Acme-Tool here\n")
    git(branch, "commit", "-qam", "name")
    run = shell_call("git push origin HEAD:feature", branch, real_process=True)
    assert_blocked(run, "`acme-tool`")


def test_push_with_quality_findings_is_blocked(
    branch: Path, config: Path, tmp_path: Path
) -> None:
    (config / "config.toml").write_text(
        "[quality]\nenabled = true\nagent_gate = true\n"
    )
    marker = tmp_path / "state" / "llm-prompts" / SINCE_FILE
    marker.parent.mkdir(parents=True)
    marker.write_text("0")
    (branch / "ruff.toml").write_text('[lint]\nselect = ["F401"]\n')
    (branch / "a.py").write_text("import os\n")
    git(branch, "add", "-A")
    git(branch, "commit", "-qm", "unused import")
    record_review(branch)
    run = shell_call("git push origin feature", branch, real_process=True)
    assert_blocked(run, "MUST fix these code-quality findings")


def test_pr_create_needs_the_review_receipts(branch: Path) -> None:
    assert_blocked(shell_call(CREATE, branch), "MUST run the pr-review skill")


def test_pr_create_needs_a_test_run(reviewed: Path) -> None:
    run = shell_call(CREATE, reviewed, {"PI_CONTEXT_TEST_CMD": "just"})
    assert_blocked(run, "pass on the current files before gh pr create")


def test_push_refuses_a_review_receipt_its_own_session_wrote(branch: Path) -> None:
    record_review(branch, session="s")
    run = shell_call("git push origin feature", branch)
    assert_blocked(run, "a separate reviewer session")


def test_pr_create_takes_a_review_receipt_another_session_wrote(
    branch: Path,
) -> None:
    record_review(branch, session="reviewer")
    run = shell_call(CREATE, branch, {"PI_CONTEXT_TEST_CMD": "just"})
    assert_blocked(run, "pass on the current files before gh pr create")


def test_pr_create_must_be_a_draft(tmp_path: Path) -> None:
    run = shell_call("gh pr create --fill --repo someone/prompts", tmp_path)
    assert_blocked(run, "MUST open the PR as a draft")


def test_pr_body_with_a_listed_name_is_blocked(tmp_path: Path, config: Path) -> None:
    (config / "internal-names.txt").write_text("acme-process\n")
    (tmp_path / "body.md").write_text("Run Acme-Process first.\n")
    run = shell_call("gh pr comment 1 --body-file body.md", tmp_path, real_process=True)
    assert_blocked(run, "`acme-process`")


def test_pr_create_in_a_contribute_repo_is_blocked(tmp_path: Path) -> None:
    run = shell_call("gh pr create --draft --fill --repo fayers-ai/prompts", tmp_path)
    assert_blocked(run, "`fai-prompts contribute open --repo fayers-ai/prompts")


def _issue_naming_notes(tmp_path: Path, config: Path, delimiter: str) -> str:
    """Write a file holding a listed name, and return an issue command naming it."""
    (config / "internal-names.txt").write_text("acme-process\n")
    (tmp_path / "notes.md").write_text("see acme-process\n")
    return (
        f"gh issue create --repo a/b --title t --body-file - <<{delimiter}\n"
        "Fix `notes.md` now.\nEOF\n"
    )


def test_expanding_heredoc_block_names_the_file(tmp_path: Path, config: Path) -> None:
    run = shell_call(
        _issue_naming_notes(tmp_path, config, "EOF"), tmp_path, real_process=True
    )
    assert_blocked(run, "notes.md`, whose text contains `acme-process`")


def test_quoted_heredoc_mentioning_a_file_is_allowed(
    tmp_path: Path, config: Path
) -> None:
    run = shell_call(
        _issue_naming_notes(tmp_path, config, "'EOF'"), tmp_path, real_process=True
    )
    assert (run.returncode, run.stderr) == (0, ""), run
