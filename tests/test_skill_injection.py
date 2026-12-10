"""Tests for the skill startup blocks."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

import pytest

from llm_prompts.hooks.skill_injection import SkillStartupBlocks


def write_skill(skills_dir: Path, name: str, metadata: str, body: str) -> Path:
    skill_dir = skills_dir / name
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: demo\n{metadata}---\n\n{body}\n",
        encoding="utf-8",
    )
    return skill_dir


@pytest.fixture
def install(monkeypatch: pytest.MonkeyPatch) -> Callable[[list[Path]], None]:
    """Make the plugin see an active frontend whose manifest lists the given skill dirs."""

    def _install(skill_dirs: list[Path]) -> None:
        monkeypatch.setattr(
            "llm_prompts.hooks.skill_injection.get_protocol",
            lambda: SimpleNamespace(frontend_spec=SimpleNamespace(name="pi")),
        )
        monkeypatch.setattr(
            "llm_prompts.hooks.skill_injection.read_manifest",
            lambda: {"pi": {"files": [str(d) for d in skill_dirs]}},
        )

    return _install


class TestSkillStartupBlocks:
    def test_flagged_skills_become_blocks_holding_their_installed_body_and_others_give_none(
        self, tmp_path: Path, install: Callable[[list[Path]], None]
    ) -> None:
        flagged = "metadata:\n  inject_at_start: true\n"
        install(
            [
                write_skill(tmp_path, "alpha", flagged, "ALPHA BODY"),
                write_skill(tmp_path, "beta", flagged, "BETA BODY"),
                write_skill(tmp_path, "gamma", "", "GAMMA BODY"),
                write_skill(
                    tmp_path,
                    "delta",
                    "metadata:\n  inject_at_start: false\n",
                    "DELTA BODY",
                ),
            ]
        )

        blocks = SkillStartupBlocks().startup_blocks(["/ws"])

        assert {b.skill: b.body(None) for b in blocks} == {
            "alpha": "ALPHA BODY",
            "beta": "BETA BODY",
        }
        assert blocks[0].title == "skill `alpha`"
        assert blocks[0].replaces == "load the `alpha` skill"
        assert blocks[0].order == 10

    def test_base_dir_placeholder_in_an_unrendered_skill_becomes_the_skill_directory(
        self, tmp_path: Path, install: Callable[[list[Path]], None]
    ) -> None:
        flagged = "metadata:\n  inject_at_start: true\n"
        skill_dir = write_skill(tmp_path, "alpha", flagged, 'run "<base-dir>/x.py"')
        install([skill_dir])

        (block,) = SkillStartupBlocks().startup_blocks(["/ws"])

        assert block.body(None) == f'run "{skill_dir}/x.py"'

    def test_relative_skill_paths_become_the_skill_directory(
        self, tmp_path: Path, install: Callable[[list[Path]], None]
    ) -> None:
        flagged = "metadata:\n  inject_at_start: true\n"
        skill_dir = write_skill(tmp_path, "alpha", flagged, 'run "./x.py" or ../y.py')
        install([skill_dir])

        (block,) = SkillStartupBlocks().startup_blocks(["/ws"])

        assert block.body(None) == f'run "{skill_dir}/x.py" or ../y.py'

    def test_a_copied_pi_agent_dir_injects_its_own_skill(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        install: Callable[[list[Path]], None],
    ) -> None:
        flagged = "metadata:\n  inject_at_start: true\n"
        install([write_skill(tmp_path / "host", "alpha", flagged, 'run "./x.py"')])
        copy = write_skill(
            tmp_path / "copy" / "skills", "alpha", flagged, 'run "./x.py"'
        )
        monkeypatch.setenv("PI_CODING_AGENT_DIR", str(tmp_path / "copy"))

        (block,) = SkillStartupBlocks().startup_blocks(["/ws"])

        assert block.body(None) == f'run "{copy}/x.py"'

    @pytest.mark.real_io
    def test_the_injected_script_result_follows_the_body(
        self, tmp_path: Path, install: Callable[[list[Path]], None]
    ) -> None:
        skill = write_skill(
            tmp_path,
            "alpha",
            "metadata:\n  inject_at_start: true\n  inject_script: run.py one two\n",
            "BODY",
        )
        (skill / "run.py").write_text(
            "import os, sys\nprint(os.getcwd(), *sys.argv[1:])\n", encoding="utf-8"
        )
        install([skill])

        (block,) = SkillStartupBlocks().startup_blocks([str(tmp_path)])

        assert block.body(None) == f"BODY\n\nScript result:\n{tmp_path} one two"

    @pytest.mark.real_io
    def test_a_failing_script_leaves_the_body_alone(
        self, tmp_path: Path, install: Callable[[list[Path]], None]
    ) -> None:
        skill = write_skill(
            tmp_path,
            "alpha",
            "metadata:\n  inject_at_start: true\n  inject_script: run.py\n",
            "BODY",
        )
        (skill / "run.py").write_text("raise SystemExit(1)\n", encoding="utf-8")
        install([skill])

        (block,) = SkillStartupBlocks().startup_blocks([str(tmp_path)])

        assert block.body(None) == "BODY"

    def test_nothing_is_contributed_without_a_frontend(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        install: Callable[[list[Path]], None],
    ) -> None:
        install([tmp_path / "missing"])
        monkeypatch.setattr(
            "llm_prompts.hooks.skill_injection.get_protocol",
            lambda: SimpleNamespace(frontend_spec=None),
        )

        assert SkillStartupBlocks().startup_blocks(["/ws"]) == []
