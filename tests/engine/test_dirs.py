"""The install engine takes its destination directories from the frontends."""

from __future__ import annotations

from pathlib import Path
from typing import ClassVar

from fai_core import FileFormat, Frontend, InstallKind

from llm_prompts import frontends
from llm_prompts.install.dirs import build_dirs


class _Custom(Frontend):
    name: ClassVar[str] = "custom"
    display_name: ClassVar[str] = "Custom"
    rules_label: ClassVar[str] = "rules"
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


class _Based(_Custom):
    name: ClassVar[str] = "based"
    base_path: ClassVar = ".based"
    base_dir_env: ClassVar = "BASED_DIR"
    install_subdirs: ClassVar = {InstallKind.RULES: "rules"}


def test_env_override_moves_the_base_directory() -> None:
    loaded = frontends.load(discover=lambda: (_Based,))
    dirs = build_dirs(Path("/h"), loaded, {"BASED_DIR": "/x"})
    assert dirs["based"]["rules"] == Path("/x/rules")


def test_override_equal_to_account_default_is_ignored() -> None:
    loaded = frontends.load(discover=lambda: (_Based,))
    dirs = build_dirs(
        Path("/h"), loaded, {"BASED_DIR": "/a/.based"}, account=Path("/a")
    )
    assert dirs["based"]["rules"] == Path("/h/.based/rules")


def test_override_through_a_symlink_to_the_account_default_is_ignored(
    tmp_path: Path,
) -> None:
    account = tmp_path / "local" / "home"
    account.mkdir(parents=True)
    alias = tmp_path / "home"
    alias.symlink_to(account)
    loaded = frontends.load(discover=lambda: (_Based,))
    dirs = build_dirs(
        alias, loaded, {"BASED_DIR": str(account / ".based")}, account=alias
    )
    assert dirs["based"]["rules"] == alias / ".based" / "rules"
