"""The fai features llm-prompts ships for a frontend, built from the shipped sources."""

from __future__ import annotations

from typing import TYPE_CHECKING, NotRequired, TypedDict

from fai_core import FrontendCapability

from llm_prompts import frontends
from llm_prompts.frontends import source_dir
from llm_prompts.pi.extension_factories import extension_entries
from llm_prompts.render.core.headers import parse_header

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from fai_core import Frontend

_GUARDS_SOURCE = "llm_prompts/guards"
_STARTUP_BLOCKS_SOURCE = "llm_prompts/guards/session/startup_blocks.py"


class FaiTool(TypedDict):
    """A tool in a frontend's fai features."""

    source: str
    params: list[str]
    role: NotRequired[str]


class FaiItem(TypedDict):
    """A command or feature in a frontend's fai features."""

    source: str


class FaiFeatures(TypedDict):
    """One frontend's shipped fai features."""

    tools: dict[str, FaiTool]
    commands: dict[str, FaiItem]
    features: dict[str, FaiItem]


def _entry_files(roots: Sequence[Path], frontend: type[Frontend]) -> dict[str, str]:
    """Find the files whose headers name the shipped tools, commands and features.

    Args:
        roots: Prompt roots, overlays first.
        frontend: The frontend whose source folder is read.

    Returns:
        The header text of each entry file by its path under its root. A file in an
        earlier root replaces the file at the same path under the frontend's folder in
        a later root.
    """
    found: dict[str, tuple[str, str]] = {}
    for root in roots:
        folder = source_dir(root, frontend)
        for path in extension_entries(folder / "extensions"):
            found.setdefault(
                path.relative_to(folder).as_posix(),
                (path.relative_to(root).as_posix(), path.read_text(encoding="utf-8")),
            )
    return dict(found.values())


def build_features(frontend: type[Frontend], roots: Sequence[Path]) -> FaiFeatures:
    """Build the fai features llm-prompts ships for a frontend.

    The tools, commands and features are the items of the ``Tools``, ``Commands``,
    ``Features`` and ``Keys`` header lines of the shipped entry files. Each
    ``Keys`` item is a feature named ``key:<key>``. The ``guards`` and
    ``startup-blocks`` features are present where the frontend can stop a tool call.

    Args:
        frontend: The frontend to build for.
        roots: Prompt roots, overlays first. An entry file in an overlay replaces the
            core file at the same path.

    Returns:
        The frontend's fai features.
    """
    features: FaiFeatures = {"tools": {}, "commands": {}, "features": {}}
    for source, text in _entry_files(roots, frontend).items():
        header = parse_header(text)
        for tool in header.tools:
            entry: FaiTool = {"source": source, "params": list(tool.params)}
            if tool.role is not None:
                entry["role"] = tool.role.value
            features["tools"].setdefault(tool.name, entry)
        for command in header.commands:
            features["commands"].setdefault(command, {"source": source})
        for name in (*header.features, *(f"key:{key}" for key in header.keys)):
            features["features"].setdefault(name, {"source": source})
    if frontend.has(FrontendCapability.TOOL_CALL_GUARDS):
        features["features"]["guards"] = {"source": _GUARDS_SOURCE}
        features["features"]["startup-blocks"] = {"source": _STARTUP_BLOCKS_SOURCE}
    return features


def runtime_features(frontend: type[Frontend]) -> FaiFeatures:
    """Build the fai features of a frontend for a running hook or guard.

    Args:
        frontend: The frontend to build for.

    Returns:
        The features from this package's prompt root and the overlay roots.
    """
    from llm_prompts.guards.push.submission import prompt_roots

    return build_features(frontend, prompt_roots())


def session_features(name: str) -> FaiFeatures:
    """Build the fai features of the frontend called ``name``.

    Args:
        name: The frontend's name.

    Returns:
        The frontend's runtime features, or empty ones where no frontend has the name.
    """
    frontend = frontends.load().get(name)
    if frontend is None:
        return {"tools": {}, "commands": {}, "features": {}}
    return runtime_features(frontend)
