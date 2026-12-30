"""Remove what only v1 seeded into the pi agent directory."""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING

from llm_prompts.common.console import log
from llm_prompts.install.pi.permissions import _dump_json_like
from llm_prompts.render.template import _read_text

if TYPE_CHECKING:
    from collections.abc import Container
    from pathlib import Path

# SHA-256 of what `jq -cjS .` prints for each file as v1 seeded it.
_DIGESTS = {
    "compact-tools": "2e601c5999cb09704a8bc7962a880c2009dbfb84d0e22a7ebbbe76ae75950515",
    "context-total": "14f94c38573ea2a8ee3d38af2687e8be98ab869156ffd5df662cebef91c3e403",
    "pane-reaper": "83e9611ca6555fd74df51b3e5c4d3493d0342c551a2842743df58653e31335f8",
    "web-search": "38913d4f567dce62630c485807f53c58c159afb22d66ee023f427abdcaed53fe",
    "zentui": "fcfc00dc9027156e7e1ad79cac192cbb2a52287d3418ee26a99845f157bfd37c",
}

WEB_PACKAGE = "pi-web-access"


def _read_json(path: Path) -> object:
    """Return the parsed JSON of ``path``, or None where it is missing or invalid."""
    try:
        return json.loads(_read_text(path))
    except (OSError, ValueError):
        return None


def disallow_web_package(net_guard: Path) -> None:
    """Take the web package v1 shipped off the net-guard ``allow`` list."""
    config = _read_json(net_guard)
    if not isinstance(config, dict):
        return
    allow = config.get("allow")
    if isinstance(allow, list) and WEB_PACKAGE in allow:
        config["allow"] = [entry for entry in allow if entry != WEB_PACKAGE]
        net_guard.write_text(
            _dump_json_like(config, _read_text(net_guard)), encoding="utf-8"
        )
        log("success", f"[pi] Removed {WEB_PACKAGE} from {net_guard}.")


def drop_v1_seeds(
    seed_home: Path, offered: dict[str, list[str]], current: Container[str]
) -> None:
    """Forget the files only v1 seeded, and delete each one that still equals its seed.

    Args:
        seed_home: The directory the seed files are in.
        offered: Seed keys offered at earlier installs, by file name, updated in place.
        current: Names of the files still seeded now.
    """
    for stem, digest in _DIGESTS.items():
        name = f"{stem}.json"
        if name in current or offered.pop(name, None) is None:
            continue
        path = seed_home / name
        text = json.dumps(
            _read_json(path), sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
        if hashlib.sha256(text.encode()).hexdigest() == digest:
            path.unlink()
            log("success", f"[pi] Removed {path}.")
