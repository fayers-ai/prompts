"""How overlay layers combine with core: merged seed JSON, test gates, agent definitions and internal tags."""

from __future__ import annotations

import contextlib
import json
import re
from collections.abc import Iterable, Sequence
from functools import cache, reduce
from pathlib import Path
from typing import Any

from llm_prompts.common.jsonfile import write_text_atomic
from llm_prompts.home import config_dir
from .template import _read_text, split_frontmatter


def deep_merge(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    """Merge ``overlay`` over ``base``, combining nested dicts and replacing other values."""
    return {
        **base,
        **{
            key: deep_merge(base[key], value)
            if isinstance(value, dict) and isinstance(base.get(key), dict)
            else value
            for key, value in overlay.items()
        },
    }


def merged_seed_text(layers: Sequence[Path]) -> str:
    """Return a seed file's text: JSON layers deep merged, otherwise the top layer's text.

    Args:
        layers: The seed file in each layer holding it, lowest priority first.
    """
    if len(layers) == 1 or layers[0].suffix != ".json":
        return _read_text(layers[-1])
    merged = reduce(deep_merge, (json.loads(_read_text(path)) for path in layers))
    return json.dumps(merged, indent=2, ensure_ascii=False) + "\n"


TEST_GATES = Path("shared/test-gates.json")


def _test_gates_entries(roots: Sequence[Path], key: str) -> list[Any]:
    """Return the entries under ``key`` of every root's test-gates.json, in root order."""
    return [
        entry
        for root in roots
        if (root / TEST_GATES).is_file()
        for entry in json.loads(_read_text(root / TEST_GATES)).get(key, [])
    ]


def merged_test_gates(roots: Sequence[Path]) -> list[dict[str, object]]:
    """Return the gates of every root's test-gates.json, in root order.

    Args:
        roots: Prompt directories, highest priority first.
    """
    return _test_gates_entries(roots, "gates")


def merged_submissions(roots: Sequence[Path]) -> list[str]:
    """Return the submission commands of every root's test-gates.json, in root order.

    Args:
        roots: Prompt directories, highest priority first.
    """
    return _test_gates_entries(roots, "submissions")


_KEY_LINE = re.compile(r"^([A-Za-z_][\w-]*):")
_Block = tuple[str | None, list[str]]


def _frontmatter_blocks(lines: Sequence[str]) -> list[_Block]:
    """Group frontmatter lines into keyed blocks; template lines get no key."""
    blocks: list[_Block] = []
    for line in lines:
        key = _KEY_LINE.match(line)
        if key:
            blocks.append((key.group(1), [line]))
        elif blocks and blocks[-1][0] and (not line.strip() or line[0] in " \t"):
            blocks[-1][1].append(line)
        else:
            blocks.append((None, [line]))
    return blocks


def _merge_tools(base_line: str, overlay_line: str) -> str:
    """Append the overlay ``tools`` tokens to the base ones, skipping duplicates."""
    base, overlay = (
        line.partition(":")[2].strip() for line in (base_line, overlay_line)
    )
    tokens = dict.fromkeys(
        token
        for value in (base, overlay)
        for token in (t.strip(" []'\"") for t in value.split(","))
        if token
    )
    joined = ", ".join(tokens)
    return f"tools: [{joined}]" if base.startswith("[") else f"tools: {joined}"


def merge_agent_text(base: str, overlay: str) -> str:
    """Merge an overlay agent definition over a base one.

    The overlay's frontmatter keys replace the base's and add new ones, except
    ``tools``, whose tokens are appended without duplicates. A non-blank
    overlay body replaces the base body.
    """
    base_lines, base_body = split_frontmatter(base) or ([], base)
    overlay_lines, overlay_body = split_frontmatter(overlay) or ([], overlay)
    blocks = _frontmatter_blocks(base_lines)
    for key, lines in _frontmatter_blocks(overlay_lines):
        indexes = [i for i, (k, _) in enumerate(blocks) if key and k == key]
        if not indexes:
            blocks.append((key, lines))
            continue
        if key == "tools":
            lines = [_merge_tools(blocks[indexes[0]][1][0], lines[0])]
        blocks[indexes[0]] = (key, lines)
        for index in reversed(indexes[1:]):
            del blocks[index]
    frontmatter = "".join(f"{line}\n" for _, lines in blocks for line in lines)
    body = overlay_body if overlay_body.strip() else base_body
    return f"---\n{frontmatter}---\n{body}" if frontmatter else body


def internal_tag(owner: str) -> str:
    """Return the suffix that marks a rule or skill as internal to ``owner``."""
    return f" (internal to {owner})"


def tag_internal_description(content: str, owner: str) -> str:
    """Add the internal tag to a skill's frontmatter description.

    Args:
        content: ``SKILL.md`` content.
        owner: The overlay that alone ships the skill.

    Returns:
        Content with the description tagged, or unchanged without one.
    """
    split = split_frontmatter(content)
    if split is None:
        return content
    lines, body = split
    for i, line in enumerate(lines):
        key, _, value = line.partition(":")
        if key != "description":
            continue
        value = value.strip()
        if value[:1] in "|>" or not value:
            j = next(
                (k for k in range(i + 1, len(lines)) if lines[k][:1] not in " \t"),
                len(lines),
            )
            nxt = lines[i + 1] if j > i + 1 else "  "
            indent = nxt[: len(nxt) - len(nxt.lstrip())]
            lines.insert(j, f"{indent}{internal_tag(owner).strip()}")
        elif value[0] in "\"'" and value[-1] == value[0]:
            lines[i] = f"description: {value[:-1]}{internal_tag(owner)}{value[0]}"
        else:
            lines[i] = f"description: {value}{internal_tag(owner)}"
        return "\n".join(["---", *lines, "---"]) + "\n" + body
    return content


PUBLIC_OVERLAY_MARKER = ".public"
PROMPT_KINDS = frozenset({"rules", "skills"})
_KIND_DEPTH = 3
INTERNAL_SOURCES_FILE = "internal-sources.txt"


@cache
def internal_overlays() -> tuple[tuple[str, Path], ...]:
    """Return each internal overlay's entry point name and resolved prompts dir.

    Every overlay is internal unless it is one of llm-prompts' own public packages
    or its prompts dir holds a ``.public`` marker.
    """
    from importlib.metadata import entry_points

    from llm_prompts import install
    from llm_prompts.tools.repos import TOOLS

    public = {tool.replace("-", "_") for tool in TOOLS}
    overlays = []
    for ep in entry_points(group="llm_prompts"):
        if ep.module in public:
            continue
        with contextlib.suppress(Exception):
            path = install.prompts_dir(ep.value).resolve()
            if path.is_dir() and not (path / PUBLIC_OVERLAY_MARKER).exists():
                overlays.append((ep.name, path))
    return tuple(overlays)


def internal_owner(src: Path) -> str | None:
    """Return the internal overlay that alone ships this rule or skill, if any.

    Args:
        src: A rule file, or a skill directory or file, under a prompts root.

    Returns:
        The overlay's entry point name, or None for a source core also ships.
    """
    from llm_prompts import install

    resolved = src.resolve()
    core = install.prompts_dir("llm_prompts")
    for name, root in internal_overlays():
        if not resolved.is_relative_to(root):
            continue
        parts = resolved.relative_to(root).parts
        if len(parts) < _KIND_DEPTH or parts[1] not in PROMPT_KINDS:
            return None
        if any((agent / parts[1] / parts[2]).exists() for agent in core.iterdir()):
            return None
        return name
    return None


def tag_internal_rule(src: Path, content: str) -> str:
    """Add the internal tag to a rule's first heading when an overlay alone ships it.

    Args:
        src: Rule source path.
        content: Installed rule content.

    Returns:
        Content with the first ``# `` heading tagged, or unchanged.
    """
    if src.parent.name != "rules" or not (owner := internal_owner(src)):
        return content
    return re.sub(
        r"^(# .*)$", rf"\1{internal_tag(owner)}", content, count=1, flags=re.MULTILINE
    )


def internal_source_names(overlay_dirs: Iterable[Path]) -> list[str]:
    """List the rule and skill names that only an internal overlay ships.

    Args:
        overlay_dirs: Overlay prompts directories.

    Returns:
        Sorted rule stems and skill directory names.
    """
    names = {
        src.stem if src.is_file() else src.name
        for overlay in overlay_dirs
        for src in overlay.glob("*/*/*")
        if src.parent.name in PROMPT_KINDS
        and (src.is_dir() or src.suffix == ".md")
        and internal_owner(src)
    }
    return sorted(names)


def tag_internal_skill(source: Path, content: str) -> str:
    """Add the internal tag to a skill's description when an overlay alone ships it.

    Args:
        source: Skill source directory.
        content: ``SKILL.md`` content.

    Returns:
        Content with the description tagged, or unchanged.
    """
    owner = internal_owner(source)
    return tag_internal_description(content, owner) if owner else content


def record_internal_sources(overlay_dirs: list[Path]) -> list[Path]:
    """Write the internal rule and skill names to the config dir.

    Args:
        overlay_dirs: Overlay prompts directories.

    Returns:
        ``overlay_dirs``, unchanged.
    """
    internal_overlays.cache_clear()
    dest = config_dir() / INTERNAL_SOURCES_FILE
    text = "".join(f"{name}\n" for name in internal_source_names(overlay_dirs))
    if not dest.is_file() or _read_text(dest) != text:
        dest.parent.mkdir(parents=True, exist_ok=True)
        write_text_atomic(dest, text)
    return overlay_dirs
