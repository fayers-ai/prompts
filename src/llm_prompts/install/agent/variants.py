"""Agent variant models, frontmatter and variant specs."""

from __future__ import annotations

from functools import partial
import re
from typing import TYPE_CHECKING, NamedTuple

from llm_prompts.claude_models import catalogue
from llm_prompts.common.console import log
from llm_prompts.render.template import parse_frontmatter, split_frontmatter

if TYPE_CHECKING:
    from collections.abc import Callable


def _override_key(target: str, key: str) -> str:
    """Return the frontmatter key that overrides ``key`` for one target.

    Args:
        target: Target agent name.
        key: Frontmatter key being overridden.

    Returns:
        ``<target>_<key>``, with hyphens in the target name as underscores.
    """
    return f"{target.replace('-', '_')}_{key}"


def _apply_frontmatter_overrides(content: str, overrides: dict[str, str]) -> str:
    """Rewrite matching frontmatter keys with override values, preserving the rest.

    Replaces each key present in both ``content``'s frontmatter and ``overrides``;
    appends any override key absent from the frontmatter. All other frontmatter
    lines and the body are carried verbatim. Synthesizes a frontmatter block if
    ``content`` has none.

    Args:
        content: Source ``SKILL.md`` content.
        overrides: Frontmatter key/value overrides, values already stringified.

    Returns:
        Content with the overrides applied.
    """
    split = split_frontmatter(content)
    frontmatter_lines, body = split if split is not None else ([], content)

    remaining = dict(overrides)
    lines = []
    for line in frontmatter_lines:
        key = line.partition(": ")[0].strip()
        if key in remaining:
            lines.append(f"{key}: {remaining.pop(key)}")
        else:
            lines.append(line)
    for key, value in remaining.items():
        lines.append(f"{key}: {value}")

    return "---\n" + "\n".join(lines) + "\n---\n" + body


_LONG_CONTEXT_SUFFIX = "[1m]"


def _resolve_variant_model(alias: str, catalogue: dict[str, str]) -> str:
    """Resolve a tier alias to the newest model of that family the install can run.

    Picks the highest version within the alias's family and prefers that version's
    long-context entry, never trading a newer model for an older long-context one.

    Args:
        alias: Tier alias from a variant token (e.g. ``haiku``).
        catalogue: Mapping from :func:`llm_prompts.claude_models.catalogue`.

    Returns:
        Resolved model value, or the alias unchanged when nothing matches.
    """
    pattern = re.compile(
        rf"claude-{re.escape(alias)}-(\d+(?:-\d+)*)"
        rf"({re.escape(_LONG_CONTEXT_SUFFIX)})?"
    )
    return _newest_variant_model(pattern, catalogue) or alias


def _newest_variant_model(
    pattern: re.Pattern[str], catalogue: dict[str, str]
) -> str | None:
    """Pick the catalogue value whose name matches ``pattern`` with the highest version.

    Args:
        pattern: Regex whose first group is the version and optional second group
            marks the preferred long-context entry.
        catalogue: Mapping of model name to the value to request.

    Returns:
        The newest matching value, or None when nothing matches.
    """
    best: tuple[tuple[int, ...], bool] | None = None
    resolved: str | None = None
    for name, value in catalogue.items():
        match = pattern.fullmatch(name)
        if match is None:
            continue
        rank = (
            tuple(int(part) for part in re.findall(r"\d+", match.group(1))),
            (match.lastindex or 0) > 1,
        )
        if best is None or rank > best:
            best, resolved = rank, value
    return resolved


def _resolve_pi_variant_model(
    tier: str, models: dict[str, str], catalogue: Callable[[], dict[str, str]]
) -> str:
    """Resolve a pi tier to its mapped model, picking the newest for a ``*`` selector.

    Args:
        tier: Tier alias from a variant token.
        models: Tier-to-model map; a value holding ``*`` selects the newest listed
            model with ``*`` standing for the version.
        catalogue: Returns :func:`pi_models.catalogue`, called only for a selector.

    Returns:
        The newest match, else the mapped value, else the tier unchanged.
    """
    mapped = models.get(tier, tier)
    if "*" not in mapped:
        return mapped
    pattern = re.compile(re.escape(mapped).replace(r"\*", r"(\d+(?:\.\d+)*)"))
    return _newest_variant_model(pattern, catalogue()) or mapped


_PI_SWITCHED_ROLES = frozenset({"worker", "surveyor", "reasoner", "reviewer"})


def _apply_variant_frontmatter(
    content: str,
    stem: str,
    model: str = "",
    effort: str = "",
    model_value: str = "",
    effort_value: str = "",
    note: str = "",
    main: str = "",
    name: str = "",
) -> str:
    """Rewrite a template's frontmatter for one generated model/effort variant.

    Overrides ``name`` to the variant's own name, appends a ``[model, effort
    effort]`` suffix (``[model, thinking off]`` when ``effort_value`` is ``off``)
    to ``description``, and adds ``model``/``effort`` keys.
    A ``note`` replaces the suffix, keeps the bare ``stem`` name and sets no
    ``model`` or ``effort``. A ``main`` replaces the description with a pointer
    to that variant, so only one variant of a role carries the full text.
    All other frontmatter keys and the body are carried verbatim. A block-scalar
    (``>-``, ``|-``, etc.) description gets the suffix as a trailing continuation
    line, folded into the value by the YAML parser, rather than appended onto
    the indicator line itself where it would break the block-scalar syntax.

    Args:
        content: Template content, already stripped of gating keys.
        stem: Template filename stem (e.g. ``worker``).
        model: Tier alias for this variant, used in its name and description.
        effort: Effort level for this variant.
        model_value: Value to emit as the ``model`` key.
        effort_value: Value to emit as the ``effort`` key; defaults to ``effort``.
        note: Description suffix of a role spawned by name instead.
        main: Name of the variant that carries the role's full description.
        name: Name that replaces the variant's own name.

    Returns:
        Content with the variant's frontmatter applied.
    """
    split = split_frontmatter(content)
    if split is None:
        return content
    frontmatter_lines, body = split
    suffix = note or (
        f"[{model}, thinking off]"
        if effort_value == "off"
        else f"[{model}, {effort} effort]"
    )
    lines = []
    in_description_block = False
    description_indent = "  "

    def close_description_block() -> None:
        nonlocal in_description_block
        if in_description_block:
            lines.append(f"{description_indent}{suffix}")
            in_description_block = False

    skip_description_block = False
    for line in frontmatter_lines:
        if skip_description_block and (not line.strip() or line[:1] in (" ", "\t")):
            continue
        skip_description_block = False
        if in_description_block and (not line.strip() or line[:1] in (" ", "\t")):
            lines.append(line)
            if line.strip():
                description_indent = line[: len(line) - len(line.lstrip())]
            continue
        close_description_block()

        key = line.partition(": ")[0].strip()
        if key == "name":
            own = stem if note else f"{stem}-{model}-{effort}"
            lines.append(f"name: {name or own}")
        elif key == "description" and main:
            lines.append(f"description: Same role as {main}. {suffix}")
            skip_description_block = True
        elif key == "description":
            value = line.partition(": ")[2].strip()
            if re.fullmatch(r"[>|][+-]?", value):
                lines.append(line)
                in_description_block = True
            else:
                lines.append(f"{line} {suffix}")
        else:
            lines.append(line)
    close_description_block()

    if not note:
        lines.append(f"model: {model_value}")
        lines.append(f"effort: {effort_value or effort}")
    return "---\n" + "\n".join(lines) + "\n---\n" + body


def _frontmatter_tokens(frontmatter: dict[str, str], key: str) -> list[str]:
    """Split a flat, comma-separated frontmatter value into stripped tokens.

    Args:
        frontmatter: Parsed frontmatter key/value pairs.
        key: Frontmatter key to read.

    Returns:
        Non-empty tokens, or an empty list when the key is absent.
    """
    return [t.strip() for t in frontmatter.get(key, "").split(",") if t.strip()]


def _append_frontmatter_tokens(content: str, additions: dict[str, list[str]]) -> str:
    """Append tokens to comma-list frontmatter keys, skipping those already there.

    Args:
        content: Agent source content.
        additions: Tokens to append for each frontmatter key; a missing key is
            created.

    Returns:
        Content with the tokens appended.
    """
    if not additions:
        return content
    frontmatter = parse_frontmatter(content)[1]
    merged: dict[str, str] = {}
    for key, tokens in additions.items():
        value = frontmatter.get(key, "")
        existing = [t.strip(" '\"") for t in value.strip("[]").split(",")]
        joined = ", ".join(dict.fromkeys([*filter(None, existing), *tokens]))
        merged[key] = f"[{joined}]" if value.startswith("[") else joined
    return _apply_frontmatter_overrides(content, merged)


class _VariantSpec(NamedTuple):
    """One model/effort variant a template generates."""

    model: str
    effort: str
    model_value: str
    effort_value: str


def _variant_specs(
    content: str,
    src_name: str,
    resolve_model: Callable[[str], str] | None,
    target: str,
    thinking_off_models: frozenset[str] = frozenset(),
) -> list[_VariantSpec]:
    """List the variants a rendered template generates for a target.

    Parses the flat, comma-separated ``generate_variants`` frontmatter key
    (each token a ``<model>-<effort>`` pair), except that a thinking-off model
    keeps only its first token. Malformed tokens are logged and skipped.
    The target's ``<target>_extra_variants`` tokens are added too, but only
    those whose model alias ``resolve_model`` maps to something else.

    Args:
        content: Template content after variable substitution.
        src_name: Template filename, for log messages.
        resolve_model: Maps a variant's tier alias to its ``model`` value;
            defaults to the Claude Code model catalogue.
        target: Target agent name whose ``<target>_extra_variants`` apply.
        thinking_off_models: Model aliases that keep only their first token.

    Returns:
        The variants, in declaration order.
    """
    _, frontmatter = parse_frontmatter(content)
    tokens = _frontmatter_tokens(frontmatter, "generate_variants")
    extra_tokens = (
        _frontmatter_tokens(frontmatter, _override_key(target, "extra_variants"))
        if target
        else []
    )
    if resolve_model is None:
        resolve_model = partial(_resolve_variant_model, catalogue=catalogue())
    specs: list[_VariantSpec] = []
    seen_thinking_off: set[str] = set()
    for token in [*tokens, *extra_tokens]:
        parts = token.split("-")
        if len(parts) != 2:
            log("warn", f"Skipping malformed variant token '{token}' in {src_name}")
            continue
        model, effort = parts
        resolved_model = resolve_model(model)
        if token in extra_tokens and resolved_model == model:
            continue
        if model in thinking_off_models:
            if model in seen_thinking_off:
                continue
            seen_thinking_off.add(model)
        specs.append(
            _VariantSpec(
                model,
                effort,
                resolved_model,
                "off" if model in thinking_off_models else "",
            )
        )
    return specs
