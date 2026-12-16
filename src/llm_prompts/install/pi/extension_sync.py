"""Install and sync pi extensions.

Copies the extension sources into pi's extensions directory.
Keeps pi's ``extensions`` setting in step.
"""

from __future__ import annotations

import json
from pathlib import Path
import shutil
from typing import TYPE_CHECKING, Any

from llm_prompts.common.console import log
from llm_prompts.render.template import _read_text
from llm_prompts.watcher_sources import copy_core

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable


_SHARED_CORE_DIR = "core"


def _pi_extension_sources(source_dirs: Iterable[Path]) -> dict[str, Path]:
    """Map each pi extension name to its source.

    Args:
        source_dirs: The ``pi/extensions`` directories. A later directory wins.

    Returns:
        Each extension name with its source path.
    """
    sources: dict[str, Path] = {}
    for source_dir in source_dirs:
        if source_dir.is_dir():
            sources.update(
                {
                    path.name: path
                    for path in sorted(source_dir.glob("*.ts"))
                    + sorted(path.parent for path in source_dir.glob("*/index.ts"))
                    + [
                        path
                        for path in [source_dir / _SHARED_CORE_DIR]
                        if path.is_dir()
                    ]
                }
            )
    return sources


def _install_pi_extensions(
    source_dirs: list[Path], dest_dir: Path, previous_files: Collection[str]
) -> list[str]:
    """Copy every pi extension from the source directories into ``dest_dir``.

    An extension is a ``*.ts`` file or a subdirectory with an ``index.ts``.
    It is copied whole.
    The ``core`` subdirectory of shared modules is copied too.
    A destination file that exists but was not installed by llm-prompts is left alone.
    A file installed last time and no longer a source is removed.

    Args:
        source_dirs: Candidate ``pi/extensions`` directories, core first, then overlays.
        dest_dir: pi's extensions directory.
        previous_files: File paths fai-prompts installed for pi last time.

    Returns:
        Installed file paths; a later source wins on a filename collision.
    """
    sources = _pi_extension_sources(source_dirs)
    if sources:
        dest_dir.mkdir(parents=True, exist_ok=True)
    installed: list[str] = []
    for name, path in sources.items():
        dest = dest_dir / name
        if dest.exists() and str(dest) not in previous_files:
            log(
                "warn",
                f"[pi] Skipped extension {name}: {dest} is not managed by llm-prompts.",
            )
            continue
        if path.is_dir():
            if dest.exists():
                shutil.rmtree(dest)
            copy_core(path, dest, source_dirs if name == _SHARED_CORE_DIR else ())
        else:
            dest.write_text(_read_text(path), encoding="utf-8")
        installed.append(str(dest))
    for stale in set(previous_files) - set(installed):
        stale_path = Path(stale)
        if stale_path.parent == dest_dir:
            if stale_path.is_dir():
                shutil.rmtree(stale_path)
            else:
                stale_path.unlink(missing_ok=True)
    return installed


def _pi_extension_settings(fragments: list[Path]) -> list[str]:
    """Collect the ``extensions`` entries declared by ``pi/settings.json`` fragments.

    A fragment whose ``extensions`` value is not a list declares none.

    Args:
        fragments: Candidate fragment paths, core first, then overlays.

    Returns:
        The distinct entries, in declaration order.
    """
    entries: list[str] = []
    for fragment in fragments:
        if fragment.is_file():
            declared = json.loads(_read_text(fragment)).get("extensions", [])
            if isinstance(declared, list):
                entries += declared
    return list(dict.fromkeys(entries))


def _sync_pi_extensions(
    settings_path: Path, wanted: list[str], owned: list[str], offered: list[str]
) -> tuple[list[str], list[str]]:
    """Offer each managed entry in ``wanted`` to pi's ``extensions`` setting once.

    An entry is added only at the first install that declares it, so a user who
    deletes it keeps it deleted. Entries the user added themselves are left alone.
    An owned entry llm-prompts no longer declares is removed, and the key goes once
    it is empty. A non-list ``extensions`` value is left as it is.

    Args:
        settings_path: pi's ``settings.json``.
        wanted: Extension entries llm-prompts now declares.
        owned: Entries llm-prompts added at earlier installs and still manages.
        offered: Entries offered at earlier installs.

    Returns:
        The entries llm-prompts now manages, and the entries offered so far.
    """
    settings: dict[str, Any] = (
        json.loads(_read_text(settings_path)) if settings_path.exists() else {}
    )
    current = settings.get("extensions", [])
    if not isinstance(current, list):
        return owned, offered
    stale = set(owned) - set(wanted)
    extensions = [entry for entry in current if entry not in stale]
    added = [e for e in wanted if e not in extensions and e not in offered]
    kept = [e for e in owned if e in extensions]
    extensions += added
    if extensions != current:
        if extensions:
            settings["extensions"] = extensions
        else:
            del settings["extensions"]
        settings_path.write_text(
            json.dumps(settings, indent=2) + "\n", encoding="utf-8"
        )
        log("success", f"[pi] Updated extensions in {settings_path}.")
    return kept + added, list(wanted)
