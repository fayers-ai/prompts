"""Remembers a repo's code-quality findings per tree fingerprint.

A repeat check of an unchanged tree then skips the slow checks.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import TYPE_CHECKING

from llm_prompts import home
from llm_prompts.git.main_sync import run_git
from llm_prompts.guards.quality_scope import SINCE_FILE
from llm_prompts.guards.receipts import ReceiptStore, tree_fingerprint
from llm_prompts.tools.setup import config_path

if TYPE_CHECKING:
    from collections.abc import Callable


def _text(path: Path) -> str:
    """Return the text of ``path``, "" where it cannot be read."""
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def _toplevel(cwd: str | Path) -> Path | None:
    """Return the root of the repo holding ``cwd``, None outside one."""
    ran = run_git(Path(cwd), "rev-parse", "--show-toplevel")
    return (
        Path(ran.stdout.strip()) if ran.returncode == 0 and ran.stdout.strip() else None
    )


def _revision(toplevel: Path, base: str) -> str:
    """Return the commit ``base`` names, else ``base`` itself."""
    ran = run_git(toplevel, "rev-parse", "--verify", "-q", f"{base}^{{commit}}")
    return ran.stdout.strip() if ran.returncode == 0 and ran.stdout.strip() else base


def cached_findings(
    cwd: str | Path,
    only: str | Path | None,
    base: str,
    compute: Callable[[], list[str]],
) -> list[str]:
    """Return the findings stored for this tree, else those ``compute`` gives.

    The stored ones count only for the same config, ``only`` and ``base``.
    """
    toplevel = _toplevel(cwd)
    if toplevel is None:
        return compute()
    fingerprint = hashlib.sha256(
        "\0".join(
            (
                tree_fingerprint(toplevel),
                _revision(toplevel, base),
                _text(config_path()),
                _text(home.state_dir(SINCE_FILE)),
            )
        ).encode()
    ).hexdigest()
    store, command = (
        ReceiptStore(home.data_dir("quality-cache.json")),
        f"{only}\0{base}\0{cwd}",
    )
    try:
        stored = json.loads(store.stored(toplevel, command) or "")
        if stored["fingerprint"] == fingerprint:
            return list(stored["findings"])
    except (ValueError, KeyError, TypeError):
        pass
    findings = compute()
    store.update(
        toplevel,
        command,
        lambda _old: json.dumps({"fingerprint": fingerprint, "findings": findings}),
    )
    return findings
