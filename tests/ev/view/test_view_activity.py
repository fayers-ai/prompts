"""Tests for the eagle-vision view's live agent activity."""

from __future__ import annotations

import http.client
import json
import os
from pathlib import Path
import threading
import time
from typing import TYPE_CHECKING, Any, Protocol

from conftest import load_skill_script
import pytest

if TYPE_CHECKING:
    from types import ModuleType


class Fetch(Protocol):
    """Gets the view server's /activity.json for a plan dir and a Claude config dir."""

    def __call__(
        self, base: Path | None = None, config: Path | None = None
    ) -> dict[str, Any]:
        """Return the parsed activity."""


@pytest.fixture
def focus() -> ModuleType:
    """Load the focus script as a module."""
    return load_skill_script("eagle-vision", "focus.py")


def _line(entry: dict[str, Any]) -> str:
    return json.dumps(entry) + "\n"


def _stamp(second: int) -> str:
    return f"2026-12-20T10:00:{second:02d}.000Z"


def get_json(focus: ModuleType, base: Path, route: str) -> dict[str, Any]:
    """Serve the plan with the view server and get one of its JSON routes."""
    server = focus.make_view_server(base, 0)
    threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
    ).start()
    client = http.client.HTTPConnection("127.0.0.1", server.server_port)
    try:
        client.request("GET", route)
        data: dict[str, Any] = json.loads(client.getresponse().read())
    finally:
        client.close()
        server.shutdown()
        server.server_close()
    return data


def get_activity(
    focus: ModuleType,
    base: Path,
    config: Path,
    monkeypatch: pytest.MonkeyPatch,
    pi: Path | None = None,
) -> dict[str, Any]:
    """Serve the plan with the view server and get its /activity.json."""
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(pi or config.parent / "agent"))
    return get_json(focus, base, "/activity.json")


class Run:
    """A fake workflow run dir under a fake Claude config dir."""

    def __init__(self, cfg: Path, plan: Path, run_id: str = "wf_1") -> None:
        self.session = cfg / "projects" / "-p" / "s1"
        self.dir = self.session / "subagents" / "workflows" / run_id
        self.dir.mkdir(parents=True)
        self.plan = plan
        self.run_id = run_id
        self.journal = self.dir / "journal.jsonl"
        self.journal.write_text(_line({"type": "launched"}))

    def start(
        self,
        agent_id: str,
        label: str,
        *,
        prompt: str | None = None,
        agent_type: str = "worker-sonnet-high",
        tool_commands: tuple[str, ...] = (),
    ) -> Path:
        """Journal an agent start and write its meta file and transcript."""
        prompt = prompt or f"work in /tmp/eagle-vision{self.plan}/wave-1/t1/scout"
        with self.journal.open("a") as journal:
            journal.write(
                _line(
                    {
                        "type": "started",
                        "agentId": agent_id,
                        "label": label,
                        "phase": "Build",
                    }
                )
            )
        (self.dir / f"agent-{agent_id}.meta.json").write_text(
            json.dumps(
                {
                    "agentType": agent_type,
                    "description": label,
                    "workflowPhase": "Build",
                }
            )
        )
        transcript = self.dir / f"agent-{agent_id}.jsonl"
        transcript.write_text(
            _line(
                {"type": "user", "timestamp": _stamp(0), "message": {"content": prompt}}
            )
        )
        self.use_tools(transcript, tool_commands)
        return transcript

    def use_tools(
        self, transcript: Path, commands: tuple[str, ...], first: int = 1
    ) -> None:
        """Append one Bash tool_use line per command to a transcript."""
        with transcript.open("a", encoding="utf-8") as handle:
            for second, command in enumerate(commands, first):
                handle.write(
                    _line(
                        {
                            "type": "assistant",
                            "timestamp": _stamp(second),
                            "message": {
                                "content": [
                                    {
                                        "type": "tool_use",
                                        "name": "Bash",
                                        "input": {"command": command},
                                    }
                                ]
                            },
                        }
                    )
                )

    def finish(self, agent_id: str, result: dict[str, Any]) -> None:
        """Journal an agent result."""
        with self.journal.open("a", encoding="utf-8") as journal:
            journal.write(
                _line({"type": "result", "agentId": agent_id, "result": result})
            )

    def end(self, status: str = "completed") -> None:
        """Write the file a run leaves at its end."""
        (self.session / "workflows").mkdir(exist_ok=True)
        (self.session / "workflows" / f"{self.run_id}.json").write_text(
            json.dumps({"status": status})
        )


@pytest.fixture
def cfg(tmp_path: Path) -> Path:
    """A fake Claude config dir."""
    return tmp_path / "claude"


@pytest.fixture
def plan(tmp_path: Path, focus: ModuleType) -> Path:
    """The plan dir the fake runs build, with nodes alpha and beta."""
    base = tmp_path / "plan"
    focus.cmd_init(base)
    for name in ("alpha", "beta"):
        focus.cmd_add(base, name, {})
    return base


@pytest.fixture
def fetch(
    focus: ModuleType, plan: Path, cfg: Path, monkeypatch: pytest.MonkeyPatch
) -> Fetch:
    """Get /activity.json from a view server of the plan."""

    def get(base: Path | None = None, config: Path | None = None) -> dict[str, Any]:
        return get_activity(focus, base or plan, config or cfg, monkeypatch)

    return get


class TestPlanActivity:
    """Tests for the run activity the view server's /activity.json gives."""

    def test_running_node_agent_is_mapped_to_its_node(
        self, fetch: Fetch, cfg: Path, plan: Path
    ) -> None:
        run = Run(cfg, plan)
        run.start("a1", "scout:wave-1")
        run.start("a2", "impl:alpha", tool_commands=("ls", "pytest -q"))
        out = fetch()
        (record,) = out["nodes"]["alpha"]
        assert record["role"] == "impl"
        assert record["node"] == "alpha"
        assert record["type"] == "worker-sonnet-high"
        assert record["state"] == "running"
        assert record["last"] == "Bash: pytest -q"
        assert record["tools"] == 2
        assert (out["runs"][0]["wave"], out["runs"][0]["stamp"]) == (1, "t1")

    @pytest.mark.parametrize("suffix", ["2", "/core"])
    def test_run_on_another_plan_is_ignored(
        self, fetch: Fetch, cfg: Path, plan: Path, suffix: str
    ) -> None:
        run = Run(cfg, Path(f"{plan}{suffix}"))
        run.start("a1", "impl:alpha")
        out = fetch()
        assert (out["runs"], out["nodes"]) == ([], {})

    def test_result_agents_are_done_with_a_summary(
        self, fetch: Fetch, cfg: Path, plan: Path
    ) -> None:
        run = Run(cfg, plan)
        run.start("a1", "gate1:alpha")
        run.start("a2", "impl:beta")
        run.finish("a1", {"lines": ["GATE_PASS abc", "GATE_EXIT 0"]})
        run.finish("a2", {"status": "blocked", "note": "no scope"})
        nodes = fetch()["nodes"]
        assert nodes["alpha"][0]["state"] == "done"
        assert nodes["alpha"][0]["result"] == "GATE_PASS abc | GATE_EXIT 0"
        assert nodes["beta"][0]["result"] == "blocked: no scope"

    def test_agent_without_result_is_stopped_once_the_run_ended(
        self, fetch: Fetch, cfg: Path, plan: Path
    ) -> None:
        run = Run(cfg, plan)
        run.start("a1", "impl:alpha")
        run.end("failed")
        out = fetch()
        assert out["nodes"]["alpha"][0]["state"] == "stopped"
        assert (out["runs"][0]["finished"], out["runs"][0]["status"]) == (
            True,
            "failed",
        )

    def test_agent_without_result_is_stopped_when_its_transcript_is_stale(
        self, fetch: Fetch, cfg: Path, plan: Path
    ) -> None:
        transcript = Run(cfg, plan).start("a1", "impl:alpha")
        fresh = fetch()
        stale = time.time() - 901
        os.utime(transcript, (stale, stale))
        later = fetch()
        assert fresh["nodes"]["alpha"][0]["state"] == "running"
        assert later["nodes"]["alpha"][0]["state"] == "stopped"

    def test_run_level_labels_go_to_the_run_and_retry_is_a_role(
        self, fetch: Fetch, cfg: Path, plan: Path
    ) -> None:
        run = Run(cfg, plan)
        for number, label in enumerate(
            ["scout:wave-1", "probe:.", "merge1:wave-1", "gate1:alpha:retry"]
        ):
            run.start(f"a{number}", label)
        out = fetch()
        assert {a["label"] for a in out["runs"][0]["agents"]} == {
            "scout:wave-1",
            "probe:.",
            "merge1:wave-1",
        }
        (retry,) = out["nodes"]["alpha"]
        assert (retry["role"], retry["node"]) == ("gate1 retry", "alpha")
        assert list(out["nodes"]) == ["alpha"]

    def test_multi_repo_target_maps_to_the_dir_slash_slug_node(
        self, focus: ModuleType, fetch: Fetch, cfg: Path, tmp_path: Path
    ) -> None:
        parent = tmp_path / "parent"
        parent.mkdir()
        focus.plan_path(parent).write_text("# plans\n")
        focus.cmd_init(parent / "core")
        focus.cmd_add(parent / "core", "port", {})
        Run(cfg, parent).start("a1", "impl:core/port")
        out = fetch(parent)
        assert out["nodes"]["core/port"][0]["role"] == "impl"

    def test_later_calls_read_only_the_lines_added_since(
        self, fetch: Fetch, cfg: Path, plan: Path
    ) -> None:
        run = Run(cfg, plan)
        transcript = run.start("a1", "impl:alpha", tool_commands=("ls",))
        first = fetch()["nodes"]["alpha"][0]
        run.use_tools(transcript, ("make", "pytest"), first=2)
        second = fetch()["nodes"]["alpha"][0]
        assert (first["tools"], first["last"]) == (1, "Bash: ls")
        assert (second["tools"], second["last"]) == (3, "Bash: pytest")
        assert second["updated"] > first["updated"]

    def test_missing_config_and_malformed_journal_give_no_activity(
        self, fetch: Fetch, cfg: Path, plan: Path
    ) -> None:
        out = fetch(config=cfg / "missing")
        assert (out["runs"], out["nodes"]) == ([], {})
        run = Run(cfg, plan)
        run.journal.write_text("not json\n{\n")
        out = fetch()
        assert (out["runs"], out["nodes"]) == ([], {})

    def test_old_journals_are_skipped(
        self, fetch: Fetch, cfg: Path, plan: Path
    ) -> None:
        run = Run(cfg, plan)
        run.start("a1", "impl:alpha")
        old = time.time() - 25 * 3600
        os.utime(run.journal, (old, old))
        out = fetch()
        assert (out["runs"], out["nodes"]) == ([], {})


class TestActivityRoute:
    """Tests for the view server's /activity.json route."""

    def test_server_serves_activity_apart_from_the_graph_data(
        self,
        focus: ModuleType,
        cfg: Path,
        plan: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        Run(cfg, plan).start("a1", "impl:alpha", tool_commands=("ls",))
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(cfg))
        server = focus.make_view_server(plan, 0)
        threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
        ).start()
        client = http.client.HTTPConnection("127.0.0.1", server.server_port)
        try:
            client.request("GET", "/activity.json")
            response = client.getresponse()
            assert response.getheader("Content-Type") == "application/json"
            activity = json.loads(response.read())
            client.request("GET", "/data.json")
            data = json.loads(client.getresponse().read())
        finally:
            client.close()
            server.shutdown()
            server.server_close()
        assert activity["nodes"]["alpha"][0]["role"] == "impl"
        assert "activity" not in data
        assert "runs" not in data
