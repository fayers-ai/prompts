"""Cline-hooks plugin that blocks an edit to a synced copy of a shared file."""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import TYPE_CHECKING, cast

from cline_hooks.core.plugin import HookResult
from cline_hooks.core.vocabulary import CanonicalHook, CanonicalTool

from llm_prompts.config.settings import configured_list
from llm_prompts.guards.gate import GatePlugin, guards_active

if TYPE_CHECKING:
    import logging

_LIST = Path(".github") / "shared-files.json"
_REPOS = Path(".github") / "repos.json"
_ORIGIN = re.compile(r'\[remote "origin"\][^\[]*?^\s*url\s*=\s*(\S+)', re.MULTILINE)
_MESSAGE = (
    "{path} is a synced copy of a shared file, so the next sync overwrites the edit."
    " Edit {source} in {repo} instead."
)


def _repo_root(path: Path) -> Path | None:
    """Return the nearest folder above ``path`` that holds a ``.git`` entry."""
    return next((p for p in path.parents if (p / ".git").exists()), None)


def _config(root: Path) -> Path:
    """Return the git config file of a checkout, following a linked worktree."""
    git = root / ".git"
    if git.is_dir():
        return git / "config"
    gitdir = root / git.read_text(encoding="utf-8").partition("gitdir:")[2].strip()
    common = gitdir / "commondir"
    return (
        gitdir / common.read_text(encoding="utf-8").strip()
        if common.exists()
        else gitdir
    ) / "config"


def _slug(root: Path) -> str:
    """Return the ``owner/name`` that the origin remote of a checkout points to."""
    try:
        text = _config(root).read_text(encoding="utf-8")
    except OSError:
        return ""
    match = _ORIGIN.search(text)
    parts = (
        match[1].strip().removesuffix(".git").replace(":", "/").split("/")
        if match
        else []
    )
    return "/".join(parts[-2:]) if len(parts) > 1 else ""


def _copies(listing: Path, in_list_repo: bool, repo: str) -> dict[str, tuple[str, str]]:
    """Return each synced path mapped to its source file and ``owner/name`` repo.

    A repo that holds the list has a copy only where an entry sets ``to-ci``.
    An entry whose source is ``repo`` has no copy there.
    """
    registry = json.loads(listing.parent.parent.joinpath(_REPOS).read_text("utf-8"))
    copies: dict[str, tuple[str, str]] = {}
    for entry in json.loads(listing.read_text(encoding="utf-8")):
        source = f"{registry['owner']}/{registry[entry['source']]}"
        target = entry["from"] if in_list_repo else entry.get("to") or entry["from"]
        if (
            source != repo
            and "{" not in target
            and (not in_list_repo or entry.get("to-ci"))
        ):
            copies[target] = (entry["from"], source)
    return copies


# Update prompts/shared/rules/hooks-llm-prompts.md if this guard's behavior changes.
class SyncedFilesGuard(GatePlugin):
    """Blocks a write to a file that ``scope.shared_files`` lists as a synced copy."""

    def on_hook(
        self, hook_name: str, *, logger: logging.Logger, **kwargs: object
    ) -> HookResult | None:
        """Block a write or edit to a synced copy outside its source repo.

        Returns:
            A block naming the source file and repo, else ``None``.
        """
        if (
            not guards_active()
            or hook_name != CanonicalHook.PRE_TOOL_USE
            or kwargs.get("tool_name") not in {CanonicalTool.WRITE, CanonicalTool.EDIT}
        ):
            return None
        lists = configured_list("scope.shared_files")
        if not lists:
            return None
        parameters = cast("dict[str, object]", kwargs.get("parameters") or {})
        roots = cast("list[str]", kwargs.get("workspace_roots") or [])
        base = Path(roots[0] if roots else Path.cwd())
        path = (base / Path(str(parameters.get("path") or "")).expanduser()).resolve()
        root = _repo_root(path)
        repo = _slug(root) if root else ""
        if root is None or not repo:
            return None
        for name in lists:
            try:
                copies = _copies(Path(name).expanduser(), (root / _LIST).exists(), repo)
            except (OSError, ValueError, KeyError, AttributeError, TypeError):
                continue
            hit = copies.get(path.relative_to(root).as_posix())
            if hit:
                return HookResult(
                    block=_MESSAGE.format(path=path, source=hit[0], repo=hit[1])
                )
        return None
