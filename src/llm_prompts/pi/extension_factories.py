"""Check that every shipped pi extension exports a default factory, starts with a summary line and names its tools and commands."""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path

from fai_core.definitions.ai.frontends.pi import Pi

from llm_prompts.frontends import source_dir
from llm_prompts.render.core.headers import parse_header

DEFAULT_FACTORY = re.compile(r"^export default (async )?function\b", re.MULTILINE)
SUMMARY_LINE = re.compile(r"// (?!(Commands|Config|Env|Tools|Features|Keys):)\S")
_NAME = r"""['"`]([^'"`]+)['"`]"""
_TOOL = re.compile(
    r"(?:\bregisterTool\(|\bdefineTool\(|\bregisterStaffed\([^(){};]*,)\s*\{\s*name:\s*"
    + _NAME
)
_COMMAND = re.compile(r"\bregisterCommand\(\s*" + _NAME)
_IMPORT = re.compile(r"""\bfrom\s+['"](\.[^'"]*\.ts)['"]""")


def _extensions_dir(root: Path) -> Path:
    """Find the pi extensions folder under a prompts root."""
    return source_dir(root, Pi) / "extensions"


def extension_entries(extensions_dir: Path) -> list[Path]:
    """List the files pi loads from an extensions directory.

    Args:
        extensions_dir: A `pi/extensions` directory; may not exist.

    Returns:
        Each top-level `*.ts` file and each subdirectory's `index.ts`, sorted by path.
    """
    return sorted([*extensions_dir.glob("*.ts"), *extensions_dir.glob("*/index.ts")])


def find_missing_default_factory(roots: Iterable[Path]) -> list[Path]:
    """List pi extension files under the roots that lack a default factory.

    Args:
        roots: Prompt roots whose pi extension entry files are checked.
    """
    return [
        extension
        for root in roots
        for extension in extension_entries(_extensions_dir(root))
        if not DEFAULT_FACTORY.search(extension.read_text(encoding="utf-8"))
    ]


def find_missing_summary_header(roots: Iterable[Path]) -> list[Path]:
    """List pi extension files under the roots whose first line is not a `// ` summary.

    Args:
        roots: Prompt roots whose pi extension entry files are checked.
    """
    return [
        extension
        for root in roots
        for extension in extension_entries(_extensions_dir(root))
        if not SUMMARY_LINE.match(extension.read_text(encoding="utf-8"))
    ]


def _imports(file: Path) -> set[Path]:
    """List the existing `.ts` files that a file imports by a relative path."""
    found = {
        (file.parent / specifier).resolve()
        for specifier in _IMPORT.findall(file.read_text(encoding="utf-8"))
    }
    return {path for path in found if path.is_file()}


def registered_items(extensions_dir: Path) -> dict[Path, tuple[set[str], set[str]]]:
    """Find the tools and commands each pi extension entry file registers.

    A registration in a file under an extension folder counts for that folder's
    `index.ts`. A file in a folder that no other file of the folder imports, but
    that another entry imports, counts for the importing entry.

    Args:
        extensions_dir: A `pi/extensions` directory; may not exist.

    Returns:
        For each entry file, its registered tool names and command names.
    """
    entries = extension_entries(extensions_dir)
    resolved = {entry.resolve() for entry in entries}
    scanned = {
        entry: (
            [entry]
            if entry.parent == extensions_dir
            else sorted(entry.parent.rglob("*.ts"))
        )
        for entry in entries
    }
    lent: list[tuple[Path, Path, Path]] = []
    for importer, files in scanned.items():
        for file in files:
            for target in _imports(file):
                for owner, owned in scanned.items():
                    if (
                        owner != importer
                        and target not in resolved
                        and target in {path.resolve() for path in owned}
                        and not any(
                            target in _imports(path)
                            for path in owned
                            if path.resolve() != target
                        )
                    ):
                        lent.append((owner, importer, target))
    for owner, importer, target in lent:
        scanned[owner] = [p for p in scanned[owner] if p.resolve() != target]
        scanned[importer].append(target)
    found: dict[Path, tuple[set[str], set[str]]] = {}
    for entry, files in scanned.items():
        texts = [file.read_text(encoding="utf-8") for file in files]
        found[entry] = (
            {name for text in texts for name in _TOOL.findall(text)},
            {name for text in texts for name in _COMMAND.findall(text)},
        )
    return found


def find_missing_header_items(roots: Iterable[Path]) -> list[str]:
    """List each tool or command a pi extension registers but its entry header lacks.

    See `registered_items` for which entry a registration counts against.

    Args:
        roots: Prompt roots whose pi extension entry files are checked.

    Returns:
        One line per missing item, naming the entry file.
    """
    missing: list[str] = []
    for root in roots:
        for entry, (tools, commands) in registered_items(_extensions_dir(root)).items():
            header = parse_header(entry.read_text(encoding="utf-8"))
            missing.extend(
                f"{entry}: tool {name} is not named in its header"
                for name in sorted(tools - {tool.name for tool in header.tools})
            )
            missing.extend(
                f"{entry}: command /{name} is not named in its header"
                for name in sorted(
                    commands - {c.removeprefix("/") for c in header.commands}
                )
            )
    return missing
