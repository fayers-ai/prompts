from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING

from fai_core.definitions.frontends.pi import Pi
import pytest

from llm_prompts.guards.sync.synced_files import SyncedFilesGuard

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.usefixtures("pi_frontend")
LOGGER = logging.getLogger("test")
ENTRIES = [
    {"from": "docs/shared.md", "source": "shared", "to-ci": True},
    {"from": "tpl/a.txt", "source": "hub", "to": "out/a.txt"},
    {"from": "own.txt", "source": "hub"},
]
REGISTRY = {"owner": "acme", "shared": "common", "hub": "hub-repo"}


@pytest.fixture
def pi_frontend(monkeypatch: pytest.MonkeyPatch) -> None:
    """Turn the guards on."""
    monkeypatch.setenv("CLINE_HOOKS_FRONTEND", Pi.name)


def make_repo(root: Path, name: str, *, lists: bool = False) -> Path:
    """Create a checkout with origin ``acme/<name>``, and the lists when asked."""
    (root / ".git").mkdir(parents=True)
    (root / ".git" / "config").write_text(
        f'[remote "origin"]\n\turl = git@host:acme/{name}.git\n', encoding="utf-8"
    )
    if lists:
        (root / ".github").mkdir()
        (root / ".github" / "shared-files.json").write_text(
            json.dumps(ENTRIES), encoding="utf-8"
        )
        (root / ".github" / "repos.json").write_text(
            json.dumps(REGISTRY), encoding="utf-8"
        )
    return root


@pytest.fixture
def hub(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Return the repo that holds the list, named in ``scope.shared_files``."""
    root = make_repo(tmp_path / "hub", "hub-repo", lists=True)
    monkeypatch.setattr(
        "llm_prompts.guards.sync.synced_files.configured_list",
        lambda _name: [str(root / ".github" / "shared-files.json")],
    )
    return root


def blocked(path: Path, tool: str = "write_to_file") -> str:
    """Return the block message for a write to ``path``, else an empty string."""
    result = SyncedFilesGuard().on_hook(
        "PreToolUse",
        logger=LOGGER,
        tool_name=tool,
        parameters={"path": str(path)},
        workspace_roots=[str(path.parent)],
    )
    return (result.block or "") if result else ""


def test_blocks_a_synced_copy_and_names_the_source_repo(
    tmp_path: Path, hub: Path
) -> None:
    caller = make_repo(tmp_path / "caller", "app")
    message = blocked(caller / "docs" / "shared.md")
    assert "docs/shared.md in acme/common" in message


def test_blocks_the_to_path_and_names_the_from_path(tmp_path: Path, hub: Path) -> None:
    caller = make_repo(tmp_path / "caller", "app")
    assert "tpl/a.txt in acme/hub-repo" in blocked(caller / "out" / "a.txt")


def test_allows_the_edit_in_the_source_repo(tmp_path: Path, hub: Path) -> None:
    common = make_repo(tmp_path / "common", "common")
    assert not blocked(common / "docs" / "shared.md")


def test_blocks_a_copy_in_the_repo_that_holds_the_list(hub: Path) -> None:
    assert "acme/common" in blocked(hub / "docs" / "shared.md")


def test_allows_the_edit_when_the_registry_is_missing(
    tmp_path: Path, hub: Path
) -> None:
    (hub / ".github" / "repos.json").unlink()
    caller = make_repo(tmp_path / "caller", "app")
    assert not blocked(caller / "docs" / "shared.md")


def test_names_the_source_of_a_linked_worktree(tmp_path: Path, hub: Path) -> None:
    main = make_repo(tmp_path / "main", "app")
    gitdir = main / ".git" / "worktrees" / "wt"
    gitdir.mkdir(parents=True)
    (gitdir / "commondir").write_text("../..", encoding="utf-8")
    tree = tmp_path / "wt"
    tree.mkdir()
    (tree / ".git").write_text(f"gitdir: {gitdir}\n", encoding="utf-8")
    assert "acme/common" in blocked(tree / "docs" / "shared.md")
