"""The size guard picks its behaviour from what a frontend definition declares."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING
from unittest.mock import patch

from fai_core import Frontend, FrontendCapability, InstallKind
import pytest

from llm_prompts import frontends, install
from llm_prompts.install import AGENT_CLASSES
from llm_prompts.size.collection import _agent_bytes, _definition_bytes
from llm_prompts.size.guard import ALLOWANCES_FILENAME, check, check_source
from llm_prompts.size.limits import (
    AGENT_DESCRIPTION_CHARS,
    NO_LONG_LINES,
    PI_ROLE_PROMPT_BYTES,
)
from llm_prompts.size.roles import agent_source_dirs, definition_source_dirs

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

NEW = "futurefront"


def _role_bundles(frontend: type[Frontend]) -> bool:
    return FrontendCapability.ROLE_BUNDLES in frontend.capabilities


def _agents_only(frontend: type[Frontend]) -> bool:
    return InstallKind.AGENTS in frontend.install_paths and not _role_bundles(frontend)


def _neither(frontend: type[Frontend]) -> bool:
    return InstallKind.AGENTS not in frontend.install_paths and not _role_bundles(
        frontend
    )


def _shipped_name(wanted: Callable[[type[Frontend]], bool]) -> str:
    return next(name for name, f in frontends.load().items() if wanted(f))


@pytest.fixture
def register_new(monkeypatch: pytest.MonkeyPatch) -> Callable[[str], None]:
    """Register a frontend that no size module has heard of.

    It declares what the shipped frontend ``like`` declares. The install
    helpers outside the size package only know shipped names, so they get the
    new name mapped back to ``like``.
    """

    def register(like: str) -> None:
        shipped = frontends.load()
        new = type(
            "New",
            (Frontend,),
            {
                "name": NEW,
                "display_name": "New",
                "rules_label": "AGENTS.md",
                "capabilities": shipped[like].capabilities,
                "install_paths": shipped[like].install_paths,
                "formats": shipped[like].formats,
            },
        )
        monkeypatch.setattr(frontends, "load", lambda: {**shipped, NEW: new})
        monkeypatch.setitem(AGENT_CLASSES, NEW, AGENT_CLASSES[like])
        dirs, render = install._get_dirs, vars(install)["render_template"]
        monkeypatch.setattr(install, "_get_dirs", lambda: {**dirs(), NEW: dirs()[like]})
        monkeypatch.setitem(
            vars(install),
            "render_template",
            lambda src, variables, target: render(
                src, variables, like if target == NEW else target
            ),
        )

    return register


def _write(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _make_tree(root: Path, target: str) -> None:
    _write(root / target / "vars.json", json.dumps({"AGENT": target}))
    _write(root / "shared" / "rules" / "a.md", "# A\n\nAAA\n")
    _write(
        root / "shared" / "rules" / "b.md",
        "---\nroles: lead\n---\n\n# B\n\nBBB\n",
    )
    _write(
        root / "shared" / "agents" / "helper.md",
        "---\nname: helper\ndescription: Does things.\n---\n\nBody.\n",
    )


def _measured(root: Path, target: str, metric: str) -> set[str]:
    with patch("llm_prompts.size.guard._own_root_dir", return_value=root):
        result = check([root], targets=(target,))
    return {a.dest_name for a in result.artifacts if a.metric == metric}


def test_new_role_bundle_frontend_gets_role_prompts_measured(
    tmp_path: Path, register_new: Callable[[str], None]
) -> None:
    register_new(_shipped_name(_role_bundles))
    _make_tree(tmp_path, NEW)

    assert _measured(tmp_path, NEW, PI_ROLE_PROMPT_BYTES) == {"lead", "helper.md"}


def test_new_agents_frontend_gets_agent_descriptions_measured(
    tmp_path: Path, register_new: Callable[[str], None]
) -> None:
    register_new(_shipped_name(_agents_only))
    _make_tree(tmp_path, NEW)

    assert _measured(tmp_path, NEW, AGENT_DESCRIPTION_CHARS) == {"helper.md"}
    assert _measured(tmp_path, NEW, PI_ROLE_PROMPT_BYTES) == set()
    assert _agent_bytes(tmp_path, [], NEW).total > 0


def test_new_frontend_without_agents_gets_no_agent_artifacts(
    tmp_path: Path, register_new: Callable[[str], None]
) -> None:
    register_new(_shipped_name(_neither))
    _make_tree(tmp_path, NEW)

    assert _measured(tmp_path, NEW, AGENT_DESCRIPTION_CHARS) == set()
    assert _measured(tmp_path, NEW, PI_ROLE_PROMPT_BYTES) == set()
    assert _agent_bytes(tmp_path, [], NEW).total == 0


def test_over_budget_rule_write_blocks_for_new_role_bundle_frontend(
    tmp_path: Path, register_new: Callable[[str], None]
) -> None:
    register_new(_shipped_name(_role_bundles))
    _make_tree(tmp_path, NEW)
    _write(
        tmp_path / ALLOWANCES_FILENAME,
        json.dumps({PI_ROLE_PROMPT_BYTES: {"helper.md": 100}}),
    )
    source = tmp_path / "shared" / "rules" / "b.md"
    content = "---\nroles: lead\n---\n\n# B\n\n" + ("B" * 100 + "\n") * 5

    with patch("llm_prompts.size.guard._own_root_dir", return_value=tmp_path):
        result = check_source(source, content, targets=(NEW,))

    assert not result.passed
    assert [(v.metric, v.dest_name) for v in result.violations] == [
        (PI_ROLE_PROMPT_BYTES, "helper.md")
    ]


@pytest.mark.parametrize("target", frontends.names())
def test_every_shipped_frontend_is_measured_by_what_it_declares(
    tmp_path: Path, target: str
) -> None:
    definition = frontends.get(target)
    _make_tree(tmp_path, target)

    expected_roles = {"lead", "helper.md"} if _role_bundles(definition) else set()
    expected_agents = {"helper.md"} if _agents_only(definition) else set()
    assert _measured(tmp_path, target, PI_ROLE_PROMPT_BYTES) == expected_roles
    assert _measured(tmp_path, target, AGENT_DESCRIPTION_CHARS) == expected_agents


def test_new_role_bundle_frontend_reads_its_own_agent_dir(
    register_new: Callable[[str], None],
) -> None:
    register_new(_shipped_name(_role_bundles))

    assert f"{NEW}/agents" in agent_source_dirs(NEW)


def test_new_role_bundle_frontend_measures_files_in_its_own_agent_dir(
    tmp_path: Path, register_new: Callable[[str], None]
) -> None:
    register_new(_shipped_name(_role_bundles))
    _make_tree(tmp_path, NEW)
    _write(
        tmp_path / NEW / "agents" / "own.md",
        "---\nname: own\ndescription: Own agent.\n---\n\nBody.\n",
    )

    other = tmp_path / "other"
    _make_tree(other, NEW)

    assert "own.md" in _measured(tmp_path, NEW, PI_ROLE_PROMPT_BYTES)
    assert "own.md" in _measured(tmp_path, NEW, NO_LONG_LINES)
    assert (
        _definition_bytes(tmp_path, [], NEW).total
        > _definition_bytes(other, [], NEW).total
    )


def test_definition_dirs_put_overlay_before_base(tmp_path: Path) -> None:
    """An overlay's agent file is measured ahead of the base's, as install picks it."""
    base, overlay = tmp_path / "base", tmp_path / "overlay"
    name = _shipped_name(_role_bundles)
    dirs = definition_source_dirs(base, [overlay], name)
    own = base / name / "agents"
    assert dirs.index(overlay / name / "agents") < dirs.index(own)
    assert dirs.index(overlay / "shared" / "agents") < dirs.index(own)
