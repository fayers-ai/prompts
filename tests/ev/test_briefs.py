"""Tests for the lint-briefs command of eagle-vision focus.py."""

from __future__ import annotations

from typing import TYPE_CHECKING

from conftest import load_skill_script
import pytest

if TYPE_CHECKING:
    from pathlib import Path
    from types import ModuleType

GOOD = """\
## In

`src/a.py` exists.

## Out

`src/b.py` holds `thing`.

## Accept

- If the parser gets an empty file, then the parser returns no rows.
"""


@pytest.fixture
def mod() -> ModuleType:
    """Load the briefs script as a module."""
    return load_skill_script("eagle-vision", "verify/briefs.py")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repo root holding src/a.py."""
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("")
    return tmp_path


def write_node(
    repo: Path, name: str, body: str = GOOD, front: str = "scope: src/b.py\n"
) -> Path:
    """Write a node file into the plan dir of the repo."""
    plan = repo / "plan"
    (plan / "nodes").mkdir(parents=True, exist_ok=True)
    (plan / "PLAN.md").write_text("# plan\n")
    (plan / "nodes" / f"{name}.md").write_text(f"---\n{front}---\n# {name}\n\n{body}")
    return plan


def lint(
    mod: ModuleType, repo: Path, capsys: pytest.CaptureFixture[str]
) -> tuple[int, str]:
    """Lint the plan dir, returning the exit code and output."""
    code = mod.run_lint(repo / "plan", repo)
    return code, capsys.readouterr().out


class TestLintBriefs:
    """Tests for the flags lint-briefs raises per node brief."""

    def test_clean_brief_passes(
        self, mod: ModuleType, repo: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        write_node(repo, "widget")
        assert lint(mod, repo, capsys) == (0, "lint-briefs ok\n")

    @pytest.mark.parametrize("section", ["In", "Out", "Accept"])
    def test_flags_a_missing_section(
        self,
        mod: ModuleType,
        repo: Path,
        capsys: pytest.CaptureFixture[str],
        section: str,
    ) -> None:
        body = GOOD.replace(f"## {section}\n", "## Other\n")
        write_node(repo, "widget", body)
        code, out = lint(mod, repo, capsys)
        assert code == 1
        assert f"plan/widget: missing {section} section" in out

    def test_flags_more_than_eight_criteria(
        self, mod: ModuleType, repo: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        body = GOOD + "- If x, then y.\n" * 8
        write_node(repo, "widget", body)
        code, out = lint(mod, repo, capsys)
        assert code == 1
        assert "plan/widget: more than 8 criteria (9)" in out

    def test_flags_a_criterion_not_in_if_then_form(
        self, mod: ModuleType, repo: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        write_node(repo, "widget", GOOD + "- The parser is fast.\n")
        code, out = lint(mod, repo, capsys)
        assert code == 1
        assert "criterion not in 'If ... then' form: The parser is fast." in out

    @pytest.mark.parametrize(
        ("word", "label"),
        [
            ("it", "bare 'it' or 'this'"),
            ("this", "bare 'it' or 'this'"),
            ("now", "the word 'now'"),
        ],
    )
    def test_flags_a_vague_word(
        self,
        mod: ModuleType,
        repo: Path,
        capsys: pytest.CaptureFixture[str],
        word: str,
        label: str,
    ) -> None:
        write_node(repo, "widget", GOOD.replace("exists.", f"has {word} done."))
        code, out = lint(mod, repo, capsys)
        assert code == 1
        assert f"plan/widget: {label}: " in out

    def test_ignores_a_vague_word_inside_code(
        self, mod: ModuleType, repo: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        write_node(repo, "widget", GOOD.replace("exists.", "has `now` set."))
        assert lint(mod, repo, capsys)[0] == 0

    def test_flags_a_contract_node_whose_out_section_is_empty(
        self, mod: ModuleType, repo: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        write_node(repo, "api", "## In\n\n## Out\n\n## Accept\n", "outputs: thing\n")
        assert lint(mod, repo, capsys) == (1, "plan/api: missing Out section\n")

    def test_passes_a_contract_node_with_an_out_section(
        self, mod: ModuleType, repo: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        body = "## In\n\n## Out\n\n`thing` is a dict.\n\n## Accept\n"
        write_node(repo, "api", body, "outputs: thing\n")
        assert lint(mod, repo, capsys) == (0, "lint-briefs ok\n")

    def test_flags_an_input_no_dependency_outputs(
        self, mod: ModuleType, repo: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        write_node(repo, "base", front="scope: src/c.py\noutputs: other\n")
        write_node(
            repo, "widget", front="depends: base\ninputs: thing\nscope: src/b.py\n"
        )
        code, out = lint(mod, repo, capsys)
        assert code == 1
        assert "plan/widget: input 'thing' is output by no dependency" in out

    def test_accepts_an_input_a_dependency_outputs(
        self, mod: ModuleType, repo: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        write_node(repo, "base", front="scope: src/c.py\noutputs: thing\n")
        write_node(
            repo, "widget", front="depends: base\ninputs: thing\nscope: src/b.py\n"
        )
        assert lint(mod, repo, capsys)[0] == 0

    def test_flags_a_scope_path_that_is_not_real_or_created(
        self, mod: ModuleType, repo: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        write_node(repo, "widget", front="scope: nope/b.py\n")
        code, out = lint(mod, repo, capsys)
        assert code == 1
        assert "scope path 'nope/b.py' is not real and not created by the plan" in out

    def test_accepts_a_scope_dir_a_dependency_creates(
        self, mod: ModuleType, repo: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        write_node(repo, "base", front="scope: new/\n")
        write_node(repo, "widget", front="depends: base\nscope: new/b.py\n")
        assert lint(mod, repo, capsys)[0] == 0
