"""Find the pi extensions that installed pi packages and the agent directory provide.

Holds the package-source helpers and the readers of registered providers and MCP names.
"""

import json
from pathlib import Path
import re
from typing import Any

from fai_core.definitions.ai.frontends.pi import Pi

from llm_prompts import frontends
from llm_prompts.install.permissions import settings_in
from llm_prompts.render.template import _read_text


def _package_source(entry: str | dict[str, Any]) -> str:
    """Return a pi ``packages`` entry's source, whether string or object form."""
    return entry if isinstance(entry, str) else str(entry.get("source", ""))


def _split_npm_source(source: str) -> tuple[str, str]:
    """Split an ``npm:`` package source into its name and pinned version.

    Args:
        source: Package source such as ``npm:name@1.0.0``.

    Returns:
        The package name and its version, empty when unpinned.
    """
    name, _, version = source.removeprefix("npm:").rpartition("@")
    return (name, version) if name else (source.removeprefix("npm:"), "")


# The package.json section pi reads, named after this package.
_MANIFEST_KEY = __name__.rpartition(".")[0].rpartition(".")[2]


def _pi_package_path(source: str, agent_dir: Path) -> Path:
    """Return where pi keeps a configured package source."""
    if source.startswith("npm:"):
        return agent_dir / "npm" / "node_modules" / _split_npm_source(source)[0]
    if source.startswith((".", "/", "~")):
        return agent_dir / Path(source).expanduser()
    remote = re.sub(r"^(?:git:)?(?:\w+://)?(?:[^@/]+@)?", "", source)
    host, _, path = (
        remote.partition("@")[0]
        .removesuffix(".git")
        .replace(":", "/", 1)
        .partition("/")
    )
    return agent_dir / "git" / host / path


def _pi_extension_entries(package: Path) -> list[Path]:
    """List the extension files a package's ``pi.extensions`` manifest names.

    Args:
        package: A package directory, or a single extension file.

    Returns:
        The extension files that exist.
    """
    if package.is_file():
        return [package]
    manifest = package / "package.json"
    declared = (
        json.loads(_read_text(manifest)).get(_MANIFEST_KEY, {}).get("extensions", [])
        if manifest.is_file()
        else []
    )
    return [path for entry in declared if (path := package / entry).is_file()]


def _pi_installed_extensions(agent_dir: Path) -> list[Path]:
    """List the extension files from pi's settings packages and agent directory.

    A package entry whose ``extensions`` filter is empty loads none.

    Args:
        agent_dir: Pi's config directory.

    Returns:
        The extension file paths.
    """
    settings = settings_in(frontends.get(Pi.name), agent_dir)
    sources = (
        json.loads(_read_text(settings)).get("packages", [])
        if settings.is_file()
        else []
    )
    extensions = agent_dir / "extensions"
    return [
        entry
        for source in sources
        if not (
            isinstance(source, dict)
            and isinstance(listed := source.get("extensions"), list)
            and not listed
        )
        for entry in _pi_extension_entries(
            _pi_package_path(_package_source(source), agent_dir)
        )
    ] + sorted([*extensions.glob("*.[tj]s"), *extensions.glob("*/index.[tj]s")])


def pi_provider_extensions(agent_dir: Path) -> list[str]:
    """Find the extension files that register a model provider.

    Args:
        agent_dir: Pi's config directory, holding its settings and extensions.

    Returns:
        Paths of the extension files, from the packages in pi's settings and
        from the agent directory, that call ``registerProvider(``.
    """
    return [
        str(e)
        for e in _pi_installed_extensions(agent_dir)
        if "registerProvider(" in _read_text(e)
    ]


_MCP_NAME_ARGUMENT = re.compile(
    r"""registerMcpServer\(\s*(?:(["'`])([^"'`$]+)\1|(\w+))\s*[,)]"""
)


def _pi_extension_mcp_names(agent_dir: Path) -> set[str]:
    """Find the MCP server names installed pi extensions register.

    A name is a string literal, or an identifier set by a ``const`` string
    literal in the same file.

    Args:
        agent_dir: Pi's config directory.

    Returns:
        The registered server names.
    """
    names: set[str] = set()
    for entry in _pi_installed_extensions(agent_dir):
        text = _read_text(entry)
        for _, literal, identifier in _MCP_NAME_ARGUMENT.findall(text):
            if literal:
                names.add(literal)
            elif constant := re.search(
                rf"""\bconst\s+{identifier}\s*(?::\s*string\s*)?=\s*(["'`])([^"'`$]+)\1""",
                text,
            ):
                names.add(constant.group(2))
    return names
