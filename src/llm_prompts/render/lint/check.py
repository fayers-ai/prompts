"""Jinja AST lint for the prompt templates, run by ``dev check``.

It parses every template and walks all branches, active or not. It fails on:
- a variable that no ``vars.json`` or Jinja global defines
  (render would leave ``{{NAME}}``)
- an unknown member of a fai-core enum, such as ``Capability.NOPE``
- an ``AGENT`` comparison above the per-file count in ``agent_allowlist.json``

The allowlist is a ratchet: a lower count fails too, until the allowlist is lowered.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import json
from pathlib import Path

from jinja2 import nodes
from jinja2.meta import find_undeclared_variables

from llm_prompts.render.template import FRONTEND_VAR, skill_render_variables

SUFFIXES = (".md", ".j2", ".jinja", ".jinja2")
ALLOWLIST = Path(__file__).with_name("agent_allowlist.json")
AGENT_VAR = "AGENT"
SHARED_DIR = "shared"
_COMPARISONS = {"eq", "ne", "in", "notin"}


def _enums() -> dict[str, type[Enum]]:
    import fai_core  # pylint: disable=import-outside-toplevel
    from fai_core import capability  # pylint: disable=import-outside-toplevel

    found: dict[str, type[Enum]] = {}
    for module in (capability, fai_core):
        for name, member in vars(module).items():
            if isinstance(member, type) and issubclass(member, Enum):
                found.setdefault(name, member)
    return found


@dataclass
class LintResult:
    """What the lint found in one template."""

    unknown_vars: list[str] = field(default_factory=list)
    bad_members: list[str] = field(default_factory=list)
    agent_comparisons: int = 0


def _is_agent(node: nodes.Node) -> bool:
    while isinstance(node, nodes.Filter):
        node = node.node  # type: ignore[assignment]
    return isinstance(node, nodes.Name) and node.name == AGENT_VAR


def lint_source(source: str, known: set[str]) -> LintResult:
    """Lint one template source against the known variable names.

    Returns:
        The unknown variables, bad enum members and ``AGENT`` comparison count.
    """
    from llm_prompts.render.template import _JINJA_ENV

    tree = _JINJA_ENV.parse(source)
    enums = _enums()
    result = LintResult()
    result.unknown_vars = sorted(
        find_undeclared_variables(tree) - known - set(enums) - set(_JINJA_ENV.globals)
    )
    for expr in tree.find_all((nodes.Getattr, nodes.Getitem)):
        node: nodes.Getattr | nodes.Getitem = expr  # type: ignore[assignment]
        base = node.node
        if not (isinstance(base, nodes.Name) and base.name in enums):
            continue
        if isinstance(node, nodes.Getattr):
            member: object = node.attr
        elif isinstance(node.arg, nodes.Const):
            member = node.arg.value
        else:
            continue
        if member not in enums[base.name].__members__:
            result.bad_members.append(f"{base.name}.{member}")
    for cmp in tree.find_all(nodes.Compare):
        if not {op.op for op in cmp.ops} <= _COMPARISONS:
            continue
        if _is_agent(cmp.expr) or any(_is_agent(op.expr) for op in cmp.ops):
            result.agent_comparisons += 1
    return result


def _template_info(source: str) -> tuple[set[str], set[str]]:
    """Return the names a template sets or imports and the templates it references."""
    from llm_prompts.render.template import _JINJA_ENV  # pylint: disable=import-outside-toplevel

    tree = _JINJA_ENV.parse(source)
    names: set[str] = set()
    for assign in tree.find_all((nodes.Assign, nodes.AssignBlock)):
        target = assign.target  # type: ignore[attr-defined]
        targets = (target, *target.find_all(nodes.Name))
        names.update(n.name for n in targets if isinstance(n, nodes.Name))
    refs: set[str] = set()
    for imp in tree.find_all(nodes.FromImport):
        names.update(n if isinstance(n, str) else n[1] for n in imp.names)
    for node in tree.find_all(
        (nodes.Extends, nodes.Include, nodes.Import, nodes.FromImport)
    ):
        template = node.template  # type: ignore[attr-defined]
        if isinstance(template, nodes.Const) and isinstance(template.value, str):
            refs.add(template.value)
    return names, refs


def known_variables(roots: list[Path]) -> dict[str, set[str]]:
    """Return the variable names each template may read, keyed by path under its root.

    A template reads the shared ``vars.json`` keys, the keys of the agent it renders
    for (those every agent defines, for a shared template), the render-time
    variables, the names it sets or imports, and the names set by the templates
    that extend or include it.

    Returns:
        The known names per template.
    """
    render_vars = set(skill_render_variables("")) | {FRONTEND_VAR}
    shared: set[str] = set()
    agents: dict[str, set[str]] = {}
    for root in roots:
        for path in root.glob("*/vars.json"):
            names = set(json.loads(path.read_text(encoding="utf-8")))
            if path.parent.name == SHARED_DIR:
                shared |= names
            else:
                agents.setdefault(path.parent.name, set()).update(names)

    def base_for(key: str) -> set[str]:
        """Return the names defined for every target the template renders for."""
        top = key.split("/", 1)[0]
        targets = [agents[top]] if top in agents else list(agents.values())
        return render_vars | shared | (set.intersection(*targets) if targets else set())

    own: dict[str, set[str]] = {}
    referrers: dict[str, set[str]] = {}
    for root in roots:
        for path in root.rglob("*"):
            if path.suffix not in SUFFIXES or not path.is_file():
                continue
            key = str(path.relative_to(root))
            names, refs = _template_info(path.read_text(encoding="utf-8"))
            own[key] = names
            for ref in refs:
                referrers.setdefault(ref, set()).add(key)
    return {
        key: base_for(key)
        | own[key].union(*(own[k] for k in _referrers_of(key, referrers)))
        for key in own
    }


def _referrers_of(key: str, referrers: dict[str, set[str]]) -> set[str]:
    """Return the templates that reach ``key`` through extends, include or import."""
    seen: set[str] = set()
    todo = [key]
    while todo:
        current = todo.pop()
        for ref_name, users in referrers.items():
            if current == ref_name or current.endswith("/" + ref_name):
                todo.extend(users - seen)
                seen |= users
    return seen


def load_allowlist() -> dict[str, int]:
    """Read the shipped per-file ``AGENT`` comparison counts.

    Returns:
        File path to allowed count.
    """
    allowlist: dict[str, int] = json.loads(ALLOWLIST.read_text(encoding="utf-8"))
    return allowlist


def count_roots(roots: list[Path], known: dict[str, set[str]]) -> dict[str, LintResult]:
    """Lint every template under the roots.

    Returns:
        Each template's result, keyed by its path under the root.
    """
    results: dict[str, LintResult] = {}
    for root in roots:
        for path in sorted(root.rglob("*")):
            if path.suffix in SUFFIXES and path.is_file():
                source = path.read_text(encoding="utf-8")
                rel = str(path.relative_to(root))
                results[rel] = lint_source(source, known.get(rel, set()))
    return results


def lint_roots(
    roots: list[Path], known: dict[str, set[str]], allowlist: dict[str, int]
) -> list[str]:
    """Check the roots against the allowlist.

    Returns:
        One message per lint failure.
    """
    errors: list[str] = []
    results = count_roots(roots, known)
    for name, result in results.items():
        errors += [f"{name}: unknown variable {v}" for v in result.unknown_vars]
        errors += [f"{name}: unknown member {m}" for m in result.bad_members]
    for name in sorted(set(results) | set(allowlist)):
        count = results[name].agent_comparisons if name in results else 0
        allowed = allowlist.get(name, 0)
        if count > allowed:
            errors.append(f"{name}: {count} AGENT comparison(s), allowed {allowed}")
        elif count < allowed:
            errors.append(
                f"{name}: {count} AGENT comparison(s), allowed {allowed}."
                " Lower the allowlist."
            )
    return errors


def run_lint(
    root: Path | None = None, allowlist: dict[str, int] | None = None
) -> list[str]:
    """Lint the core prompts against the shipped allowlist.

    Returns:
        One message per lint failure.
    """
    root = root or Path(__file__).parents[2] / "prompts"
    return lint_roots(
        [root],
        known_variables([root]),
        load_allowlist() if allowlist is None else allowlist,
    )
