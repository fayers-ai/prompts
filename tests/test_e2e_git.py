"""End-to-end tests that run real git against temporary repositories."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any, Literal

import pytest
from conftest import load_skill_script, skill_script_path

from llm_prompts import cli
from llm_prompts.git import graceful, main_sync
from llm_prompts.git.replay import rebuild
from llm_prompts.git.sync import repo_state
from llm_prompts.hooks import remedies
from llm_prompts.tools import plugins, setup

_SCRIPT = skill_script_path("git-usage", "rewrite_range.py")


pytestmark = pytest.mark.real_io

_IDENTITY = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_SYSTEM": os.devnull,
    "GIT_AUTHOR_NAME": "Test",
    "GIT_AUTHOR_EMAIL": "test@example.com",
    "GIT_COMMITTER_NAME": "Test",
    "GIT_COMMITTER_EMAIL": "test@example.com",
    "GIT_CONFIG_COUNT": "3",
    "GIT_CONFIG_KEY_0": "core.fsync",
    "GIT_CONFIG_VALUE_0": "none",
    "GIT_CONFIG_KEY_1": "maintenance.auto",
    "GIT_CONFIG_VALUE_1": "false",
    "GIT_CONFIG_KEY_2": "init.templateDir",
    "GIT_CONFIG_VALUE_2": "",
}


def git(repo: Path, *args: str) -> str:
    """Run real git in repo and return stdout."""
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, **_IDENTITY},
    ).stdout.strip()


def commit_file(repo: Path, name: str, content: str, message: str) -> None:
    """Write a file and commit it."""
    is_new = not (repo / name).exists()
    (repo / name).write_text(content)
    if is_new:
        git(repo, "add", name)
    git(repo, "commit", "-q", "-a", "-m", message)


def subjects(repo: Path) -> list[str]:
    """Return the commit subjects of HEAD, newest first."""
    return git(repo, "log", "--format=%s").splitlines()


def copy_repo(source: Path, dest: Path, old_url: Path, new_url: Path) -> Path:
    """Copy a repository without spawning git, repointing its origin."""
    shutil.copytree(source, dest)
    config = dest / ".git" / "config"
    config.write_text(config.read_text().replace(str(old_url), str(new_url)))
    return dest


@pytest.fixture(autouse=True)
def git_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give real git a fixed identity and no user or system config."""
    for key, value in _IDENTITY.items():
        monkeypatch.setenv(key, value)


@pytest.fixture(scope="session")
def template(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    """Build once a bare upstream with one commit on main and a clone of it."""
    root = tmp_path_factory.mktemp("template")
    seed, bare, clone = root / "seed", root / "upstream.git", root / "clone"
    git(root, "init", "-q", "-b", "main", str(seed))
    commit_file(seed, "shared.txt", "base\n", "base")
    git(root, "clone", "-q", "--bare", str(seed), str(bare))
    git(root, "clone", "-q", str(bare), str(clone))
    return bare, clone


@pytest.fixture
def upstream(tmp_path: Path, template: tuple[Path, Path]) -> Path:
    """Return a per-test copy of the bare upstream."""
    return shutil.copytree(template[0], tmp_path / "upstream.git")


@pytest.fixture
def clone(tmp_path: Path, template: tuple[Path, Path], upstream: Path) -> Path:
    """Return a per-test clone tracking origin/main."""
    return copy_repo(template[1], tmp_path / "clone", template[0], upstream)


@pytest.fixture
def other(tmp_path: Path, template: tuple[Path, Path], upstream: Path) -> Path:
    """Return a second clone, used to push upstream changes."""
    return copy_repo(template[1], tmp_path / "other", template[0], upstream)


def push_commit(other: Path, name: str, content: str) -> None:
    """Push a new commit that rewrites shared.txt."""
    commit_file(other, "shared.txt", content, name)
    git(other, "push", "-q", "origin", "main")


def sync(clone: Path) -> list[str]:
    """Run the local-source pull on the clone and return its messages."""
    return cli._pull_one_local_source("core", str(clone)).messages


class TestRewriteRangeE2E:
    """e2e: rewrite_range.py drives a real `git rebase -i`."""

    @pytest.fixture
    def mod(self, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
        """Load the rewrite_range script as a module."""
        monkeypatch.syspath_prepend(str(_SCRIPT.parent))
        return load_skill_script("git-usage", "rewrite_range.py")

    def test_e2e_reorders_and_squashes_real_commits(
        self,
        mod: ModuleType,
        clone: Path,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        base = git(clone, "rev-parse", "HEAD")
        for name in "bcd":
            commit_file(clone, f"{name}.txt", name, f"feat: {name.upper()}")
        shas = git(clone, "log", "--reverse", "--format=%H", f"{base}..HEAD").split()
        plan = [
            {"sha": shas[1], "verb": "pick"},
            {"sha": shas[0], "verb": "pick"},
            {"sha": shas[2], "verb": "squash", "message": "feat: B and D"},
        ]
        plan_path = tmp_path / "plan.json"
        plan_path.write_text(json.dumps(plan))
        monkeypatch.chdir(clone)
        monkeypatch.setattr(sys, "argv", ["rewrite_range.py", str(plan_path), base])

        with pytest.raises(SystemExit) as exited:
            mod.main()

        assert exited.value.code == 0
        assert subjects(clone) == ["feat: B and D", "feat: C", "base"]
        assert git(clone, "status", "--porcelain") == ""

    def test_e2e_message_overrides_follow_plan_order(
        self,
        mod: ModuleType,
        clone: Path,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        base = git(clone, "rev-parse", "HEAD")
        for name in "bcde":
            commit_file(clone, f"{name}.txt", name, f"feat: {name.upper()}")
        shas = git(clone, "log", "--reverse", "--format=%H", f"{base}..HEAD").split()
        verbs = [("reword", None), ("reword", "feat: renamed C")]
        verbs += [("squash", None), ("squash", "feat: group")]
        plan = [
            {"sha": sha, "verb": verb, **({"message": msg} if msg else {})}
            for sha, (verb, msg) in zip(shas, verbs, strict=True)
        ]
        plan_path = tmp_path / "plan.json"
        plan_path.write_text(json.dumps(plan))
        monkeypatch.chdir(clone)
        monkeypatch.setattr(sys, "argv", ["rewrite_range.py", str(plan_path), base])

        with pytest.raises(SystemExit) as exited:
            mod.main()

        assert exited.value.code == 0
        assert subjects(clone) == ["feat: group", "feat: B", "base"]


class TestPullLocalSourceE2E:
    """e2e: syncing a real clone against a real upstream."""

    def test_e2e_fast_forward_then_diverged_clone_syncs_onto_upstream(
        self, clone: Path, other: Path
    ) -> None:
        push_commit(other, "upstream change", "up\n")

        assert sync(clone) == ["[core] pulled 1 new commit(s)"]
        assert subjects(clone) == ["upstream change", "base"]

        commit_file(clone, "local.txt", "local\n", "local change")
        push_commit(other, "second upstream change", "up again\n")

        assert sync(clone)[0] == "[core] rebased local commits onto 1 new commit(s)"
        assert subjects(clone) == [
            "local change",
            "second upstream change",
            "upstream change",
            "base",
        ]
        assert git(clone, "status", "--porcelain") == ""

    @pytest.mark.parametrize("upstream_moved", [False, True])
    @pytest.mark.parametrize("on_open_pr", [False, True])
    def test_e2e_warns_only_about_local_commits_on_no_open_pr(
        self, clone: Path, other: Path, on_open_pr: bool, upstream_moved: bool
    ) -> None:
        commit_file(clone, "local.txt", "local\n", "local change")
        if on_open_pr:
            for ref in ("heads/local", "pull/5/head", "pull/5/merge"):
                git(clone, "push", "-q", "origin", f"HEAD:refs/{ref}")
        if upstream_moved:
            push_commit(other, "upstream change", "up\n")

        messages = sync(clone)

        warning = (
            f"[core] warning: main holds 1 commit(s) on no open PR"
            f" ({git(clone, 'rev-parse', '--short', 'HEAD')}); drop them with:"
            f" cd {clone} && git reset --keep {main_sync.UPSTREAM}"
        )
        moved = ["[core] rebased local commits onto 1 new commit(s)"]
        assert messages == [
            *(moved if upstream_moved else []),
            *([] if on_open_pr else [warning]),
        ]

    def test_e2e_unpublished_leaves_out_recorded_copies(self, clone: Path) -> None:
        commit_file(clone, "local.txt", "local\n", "local change")
        identity = git(clone, "log", "-1", "--format=%at%x09%s")

        assert main_sync.unpublished(clone, "origin/main", {identity}) == []
        assert main_sync.unpublished(clone, "origin/main", set()) == [
            git(clone, "rev-parse", "--short", "HEAD")
        ]

    @pytest.mark.parametrize("subject", ["local change", "local change (#7)"])
    def test_e2e_unpublished_leaves_out_commits_on_the_followed_branch_past_the_release(
        self, clone: Path, other: Path, subject: str
    ) -> None:
        release = git(clone, "rev-parse", "HEAD")
        commit_file(clone, "local.txt", "local\n", "local change")
        content = "local\n" if subject == "local change" else "squashed\n"
        commit_file(other, "local.txt", content, subject)
        git(other, "push", "-q", "origin", "main")
        git(clone, "fetch", "-q")

        assert main_sync.unpublished(clone, release, set()) == []

    @pytest.mark.parametrize("identical", [False, True])
    def test_e2e_a_rewritten_main_stays_reachable_from_the_earlier_mains_ref(
        self, clone: Path, other: Path, identical: bool
    ) -> None:
        commit_file(clone, "local.txt", "local\n", "local change")
        if identical:
            commit_file(other, "local.txt", "local\n", "same change")
            git(other, "push", "-q", "origin", "main")
        else:
            push_commit(other, "upstream change", "up\n")
        git(clone, "fetch", "-q")
        head = git(clone, "rev-parse", "HEAD")

        result = main_sync.sync_diverged(clone)

        assert result.mode in {"rebased", "reset"}
        git(clone, "merge-base", "--is-ancestor", head, main_sync.EARLIER_MAINS_REF)

    def test_e2e_conflicting_local_commit_is_saved_on_a_branch_and_main_moves(
        self, clone: Path, other: Path
    ) -> None:
        commit_file(clone, "shared.txt", "local\n", "local change")
        local = git(clone, "rev-parse", "HEAD")
        push_commit(other, "upstream change", "up\n")

        outcome = cli._pull_one_local_source("core", str(clone))
        branch = f"llm-prompts/conflict-{local[:12]}"
        work = main_sync.resolve_worktree(clone).with_name(
            f"llm-prompts-reapply-{local[:12]}"
        )
        saved = (
            f"[core] local commits that a sync set aside are saved on branch"
            f" {branch}; reapply them with: cd {clone} && git worktree add {work}"
            f" {branch} && git -C {work} rebase main && git worktree remove {work}"
            f" && git switch main && git merge --ff-only {branch}"
            f" && git branch -d {branch}"
        )
        notes = [saved, remedies.REAPPLY_INSTRUCTION]
        assert outcome.failed is None
        assert outcome.messages == ["[core] moved main to 1 new commit(s)", *notes]
        assert cli._waiting_conflict_messages("core", str(clone)) == notes
        assert git(clone, "rev-parse", branch) == local
        assert git(clone, "status", "--porcelain") == ""
        assert subjects(clone) == ["upstream change", "base"]

    def test_e2e_a_saved_conflict_branch_whose_change_landed_upstream_is_not_reported(
        self, clone: Path, other: Path
    ) -> None:
        commit_file(clone, "shared.txt", "local\n", "local change")
        push_commit(other, "upstream change", "up\n")
        cli._pull_one_local_source("core", str(clone))
        assert main_sync.saved_conflicts(clone)
        push_commit(other, "local change", "local\n")
        git(clone, "pull", "-q", "--ff-only")

        assert main_sync.saved_conflicts(clone) == []

    @pytest.mark.parametrize(
        ("rule_file", "mode", "replayed", "main_subjects"),
        [
            ("shared.txt", "saved", 1, []),
            ("rule.txt", "squash-synced", 2, ["feat: rule"]),
        ],
    )
    def test_e2e_a_local_commit_whose_reworded_squash_merged_upstream_is_saved_or_replayed(
        self,
        clone: Path,
        other: Path,
        rule_file: str,
        mode: Literal["saved", "squash-synced"],
        replayed: int,
        main_subjects: list[str],
    ) -> None:
        lines = "".join(f"l{n}\n" for n in range(1, 11))
        push_commit(other, "chore: lines", lines)
        git(clone, "pull", "-q", "--ff-only")
        commit_file(clone, "other.txt", "other\n", "chore: other")
        commit_file(clone, rule_file, lines.replace("l2\n", "l2\nrule\n"), "feat: rule")
        local = git(clone, "rev-parse", "HEAD")
        push_commit(
            other, "feat: rule (#5)", lines.replace("l8\n", "l8\nreworded rule\n")
        )
        git(clone, "fetch", "-q")

        result = main_sync.sync_diverged(clone)

        branch = f"llm-prompts/conflict-{local[:12]}" if mode == "saved" else ""
        assert result == main_sync.SyncResult(mode, replayed=replayed, detail=branch)
        assert subjects(clone) == [
            *main_subjects,
            "chore: other",
            "feat: rule (#5)",
            "chore: lines",
            "base",
        ]
        conflict_tips = git(
            clone,
            "for-each-ref",
            "--format=%(objectname)",
            "refs/heads/llm-prompts/conflict-*",
        )
        assert conflict_tips == (local if branch else "")

    def test_e2e_only_conflicting_local_commits_stay_off_main(
        self, clone: Path, other: Path
    ) -> None:
        commit_file(clone, "local.txt", "local\n", "clean change")
        commit_file(clone, "shared.txt", "local\n", "conflicting change")
        local = git(clone, "rev-parse", "HEAD")
        push_commit(other, "upstream change", "up\n")
        git(clone, "fetch", "-q")

        result = main_sync.sync_diverged(clone)

        branch = f"llm-prompts/conflict-{local[:12]}"
        assert result == main_sync.SyncResult("saved", replayed=1, detail=branch)
        assert subjects(clone) == ["clean change", "upstream change", "base"]
        assert git(clone, "rev-parse", branch) == local

    def test_e2e_an_existing_conflict_branch_at_the_same_commit_is_kept(
        self, clone: Path, other: Path
    ) -> None:
        commit_file(clone, "shared.txt", "local\n", "local change")
        local = git(clone, "rev-parse", "HEAD")
        branch = f"llm-prompts/conflict-{local[:12]}"
        git(clone, "branch", branch)
        push_commit(other, "upstream change", "up\n")
        git(clone, "fetch", "-q")

        result = main_sync.sync_diverged(clone)

        assert result == main_sync.SyncResult("saved", detail=branch)
        assert git(clone, "rev-parse", branch) == local

    def test_e2e_a_stale_index_lock_is_named_with_its_remedy_and_main_is_untouched(
        self, clone: Path, other: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(repo_state, "git_running", lambda *_: False)
        commit_file(clone, "local.txt", "local\n", "local change")
        push_commit(other, "upstream change", "up\n")
        git(clone, "fetch", "-q")
        head = git(clone, "rev-parse", "HEAD")
        lock = clone / ".git" / "index.lock"
        lock.touch()

        messages = sync(clone)

        assert f"rm {lock}" in messages[1]
        assert git(clone, "rev-parse", "HEAD") == head

    def test_e2e_an_old_empty_unheld_index_lock_is_removed_and_the_sync_goes_on(
        self,
        clone: Path,
        other: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.setattr(repo_state, "git_running", lambda *_: False)
        push_commit(other, "upstream change", "up\n")
        git(clone, "fetch", "-q")
        lock = clone / ".git" / "index.lock"
        lock.touch()
        os.utime(lock, (1_000_000_000, 1_000_000_000))

        sync(clone)

        assert not lock.exists()
        assert git(clone, "rev-parse", "HEAD") == git(clone, "rev-parse", "origin/main")
        assert "removed the stale empty" in capsys.readouterr().err

    def test_e2e_an_old_empty_index_lock_that_a_git_may_hold_stays(
        self, clone: Path, other: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(repo_state, "git_running", lambda *_: True)
        push_commit(other, "upstream change", "up\n")
        git(clone, "fetch", "-q")
        lock = clone / ".git" / "index.lock"
        lock.touch()
        os.utime(lock, (1_000_000_000, 1_000_000_000))

        assert "may be in use" in sync(clone)[1]
        assert lock.exists()

    def test_e2e_a_lock_next_to_the_repo_is_never_removed_without_an_index_path(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(repo_state, "git_running", lambda *_: False)
        lock = tmp_path / ".lock"
        lock.touch()
        os.utime(lock, (1_000_000_000, 1_000_000_000))

        assert repo_state.clear_stale_lock(tmp_path, "") is None
        assert lock.exists()

    def test_e2e_a_fresh_or_non_empty_index_lock_stays(
        self, clone: Path, other: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(repo_state, "git_running", lambda *_: False)
        push_commit(other, "upstream change", "up\n")
        git(clone, "fetch", "-q")
        lock = clone / ".git" / "index.lock"
        lock.touch()
        assert "is stale" in sync(clone)[1]
        assert lock.exists()
        lock.write_text("x")
        os.utime(lock, (1_000_000_000, 1_000_000_000))
        assert "is stale" in sync(clone)[1]
        assert lock.exists()

    def test_e2e_a_stale_index_lock_is_called_stale_only_with_no_git_process(
        self, clone: Path, other: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        commit_file(clone, "local.txt", "local\n", "local change")
        push_commit(other, "upstream change", "up\n")
        git(clone, "fetch", "-q")
        (clone / ".git" / "index.lock").touch()

        monkeypatch.setattr(repo_state, "git_running", lambda *_: False)
        assert "is stale" in sync(clone)[1]
        monkeypatch.setattr(repo_state, "git_running", lambda *_: True)
        assert "is stale" not in sync(clone)[1]

    @pytest.mark.parametrize(
        ("comm", "cwd_in_repo", "held"),
        [
            ("gitstatusd-linux-x86_64", True, False),
            ("git", False, False),
            ("git", True, True),
        ],
    )
    def test_git_running_needs_a_real_git_in_the_repo(
        self, tmp_path: Path, comm: str, cwd_in_repo: bool, held: bool
    ) -> None:
        repo = tmp_path / "repo"
        repo.mkdir()
        lock = repo / ".git" / "index.lock"
        proc = tmp_path / "proc" / "123"
        proc.mkdir(parents=True)
        (proc / "comm").write_text(f"{comm}\n")
        (proc / "cwd").symlink_to(repo if cwd_in_repo else tmp_path)
        (proc / "fd").mkdir()

        assert repo_state.git_running(repo, lock, tmp_path / "proc") is held

    def test_git_running_is_true_where_a_process_holds_the_lock(
        self, tmp_path: Path
    ) -> None:
        repo = tmp_path / "repo"
        (repo / ".git").mkdir(parents=True)
        lock = repo / ".git" / "index.lock"
        lock.touch()
        proc = tmp_path / "proc" / "5"
        (proc / "fd").mkdir(parents=True)
        (proc / "comm").write_text("other\n")
        (proc / "cwd").symlink_to(tmp_path)
        (proc / "fd" / "3").symlink_to(lock)

        assert repo_state.git_running(repo, lock, tmp_path / "proc") is True

    def test_e2e_the_reapply_command_on_a_detached_head_lands_the_commits(
        self, clone: Path, other: Path
    ) -> None:
        commit_file(clone, "local.txt", "local\n", "local change")
        local = git(clone, "rev-parse", "HEAD")
        git(clone, "branch", f"llm-prompts/conflict-{local[:12]}")
        git(clone, "reset", "-q", "--hard", "HEAD^")
        git(clone, "switch", "-q", "--detach")

        [line] = main_sync.saved_conflicts(clone)
        subprocess.run(line.partition("reapply them with: ")[2], shell=True, check=True)

        assert git(clone, "rev-parse", "HEAD") == local
        assert main_sync.saved_conflicts(clone) == []

    def test_e2e_a_conflicting_reapply_leaves_the_checkout_on_main(
        self, clone: Path, other: Path
    ) -> None:
        commit_file(clone, "shared.txt", "local\n", "local change")
        push_commit(other, "upstream change", "up\n")
        cli._pull_one_local_source("core", str(clone))

        [line] = main_sync.saved_conflicts(clone)
        reapply = subprocess.run(
            line.partition("reapply them with: ")[2], shell=True, check=False
        )

        assert reapply.returncode == 1
        assert git(clone, "symbolic-ref", "--short", "HEAD") == "main"
        assert not Path(git(clone, "rev-parse", "--git-path", "rebase-merge")).exists()

    def test_e2e_a_branch_that_landed_by_squash_merge_is_not_named(
        self, clone: Path, other: Path
    ) -> None:
        commit_file(clone, "feature.txt", "one\n", "feat: one")
        commit_file(clone, "feature.txt", "two\n", "feat: two")
        branch = "llm-prompts/conflict-abcdef123456"
        git(clone, "branch", branch)
        git(clone, "reset", "-q", "--hard", "HEAD~2")
        commit_file(other, "feature.txt", "one\n", "feat: one (#4)")
        commit_file(other, "feature.txt", "two\n", "feat: two (#5)")
        commit_file(other, "feature.txt", "later\n", "fix: later edit (#6)")
        git(other, "push", "-q", "origin", "main")
        git(clone, "pull", "-q")

        assert main_sync.saved_conflicts(clone) == []

    def test_e2e_a_branch_whose_change_landed_under_another_subject_is_not_named(
        self, clone: Path, other: Path
    ) -> None:
        commit_file(clone, "feature.txt", "one\n", "feat: one")
        branch = "llm-prompts/conflict-abcdef123456"
        git(clone, "branch", branch)
        git(clone, "reset", "-q", "--hard", "HEAD~1")
        (other / "extra.txt").write_text("extra\n")
        git(other, "add", "extra.txt")
        commit_file(other, "feature.txt", "one\n", "feat: other title (#4)")
        commit_file(other, "feature.txt", "later\n", "fix: later edit (#6)")
        git(other, "push", "-q", "origin", "main")
        git(clone, "pull", "-q")

        assert main_sync.saved_conflicts(clone) == []

    def test_e2e_a_partly_landed_branch_is_reapplied_by_one_rebase_command(
        self, clone: Path, other: Path
    ) -> None:
        commit_file(clone, "landed.txt", "one\n", "feat: landed")
        commit_file(clone, "new.txt", "two\n", "feat: new")
        branch = "llm-prompts/conflict-abcdef123456"
        git(clone, "branch", branch)
        git(clone, "reset", "-q", "--hard", "HEAD~2")
        (other / "extra.txt").write_text("extra\n")
        git(other, "add", "extra.txt")
        commit_file(other, "landed.txt", "one\n", "feat: other title (#4)")
        commit_file(other, "landed.txt", "later\n", "fix: later edit (#6)")
        git(other, "push", "-q", "origin", "main")
        git(clone, "pull", "-q")

        [line] = main_sync.saved_conflicts(clone)
        command = line.partition("reapply them with: ")[2]
        assert "rebase main" in command
        assert "cherry-pick" not in command
        work = main_sync.resolve_worktree(clone).with_name(
            "llm-prompts-reapply-abcdef123456"
        )
        subprocess.run(" && ".join(command.split(" && ")[:2]), shell=True, check=True)
        subprocess.run(["git", "-C", str(work), "rebase", "main"], check=False)
        subprocess.run(["git", "-C", str(work), "rebase", "--skip"], check=True)
        subprocess.run(
            f"git worktree remove {work}"
            f" && git switch main && git merge --ff-only {branch}"
            f" && git branch -d {branch}",
            shell=True,
            check=True,
            cwd=clone,
        )

        assert git(clone, "show", "--format=%s", "--no-patch", "HEAD") == "feat: new"
        assert git(clone, "branch", "--list", branch) == ""

    def test_a_timeout_listing_the_files_leaves_the_commit_eligible_for_replay(
        self, clone: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def hang(argv: list[str], **kwargs: Any) -> None:
            raise subprocess.TimeoutExpired(argv, 1)

        monkeypatch.setattr(graceful, "run", hang)

        assert not main_sync._landed_as_change(clone, "HEAD", "HEAD", "HEAD")

    @pytest.mark.skipif(
        os.name != "posix" or sys.platform == "darwin",
        reason="needs non-UTF-8 file names",
    )
    def test_e2e_a_rebuild_drops_a_commit_with_an_unusual_file_name_that_landed_and_was_edited(
        self, clone: Path, other: Path
    ) -> None:
        name = "n\u00e4me \udcff\rwith space.txt"
        commit_file(clone, name, "new\n", "feat: new file")
        (other / "extra.txt").write_text("extra\n")
        git(other, "add", "extra.txt")
        commit_file(other, name, "new\n", "feat: other title")
        commit_file(other, name, "later\n", "fix: later edit")
        git(other, "push", "-q", "origin", "main")
        git(clone, "fetch", "-q")

        main_sync.sync_diverged(clone, "origin/main")

        assert git(clone, "rev-parse", "HEAD") == git(clone, "rev-parse", "origin/main")
        assert git(clone, "branch", "--list", "llm-prompts/conflict-*") == ""

    def test_e2e_a_rebuild_keeps_a_commit_whose_change_only_a_discarded_side_branch_held(
        self, clone: Path, other: Path
    ) -> None:
        commit_file(clone, "shared.txt", "base\n\nlocal\n", "ci: local copy")
        git(other, "switch", "-q", "-c", "side")
        (other / "extra.txt").write_text("extra\n")
        git(other, "add", "extra.txt")
        commit_file(other, "shared.txt", "base\n\nlocal\n", "ci: side copy")
        git(other, "switch", "-q", "main")
        commit_file(other, "shared.txt", "up\n", "fix: upstream edit")
        git(other, "merge", "-s", "ours", "--no-commit", "side")
        (other / "shared.txt").write_text("mixed\n")
        git(other, "add", "shared.txt")
        git(other, "commit", "-q", "-m", "merge side")
        git(other, "push", "-q", "origin", "main")
        git(clone, "fetch", "-q")

        main_sync.sync_diverged(clone, "origin/main")

        assert main_sync.saved_conflicts(clone) != []

    def test_e2e_a_rebuild_drops_a_commit_whose_change_upstream_moved_to_another_file(
        self, clone: Path, other: Path
    ) -> None:
        commit_file(clone, "new.txt", "new\n", "feat: new file")
        (other / "extra.txt").write_text("extra\n")
        git(other, "add", "extra.txt")
        commit_file(other, "new.txt", "new\n", "feat: new file (#4)")
        git(other, "mv", "new.txt", "moved.txt")
        git(other, "commit", "-q", "-m", "refactor: move it")
        git(other, "push", "-q", "origin", "main")
        git(clone, "fetch", "-q")

        main_sync.sync_diverged(clone, "origin/main")

        assert git(clone, "rev-parse", "HEAD") == git(clone, "rev-parse", "origin/main")

    def test_e2e_the_reapply_command_targets_the_synced_branch(
        self, clone: Path, other: Path
    ) -> None:
        commit_file(clone, "shared.txt", "local\n", "local change")
        branch = f"llm-prompts/conflict-{git(clone, 'rev-parse', 'HEAD')[:12]}"
        push_commit(other, "upstream change", "up\n")
        git(clone, "fetch", "-q")
        main_sync.sync_diverged(clone)
        git(clone, "switch", "-q", "-c", "feature")

        [line] = main_sync.saved_conflicts(clone)
        work = main_sync.resolve_worktree(clone).with_name(
            f"llm-prompts-reapply-{branch.removeprefix('llm-prompts/conflict-')}"
        )

        assert line.endswith(
            f"rebase main && git worktree remove {work} && git switch main"
            f" && git merge --ff-only {branch} && git branch -d {branch}"
        )

    def test_e2e_edits_are_restored_when_the_sync_raises(
        self, clone: Path, other: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        commit_file(clone, "local.txt", "local\n", "local change")
        (clone / "local.txt").write_text("edited\n")
        push_commit(other, "upstream change", "up\n")

        def fail(repo: Path, upstream: str) -> main_sync.SyncResult:
            raise RuntimeError("boom")

        monkeypatch.setattr(main_sync, "_sync_clean", fail)

        with pytest.raises(RuntimeError):
            main_sync.sync_diverged(clone, "origin/main")

        assert (clone / "local.txt").read_text() == "edited\n"
        assert git(clone, "stash", "list") == ""

    def test_e2e_only_the_stash_entry_of_this_sync_is_popped(
        self, clone: Path, other: Path
    ) -> None:
        (clone / "other.txt").write_text("older\n")
        git(clone, "add", "other.txt")
        git(clone, "stash", "push", "-q", "-m", "older work")
        commit_file(clone, "local.txt", "local\n", "local change")
        (clone / "local.txt").write_text("edited\n")
        push_commit(other, "upstream change", "up\n")
        git(clone, "fetch", "-q")

        main_sync.sync_diverged(clone, "origin/main")

        assert (clone / "local.txt").read_text() == "edited\n"
        assert not (clone / "other.txt").exists()
        assert git(clone, "stash", "list", "--format=%s").endswith("older work")

    def test_e2e_uncommitted_edits_are_kept_across_the_sync(
        self, clone: Path, other: Path
    ) -> None:
        commit_file(clone, "local.txt", "local\n", "local change")
        (clone / "local.txt").write_text("edited\n")
        git(clone, "add", "local.txt")
        (clone / "local.txt").write_text("edited again\n")
        push_commit(other, "upstream change", "up\n")

        messages = sync(clone)

        assert messages[0] == "[core] rebased local commits onto 1 new commit(s)"
        assert not any("stash" in message for message in messages)
        assert (clone / "local.txt").read_text() == "edited again\n"
        assert git(clone, "show", ":local.txt") == "edited"
        assert subjects(clone) == ["local change", "upstream change", "base"]
        assert git(clone, "stash", "list") == ""

    def test_e2e_edits_that_would_not_apply_keep_main_at_its_version(
        self, clone: Path, other: Path
    ) -> None:
        commit_file(clone, "local.txt", "local\n", "local change")
        local = git(clone, "rev-parse", "HEAD")
        (clone / "shared.txt").write_text("edited\n")
        push_commit(other, "upstream change", "up\n")

        outcome = cli._pull_one_local_source("core", str(clone))

        assert outcome.failed == "source_edits_held"
        assert outcome.messages == [
            f"[core] held at its version: {cli._HELD_CAUSES['source_edits_held']}",
            f"  {main_sync.EDITS_HELD}",
        ]
        assert git(clone, "rev-parse", "HEAD") == local
        assert (clone / "shared.txt").read_text() == "edited\n"
        assert git(clone, "stash", "list") == ""

    def test_e2e_a_held_sync_drops_the_conflict_branch_it_saved(
        self, clone: Path, other: Path
    ) -> None:
        commit_file(clone, "shared.txt", "local\n", "local change")
        local = git(clone, "rev-parse", "HEAD")
        (clone / "shared.txt").write_text("edited\n")
        push_commit(other, "upstream change", "up\n")

        outcome = cli._pull_one_local_source("core", str(clone))

        assert outcome.failed == "source_edits_held"
        assert not any("set aside" in message for message in outcome.messages)
        assert git(clone, "branch", "--list", "llm-prompts/conflict-*") == ""
        assert git(clone, "rev-parse", "HEAD") == local
        assert (clone / "shared.txt").read_text() == "edited\n"
        assert git(clone, "stash", "list") == ""

    def test_e2e_an_edit_made_before_the_held_reset_is_never_overwritten(
        self, clone: Path, other: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        commit_file(clone, "local.txt", "local\n", "local change")
        (clone / "shared.txt").write_text("edited\n")
        push_commit(other, "upstream change", "up\n")
        git(clone, "fetch", "-q")
        run_git = main_sync.run_git

        def write_then_run(
            repo: Path, *args: str, **kwargs: Any
        ) -> subprocess.CompletedProcess[str]:
            if args[:1] == ("reset",) and "--soft" not in args:
                (clone / "shared.txt").write_text("written before the reset\n")
            return run_git(repo, *args, **kwargs)

        monkeypatch.setattr(main_sync, "run_git", write_then_run)

        main_sync.sync_diverged(clone)

        assert (clone / "shared.txt").read_text() == "written before the reset\n"
        assert git(clone, "show", "stash@{0}:shared.txt") == "edited"

    def test_e2e_a_stash_with_the_old_subject_is_still_listed(
        self, clone: Path, other: Path
    ) -> None:
        (clone / "local.txt").write_text("old\n")
        git(
            clone,
            "stash",
            "push",
            "-q",
            "-u",
            "-m",
            "llm-prompts: edits from before a sync",
        )

        assert len(main_sync.saved_conflicts(clone)) == 1

    def test_e2e_kept_stashes_are_listed_highest_first_so_each_command_holds(
        self, clone: Path, other: Path
    ) -> None:
        for content in ("first\n", "second\n"):
            (clone / "local.txt").write_text(content)
            git(clone, "stash", "push", "-q", "-u", "-m", main_sync.KEPT_STASH)
        (clone / "own.txt").write_text("own\n")
        git(clone, "stash", "push", "-q", "-u", "-m", "own work")

        first, second = main_sync.saved_conflicts(clone)
        subprocess.run(
            first.partition("reapply them with: ")[2], shell=True, check=True
        )
        git(clone, "reset", "-q", "--hard")
        git(clone, "clean", "-qfd")
        subprocess.run(
            second.partition("reapply them with: ")[2], shell=True, check=True
        )

        assert (clone / "local.txt").read_text() == "second\n"
        assert git(clone, "stash", "list", "--format=%s").endswith("own work")

    def test_e2e_untracked_files_upstream_adds_keep_main_at_its_version(
        self, clone: Path, other: Path
    ) -> None:
        (clone / "new.txt").write_text("mine\n")
        commit_file(clone, "local.txt", "local\n", "local change")
        local = git(clone, "rev-parse", "HEAD")
        (clone / "local.txt").write_text("edited\n")
        commit_file(other, "new.txt", "theirs\n", "upstream adds new.txt")
        git(other, "push", "-q", "origin", "main")

        outcome = cli._pull_one_local_source("core", str(clone))

        assert outcome.failed == "source_edits_held"
        assert git(clone, "rev-parse", "HEAD") == local
        assert (clone / "new.txt").read_text() == "mine\n"
        assert (clone / "local.txt").read_text() == "edited\n"
        assert git(clone, "stash", "list") == ""

    def test_e2e_edits_made_during_the_sync_are_never_overwritten(
        self, clone: Path, other: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        commit_file(clone, "local.txt", "local\n", "local change")
        (clone / "local.txt").write_text("edited\n")
        push_commit(other, "upstream change", "up\n")
        git(clone, "fetch", "-q")
        sync_clean = main_sync._sync_clean

        def sync_then_write(repo: Path, upstream: str) -> main_sync.SyncResult:
            synced = sync_clean(repo, upstream)
            (clone / "local.txt").write_text("written during the sync\n")
            return synced

        monkeypatch.setattr(main_sync, "_sync_clean", sync_then_write)

        main_sync.sync_diverged(clone)

        assert (clone / "local.txt").read_text() == "written during the sync\n"
        assert git(clone, "show", "stash@{0}:local.txt") == "edited"


class TestSquashedWorktreeCopyE2E:
    """e2e: a local squash of a worktree is dropped once its PR is squash-merged upstream."""

    @pytest.mark.parametrize("updated_branch", [False, True])
    def test_e2e_squashed_copy_of_a_multi_commit_pr_is_dropped_after_its_squash_merge(
        self, clone: Path, other: Path, updated_branch: bool
    ) -> None:
        lines = "".join(f"l{n}\n" for n in range(1, 11))
        commit_file(other, "f.txt", lines, "chore: f")
        git(other, "push", "-q", "origin", "main")
        git(clone, "pull", "-q", "--ff-only")
        git(other, "checkout", "-q", "-b", "pr")
        first = lines.replace("l5\n", "a1\n")
        commit_file(other, "f.txt", first, "feat: a")
        commit_file(other, "f.txt", first.replace("l9\n", "a2\n"), "feat: a2")
        git(other, "push", "-q", "origin", "pr:refs/pull/5/head")
        date = git(other, "log", "--format=%aI", "--reverse", "main..pr").splitlines()[
            0
        ]
        git(clone, "fetch", "-q", "origin", "refs/pull/5/head")
        git(clone, "cherry-pick", "-n", "main..FETCH_HEAD")
        git(clone, "commit", "-q", "-m", "feat: a", "--date", date)
        if updated_branch:
            git(other, "checkout", "-q", "main")
            commit_file(other, "f.txt", lines.replace("l2\n", "u1\n"), "chore: u1")
            git(other, "push", "-q", "origin", "main")
            git(other, "checkout", "-q", "pr")
            git(other, "merge", "-q", "--no-edit", "main")
            git(other, "push", "-q", "origin", "pr:refs/pull/5/head")
        git(other, "checkout", "-q", "main")
        git(other, "merge", "-q", "--squash", "pr")
        git(other, "commit", "-q", "-m", "feat: a (#5)")
        later = git(other, "show", "main:f.txt").replace("a1\n", "z\n")
        commit_file(other, "f.txt", later, "chore: later")
        git(other, "push", "-q", "origin", "main")
        git(clone, "fetch", "-q")

        result = main_sync.sync_diverged(clone)

        assert result.mode != "failed", result
        assert git(clone, "log", "--format=%s", "origin/main..main") == ""


class TestMergedCopyE2E:
    """e2e: a local copy of a PR that squash-merged upstream leaves no commit behind."""

    @staticmethod
    def _merge_pr_then_change_it(
        clone: Path, other: Path, local_extra: bool, namesake: bool = False
    ) -> None:
        lines = "".join(f"l{n}\n" for n in range(1, 11))
        commit_file(other, "shared.txt", lines, "chore: lines")
        git(other, "push", "-q", "origin", "main")
        git(clone, "pull", "-q", "--ff-only")
        local = lines.replace("l2\n", "a\n")
        if local_extra:
            local = local.replace("l5\n", "extra\n")
        commit_file(clone, "shared.txt", local, "feat: clash")
        commit_file(clone, "b.txt", "b\n", "feat: b")
        commit_file(clone, "keep.txt", "keep\n", "feat: keep")
        git(clone, "commit", "-q", "--allow-empty", "-m", "chore: marker")
        merged = lines.replace("l2\n", "a\n").replace("l8\n", "a2\n")
        if namesake:
            commit_file(other, "older.txt", "older\n", "feat: clash (#8)")
        commit_file(other, "shared.txt", merged, "feat: clash (#9)")
        (other / "b.txt").write_text("b\n")
        (other / "extra.txt").write_text("extra\n")
        git(other, "add", "b.txt", "extra.txt")
        git(other, "commit", "-q", "-m", "feat: b (#10)")
        commit_file(other, "shared.txt", merged.replace("a\n", "z\n"), "chore: later")
        git(other, "push", "-q", "origin", "main")
        git(clone, "fetch", "-q")

    def test_e2e_a_copy_whose_change_is_upstream_leaves_no_empty_commit(
        self, clone: Path, other: Path
    ) -> None:
        self._merge_pr_then_change_it(clone, other, local_extra=False)

        result = main_sync.sync_diverged(clone)

        assert result.mode == "squash-synced", result
        assert git(clone, "log", "--format=%s", "origin/main..main").splitlines() == [
            "chore: marker",
            "feat: keep",
        ]
        assert git(clone, "diff", "origin/main", "main", "--", "shared.txt") == ""

    def test_e2e_a_copy_with_an_extra_edit_is_saved_on_a_branch(
        self, clone: Path, other: Path
    ) -> None:
        self._merge_pr_then_change_it(clone, other, local_extra=True)
        head = git(clone, "rev-parse", "HEAD")

        result = main_sync.sync_diverged(clone)

        assert result.mode == "saved", result
        assert git(clone, "rev-parse", result.detail) == head
        assert git(clone, "log", "--format=%s", "origin/main..main").splitlines() == [
            "chore: marker",
            "feat: keep",
        ]

    def test_e2e_a_copy_is_dropped_when_an_older_pr_shares_its_subject(
        self, clone: Path, other: Path
    ) -> None:
        self._merge_pr_then_change_it(clone, other, local_extra=False, namesake=True)

        result = main_sync.sync_diverged(clone)

        assert result.mode == "squash-synced", result
        assert git(clone, "log", "--format=%s", "origin/main..main").splitlines() == [
            "chore: marker",
            "feat: keep",
        ]

    def test_e2e_rebuild_drops_a_commit_that_becomes_empty(
        self, clone: Path, other: Path
    ) -> None:
        commit_file(clone, "b.txt", "b\n", "feat: b")
        (other / "b.txt").write_text("b\n")
        (other / "extra.txt").write_text("extra\n")
        git(other, "add", "b.txt", "extra.txt")
        git(other, "commit", "-q", "-m", "feat: b (#10)")
        git(other, "push", "-q", "origin", "main")
        git(clone, "fetch", "-q")

        result = rebuild.rebuild_local(clone, "origin/main", {}, (), {}, ())

        assert result.mode == "rebuilt", result
        assert result.replayed == 0
        assert git(clone, "log", "--format=%s", "origin/main..main") == ""


class TestPluginsE2E:
    """e2e: plugin checkouts cloned and refreshed with real git."""

    @pytest.fixture
    def plugin(self, upstream: Path) -> dict[str, str]:
        """Return a plugin entry sourced from the local bare upstream."""
        return {"name": "p", "source": f"git+file://{upstream}"}

    def test_e2e_clone_then_reset_hard_follows_force_updated_upstream(
        self,
        tmp_path: Path,
        other: Path,
        plugin: dict[str, str],
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        skill = other / "skills" / "demo" / "SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text("---\nname: demo\ndescription: demo\n---\n")
        git(other, "add", ".")
        git(other, "commit", "-q", "-m", "add skill")
        git(other, "push", "-q", "origin", "main")
        config = tmp_path / "config.toml"
        config.write_text(f'[[plugins]]\nname = "p"\nsource = "{plugin["source"]}"\n')
        monkeypatch.setattr(setup, "config_path", lambda: config)

        dest = plugins.ensure_cloned(plugin)

        assert dest is not None
        assert (dest / ".git").is_dir()
        assert (dest / "skills" / "demo" / "SKILL.md").is_file()

        (other / "shared.txt").write_text("rewritten\n")
        git(other, "commit", "-q", "-a", "--amend", "-m", "rewritten skill")
        git(other, "push", "-q", "--force", "origin", "main")

        plugins.pull_plugin_sources()

        assert git(dest, "rev-parse", "HEAD") == git(other, "rev-parse", "HEAD")
        assert (dest / "shared.txt").read_text() == "rewritten\n"
        assert subjects(dest) == ["rewritten skill", "base"]
        assert "[p] updated to" in capsys.readouterr().out


class TestSizeGuardPulledFiles:
    @staticmethod
    def _split(path: Path) -> tuple[list[Any], list[Any]]:
        from llm_prompts.size.guard import Violation, snapshot_sources, split_by_change

        violation = Violation("rule_bytes", "pi", path.name, 9, 1, path)
        return split_by_change([violation], snapshot_sources([path.parent]))

    def test_file_matching_upstream_counts_as_pulled(self, clone: Path) -> None:
        blocking, pulled = self._split(clone / "shared.txt")

        assert (len(blocking), len(pulled)) == (0, 1)

    def test_local_edit_still_blocks(self, clone: Path) -> None:
        commit_file(clone, "shared.txt", "local\n", "local edit")

        blocking, pulled = self._split(clone / "shared.txt")

        assert (len(blocking), len(pulled)) == (1, 0)
