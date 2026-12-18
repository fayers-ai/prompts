"""``fai-prompts session build WORKTREE``: the pi agent dir of a change session."""

from __future__ import annotations

import fcntl
import os
from pathlib import Path
import shutil

from llm_prompts.benchmark import paths
from llm_prompts.benchmark.agents.adapter import VariantBuildError
from llm_prompts.benchmark.agents.pi import PiAdapter
from llm_prompts.benchmark.cell import variants
from llm_prompts.benchmark.cell.env import isolated_env
from llm_prompts.benchmark.types import WORKTREE
from llm_prompts.config.file import config_path
from llm_prompts.tools import setup

SEEDED_FILES = ("settings.json", "mcp.json")
COMPLETE = ".complete"


def shared_agent_dir() -> Path:
    """Return the agent dir the user's other sessions share."""
    env = os.environ.get("PI_CODING_AGENT_DIR")
    return Path(env) if env else Path.home() / ".pi" / "agent"


def _install(cache: Path, shared: Path) -> None:
    """Run a rooted install of pi from the venv into ``cache/home``."""
    home = cache / "home"
    agent = home / ".pi" / "agent"
    agent.mkdir(parents=True)
    config = home / ".config" / "llm-prompts" / "config.toml"
    config.parent.mkdir(parents=True)
    if config_path().is_file():
        shutil.copy2(config_path(), config)
    for name in SEEDED_FILES:
        if (shared / name).is_file():
            shutil.copy2(shared / name, agent / name)
    variants.run(
        PiAdapter.template_name,
        [
            str(cache / "venv" / "bin" / "fai-prompts"),
            "install",
            PiAdapter.template_name,
            "--root",
            str(home),
            "--no-update",
        ],
        isolated_env(home, cache / "venv"),
    )


def _link_shared(agent: Path, shared: Path) -> None:
    """Symlink each shared entry the install does not own into ``agent``."""
    if not shared.is_dir():
        return
    for entry in shared.iterdir():
        target = agent / entry.name
        if not target.exists() and not target.is_symlink():
            target.symlink_to(entry)


def build(worktree: Path) -> dict[str, str]:
    """Return the env of a change session for ``worktree``, built if not cached.

    The sources are ``worktree`` and the origin default branch of every other tool.

    Raises:
        VariantBuildError: If ``worktree`` is not an llm-prompts checkout.
    """
    worktree = worktree.resolve()
    if not (worktree / variants.PROMPTS).is_dir():
        raise VariantBuildError(str(worktree), "not an llm-prompts worktree")
    shared = shared_agent_dir()
    with variants.locked(variants.BUILD_LOCK, fcntl.LOCK_EX):
        key, src = variants.source(WORKTREE, worktree)
        config = setup.read_config()
        overlays = variants.overlay_names(config)
        config = variants.with_origin_tools(config, overlays, key, ())
        suffix = variants.cache_suffix(config, overlays, key)
        cache = paths.cache_dir() / "sessions" / f"{key}-{suffix}"
        if not (cache / COMPLETE).exists():
            shutil.rmtree(cache, ignore_errors=True)
            variants.venv(src, cache / "venv", config, overlays, key)
            _install(cache, shared)
            (cache / COMPLETE).touch()
    agent = cache / "home" / ".pi" / "agent"
    _link_shared(agent, shared)
    return {
        "PI_CODING_AGENT_DIR": str(agent),
        "LLM_PROMPTS_CHANGE_WORKTREE": str(worktree),
    }
