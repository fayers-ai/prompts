"""Extension code installs go to the folder core names for the kind."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import patch

from fai_core import InstallKind
from fai_core.definitions.ai.frontends.codex import Codex
from fai_core.definitions.ai.frontends.pi import Pi
import pytest
from support.frontends import new_frontend

from llm_prompts.frontends import source_dir
from llm_prompts.install import (
    AGENT_CLASSES,
    main as install_main,
)

if TYPE_CHECKING:
    from pathlib import Path

    from fai_core import Frontend

pytestmark = pytest.mark.usefixtures("bare_tree")


def _extension(tmp_path: Path, copy: type[Frontend], label: str, text: str) -> Path:
    """Build an overlay root `label` with `demo.ts` in the extensions of `copy`."""
    overlay = tmp_path / label
    extensions = source_dir(overlay, copy) / "extensions"
    extensions.mkdir(parents=True)
    (extensions / "demo.ts").write_text(text, encoding="utf-8")
    return overlay


def _register(
    monkeypatch: pytest.MonkeyPatch,
    copy: type[Frontend],
    like: type[Frontend],
) -> None:
    """Give `copy` the agent class of `like` and no base dir env."""
    if copy.base_dir_env:
        monkeypatch.delenv(copy.base_dir_env, raising=False)
    monkeypatch.setitem(AGENT_CLASSES, copy.name, AGENT_CLASSES[like.name])


def _install(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    copy: type[Frontend],
    overlays: list[Path],
) -> Path:
    """Run a full install for `copy` and return the fake home."""
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    with (
        patch("llm_prompts.install.Path.home", return_value=home),
        patch("llm_prompts.install.shutil.which", return_value=None),
        patch("llm_prompts.install._discover_overlay_paths", return_value=overlays),
        patch(
            "llm_prompts.render.manifest.manifest_path",
            return_value=tmp_path / "installed.json",
        ),
    ):
        install_main([copy.name])
    return home


def _found(home: Path, filename: str) -> list[Path]:
    return sorted(home.rglob(filename))


@pytest.mark.usefixtures("core_tree")
def test_extension_lands_in_the_folder_the_copys_extensions_kind_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Pi)
    _register(monkeypatch, copy, Pi)
    overlay = _extension(tmp_path, copy, "overlay", "export default 1;\n")
    home = _install(tmp_path, monkeypatch, copy, [overlay])
    (installed,) = _found(home, "demo.ts")
    assert installed.parent.name == copy.install_subdirs[InstallKind.EXTENSIONS]
    assert installed.read_text(encoding="utf-8") == "export default 1;\n"


@pytest.mark.usefixtures("core_tree")
def test_frontend_with_no_extension_kind_gets_no_code_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Codex)
    _register(monkeypatch, copy, Codex)
    assert InstallKind.EXTENSIONS not in copy.install_subdirs
    extension = _extension(tmp_path, copy, "extension-overlay", "export default 1;\n")
    home = _install(tmp_path, monkeypatch, copy, [extension])
    assert not _found(home, "demo.ts")


@pytest.mark.usefixtures("core_tree")
def test_later_overlay_extension_replaces_the_earlier_one_of_the_same_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Pi)
    _register(monkeypatch, copy, Pi)
    first = _extension(tmp_path, copy, "first", "export default 'first';\n")
    second = _extension(tmp_path, copy, "second", "export default 'second';\n")
    home = _install(tmp_path, monkeypatch, copy, [first, second])
    (installed,) = _found(home, "demo.ts")
    assert installed.read_text(encoding="utf-8") == "export default 'second';\n"


@pytest.mark.usefixtures("core_tree")
def test_unmanaged_extension_file_is_kept_and_named_in_a_warning(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    copy = new_frontend(monkeypatch, like=Pi)
    _register(monkeypatch, copy, Pi)
    overlay = _extension(tmp_path, copy, "overlay", "export default 'ours';\n")
    home = _install(tmp_path, monkeypatch, copy, [overlay])
    (installed,) = _found(home, "demo.ts")
    installed.write_text("export default 'theirs';\n", encoding="utf-8")
    (tmp_path / "installed.json").unlink()
    capsys.readouterr()
    _install(tmp_path, monkeypatch, copy, [overlay])
    assert installed.read_text(encoding="utf-8") == "export default 'theirs';\n"
    assert "demo.ts" in capsys.readouterr().err


@pytest.mark.usefixtures("core_tree")
def test_extension_with_no_source_left_is_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = new_frontend(monkeypatch, like=Pi)
    _register(monkeypatch, copy, Pi)
    overlay = _extension(tmp_path, copy, "overlay", "export default 1;\n")
    home = _install(tmp_path, monkeypatch, copy, [overlay])
    (installed,) = _found(home, "demo.ts")
    (source_dir(overlay, copy) / "extensions" / "demo.ts").unlink()
    _install(tmp_path, monkeypatch, copy, [overlay])
    assert not installed.exists()
