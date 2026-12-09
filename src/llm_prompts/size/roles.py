"""Measures pi role prompts: core bytes per role, and each overlay's share."""

from __future__ import annotations

from typing import TYPE_CHECKING

from llm_prompts.install import (
    _agent_source_dirs,
    _builtin_skill_vars,
    _expanded_definition,
    _pi_agent_dialect,
    _pi_definitions,
    _PiRuleBundle,
)

from .guard import Artifact, _agent_for, _declared_allowances, _own_vars_path
from .limits import (
    COLLECTION_SHARE_BYTES,
    OVERLAY_SHARE_CAP,
    PI_ROLE_PROMPT_BYTES,
    PI_ROLE_SHARE_BYTES,
    TEMPLATE_RENDERS,
)

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence
    from pathlib import Path


def _role_prompts(
    root: Path, overlays: Sequence[Path], vars_root: Path | None
) -> tuple[dict[str, tuple[int, Path]], dict[tuple[str, Path], None]]:
    """Measure each pi role prompt of one installation union.

    Args:
        root: This package's own prompts directory.
        overlays: Overlay prompts directories to install with it.
        vars_root: Prompts directory to read variables from, instead of this
            package's own.

    Returns:
        Each role's expanded prompt bytes and source by role name: the global
        ``AGENTS.md`` as ``lead``, then each generated definition. Then the
        (name, source) of each source that failed to render.
    """
    vars_path = _own_vars_path("pi", vars_root)
    bundle = _PiRuleBundle.build(_agent_for("pi", root), overlays, vars_path=vars_path)
    failed = {
        (src.name, src): None for src, _ in (*bundle.failures, *bundle.selector_errors)
    }
    sizes = {"lead": (len(bundle.lead_text().encode()), root)}
    definitions, unrendered = _pi_definitions(
        _agent_source_dirs(root, overlays, "pi"),
        bundle,
        _pi_agent_dialect(root, overlays, strict_skills=False),
        _builtin_skill_vars(vars_path),
    )
    failed.update(((src.name, src), None) for src in unrendered)
    for name, src, content in definitions:
        try:
            sizes[name] = (
                len(_expanded_definition(content, bundle.texts).encode()),
                src,
            )
        except ValueError:
            failed[name, src] = None
    return sizes, failed


def pi_role_artifacts(
    roots: Sequence[Path], vars_root: Path | None = None
) -> Iterator[Artifact]:
    """Yield each pi role prompt's core bytes and each overlay's share of it.

    `pi_role_prompt_bytes` measures this package's own sources only. Each
    overlay that adds bytes to a role prompt gets a `pi_role_share_bytes`
    artifact named for the role: the bytes it adds, against the budget it
    declares for ``pi``, else `OVERLAY_SHARE_CAP`.

    Args:
        roots: Prompts directories, this package's own first, then overlays.
        vars_root: Prompts directory to read variables from, instead of this
            package's own.
    """
    if not roots:
        return
    root, overlays = roots[0], roots[1:]
    allowances = _declared_allowances(root)[0].get(PI_ROLE_PROMPT_BYTES, {})
    core, failed = _role_prompts(root, (), vars_root)
    for name, (size, src) in core.items():
        yield Artifact(
            PI_ROLE_PROMPT_BYTES, "pi", name, size, src, allowances.get(name)
        )
    for overlay in overlays:
        budget = (
            _declared_allowances(overlay)[0]
            .get(COLLECTION_SHARE_BYTES, {})
            .get("pi", OVERLAY_SHARE_CAP)
        )
        combined, overlay_failed = _role_prompts(root, (overlay,), vars_root)
        failed.update(overlay_failed)
        for name, (size, _) in combined.items():
            if (added := size - core.get(name, (0, root))[0]) > 0:
                yield Artifact(PI_ROLE_SHARE_BYTES, "pi", name, added, overlay, budget)
    for name, src in failed:
        yield Artifact(TEMPLATE_RENDERS, "pi", name, value=False, source=src)
