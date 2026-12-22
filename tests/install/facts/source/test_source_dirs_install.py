"""Install builds each frontend's source folder with source_dir."""

from __future__ import annotations

import json
import subprocess
from typing import TYPE_CHECKING
from unittest.mock import patch

from fai_core import InstallKind
from fai_core.definitions.ai.frontends.claude_code import ClaudeCode
from fai_core.definitions.ai.frontends.codex import Codex
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend

from llm_prompts import frontends
from llm_prompts.install import (
    _agent_source_dirs,
    _install_extension_only,
    _validate_rule_conditions,
    _write_pi_fork_tiers,
    main as install_main,
    partial_source,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def prompts_roots(tmp_path: Path) -> Iterator[Path]:
    """Make ``tmp_path / "root"`` the only prompts root, with no overlays."""
    root = (tmp_path / "root").resolve()
    root.mkdir()
    with (
        patch("llm_prompts.install.Path.home", return_value=tmp_path / "home"),
        patch("llm_prompts.size.guard._own_root_dir", return_value=root),
        patch("llm_prompts.install._discover_overlay_paths", return_value=[]),
        patch("llm_prompts.size.guard._discover_overlay_paths", return_value=[]),
        patch("llm_prompts.install.get_managed_files", return_value=set()),
    ):
        yield root


def test_agent_dirs_of_a_pi_like_copy_hold_its_own_folder_per_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Pi)
    root, overlay = tmp_path / "root", tmp_path / "overlay"
    dirs = _agent_source_dirs(root, [overlay], copy.name)
    assert dirs.index(overlay / copy.name / "agents") < dirs.index(
        root / copy.name / "agents"
    )
    assert dirs[-1] == root / "shared" / "agents"


def test_agent_dirs_of_a_claude_code_like_copy_hold_its_own_folder_per_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=ClaudeCode)
    root, overlay = tmp_path / "root", tmp_path / "overlay"
    dirs = _agent_source_dirs(root, [overlay], copy.name)
    assert root / copy.name / "agents" in dirs
    assert overlay / copy.name / "agents" in dirs
    assert not any(Pi.name in path.parts for path in dirs)


def test_partial_source_accepts_an_extension_of_a_frontend_that_takes_extensions(
    prompts_roots: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Pi)
    extension = _write(prompts_roots / copy.name / "extensions" / "demo.ts", "x")
    assert partial_source(extension) == extension


def test_partial_source_refuses_an_extension_of_a_frontend_without_extensions(
    prompts_roots: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Codex)
    assert InstallKind.EXTENSIONS not in copy.install_paths
    extension = _write(prompts_roots / copy.name / "extensions" / "demo.ts", "x")
    assert partial_source(extension) is None


def test_single_extension_reinstall_writes_the_copys_extensions_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Pi)
    monkeypatch.delenv(copy.base_dir_env or "PI_CODING_AGENT_DIR", raising=False)
    monkeypatch.delenv("PI_CODING_AGENT_DIR", raising=False)
    home = tmp_path / "home"
    root = tmp_path / "root"
    source = _write(root / copy.name / "extensions" / "demo.ts", "new\n")
    installed = _write(
        home / copy.install_paths[InstallKind.EXTENSIONS] / "demo.ts", "old\n"
    )
    previous = {copy.name: {"files": [str(installed)]}}
    with (
        patch("llm_prompts.install.Path.home", return_value=home),
        patch("llm_prompts.install._running_overlays_resolve", return_value=True),
        patch("llm_prompts.install._installed_overlay_paths", return_value=[]),
        patch("llm_prompts.install._load_config", side_effect=KeyError),
    ):
        failure = _install_extension_only(source, [copy.name], previous, root, [])  # type: ignore[arg-type]
    assert failure is None
    assert installed.read_text(encoding="utf-8") == "new\n"


def test_overlay_tier_file_of_a_pi_like_copy_wins_over_the_core_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Pi)
    root, overlay = tmp_path / "root", tmp_path / "overlay"
    _write(root / copy.name / "agent-models.json", json.dumps({"fast": "a"}))
    _write(overlay / copy.name / "agent-models.json", json.dumps({"fast": "b"}))
    monkeypatch.setattr(
        "llm_prompts.install._resolve_pi_variant_model",
        lambda tier, models, _catalogue: models[tier],
    )
    out = tmp_path / "out" / "models.json"
    _write_pi_fork_tiers(out, root, [overlay], copy)
    assert json.loads(out.read_text(encoding="utf-8")) == {"fast": "b"}


def test_unknown_package_condition_in_a_copys_settings_names_that_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Pi)
    root = tmp_path / "root"
    settings = _write(
        root / copy.name / "settings.json",
        json.dumps({"packages": [{"source": "npm:x", "load_when": "bogus:x"}]}),
    )
    with pytest.raises(ValueError, match=str(settings)):
        _validate_rule_conditions(root, [])


@pytest.mark.usefixtures("bare_tree")
def test_install_reads_pi_extensions_from_the_folder_source_dir_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PI_CODING_AGENT_DIR", raising=False)
    monkeypatch.setattr(
        frontends,
        "source_dir",
        lambda root, frontend: (
            root / ("pi-src" if frontend.name == Pi.name else frontend.name)
        ),
    )
    home = tmp_path / "home"
    home.mkdir()
    overlay = tmp_path / "overlay"
    _write(overlay / "pi-src" / "extensions" / "demo.ts", "export {}\n")
    _write(overlay / Pi.name / "extensions" / "old.ts", "export {}\n")
    done = subprocess.CompletedProcess([], 0, "", "")
    with (
        patch("llm_prompts.install.subprocess.run", return_value=done),
        patch("llm_prompts.install.Path.home", return_value=home),
        patch("llm_prompts.install.shutil.which", return_value=None),
        patch("llm_prompts.install._discover_overlay_paths", return_value=[overlay]),
        patch(
            "llm_prompts.render.manifest.manifest_path",
            return_value=tmp_path / "installed.json",
        ),
    ):
        install_main([Pi.name])
    extensions = home / Pi.install_paths[InstallKind.EXTENSIONS]
    assert (extensions / "demo.ts").is_file()
    assert not (extensions / "old.ts").exists()
