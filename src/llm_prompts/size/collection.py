"""Measures the bytes one session can load per target, for `collection_bytes`.

Unlike the per-file metrics in `size_guard`, a collection total must count each
installed artifact exactly once, so every kind is resolved with the same
overlay priority `install.main` applies rather than measuring each root
independently. It also counts what no per-file metric does: a skill's whole
`SKILL.md` as materialized, plus its part files. Agent bodies are measured but
not totalled.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from fai_core import FrontendCapability, InstallKind
from jinja2 import TemplateError

from .. import frontends
from ..install import (
    _GATING_FRONTMATTER_KEYS,
    _agent_source_dirs,
    _agent_sources,
    _append_included_rules,
    _collect_content_srcs,
    _expand_agent_variants,
    _linked_content,
    _pi_agent_dialect,
    _pi_definitions,
    _PiRuleBundle,
    _rendered_content,
    _resolve_skill_dirs,
    _RuleSources,
    content_subdirs,
)
from ..install.skill.layers import _builtin_skill_vars, _skill_layers, _skill_part_files
from ..render.template import (
    MEASURED_SKILL_DIR,
    _read_text,
    parse_frontmatter,
    render_skill_part,
    skill_render_variables,
    split_frontmatter,
    strip_gating_keys,
    substitute_variables,
)
from .guard import (
    CHECKED_TARGETS,
    Artifact,
    Violation,
    _agent_for,
    _declared_allowances,
    _own_vars_path,
    ceiling_violation,
    measured_skill_gate,
)
from .limits import (
    ALWAYS_AGENT_FRONTMATTER_BYTES,
    ALWAYS_LOADED_METRICS,
    ALWAYS_RULE_BYTES,
    ALWAYS_SKILL_FRONTMATTER_BYTES,
    COLLECTION_BYTES,
    COLLECTION_SHARE_BYTES,
    ON_DEMAND_AGENT_BODY_BYTES,
    ON_DEMAND_ROLE_RULE_BYTES,
    ON_DEMAND_SKILL_BODY_BYTES,
    ON_DEMAND_WORKFLOW_BYTES,
    OVERLAY_SHARE_CAP,
    START_BYTES,
    WORST_CASE_ON_DEMAND_METRICS,
)
from .roles import definition_source_dirs

_KIND_METRICS = {
    "rules": ALWAYS_RULE_BYTES,
    "workflows": ON_DEMAND_WORKFLOW_BYTES,
}


@dataclass(frozen=True)
class LoadedBytes:
    """Installed bytes split by when a session loads them.

    Args:
        frontmatter: Bytes of the frontmatter block, which a session lists up
            front.
        body: Bytes after the frontmatter, loaded when the artifact is used.
    """

    frontmatter: int = 0
    body: int = 0

    @property
    def total(self) -> int:
        """Frontmatter plus body bytes."""
        return self.frontmatter + self.body

    def __add__(self, other: LoadedBytes) -> LoadedBytes:
        return LoadedBytes(self.frontmatter + other.frontmatter, self.body + other.body)

    @classmethod
    def of(cls, content: str) -> LoadedBytes:
        """Split installed content at the end of its frontmatter block.

        Args:
            content: Installed file content.

        Returns:
            The content's frontmatter and body byte counts.
        """
        split = split_frontmatter(content)
        body = split[1] if split else content
        return cls(len(content.encode()) - len(body.encode()), len(body.encode()))


def _counted_files(
    root: Path,
    overlays: Sequence[Path],
    target: str,
    subdir: str,
    vars_root: Path | None = None,
) -> Iterator[tuple[str, Path, LoadedBytes]]:
    """Yield each file one content subdir installs for a target, priority resolved.

    A skill yields the whole substituted ``SKILL.md`` `_materialize_builtin_skill`
    writes, not just the body `skill_body_bytes` gates, then each sibling
    ``*.md`` part. A part is read on demand like a body, so all its bytes are
    ``body``.

    Args:
        root: This package's own prompts directory.
        overlays: Discovered overlay prompts directories, in priority order.
        target: Render target.
        subdir: Content subdirectory (``"rules"``, ``"workflows"`` or
            ``"skills"``).
        vars_root: Prompts directory to read variables from, instead of this
            package's own.

    Yields:
        The installed name, the source file and its installed bytes. A skill's
        files all carry the skill's name, its ``SKILL.md`` first.
    """
    vars_path = _own_vars_path(target, vars_root)
    if subdir != "skills":
        for name, src, agent_specific in _collect_content_srcs(
            _agent_for(target, root),
            subdir,
            root / "shared" / subdir,
            [d / "shared" / subdir for d in overlays],
            [d / target / subdir for d in overlays],
        ):
            try:
                content = (
                    _linked_content(src, vars_path)
                    if agent_specific
                    else _rendered_content(src, vars_path, target)
                )
            except TemplateError:
                continue
            yield name, src, LoadedBytes.of(content)
        return

    variables = {
        **_builtin_skill_vars(vars_path),
        **skill_render_variables(MEASURED_SKILL_DIR),
    }

    candidate_dirs = [
        *(d / "shared" / "skills" for d in overlays),
        root / "shared" / "skills",
        root / target / "skills",
        *(d / target / "skills" for d in overlays),
    ]
    gate = measured_skill_gate(target)
    resolved = _resolve_skill_dirs(candidate_dirs, gate)
    for name, skill_dir in resolved:
        try:
            substituted = strip_gating_keys(
                substitute_variables(_read_text(skill_dir / "SKILL.md"), variables),
                _GATING_FRONTMATTER_KEYS,
            )
            parts = [
                (
                    part,
                    LoadedBytes(
                        body=len(
                            render_skill_part(_read_text(part), variables).encode()
                        )
                    ),
                )
                for part in _skill_part_files(_skill_layers(candidate_dirs, name, gate))
            ]
        except TemplateError:
            continue
        yield name, skill_dir / "SKILL.md", LoadedBytes.of(substituted)
        for part, size in parts:
            yield name, part, size


def _rendered_kind_bytes(
    root: Path,
    overlays: Sequence[Path],
    target: str,
    subdir: str,
    vars_root: Path | None = None,
) -> int:
    """Sum installed bytes for one rules/workflows subdir, priority resolved.

    Args:
        root: This package's own prompts directory.
        overlays: Discovered overlay prompts directories, in priority order.
        target: Render target.
        subdir: Content subdirectory (``"rules"`` or ``"workflows"``).
        vars_root: Prompts directory to read variables from, instead of this
            package's own.

    Returns:
        Total bytes the install writes for this target and subdirectory.
    """
    return sum(
        size.total
        for _, _, size in _counted_files(root, overlays, target, subdir, vars_root)
    )


def _skill_bytes(
    root: Path,
    overlays: Sequence[Path],
    target: str,
    vars_root: Path | None = None,
) -> LoadedBytes:
    """Sum the bytes a session loads from skills for one target, priority resolved.

    Args:
        root: This package's own prompts directory.
        overlays: Discovered overlay prompts directories, in priority order.
        target: Render target.
        vars_root: Prompts directory to read variables from, instead of this
            package's own.

    Returns:
        Skill bytes a session loads for this target, split into frontmatter and
        body.
    """
    return sum(
        (
            size
            for _, _, size in _counted_files(
                root, overlays, target, "skills", vars_root
            )
        ),
        LoadedBytes(),
    )


def _agent_bytes(
    root: Path,
    overlays: Sequence[Path],
    target: str,
    vars_root: Path | None = None,
) -> LoadedBytes:
    """Sum installed agent-definition bytes, expanding variants and included rules.

    Args:
        root: This package's own prompts directory.
        overlays: Discovered overlay prompts directories, in priority order.
        target: Render target - only a frontend that installs agents counts.
        vars_root: Prompts directory to read variables from, instead of this
            package's own.

    Returns:
        Agent-definition bytes installed, split into frontmatter and body, or
        zero for a frontend that installs none.
    """
    if not frontends.get(target).supports(InstallKind.AGENTS):
        return LoadedBytes()
    variables = _builtin_skill_vars(_own_vars_path(target, vars_root))
    rules = _RuleSources.collect(_agent_for(target, root), overlays)
    total = LoadedBytes()
    for _, src, source in _agent_sources(_agent_source_dirs(root, overlays, target)):
        try:
            rendered = substitute_variables(source, variables)
        except TemplateError:
            continue
        _, frontmatter = parse_frontmatter(rendered)
        files = (
            _expand_agent_variants(src, variables=variables, source=source)
            if "generate_variants" in frontmatter
            else [(src.name, strip_gating_keys(rendered, _GATING_FRONTMATTER_KEYS))]
        )
        for _, content in files:
            total += LoadedBytes.of(_append_included_rules(content, src, rules, source))
    return total


def _bundle_bytes(
    root: Path,
    overlays: Sequence[Path],
    target: str,
    vars_root: Path | None = None,
) -> LoadedBytes:
    """Sum the bytes of the global ``AGENTS.md`` and the rule files outside it.

    A rule in ``AGENTS.md`` is not counted again as a rule file. The global
    ``AGENTS.md`` loads in every session, so it is the ``frontmatter`` part. The
    other rules load when a role that selects them is spawned, so they are the
    ``body`` part.

    Args:
        root: This package's own prompts directory.
        overlays: Discovered overlay prompts directories, in priority order.
        target: Role-bundle render target.
        vars_root: Prompts directory to read variables from, instead of this
            package's own.

    Returns:
        Bytes of ``AGENTS.md`` as ``frontmatter`` and of the other rule files as
        ``body``.
    """
    bundle = _PiRuleBundle.build(
        _agent_for(target, root),
        overlays,
        vars_path=_own_vars_path(target, vars_root),
    )
    in_agents_md = set(bundle.lead_names())
    return LoadedBytes(
        len(bundle.lead_text().encode()),
        sum(
            len(text.encode())
            for name, text in bundle.texts.items()
            if name not in in_agents_md
        ),
    )


def _definition_bytes(
    root: Path,
    overlays: Sequence[Path],
    target: str,
    vars_root: Path | None = None,
) -> LoadedBytes:
    """Sum the role-bundle agent definition files, which reference rules.

    Args:
        root: This package's own prompts directory.
        overlays: Discovered overlay prompts directories, in priority order.
        target: Role-bundle render target.
        vars_root: Prompts directory to read variables from, instead of this
            package's own.

    Returns:
        Bytes of the installed definitions, split into frontmatter and body.
    """
    vars_path = _own_vars_path(target, vars_root)
    bundle = _PiRuleBundle.build(
        _agent_for(target, root), overlays, vars_path=vars_path
    )
    definitions, _ = _pi_definitions(
        definition_source_dirs(root, overlays, target),
        bundle,
        _pi_agent_dialect(root, overlays, strict_skills=False),
        _builtin_skill_vars(vars_path),
    )
    total = LoadedBytes()
    for _, _, content in definitions:
        total += LoadedBytes.of(content)
    return total


def _target_parts(
    root: Path, overlays: Sequence[Path], target: str, vars_root: Path | None
) -> dict[str, int]:
    """Measure one target's installed bytes by when a session loads them.

    Args:
        root: This package's own prompts directory.
        overlays: Discovered overlay prompts directories, in priority order.
        target: Render target.
        vars_root: Prompts directory to read variables from, instead of this
            package's own.

    Returns:
        Installed bytes by part metric.
    """
    parts = dict.fromkeys(
        (
            ALWAYS_RULE_BYTES,
            ALWAYS_SKILL_FRONTMATTER_BYTES,
            ALWAYS_AGENT_FRONTMATTER_BYTES,
            ON_DEMAND_ROLE_RULE_BYTES,
            ON_DEMAND_SKILL_BODY_BYTES,
            ON_DEMAND_AGENT_BODY_BYTES,
            ON_DEMAND_WORKFLOW_BYTES,
        ),
        0,
    )
    for subdir in content_subdirs(target):
        if (
            frontends.get(target).supports(FrontendCapability.ROLE_BUNDLES)
            and subdir == "rules"
        ):
            bundle = _bundle_bytes(root, overlays, target, vars_root)
            parts[ALWAYS_RULE_BYTES] += bundle.frontmatter
            parts[ON_DEMAND_ROLE_RULE_BYTES] += bundle.body
        else:
            parts[_KIND_METRICS[subdir]] += _rendered_kind_bytes(
                root, overlays, target, subdir, vars_root
            )
    skills = _skill_bytes(root, overlays, target, vars_root)
    parts[ALWAYS_SKILL_FRONTMATTER_BYTES] = skills.frontmatter
    parts[ON_DEMAND_SKILL_BODY_BYTES] = skills.body
    agents = (
        _definition_bytes(root, overlays, target, vars_root)
        if frontends.get(target).supports(FrontendCapability.ROLE_BUNDLES)
        else _agent_bytes(root, overlays, target, vars_root)
    )
    parts[ALWAYS_AGENT_FRONTMATTER_BYTES] = agents.frontmatter
    parts[ON_DEMAND_AGENT_BODY_BYTES] = agents.body
    return parts


def _session_bytes(parts: dict[str, int]) -> int:
    """Return a target's worst-case session bytes from its measured parts."""
    return sum(
        parts[m] for m in (*ALWAYS_LOADED_METRICS, *WORST_CASE_ON_DEMAND_METRICS)
    )


def collection_artifacts(
    roots: Sequence[Path],
    targets: tuple[str, ...] = CHECKED_TARGETS,
    vars_root: Path | None = None,
) -> list[Artifact]:
    """Measure one per-target collection total, and its parts, across every root.

    The total is the worst case for one session: the bytes loaded at session
    start plus every skill body and workflow. Agent bodies and pi role-only
    rules are parts but not in the total, as each loads only into its own
    spawned agent's session. `pi_role_prompt_bytes` guards those prompts.

    Args:
        roots: Prompts directories, this package's own first and discovered
            overlays after it - the shape both `install.main` and the `check`
            subcommand already assemble.
        targets: Render targets to measure.
        vars_root: Prompts directory to read variables from, instead of this
            package's own.

    Returns:
        One `collection_bytes` `Artifact` per target, carrying that target's
        worst-case session bytes and any allowance the base root declares for
        it, measured on this package's own sources only, then report-only
        artifacts per target: `start_bytes` and one for each part that splits
        the bytes into up-front and on-demand. Each overlay that adds bytes to
        a target gets a `collection_share_bytes` artifact: the bytes it adds,
        against the budget it declares for that target, else
        `OVERLAY_SHARE_CAP`.
    """
    if not roots:
        return []
    root, overlays = roots[0], roots[1:]
    allowances, _ = _declared_allowances(root)
    declared = allowances.get(COLLECTION_BYTES, {})
    measured = {t: _target_parts(root, overlays, t, vars_root) for t in targets}
    core = {
        t: _session_bytes(_target_parts(root, (), t, vars_root))
        if overlays
        else _session_bytes(parts)
        for t, parts in measured.items()
    }
    start = {
        t: sum(parts[m] for m in ALWAYS_LOADED_METRICS) for t, parts in measured.items()
    }
    return [
        *(
            Artifact(
                COLLECTION_BYTES,
                target,
                target,
                core[target],
                root,
                declared.get(target),
            )
            for target in measured
        ),
        *(
            Artifact(START_BYTES, target, target, start[target], root)
            for target in measured
        ),
        *(
            Artifact(metric, target, target, value, root)
            for target, parts in measured.items()
            for metric, value in parts.items()
        ),
        *(
            Artifact(
                COLLECTION_SHARE_BYTES,
                target,
                target,
                added,
                overlay,
                _declared_allowances(overlay)[0]
                .get(COLLECTION_SHARE_BYTES, {})
                .get(target, OVERLAY_SHARE_CAP),
            )
            for overlay in overlays
            for target in measured
            if (
                added := _session_bytes(
                    _target_parts(root, (overlay,), target, vars_root)
                )
                - core[target]
            )
            > 0
        ),
    ]


def evaluate_collection(artifacts: Iterable[Artifact]) -> list[Violation]:
    """Check per-target collection totals against the active schedule step.

    `collection_bytes` has no final to fall back on the way the per-file
    metrics do, so the active step is the whole ceiling rather than a
    tightening on top of one - which is why these artifacts are evaluated here
    rather than by `size_guard.evaluate`.

    Args:
        artifacts: Collection artifacts from `collection_artifacts`. Only the
            `collection_bytes` totals and overlay shares have a ceiling.

    Returns:
        Violations for every target over its ceiling.

    Raises:
        KeyError: If `COLLECTION_SCHEDULE.active_step` names no known step.
    """
    violations: list[Violation] = []
    for artifact in artifacts:
        if artifact.metric not in {COLLECTION_BYTES, COLLECTION_SHARE_BYTES}:
            continue
        if violation := ceiling_violation(artifact):
            violations.append(violation)
    return violations
