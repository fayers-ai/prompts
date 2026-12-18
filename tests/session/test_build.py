"""Tests for ``fai-prompts session build``."""

from __future__ import annotations

from pathlib import Path

import pytest

from llm_prompts.benchmark import paths
from llm_prompts.benchmark.cell import variants
from llm_prompts.session import build as session_build
from llm_prompts.tools import setup


def _worktree(root: Path, rule: str) -> Path:
    repo = root / f"wt-{rule}"
    (repo / variants.PROMPTS).mkdir(parents=True)
    (repo / variants.PROMPTS / "rule.md").write_text(rule)
    return repo


@pytest.fixture
def stubbed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    shared = tmp_path / "shared"
    shared.mkdir()
    (shared / "auth.json").write_text("{}")
    (shared / "settings.json").write_text('{"model": "x"}')
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(shared))
    monkeypatch.setattr(paths, "cache_dir", lambda: tmp_path / "cache")
    monkeypatch.setattr(setup, "read_config", lambda: {"tools": []})
    monkeypatch.setattr(variants, "overlay_names", lambda config: ())
    monkeypatch.setattr(variants, "with_origin_tools", lambda c, *a: c)
    monkeypatch.setattr(variants, "cache_suffix", lambda *a: "sfx")

    def venv(src: Path, venv_dir: Path, *args: object) -> None:
        venv_dir.mkdir(parents=True)
        (venv_dir / "src").write_text((src / variants.PROMPTS / "rule.md").read_text())

    def run(ref: str, argv: list[str], env: dict[str, str]) -> str:
        agent = Path(env["PI_CODING_AGENT_DIR"])
        (agent / "rules").mkdir()
        built = Path(argv[0]).parents[1] / "src"
        (agent / "rules" / "rule.md").write_text(built.read_text())
        return ""

    monkeypatch.setattr(variants, "source", lambda ref, repo: (repo.name, repo))
    monkeypatch.setattr(variants, "venv", venv)
    monkeypatch.setattr(variants, "run", run)
    return shared


def test_each_worktree_gets_its_own_dir(stubbed: Path, tmp_path: Path) -> None:
    installed = stubbed.parent / "installed.json"
    installed.write_text("global")
    first = session_build.build(_worktree(tmp_path, "AAA"))
    second = session_build.build(_worktree(tmp_path, "BBB"))
    one, two = (Path(e["PI_CODING_AGENT_DIR"]) for e in (first, second))
    assert one != two
    assert (one / "rules" / "rule.md").read_text() == "AAA"
    assert (two / "rules" / "rule.md").read_text() == "BBB"
    assert (one / "auth.json").is_symlink()
    assert (one / "settings.json").read_text() == '{"model": "x"}'
    assert not (one / "settings.json").is_symlink()
    assert installed.read_text() == "global"
    assert first["LLM_PROMPTS_CHANGE_WORKTREE"].endswith("wt-AAA")
