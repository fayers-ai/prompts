"""Translate the retired frontmatter keys an overlay or user prompt may still use.

Delete this package and its calls to drop the keys.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from llm_prompts import frontends
from llm_prompts.common.console import log
from llm_prompts.render.template import (
    _read_text,
    parse_frontmatter,
    split_frontmatter,
)

if TYPE_CHECKING:
    from pathlib import Path

_TARGET_KEYS = ("targets", "exclude_targets")
_LOAD_WHEN = "load_when"
_GATE_HINT = "load_when: has:<capability> or load_when: tool-role:<role>"
_FRONTEND_KEYS = {
    _LOAD_WHEN: _LOAD_WHEN,
    "extra_variants": "extra_variants",
    "paths": "install_paths",
    "file_match_pattern": "soft_paths",
    "inclusion": "inclusion",
    **{key: key for key in _TARGET_KEYS},
}
RENAMED = {"pi_skills": "subagent_skills"}


def _named(frontend: str, key: str) -> str:
    """Return the retired ``<frontend>_<key>`` spelling of a key."""
    return f"{frontend.replace('-', '_')}_{key}"


def _key(line: str) -> str:
    """Return the key a frontmatter line declares."""
    return line.partition(":")[0].strip()


def _hints(content: str) -> dict[str, str]:
    """Return each retired key a source declares with what to use instead."""
    split = split_frontmatter(content)
    if split is None:
        return {}
    gates = {_LOAD_WHEN, *_TARGET_KEYS}
    hints = {**RENAMED, **dict.fromkeys(_TARGET_KEYS, _GATE_HINT)}
    for name in frontends.names():
        for key, new in _FRONTEND_KEYS.items():
            hints[_named(name, key)] = _GATE_HINT if key in gates else new
    return {key: hints[key] for key in map(_key, split[0]) if key in hints}


def reject(content: str, label: str) -> None:
    """Fail on a retired key in one of this package's own sources.

    Args:
        content: Source content, frontmatter intact.
        label: Source name for the error message.

    Raises:
        ValueError: The source declares a retired key.
    """
    if hints := _hints(content):
        raise ValueError(
            "; ".join(
                f"{label}: {key} is no longer supported - use {new}"
                for key, new in hints.items()
            )
        )


def warn(content: str, label: str) -> None:
    """Log one deprecation warning naming every retired key a source declares.

    Args:
        content: Source content, frontmatter intact.
        label: Source name for the warning.
    """
    if hints := _hints(content):
        uses = ", ".join(f"{key} (use {new})" for key, new in hints.items())
        log("warn", f"{label}: deprecated frontmatter: {uses}")


def check_additions(path: Path, *, core: bool) -> None:
    """Warn once about the retired keys in an ``agent-additions.json``.

    Args:
        path: The file, which may be missing.
        core: The file is this package's own.

    Raises:
        ValueError: This package's own file declares a retired key.
    """
    if not path.is_file():
        return
    agents = json.loads(_read_text(path)).values()
    for key in sorted(RENAMED.keys() & {key for keys in agents for key in keys}):
        if core:
            raise ValueError(
                f"{path}: {key} is no longer supported - use {RENAMED[key]}"
            )
        log("warn", f"{path}: key '{key}' is deprecated, use {RENAMED[key]}")


def installs(content: str, target: str) -> bool:
    """Return whether ``targets`` and ``exclude_targets`` let a source install.

    Args:
        content: Source content, frontmatter intact.
        target: Frontend name.

    Returns:
        False where the source leaves the frontend out.
    """
    frontmatter = parse_frontmatter(content)[1]
    included, excluded = (
        {
            name.strip()
            for name in frontmatter.get(
                _named(target, key), frontmatter.get(key, "")
            ).split(",")
            if name.strip()
        }
        for key in _TARGET_KEYS
    )
    return (not included or target in included) and target not in excluded


def translated(content: str, target: str) -> str:
    """Replace a source's retired keys with the ones one frontend reads.

    Args:
        content: Source content, frontmatter intact.
        target: Frontend name, whose own keys win over the generic ones.

    Returns:
        The content without retired keys, unchanged where it declares none.
    """
    retired = _hints(content)
    split = split_frontmatter(content)
    if not retired or split is None:
        return content
    lines, body = split
    own = {
        _named(target, key): new
        for key, new in _FRONTEND_KEYS.items()
        if key not in _TARGET_KEYS
    } | RENAMED
    values = {
        own[key]: line.partition(":")[2].strip()
        for line in lines
        if (key := _key(line)) in own
    }
    kept = [line for line in lines if _key(line) not in {*retired, *values}]
    kept += [f"{key}: {v}".rstrip() for key, v in values.items() if v != "[]"]
    return "\n".join(["---", *kept, "---"]) + "\n" + body if kept else body


def translations(content: str) -> list[str]:
    """Return every distinct translation of a source across the frontends.

    Args:
        content: Source content, frontmatter intact.

    Returns:
        The translations, or the content alone where it declares no retired key.
    """
    if not _hints(content):
        return [content]
    return list(dict.fromkeys(translated(content, n) for n in frontends.names()))
