"""Tests for the planning status the eagle-vision view shows."""

from __future__ import annotations

import json
import os
import time
from typing import TYPE_CHECKING, Any

from conftest import load_skill_script
import pytest
from test_view_activity import get_activity, get_json

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path
    from types import ModuleType

    Planning = Callable[[], dict[str, Any]]
    NodeEntry = Callable[..., dict[str, Any]]


@pytest.fixture
def focus() -> ModuleType:
    """Load the focus script as a module."""
    return load_skill_script("eagle-vision", "focus.py")


@pytest.fixture
def plan(tmp_path: Path, focus: ModuleType) -> Path:
    """A plan dir with nodes that have nothing filled in."""
    base = tmp_path / "plan"
    focus.cmd_init(base)
    for name in ("alpha", "b", "c", "d"):
        focus.cmd_add(base, name, {})
    return base


@pytest.fixture
def entry(focus: ModuleType, plan: Path) -> NodeEntry:
    """Get a node from the view server's /data.json."""

    def get(node_id: str = "alpha") -> dict[str, Any]:
        data = get_json(focus, plan, "/data.json")
        return next(n for n in data["nodes"] if n["id"] == node_id)

    return get


class TestNodePlanStatus:
    """Tests for the plan field of a view node."""

    def test_unfinished_node_lists_what_is_missing_and_its_edit_time(
        self, entry: NodeEntry, plan: Path
    ) -> None:
        path = plan / "nodes" / "alpha.md"
        os.utime(path, (1_000_000, 1_000_000))
        status = entry()["plan"]
        assert status["missing"] == ["In", "Out", "Accept", "test", "subject"]
        assert status["edited"] == "1970-01-12T13:46:40+00:00"
        front = "---\ntest: pytest\nsubject: feat: alpha\n---\n"
        path.write_text(
            front + "# alpha\n\n## In\nx\n\n## Out\ny\n\n## Accept\n", encoding="utf-8"
        )
        assert entry()["plan"]["missing"] == ["Accept"]

    def test_contract_node_has_nothing_missing(
        self, focus: ModuleType, entry: NodeEntry, plan: Path
    ) -> None:
        focus.cmd_add(plan, "api", {"outputs": ["thing"]})
        assert entry("api")["plan"]["missing"] == []
        assert entry()["plan"]["missing"] != []

    def test_node_past_todo_has_nothing_missing(
        self, entry: NodeEntry, plan: Path
    ) -> None:
        (plan / "nodes" / "alpha.md").rename(plan / "nodes" / "building" / "alpha.md")
        assert entry()["plan"]["missing"] == []


class TestPlanLayer:
    """Tests for the layer field of the view data."""

    def test_layer_is_the_first_empty_plan_section_else_none(
        self, focus: ModuleType, plan: Path
    ) -> None:
        assert focus.view_data(plan)["layer"] == "Goal"
        text = plan.joinpath("PLAN.md").read_text()
        sections = focus.parse_sections(text)
        filled = {k: (v or "x") for k, v in sections.items()}
        plan.joinpath("PLAN.md").write_text(focus.render_plan("plan", filled))
        assert focus.view_data(plan)["layer"] is None
        filled["Approach"] = ""
        plan.joinpath("PLAN.md").write_text(focus.render_plan("plan", filled))
        assert focus.view_data(plan)["layer"] == "Approach"


class TestParentPlanLayer:
    """Tests for the layer of a plan dir that holds child plans."""

    def test_parent_names_the_early_layers_and_its_children_the_later_ones(
        self, focus: ModuleType, tmp_path: Path
    ) -> None:
        parent = tmp_path / "parent"
        child = parent / "child"
        focus.cmd_init(child)
        filled = {
            k: (v or "x")
            for k, v in focus.parse_sections(
                child.joinpath("PLAN.md").read_text()
            ).items()
        }
        empty = dict.fromkeys(("Graph", "Scope", "Nodes", "Checks"), "")

        def layer(top: dict[str, str], low: dict[str, str]) -> str | None:
            child.joinpath("PLAN.md").write_text(focus.render_plan("child", low))
            parent.joinpath("PLAN.md").write_text(focus.render_plan("parent", top))
            layer_name: str | None = focus.view_data(parent)["layer"]
            return layer_name

        top = {**filled, **empty}
        assert layer({**top, "Later": ""}, {**filled, "Goal": "", "Later": ""}) is None
        assert layer(top, {**filled, "Checks": ""}) == "Checks"
        assert layer({**top, "Approach": ""}, filled) == "Approach"


def _write(path: Path, lines: list[dict[str, Any]], age: float = 0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")
    stamp = time.time() - age
    os.utime(path, (stamp, stamp))
    return path


def _turn(*calls: dict[str, Any], kind: str = "tool_use") -> dict[str, Any]:
    content = [{"type": kind, **c} for c in calls]
    return {
        "type": "assistant",
        "timestamp": "2026-12-20T10:00:00Z",
        "message": {"role": "assistant", "content": content},
    }


def _subagent(cfg: Path, lines: list[dict[str, Any]], age: float = 0) -> Path:
    session = cfg / "projects" / "proj" / "sess"
    _write(session.with_suffix(".jsonl"), [_turn()])
    meta = session / "subagents" / "agent-w1.meta.json"
    meta.parent.mkdir(parents=True, exist_ok=True)
    meta.write_text(
        json.dumps({"name": "writer", "customAgentType": "reasoner"}), encoding="utf-8"
    )
    return _write(session / "subagents" / "agent-w1.jsonl", lines, age)


@pytest.fixture
def planning(
    focus: ModuleType, plan: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Planning:
    """Get the planning agents the view server's /activity.json gives."""

    def get() -> dict[str, Any]:
        activity = get_activity(
            focus, plan, tmp_path / "claude", monkeypatch, tmp_path / "agent"
        )
        planning_agents: dict[str, Any] = activity["planning"]
        return planning_agents

    return get


class TestPlanningAgents:
    """Tests for planning_activity."""

    def test_subagent_edit_of_a_node_file_gives_its_node_and_touched(
        self, planning: Planning, plan: Path, tmp_path: Path
    ) -> None:
        edit = {"name": "Edit", "input": {"file_path": f"{plan}/nodes/alpha.md"}}
        _subagent(tmp_path / "claude", [_turn(edit)])
        out = planning()
        (agent,) = out["agents"]
        assert out["sources"] == [str(tmp_path / "claude" / "projects")]
        assert (agent["name"], agent["type"], agent["state"]) == (
            "writer",
            "reasoner",
            "running",
        )
        assert (agent["node"], agent["touched"], agent["tools"]) == (
            "alpha",
            ["alpha"],
            1,
        )
        assert out["nodes"]["alpha"] == [agent]

    @pytest.mark.parametrize(
        "case",
        [
            ("REPL", {"code": "await Read({file_path: 'PLAN/nodes/alpha.md'})"}, []),
            ("Bash", {"command": "cat PLAN/nodes/done/alpha.md"}, []),
            ("Bash", {"command": "focus.py set-test PLAN alpha 'pytest'"}, ["alpha"]),
            ("Bash", {"command": "focus.py add PLAN 'Alpha'"}, ["alpha"]),
            ("Bash", {"command": 'focus.py add PLAN "Alpha"'}, ["alpha"]),
            ("Bash", {"command": 'focus.py set-test "PLAN" alpha "pytest"'}, ["alpha"]),
            ("Bash", {"command": 'focus.py rename PLAN gone "Alpha"'}, ["alpha"]),
            (
                "Bash",
                {"command": 'uv run --script "/s/focus.py" set-test PLAN alpha "x"'},
                ["alpha"],
            ),
        ],
    )
    def test_node_is_matched_from_repl_code_and_focus_commands(
        self,
        planning: Planning,
        plan: Path,
        tmp_path: Path,
        case: tuple[str, dict[str, str], list[str]],
    ) -> None:
        name, args, touched = case
        args = {k: v.replace("PLAN", str(plan)) for k, v in args.items()}
        _subagent(tmp_path / "claude", [_turn({"name": name, "input": args})])
        (agent,) = planning()["agents"]
        assert (agent["node"], agent["touched"]) == ("alpha", touched)

    def test_batch_read_names_no_node_and_other_plans_are_skipped(
        self, planning: Planning, plan: Path, tmp_path: Path
    ) -> None:
        paths = " ".join(f"{plan}/nodes/{n}.md" for n in ["alpha", "b", "c", "d"])
        batch = {"name": "Bash", "input": {"command": f"cat {paths}"}}
        other = {"name": "Bash", "input": {"command": "cat /x/other/nodes/alpha.md"}}
        _subagent(tmp_path / "claude", [_turn(batch)])
        (agent,) = planning()["agents"]
        assert (agent["node"], agent["scope"], agent["touched"]) == (
            None,
            "plan-wide",
            [],
        )
        _subagent(tmp_path / "claude", [_turn(other)])
        assert planning()["agents"] == []

    def test_pi_fork_is_read_with_its_role_and_a_stale_one_is_stopped(
        self, planning: Planning, plan: Path, tmp_path: Path
    ) -> None:
        header = {"type": "session", "piContextForkInfo": {"role": "writer"}}
        call = {"name": "edit", "arguments": {"path": f"{plan}/nodes/alpha.md"}}
        lines = [header, _turn(call, kind="toolCall")]
        fork = tmp_path / "agent" / "sessions" / "pi-context"
        path = _write(fork / "fork-1.jsonl", lines, 901)
        out = planning()
        (agent,) = out["agents"]
        assert out["sources"] == [str(tmp_path / "agent" / "sessions")]
        assert (agent["type"], agent["name"]) == ("writer", path.stem)
        assert (agent["state"], agent["node"], agent["touched"]) == (
            "stopped",
            "alpha",
            ["alpha"],
        )

    def test_lead_transcript_ended_by_cost_state_is_stopped_and_empty_input_is_bare(
        self, planning: Planning, plan: Path, tmp_path: Path
    ) -> None:
        edit = {"name": "Edit", "input": {"file_path": f"{plan}/nodes/alpha.md"}}
        poll = {"name": "Poll", "input": {}}
        lead = tmp_path / "claude" / "projects" / "proj" / "lead.jsonl"
        _write(lead, [_turn(edit), _turn(poll)])
        (agent,) = planning()["agents"]
        assert (agent["name"], agent["state"], agent["last"]) == (
            "lead",
            "running",
            "Poll",
        )
        _write(
            lead,
            [_turn(edit), {"type": "cost-state"}, {"type": "queue-operation"}],
        )
        (agent,) = planning()["agents"]
        assert agent["state"] == "stopped"
        with lead.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(_turn(poll)) + "\n")
        (agent,) = planning()["agents"]
        assert agent["state"] == "running"

    def test_last_call_is_one_line(
        self, planning: Planning, plan: Path, tmp_path: Path
    ) -> None:
        command = f"cd /x\n  && cat {plan}/nodes/alpha.md"
        _subagent(
            tmp_path / "claude",
            [_turn({"name": "Bash", "input": {"command": command}})],
        )
        (agent,) = planning()["agents"]
        assert agent["last"] == f"Bash: cd /x && cat {plan}/nodes/alpha.md"[:166]

    def test_no_transcript_dirs_give_no_sources(
        self, planning: Planning, plan: Path, tmp_path: Path
    ) -> None:
        assert planning() == {
            "sources": [],
            "agents": [],
            "nodes": {},
        }

    def test_a_big_transcript_is_read_from_its_last_4_mib_at_a_line_start(
        self, planning: Planning, plan: Path, tmp_path: Path
    ) -> None:
        def call(node: str) -> dict[str, Any]:
            return _turn(
                {"name": "Edit", "input": {"file_path": f"{plan}/nodes/{node}.md"}}
            )

        pad = {"type": "user", "message": {"role": "user", "content": "x" * 999}}
        lines = [call("b"), *[pad] * 5000, call("alpha")]
        _subagent(tmp_path / "claude", lines)
        (agent,) = planning()["agents"]
        assert agent["touched"] == ["alpha"]
