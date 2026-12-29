"""Render templates with variable substitution and frontmatter transformation."""

from __future__ import annotations

import argparse
import contextlib
import glob
import io
import json
import os
import re
import shutil
import sys
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING

from fai_core import (
    ConditionKind,
    ForkParam,
    FrontendCapability,
    InstallKind,
    ToolRole,
)
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from jinja2 import (
    BaseLoader,
    Environment,
    FileSystemLoader,
    Template,
    Undefined,
    pass_context,
)

from .. import frontends
from ..guards.edits.file_structure import MAX_FILES_PER_FOLDER
from ..home import user_home
from ..tools import repos
from .core.features import build_features
from .core.frontend import (
    current_frontend,
    has_fai_command,
    has_fai_feature,
    has_fai_tool,
    has_tool_role,
    prompt_roots,
    tool_name,
)
from .core.models import cross_author_delegates, delegate_tier
from .shipped import shipped

if TYPE_CHECKING:
    from jinja2.runtime import Context
    from collections.abc import Callable, Sequence
    from fai_core import Frontend, RuleFrontmatter


FRONTEND_VAR = "frontend"
_READ_CACHE: dict[tuple[Path, int, int], str] = {}


def clear_read_cache() -> None:
    """Forget every file content cached by `_read_text`."""
    _READ_CACHE.clear()


def _read_text(path: Path) -> str:
    """Read UTF-8 text from disk, reusing content for an unchanged file.

    Args:
        path: Path to read.

    Returns:
        File content.
    """
    stat = path.stat()
    key = (path, stat.st_mtime_ns, stat.st_size)
    if key not in _READ_CACHE:
        _READ_CACHE[key] = path.read_text(encoding="utf-8")
    return _READ_CACHE[key]


def parse_frontmatter(content: str) -> tuple[str, dict[str, str]]:
    """Extract YAML frontmatter and body from content.

    Args:
        content: Template content that may include frontmatter.

    Returns:
        Tuple containing body and parsed frontmatter.
    """
    frontmatter_match = re.match(r"^---\n(.*?)\n---\n?", content, re.DOTALL)

    if not frontmatter_match:
        return content, {}

    body = content[frontmatter_match.end() :].lstrip("\n")
    frontmatter_text = frontmatter_match.group(1)

    frontmatter_dict = {}
    for line in frontmatter_text.splitlines():
        if ": " not in line:
            continue
        key, _, value = line.partition(": ")
        frontmatter_dict[key.strip()] = value.strip().strip("'\"")

    return body, frontmatter_dict


def split_frontmatter(content: str) -> tuple[list[str], str] | None:
    """Split content into its frontmatter lines and verbatim body.

    Args:
        content: File content that may begin with a ``---`` frontmatter block.

    Returns:
        A ``(frontmatter_lines, body)`` pair, or ``None`` when no block is
        present. The body is returned verbatim (no leading-newline stripping).
    """
    match = re.match(r"^---\n(.*?)\n---\n?", content, re.DOTALL)
    if not match:
        return None
    return match.group(1).splitlines(), content[match.end() :]


_BLOCK_SCALAR_INDICATOR = re.compile(r"[>|][+-]?")


def resolve_frontmatter(frontmatter_lines: list[str]) -> dict[str, str] | None:
    """Resolve flat frontmatter lines into key/value strings, folding block scalars.

    Uses the same flat frontmatter model as :func:`parse_frontmatter`, but also
    folds ``>``/``|`` block-scalar values the way YAML would, instead of only
    returning their indicator line. A value line whose indicator carries
    trailing content beyond the bare ``>``/``>-``/``>+``/``|``/``|-``/``|+``
    marker - the shape of a suffix mistakenly appended onto the indicator
    itself, rather than as a continuation line - is malformed and fails the
    whole block.

    Args:
        frontmatter_lines: Frontmatter lines, as returned by split_frontmatter.

    Returns:
        Mapping of key to resolved value, or None if any value is malformed.
    """
    resolved: dict[str, str] = {}
    lines = frontmatter_lines
    i = 0
    while i < len(lines):
        key, _, raw_value = lines[i].partition(": ")
        key = key.strip()
        raw_value = raw_value.strip()
        i += 1
        if not raw_value or raw_value[0] not in ">|":
            resolved[key] = raw_value.strip("'\"")
            continue
        if not _BLOCK_SCALAR_INDICATOR.fullmatch(raw_value):
            return None

        block_lines: list[str] = []
        indent = None
        while i < len(lines) and (not lines[i].strip() or lines[i][:1] in " \t"):
            if lines[i].strip():
                if indent is None:
                    indent = len(lines[i]) - len(lines[i].lstrip())
                block_lines.append(lines[i][indent:])
            else:
                block_lines.append("")
            i += 1
        resolved[key] = ("\n" if raw_value[0] == "|" else " ").join(block_lines)
    return resolved


def frontmatter_list(value: str) -> list[str]:
    """Split a flat frontmatter list such as ``[a, b]`` into its items."""
    return [n.strip().strip("'\"") for n in value.strip("[]").split(",") if n.strip()]


def strip_gating_keys(content: str, keys: set[str]) -> str:
    """Remove gating frontmatter keys from content, preserving other keys verbatim.

    Uses the same flat frontmatter model as :func:`parse_frontmatter`. Lines whose
    key is in ``keys`` are dropped; all other lines are kept exactly as written. If
    no keys remain, the entire frontmatter block is removed.

    Args:
        content: File content that may begin with a frontmatter block.
        keys: Frontmatter keys to strip.

    Returns:
        Content with the named gating keys removed from its frontmatter.
    """
    split = split_frontmatter(content)
    if split is None:
        return content
    frontmatter_lines, body = split
    kept = [
        line
        for line in frontmatter_lines
        if line.partition(": ")[0].strip() not in keys
    ]
    if not kept:
        return body
    return "---\n" + "\n".join(kept) + "\n---\n" + body


class _PlaceholderUndefined(Undefined):
    """Undefined variable that renders back as its own ``{{NAME}}`` placeholder."""

    def __str__(self) -> str:
        return "{{" + str(self._undefined_name) + "}}"


CORE_PREFIX = "core:"
"""Template-name prefix that resolves in the core prompt root only."""


class _PromptRootLoader(BaseLoader):
    """Load templates by path under the prompt roots, overlays before core.

    A name starting with ``core:`` skips the overlays, so an overlay file can
    extend or include the core file it overrides.
    """

    def get_source(
        self, environment: Environment, template: str
    ) -> tuple[str, str, Callable[[], bool]]:
        from ..install import _discover_overlay_paths, prompts_dir

        core = prompts_dir("llm_prompts")
        if template.startswith(CORE_PREFIX):
            roots = [core]
            template = template.removeprefix(CORE_PREFIX)
        else:
            with contextlib.redirect_stderr(io.StringIO()):
                roots = [*_discover_overlay_paths(), core]
        return FileSystemLoader(roots).get_source(environment, template)


_JINJA_ENV = Environment(
    loader=_PromptRootLoader(),
    cache_size=0,
    undefined=_PlaceholderUndefined,
    autoescape=False,
    keep_trailing_newline=True,
    trim_blocks=True,
    lstrip_blocks=True,
)


@cache
def _compile_template(content: str) -> Template:
    """Compile ``content`` as a Jinja template.

    Args:
        content: Template source.

    Returns:
        The compiled template.
    """
    return _JINJA_ENV.from_string(content)


def _has_command(name: str) -> bool:
    """Report whether ``name`` resolves to an executable on PATH.

    Args:
        name: Command name to look up.

    Returns:
        True when the command is on PATH.
    """
    return shutil.which(name) is not None


_TRUTHY_ENV_VALUES = frozenset({"1", "true", "yes", "on"})


def claude_settings_path() -> Path:
    """Return the settings file in Claude Code's default folder."""
    from llm_prompts.install.permissions import settings_in

    claude = frontends.get(ClaudeCode.name)
    return settings_in(claude, user_home() / claude.base_path)


def env_set(name: str) -> bool:
    """Check whether an env var is turned on in the process env or Claude Code settings.

    Args:
        name: Environment variable name.

    Returns:
        True if the variable's value in ``os.environ``, else in the ``env``
        block of Claude Code's settings file, is one Claude Code reads as on.
    """
    value = os.environ.get(name)
    if not value:
        try:
            value = (
                json.loads(_read_text(claude_settings_path())).get("env", {}).get(name)
            )
        except (json.JSONDecodeError, OSError):
            return False
    return str(value).strip().lower() in _TRUTHY_ENV_VALUES


def _setting(name: str) -> bool | int | float | str:
    """Return a ``config.toml`` setting, or its default when the file leaves it out.

    Args:
        name: The setting as ``table.key``.

    Returns:
        The setting's value.
    """
    from ..config.settings import configured

    return configured(name)


@pass_context
def _has(context: Context, feature: FrontendCapability | InstallKind) -> bool:
    """Report whether the frontend being rendered for has a capability or installs a content kind.

    Args:
        context: Render context, whose ``AGENT`` names the frontend.
        feature: The capability or content kind to check.

    Returns:
        True when the frontend declares the capability or installs the content kind.
    """
    return current_frontend(context).supports(feature)


@pass_context
def _code_mode(context: Context) -> bool:
    """Report whether code mode is on for the frontend being rendered for.

    Args:
        context: Render context, whose ``AGENT`` names the frontend.

    Returns:
        True when the frontend has code mode and its switch, if it has one, is set.
    """
    frontend = current_frontend(context)
    return frontend.has(FrontendCapability.CODE_MODE) and (
        frontend.code_mode_env is None or env_set(frontend.code_mode_env)
    )


_JINJA_ENV.globals.update(
    has=_has,
    code_mode=_code_mode,
    has_fai_tool=has_fai_tool,
    has_fai_command=has_fai_command,
    has_fai_feature=has_fai_feature,
    has_tool_role=has_tool_role,
    tool_name=tool_name,
    delegate_tier=delegate_tier,
    cross_author_delegates=cross_author_delegates,
    FrontendCapability=FrontendCapability,
    InstallKind=InstallKind,
    ToolRole=ToolRole,
    ForkParam=ForkParam,
    has_command=_has_command,
    setting=_setting,
    env_set=env_set,
    max_files_per_folder=MAX_FILES_PER_FOLDER,
    repo_url=repos.repo_url,
    ci_url=repos.ci_url,
    ci_repo=repos.CI_REPO,
    shipped=shipped,
)


def substitute_variables(content: str, variables: dict[str, str]) -> str:
    """Render ``content`` as a Jinja template with ``variables``.

    Args:
        content: Input content containing ``{{NAME}}`` placeholders and
            optional Jinja block tags.
        variables: Mapping of variable names to replacement values.

    Returns:
        Rendered content, with retired frontmatter keys translated for the
        frontend ``AGENT`` names. Unknown variables stay as ``{{NAME}}``.

    Raises:
        jinja2.TemplateSyntaxError: If ``content`` is not a valid template.
    """
    frontend = frontends.load().get(variables.get("AGENT", ""))
    context: dict[str, object] = {FRONTEND_VAR: frontend, **variables}
    if frontend is not None and "FEATURES" not in variables:
        context["FEATURES"] = build_features(frontend, prompt_roots())
    rendered = _compile_template(content).render(context)
    if frontend is None:
        return rendered
    from llm_prompts.render.compat import retired_keys

    return retired_keys.translated(rendered, frontend.name)


def skill_render_variables(skill_dir: str) -> dict[str, str]:
    """Return the variables set while rendering a skill.

    Args:
        skill_dir: Directory value for ``{{SKILL_DIR}}``.

    Returns:
        Mapping of variable name to value. Its keys are the render-time variables.
    """
    return {"SKILL_DIR": skill_dir}


MEASURED_SKILL_DIR = "<skill-dir>"
"""Stand-in for ``{{SKILL_DIR}}`` when measuring a skill, whose installed path varies."""


def render_skill_part(part: str, variables: dict[str, str]) -> str:
    """Render a skill part, keeping its final newline.

    Args:
        part: Part source text.
        variables: Variables to substitute.

    Returns:
        Rendered part, ending in a newline when ``part`` does.
    """
    rendered = substitute_variables(part, variables)
    if part.endswith("\n") and not rendered.endswith("\n"):
        return rendered + "\n"
    return rendered


def normalize_whitespace(content: str) -> str:
    """Collapse excessive blank lines to maximum of two.

    Args:
        content: Input text to normalize.

    Returns:
        Normalized content with a trailing newline.
    """
    return re.sub(r"\n{3,}", "\n\n", content).strip() + "\n"


_INSTALL_PATHS = "install_paths"
_SOFT_PATHS = "soft_paths"
RULE_DIALECT_KEYS = ("inclusion", _INSTALL_PATHS, _SOFT_PATHS)


def _scoped_paths(
    frontmatter: dict[str, str], frontend: type[Frontend] | None = None
) -> list[str]:
    """Return the glob patterns scoping a rule for a frontend.

    Args:
        frontmatter: Parsed frontmatter key-value pairs.
        frontend: Frontend the rule installs for. Where it checks ``load_when``
            only at install, ``install_paths`` wins over ``paths``.

    Returns:
        Stripped, non-empty glob patterns in source order.
    """
    raw = frontmatter.get("paths", "")
    if frontend is not None and not frontend.condition_kinds - {ConditionKind.PATH}:
        raw = frontmatter.get(_INSTALL_PATHS, raw)
    return [p.strip() for p in raw.split(",") if p.strip()]


def _dialect_keys(
    frontmatter: dict[str, str],
    frontend: type[Frontend],
    dialect: RuleFrontmatter,
) -> dict[str, str]:
    """Return the generic rule keys a frontend's dialect reads.

    Args:
        frontmatter: Parsed frontmatter key-value pairs.
        frontend: Frontend the rule renders for.
        dialect: The frontend's rule frontmatter dialect.

    Returns:
        The frontmatter with ``paths`` holding the globs that scope the rule.
        ``soft_paths`` wins where the dialect writes a ``fileMatch`` inclusion. A
        ``fileMatch`` inclusion is left to the dialect to derive from the paths.
    """
    keys = dict(frontmatter)
    if scoped := _scoped_paths(frontmatter, frontend):
        keys["paths"] = ", ".join(scoped)
    if (soft := keys.get(_SOFT_PATHS)) and dialect.render({"inclusion": "fileMatch"}):
        keys["paths"] = soft
    if keys.get("inclusion") == "fileMatch" and keys.get("paths"):
        del keys["inclusion"]
    return keys


def render_for_codex(body: str) -> str:
    """Render template for Codex.

    Args:
        body: Template body.

    Returns:
        Normalized body content.
    """
    return normalize_whitespace(body)


def resolve_source_file(frontmatter: dict[str, str]) -> Path | None:
    """Find the newest file matching the ``source_file`` glob.

    Args:
        frontmatter: Parsed frontmatter key-value pairs.

    Returns:
        The match with the latest mtime (path breaks ties), or None when the key
        is absent or nothing matches.
    """
    matches = glob.glob(os.path.expanduser(frontmatter.get("source_file", "")))
    return max(
        map(Path, matches), key=lambda p: (p.stat().st_mtime_ns, p), default=None
    )


def substitute_template(template_path: str, target: str | None = None) -> str:
    """Substitute a template file's variables, leaving its frontmatter intact.

    Args:
        template_path: Path to the template file.
        target: Name of the frontend the template renders for, which sets ``AGENT``.

    Returns:
        The template content after variable substitution.
    """
    template_content = _read_text(Path(template_path))
    variables = {"AGENT": target} if target else {}
    variables.setdefault(
        "REPO_ROOT", str(Path(__file__).parent.parent.parent.resolve())
    )
    return substitute_variables(template_content, variables)


def render_template(template_path: str, target: str) -> str:
    """Render a template file with variable substitution.

    Args:
        template_path: Path to the template file.
        target: Name of a frontend that core defines.

    Returns:
        Rendered content, with the frontmatter block of the frontend's rule
        frontmatter dialect, or the plain body where it has none.

    Raises:
        ValueError: If target is not a frontend that core defines.
    """
    try:
        frontend = frontends.get(target)
    except KeyError as error:
        msg = f"Unknown target format: {target}"
        raise ValueError(msg) from error
    body, frontmatter = parse_frontmatter(substitute_template(template_path, target))
    source = resolve_source_file(frontmatter)
    if source:
        body = _read_text(source)

    dialect = frontend.rule_frontmatter
    if dialect is None:
        return render_for_codex(body)
    block = dialect.render(_dialect_keys(frontmatter, frontend, dialect))
    return normalize_whitespace(f"{block}\n{body}" if block else body)


def build_parser() -> argparse.ArgumentParser:
    """Build a command-line argument parser.

    Returns:
        Configured argument parser.
    """
    parser = argparse.ArgumentParser(
        description="Render a template file for an agent.",
    )
    parser.add_argument("template_path", help="Path to the template file.")
    parser.add_argument(
        "target",
        choices=frontends.names(),
        help="Output target format.",
    )
    return parser


def run_cli(argv: Sequence[str] | None = None) -> int:
    """Run the command-line interface.

    Args:
        argv: Optional argument sequence excluding program name.

    Returns:
        Process exit code.
    """
    parser = build_parser()
    args = parser.parse_args(argv)
    output = render_template(args.template_path, args.target)
    sys.stdout.write(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(run_cli())
