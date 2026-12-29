"""The llm-prompts config file location and parser."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

from .. import home


def config_path() -> Path:
    """Return the path of the llm-prompts config file."""
    return home.config_dir() / "config.toml"


def load_config(path: Path) -> dict[str, Any]:
    """Return the parsed config file at ``path``, or an empty dict when it does not exist.

    Raises:
        tomllib.TOMLDecodeError: If the file is not valid TOML.
        UnicodeDecodeError: If the file is not UTF-8.
    """
    if not path.exists():
        return {}
    config: dict[str, Any] = tomllib.loads(path.read_text(encoding="utf-8"))
    return config


def in_hook() -> bool:
    """Return whether this process is handling an agent hook."""
    from cline_hooks.core.protocol import get_protocol

    try:
        get_protocol()
    except RuntimeError:
        return False
    return True


def describe_error(path: Path, error: OSError | ValueError) -> str:
    """Return a line naming the config file and why ``load_config`` raised ``error``."""
    if isinstance(error, tomllib.TOMLDecodeError):
        return f"{path} is not valid TOML: {error}"
    if isinstance(error, UnicodeDecodeError):
        return f"{path} is not UTF-8: {error}"
    return f"{path} cannot be read: {getattr(error, 'strerror', error)}"


def config_problem() -> str | None:
    """Return a line naming the config file and why it is broken, or None when it is not."""
    try:
        load_config(config_path())
    except (OSError, ValueError) as error:
        return describe_error(config_path(), error)
    return None
