"""Agent classes that install rules, skills and workflows for each frontend."""
# ruff: file-ignore[private-member-access]

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

from llm_prompts import frontends, install
from llm_prompts.common.console import log
from llm_prompts.render.template import (
    CLAUDE_CODE_PATHS,
    _read_text,
    _scoped_paths,
    normalize_whitespace,
    parse_frontmatter,
)

if TYPE_CHECKING:
    from collections.abc import Container

    from llm_prompts.render.manifest import AgentManifest


@dataclass(frozen=True)
class _AllExcept:
    """Skip set holding every source except ``kept``.

    ``over_limit`` names the skipped sources that failed the size guard.
    """

    kept: frozenset[Path]
    over_limit: frozenset[Path] = frozenset()

    def __contains__(self, item: object) -> bool:
        return item not in self.kept


@dataclass
class _Agent:
    """Agent installation configuration."""

    name: str
    root_dir: Path
    dirs: dict[str, dict[str, Path]]

    def vars_path(self) -> Path:
        """Return the path to the agent's variables JSON file."""
        return self.root_dir / self.name / "vars.json"

    def agent_src(self, subdir: str) -> Path:
        """Return the path to agent-specific source files for a content subdir."""
        return self.root_dir / self.name / subdir

    def dest_dir(self, subdir: str) -> Path:
        """Return the destination directory for a content subdir."""
        return self.dirs[self.name][subdir]

    def dest_name(self, src: Path, subdir: str) -> str:
        """Return the destination filename for a source file."""
        return src.name

    def joins_rule(self, src: Path) -> bool:
        """Return whether a rule source is joined into the agent's single rules file."""
        return False

    def install_rules(
        self,
        shared_src: Path,
        overlay_srcs: list[Path],
        overlay_agent_srcs: list[Path],
        skip_set: Container[Path] = frozenset(),
        previous_manifest: dict[str, AgentManifest] | None = None,
    ) -> set[str]:
        """Install rule content, returning the destination filenames written.

        Args:
            shared_src: Base shared rules source directory.
            overlay_srcs: Overlay shared rules directories in priority order.
            overlay_agent_srcs: Overlay agent-specific rules directories.
            skip_set: Resolved source paths to leave untouched.
            previous_manifest: The manifest from the previous installation.

        Returns:
            Set of destination filenames that were installed.
        """
        return install._install_content(
            self,
            "rules",
            shared_src,
            overlay_srcs,
            overlay_agent_srcs,
            skip_set,
            previous_manifest,
        )


class _CodexAgent(_Agent):
    """Codex agent that concatenates all rules into a single AGENTS.md file."""

    AGENTS_MD: ClassVar[str] = "AGENTS.md"

    def joins_rule(self, src: Path) -> bool:
        return True

    def files_kept(
        self,
        dest: Path,
        rule_names: list[str],
        skip_set: Container[Path],
        previous_manifest: dict[str, AgentManifest] | None,
        *,
        incomplete: bool,
    ) -> set[str] | None:
        """Return the filenames to leave as they are instead of writing the joined file.

        Args:
            dest: The joined rules file.
            rule_names: Filenames of the rules joined into ``dest``.
            skip_set: Resolved source paths to leave untouched.
            previous_manifest: The manifest from the previous installation.
            incomplete: Whether a rule is held back or failed to render.

        Returns:
            Filenames to leave untouched, or ``None`` to write the file.
        """
        return {self.AGENTS_MD} if incomplete and dest.exists() else None

    def install_rules(
        self,
        shared_src: Path,
        overlay_srcs: list[Path],
        overlay_agent_srcs: list[Path],
        skip_set: Container[Path] = frozenset(),
        previous_manifest: dict[str, AgentManifest] | None = None,
    ) -> set[str]:
        from llm_prompts.render.manifest import read_rendered_rule, write_rendered_rules

        dest_dir = self.dest_dir("rules")
        vars_path = self.vars_path()
        dest = dest_dir / self.AGENTS_MD

        log("debug", f"[{self.name}] Installing rules...")
        collected = install._collect_content_srcs(
            self, "rules", shared_src, overlay_srcs, overlay_agent_srcs
        )

        rules: dict[str, str] = {}
        held_back: list[str] = []
        joined = sorted(
            (name, src) for name, src, _ in collected if self.joins_rule(src)
        )
        for name, src in joined:
            if src.resolve() in skip_set:
                cached = read_rendered_rule(self.name, name)
                if cached is not None:
                    rules[name] = cached
                    continue
                if not isinstance(skip_set, _AllExcept):
                    held_back.append(name)
                    continue
            try:
                rules[name] = install._rendered_content(src, vars_path, self.name)
            except Exception as e:
                log("error", f"Failed to render rules/{src.name}: {e}")

        for name in held_back:
            log(
                "warn",
                f"[{self.name}] Held back {self.AGENTS_MD}: "
                f"rules/{name} skipped with no cached copy",
            )
        names = [name for name, _ in joined]
        kept = self.files_kept(
            dest,
            names,
            skip_set,
            previous_manifest,
            incomplete=bool(held_back or len(rules) < len(joined)),
        )
        if kept is not None:
            return kept

        output = normalize_whitespace("\n\n".join(rules.values()))

        dest_dir.mkdir(parents=True, exist_ok=True)
        install._write_if_changed(dest, output, self.AGENTS_MD, "rules")
        if not dest.is_file() or dest.read_text(encoding="utf-8") != output:
            kept = self.files_kept(
                dest, names, skip_set, previous_manifest, incomplete=True
            )
            return {self.AGENTS_MD} if kept is None else kept
        write_rendered_rules(self.name, rules)
        return {self.AGENTS_MD}


class _AntigravityAgent(_CodexAgent):
    """Antigravity agent that concatenates all rules into a single AGENTS.md file."""

    AGENTS_MD: ClassVar[str] = "AGENTS.md"


class _OpencodeAgent(_CodexAgent):
    """Opencode agent that concatenates all rules into its global AGENTS.md file."""

    AGENTS_MD: ClassVar[str] = "AGENTS.md"


class _ClaudeAgent(_CodexAgent):
    """Claude Code agent that joins its always-loaded rules into one file.

    Rules scoped with ``paths`` or ``claude_code_paths`` stay separate files,
    so Claude Code keeps loading them only for matching files.
    """

    AGENTS_MD: ClassVar[str] = "llm-prompts.md"

    def joins_rule(self, src: Path) -> bool:
        return not _scoped_paths(
            parse_frontmatter(_read_text(src))[1], CLAUDE_CODE_PATHS
        )

    def _previous_files(
        self, previous_manifest: dict[str, AgentManifest] | None
    ) -> set[Path]:
        entry = (previous_manifest or {}).get(self.name, {})
        return {Path(f) for f in entry.get("files", [])}

    def files_kept(
        self,
        dest: Path,
        rule_names: list[str],
        skip_set: Container[Path],
        previous_manifest: dict[str, AgentManifest] | None,
        *,
        incomplete: bool,
    ) -> set[str] | None:
        previous = self._previous_files(previous_manifest)
        if dest in previous and dest.exists():
            return {dest.name} if incomplete else None
        legacy = {
            n
            for n in rule_names
            if (dest.parent / n) in previous and (dest.parent / n).is_file()
        }
        if isinstance(skip_set, _AllExcept) or (incomplete and legacy):
            return legacy
        return None

    def install_rules(
        self,
        shared_src: Path,
        overlay_srcs: list[Path],
        overlay_agent_srcs: list[Path],
        skip_set: Container[Path] = frozenset(),
        previous_manifest: dict[str, AgentManifest] | None = None,
    ) -> set[str]:
        bundle = self.dest_dir("rules") / self.AGENTS_MD
        if any(
            name.casefold() == self.AGENTS_MD.casefold()
            for name, _, _ in install._collect_content_srcs(
                self, "rules", shared_src, overlay_srcs, overlay_agent_srcs
            )
        ):
            raise RuntimeError(
                f"rules/{self.AGENTS_MD} is the name of the joined rules file. "
                "Rename the rule."
            )
        if (bundle.is_symlink() or bundle.exists()) and bundle not in (
            self._previous_files(previous_manifest)
        ):
            raise RuntimeError(
                f"{bundle} exists and was not installed by llm-prompts. "
                "Move or delete it, then run the command again."
            )
        args = (shared_src, overlay_srcs, overlay_agent_srcs, skip_set)
        bundled = super().install_rules(*args, previous_manifest)
        return bundled | install._install_content(
            self,
            "rules",
            *args,
            previous_manifest,
            include_joined=self.AGENTS_MD not in bundled,
        )


class _PiAgent(_CodexAgent):
    """Pi agent that concatenates all rules into its global AGENTS.md file."""

    AGENTS_MD: ClassVar[str] = "AGENTS.md"
    DELEGATE_AGENTS_MD: ClassVar[str] = "AGENTS.delegate.md"
    READER_AGENTS_MD: ClassVar[str] = "AGENTS.reader.md"
    WRITER_AGENTS_MD: ClassVar[str] = "AGENTS.writer.md"


REMOVED_AGENTS = ("cline", "copilot")
# Only frontends with their own install behaviour are listed. Every other
# frontend core defines, such as kiro, installs through the plain ``_Agent``.
_AGENT_BEHAVIOURS: dict[str, type[_Agent]] = {
    "claude-code": _ClaudeAgent,
    "codex": _CodexAgent,
    "antigravity": _AntigravityAgent,
    "opencode": _OpencodeAgent,
    "pi": _PiAgent,
}


def _agent_classes() -> dict[str, type[_Agent]]:
    """Map every frontend name to its behaviour class.

    A frontend that core defines without a behaviour class installs as a plain agent.

    Returns:
        The classes. An overlay that cannot load leaves the known agents, so
        the installer's own refusal for it still runs.
    """
    try:
        names = frontends.names()
    except ImportError:
        names = tuple(_AGENT_BEHAVIOURS)
    return {name: _AGENT_BEHAVIOURS.get(name, _Agent) for name in names}


AGENT_CLASSES = _agent_classes()
