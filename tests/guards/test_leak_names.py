"""Tests for the push block on internal names bound for a public remote."""

from __future__ import annotations

import logging
import shutil
import subprocess
from typing import TYPE_CHECKING

import pytest

from llm_prompts.guards.commit_guard import CommitGuard

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.real_io
GIT = shutil.which("git") or "git"
PUBLIC = "git@github.com:someone/project.git"
CORP = "ssh://git.corp.example/project"


@pytest.fixture
def repo(
    tmp_path: Path, isolated_config_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """Return a repo whose `origin/main` holds a clean base commit."""
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", "pi")
    (isolated_config_dir / "internal-names.txt").write_text(
        "# names\n\nacme-tool\nacme\ni\n", encoding="utf-8"
    )
    path = tmp_path / "repo"
    subprocess.run([GIT, "init", "-q", "-b", "main", str(path)], check=True)
    _git(path, "commit", "-q", "--allow-empty", "-m", "base")
    _git(path, "remote", "add", "origin", PUBLIC)
    _git(path, "update-ref", "refs/remotes/origin/main", "HEAD")
    return path


def _git(repo: Path, *args: str) -> None:
    git = [GIT, "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, *args], check=True, capture_output=True)


def _commit(repo: Path, content: str | bytes, name: str = "a.txt") -> None:
    data = content if isinstance(content, bytes) else content.encode()
    (repo / name).write_bytes(data)
    _git(repo, "add", name)
    _git(repo, "commit", "-qm", f"add {name}")


def _block(repo: Path, command: str) -> str | None:
    result = CommitGuard().on_hook(
        "PreShell",
        logger=logging.getLogger(__name__),
        workspace_roots=[str(repo)],
        command=command,
    )
    return result.block if result else None


@pytest.mark.parametrize("text", ["uses Acme-Tool here", "plain text"])
def test_a_listed_name_blocks_a_push_to_a_public_remote_only(
    repo: Path, isolated_config_dir: Path, text: str
) -> None:
    _commit(repo, f"{text}\nacmetool\n")

    block = _block(repo, "git push origin HEAD:feature")

    if text == "plain text":
        assert block is None
    else:
        assert block is not None
        assert "`acme-tool`" in block
        assert str(isolated_config_dir / "internal-names.txt") in block
        assert "here" not in block
        _git(repo, "remote", "set-url", "origin", CORP)
        assert _block(repo, "git push origin HEAD:feature") is None


@pytest.mark.parametrize(
    ("change", "blocks"),
    [
        ("remove", False),
        ("context", False),
        ("add", True),
        ("message", True),
        ("author", True),
    ],
)
def test_only_added_lines_messages_and_authors_block(
    repo: Path, change: str, *, blocks: bool
) -> None:
    _commit(repo, "one\nacme\nthree\n")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    content = {
        "remove": "one\nthree\n",
        "context": "one\nacme\n3\n",
        "add": "one\nacme\nthree\nacme\n",
    }
    (repo / "a.txt").write_text(content.get(change, "one\n"), encoding="utf-8")
    _git(repo, "add", "a.txt")
    message = "uses acme" if change == "message" else "edit"
    author = "acme" if change == "author" else "t"
    _git(repo, "-c", f"user.name={author}", "commit", "-qm", message)

    assert (_block(repo, "git push origin HEAD:main") is not None) is blocks


@pytest.mark.parametrize("move", [False, True])
def test_a_new_file_path_with_a_listed_name_blocks(repo: Path, *, move: bool) -> None:
    _commit(repo, "x\n")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    if move:
        _git(repo, "mv", "a.txt", "acme.txt")
        _git(repo, "commit", "-qm", "move")
    else:
        _commit(repo, "x\n", name="acme.txt")

    assert _block(repo, "git push origin HEAD:main") is not None


def test_a_commit_on_the_tracking_ref_is_not_outgoing(repo: Path) -> None:
    _commit(repo, "acme\n")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")

    assert _block(repo, "git push origin HEAD:main") is None


@pytest.mark.parametrize(
    "push_urls",
    [[PUBLIC], [CORP, PUBLIC]],
    ids=["separate-pushurl", "second-pushurl"],
)
def test_a_push_url_other_than_the_fetch_url_scans_the_tracked_commits(
    repo: Path, push_urls: list[str]
) -> None:
    _git(repo, "remote", "set-url", "origin", CORP)
    _commit(repo, "acme\n")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    for url in push_urls:
        _git(repo, "config", "--add", "remote.origin.pushurl", url)

    assert _block(repo, "git push origin HEAD:main") is not None


@pytest.mark.parametrize(
    "command",
    [
        "git push --all origin",
        "git push --branches origin",
        "git push --mirror origin",
        "git push origin :",
        "git push origin 'refs/heads/*:refs/heads/*'",
    ],
)
def test_a_bulk_push_scans_every_local_branch(repo: Path, command: str) -> None:
    _git(repo, "switch", "-qc", "other")
    _commit(repo, "acme\n")
    _git(repo, "switch", "-q", "main")

    assert _block(repo, command) is not None


def test_a_tag_push_scans_the_tags(repo: Path) -> None:
    _git(repo, "switch", "-qc", "other")
    _commit(repo, "acme\n")
    _git(repo, "tag", "v1")
    _git(repo, "switch", "-q", "main")
    _git(repo, "branch", "-qD", "other")

    assert _block(repo, "git push --tags origin") is not None


def test_a_push_whose_commits_git_cannot_list_blocks(repo: Path) -> None:
    block = _block(repo, "git push origin no-such-ref:main")

    assert block is not None
    assert "refspec" in block


@pytest.mark.parametrize("config", ["remote.origin.push", "push.default"])
def test_a_push_with_no_refspec_scans_what_the_config_sends(
    repo: Path, config: str
) -> None:
    _git(repo, "switch", "-qc", "other")
    _commit(repo, "acme\n")
    _git(repo, "switch", "-q", "main")
    value = "matching" if config == "push.default" else "refs/heads/other:other"
    _git(repo, "config", config, value)

    assert _block(repo, "git push origin") is not None


def test_a_repo_option_names_the_remote(repo: Path) -> None:
    _git(repo, "remote", "set-url", "origin", CORP)
    _git(repo, "remote", "add", "public", PUBLIC)
    _commit(repo, "acme\n")

    assert _block(repo, "git push --repo public") is not None
    assert _block(repo, "git push --repo=public") is not None


def test_a_name_added_by_a_merge_resolution_blocks(repo: Path) -> None:
    _commit(repo, "base\n")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    _git(repo, "switch", "-qc", "other")
    _commit(repo, "other\n")
    _git(repo, "switch", "-q", "main")
    _commit(repo, "main\n")
    subprocess.run(
        [GIT, "-C", str(repo), "merge", "-q", "other"],
        check=False,
        capture_output=True,
    )
    (repo / "a.txt").write_text("acme\n", encoding="utf-8")
    _git(repo, "add", "a.txt")
    _git(repo, "commit", "-qm", "merge")

    assert _block(repo, "git push origin HEAD:main") is not None


@pytest.mark.parametrize(
    ("url", "public"),
    [
        ("https://GitHub.com/someone/project", True),
        ("git@GITLAB.com:someone/project.git", True),
        ("ssh://git@Bitbucket.org:22/someone/project", True),
        ("ssh://git.corp.example/github.com/project", False),
        ("https://git.corp.example/@github.com:x", False),
    ],
)
def test_the_url_host_decides_whether_the_remote_is_public(
    repo: Path, url: str, *, public: bool
) -> None:
    _git(repo, "remote", "set-url", "origin", url)
    _commit(repo, "acme\n")

    assert (_block(repo, "git push origin HEAD:feature") is not None) is public


def test_a_direct_url_scans_without_tracking_refs(repo: Path) -> None:
    _commit(repo, "acme\n")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")

    block = _block(repo, "git push https://user:secret@github.com/x HEAD:main")

    assert block is not None
    assert "secret" not in block
    assert "user" not in block


def test_the_reported_name_comes_from_the_match(repo: Path) -> None:
    _commit(repo, "\N{LATIN CAPITAL LETTER I WITH DOT ABOVE}\n")

    block = _block(repo, "git push origin HEAD:feature")

    assert block is not None
    assert "`i`" in block


def test_a_diff_that_is_not_utf8_still_scans(repo: Path) -> None:
    _commit(repo, b"\xff acme\n", name="b.dat")

    assert _block(repo, "git push origin HEAD:feature") is not None


def test_follow_tags_also_scans_the_default_branch(repo: Path) -> None:
    _commit(repo, "acme\n")

    assert _block(repo, "git push --follow-tags origin") is not None


def test_a_tag_keyword_push_scans_that_tag(repo: Path) -> None:
    _git(repo, "switch", "-qc", "other")
    _commit(repo, "acme\n")
    _git(repo, "tag", "v1")
    _git(repo, "switch", "-q", "main")

    assert "`acme`" in (_block(repo, "git push origin tag v1") or "")


@pytest.mark.parametrize("destination", ["origin", "ssh://git.corp.example/project"])
def test_a_push_insteadof_url_decides_the_destination(
    repo: Path, destination: str
) -> None:
    _git(repo, "remote", "set-url", "origin", CORP)
    _git(
        repo,
        "config",
        "url.git@github.com:someone/.pushInsteadOf",
        "ssh://git.corp.example/",
    )
    _commit(repo, "acme\n")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")

    assert _block(repo, f"git push {destination} HEAD:main") is not None
