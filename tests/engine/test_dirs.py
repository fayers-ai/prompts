"""The install engine takes its destination directories from the frontends."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

from fai_core import FileFormat, Frontend, InstallKind

from llm_prompts import frontends, install
from llm_prompts.home import user_home
from llm_prompts.install.dirs import build_dirs

if TYPE_CHECKING:
    import pytest


class _Custom(Frontend):
    name: ClassVar[str] = "custom"
    install_paths: ClassVar = {
        InstallKind.RULES: ".custom/rules",
        InstallKind.SKILLS: ".custom/skills",
    }
    formats: ClassVar = frozenset({FileFormat.MARKDOWN})


def test_every_core_frontend_gets_its_core_paths() -> None:
    home = Path("/h")
    dirs = build_dirs(home, frontends.load())
    for name, cls in frontends.load().items():
        assert dirs[name] == {
            kind.value: home / path for kind, path in cls.install_paths.items()
        }


def test_overlay_frontend_paths_are_used() -> None:
    dirs = build_dirs(Path("/h"), frontends.load(discover=lambda: (_Custom,)))
    assert dirs == {
        "custom": {
            "rules": Path("/h/.custom/rules"),
            "skills": Path("/h/.custom/skills"),
        }
    }


class _Nested(_Custom):
    name: ClassVar[str] = "nested"
    install_paths: ClassVar = {
        InstallKind.RULES: ".nested",
        InstallKind.SKILLS: ".nested/skills",
    }


def test_root_override_moves_every_kind() -> None:
    loaded = frontends.load(discover=lambda: (_Nested,))
    dirs = build_dirs(Path("/h"), loaded, roots={"nested": Path("/x")})
    assert dirs["nested"]["rules"] == Path("/x")
    assert dirs["nested"]["skills"] == Path("/x/skills")


def _named_by_rules_path(fragment: str) -> str:
    """Name the core frontend whose rules path holds the fragment."""
    return next(
        name
        for name, cls in frontends.load().items()
        if fragment in cls.install_paths.get(InstallKind.RULES, "")
    )


KIRO = _named_by_rules_path("steering")
CLAUDE = _named_by_rules_path(".claude")


def _with_overlay(monkeypatch: pytest.MonkeyPatch, *overlay: type[Frontend]) -> None:
    real = frontends.load
    monkeypatch.setattr(
        frontends,
        "load",
        lambda: real(discover=lambda: tuple(overlay)),
    )


def test_overlay_skills_path_is_used_by_every_consumer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _First(_Custom):
        name: ClassVar[str] = KIRO
        install_paths: ClassVar = {
            InstallKind.RULES: ".k/steering",
            InstallKind.SKILLS: ".elsewhere/my-skills",
        }

    class _Second(_First):
        name: ClassVar[str] = CLAUDE

    _with_overlay(monkeypatch, _First, _Second)
    dirs = install._get_dirs()
    home = user_home()
    for agent in (KIRO, CLAUDE):
        assert install._skills_dir(dirs, agent) == home / ".elsewhere/my-skills"
    assert f"skill://{home}/.elsewhere/my-skills/**/SKILL.md" in (
        install._kiro_resources()
    )
    assert home / ".elsewhere/my-skills" in install.get_managed_dirs()


def test_overlay_frontend_with_skills_is_a_skill_target(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _NoSkills(_Custom):
        name: ClassVar[str] = "noskills"
        install_paths: ClassVar = {InstallKind.RULES: ".ns/rules"}

    _with_overlay(monkeypatch, _Custom, _NoSkills)
    dirs = install._get_dirs()
    assert install._skill_targets(dirs, ["custom", "noskills", "ghost"]) == ["custom"]


def test_steering_frontend_is_still_installed_from_the_core_definition() -> None:
    assert KIRO in install.AGENT_CLASSES
    assert install.AGENT_CLASSES[KIRO] is install._Agent
    assert install._get_dirs()[KIRO]["rules"] == (
        user_home() / frontends.load()[KIRO].install_paths[InstallKind.RULES]
    )
    assert install._skill_targets(install._get_dirs(), [KIRO]) == [KIRO]
