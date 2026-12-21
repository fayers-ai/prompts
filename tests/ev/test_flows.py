"""Tests for the eagle-vision build-plan loop against stub child scripts."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
from typing import Any

from conftest import assert_runner_line_makes_state_dir, ev_scripts, skill_script_path
import pytest

_BUILD_PLAN = skill_script_path("eagle-vision", "flows/build-plan.js")
_HARNESS = Path(__file__).parent.parent / "build_wave_harness.mjs"
_PLAN = "/plans/p"
_SKILL = "/skills/eagle-vision"
_NOT_READABLE = (
    "cannot read {path}: the plan dir must be under the session's working directory"
    " or an added dir (/add-dir)"
)

pytestmark = [
    pytest.mark.skipif(shutil.which("node") is None, reason="node missing"),
    pytest.mark.real_io,
]

_BUILD_STUB = """export const meta = { name: 'stub-build', description: 'stub' }
const REPLIES = %s
return REPLIES[args.replay ? 'replay:' + args.replay.id : String(args.wave)]
"""
_LAND_STUB = """export const meta = { name: 'stub-land', description: 'stub' }
const REPLIES = %s
const kind = args.finish ? 'finish' : args.resolve ? 'resolve' : 'first'
return REPLIES[args.wave + ':' + kind] ?? { conflicts: [], escalations: [], due: [] }
"""


def _node(node_id: str) -> dict[str, str]:
    """A passed build node."""
    return {
        "id": node_id,
        "branch": f"ev-{node_id}",
        "commit": "abc",
        "pkgDir": f"/pkgs/{node_id}",
    }


def _built(*ids: str, last: bool = False, **extra: Any) -> dict[str, Any]:
    """A build-wave reply that passed the given nodes."""
    return {
        "passed": [_node(i) for i in ids],
        "escalations": [],
        "notReady": [],
        "last": last,
        "probeDirs": [],
        "leadDue": [],
        "touched": [],
        **extra,
    }


def _run(
    tmp_path: Path,
    builds: dict[str, Any] | str,
    lands: dict[str, Any],
    scenario: dict[str, Any] | None = None,
    **args: Any,
) -> dict[str, Any]:
    """Run build-plan.js beside its stub children, or the real build-wave.js."""
    shutil.copy(_BUILD_PLAN, tmp_path / "build-plan.js")
    if builds == "real":
        shutil.copy(ev_scripts(tmp_path) / "build-wave.js", tmp_path / "build-wave.js")
    else:
        (tmp_path / "build-wave.js").write_text(_BUILD_STUB % json.dumps(builds))
    (tmp_path / "land-wave.js").write_text(_LAND_STUB % json.dumps(lands))
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps(
            {
                "script": str(tmp_path / "build-plan.js"),
                "args": {
                    "plan": _PLAN,
                    "skill": _SKILL,
                    "scripts": str(tmp_path),
                    "from": 1,
                    "to": 2,
                    "stamp": "t1",
                    **args,
                },
                "scenario": scenario or {},
            }
        )
    )
    done = subprocess.run(
        [str(shutil.which("node")), str(_HARNESS), str(config)],
        check=True,
        capture_output=True,
        text=True,
    )
    output: dict[str, Any] = json.loads(done.stdout)
    assert output["errors"] == []
    return output


def _calls(output: dict[str, Any]) -> list[str]:
    """The child scripts called, each with the wave and its kind."""
    return [
        f"{w['script']}:{w['args']['wave']}"
        + (":replay" if w["args"].get("replay") else "")
        + (":resolve" if w["args"].get("resolve") else "")
        + (":finish" if w["args"].get("finish") else "")
        for w in output["workflows"]
    ]


def test_two_waves_run_and_stop_clean(tmp_path: Path) -> None:
    """A two-wave plan builds, lands and finishes each wave, then stops done."""
    output = _run(tmp_path, {"1": _built("a"), "2": _built("b", last=True)}, {})
    assert output["result"]["stop"] == "done"
    assert output["result"]["resume"] is None
    assert _calls(output) == [
        "build-wave.js:1",
        "land-wave.js:1",
        "land-wave.js:1:finish",
        "build-wave.js:2",
        "land-wave.js:2",
        "land-wave.js:2:finish",
    ]
    finish = output["workflows"][2]["args"]
    assert finish["merged"] == ["a"]
    assert finish["unmerged"] == []


def test_a_wave_escalation_stops_before_the_next_wave(tmp_path: Path) -> None:
    """A build escalation still lands and finishes its wave, then stops the loop."""
    output = _run(
        tmp_path, {"1": _built("a", escalations=["gate red"]), "2": _built("b")}, {}
    )
    result = output["result"]
    assert result["stop"] == "escalation"
    assert result["wave"] == 1
    assert result["escalations"] == ["gate red"]
    assert result["resume"]["from"] == 1
    assert "build-wave.js:2" not in _calls(output)
    assert _calls(output)[-1] == "land-wave.js:1:finish"


def test_a_lead_node_stops_the_loop(tmp_path: Path) -> None:
    """A node for the lead stops the loop after its wave."""
    output = _run(tmp_path, {"1": _built("a", leadDue=["n"]), "2": _built("b")}, {})
    assert output["result"]["stop"] == "leadDue"
    assert "build-wave.js:2" not in _calls(output)


def test_a_failed_node_runs_the_later_waves_and_resumes_from_its_wave(
    tmp_path: Path,
) -> None:
    """A node failure in wave 2 still builds wave 3, then resumes from wave 2."""
    gate = {"what": "b", "reason": "gate red"}
    builds = {
        "1": _built("a"),
        "2": _built(escalations=[gate], failed=["b"]),
        "3": _built("c", last=True),
    }
    output = _run(tmp_path, builds, {}, to=3)
    result = output["result"]
    assert "build-wave.js:3" in _calls(output)
    assert result["stop"] == "escalation"
    assert result["wave"] == 2
    assert result["escalations"] == [gate]
    assert result["resume"]["from"] == 2
    assert result["resume"]["resume"] is True


def test_a_not_ready_node_runs_the_later_waves_and_counts_as_unmerged(
    tmp_path: Path,
) -> None:
    """A not-ready node runs on to the last wave and counts as unmerged there."""
    builds = {"1": _built("a", notReady=["n"]), "2": _built("b", last=True)}
    output = _run(tmp_path, builds, {})
    result = output["result"]
    assert result["stop"] == "notReady"
    assert result["notReady"] == ["n"]
    assert result["resume"]["from"] == 1
    assert _calls(output)[-1] == "land-wave.js:2:finish"
    finish = output["workflows"][-1]["args"]
    assert finish["unmerged"] == ["n"]
    assert finish["last"] is False


def test_a_later_stop_lists_the_earlier_failure_and_carries_its_wave(
    tmp_path: Path,
) -> None:
    """A lead stop after a failed node lists the failure and passes its wave on."""
    gate = {"what": "a", "reason": "gate red"}
    builds = {
        "1": _built(escalations=[gate], failed=["a"]),
        "2": _built("b", leadDue=["l"]),
        "3": _built("c", last=True),
    }
    output = _run(tmp_path, builds, {}, to=3)
    result = output["result"]
    assert result["stop"] == "leadDue"
    assert result["escalations"] == [gate]
    assert result["resume"]["from"] == 2
    assert result["resume"]["failedFrom"] == 1
    assert "build-wave.js:3" not in _calls(output)


def test_a_clean_rerun_given_failed_from_resumes_from_that_wave(
    tmp_path: Path,
) -> None:
    """A run with no new failure, given failedFrom, stops to rerun from that wave."""
    args: dict[str, Any] = {"from": 2, "to": 2, "failedFrom": 1}
    output = _run(tmp_path, {"2": _built("b", last=True)}, {}, **args)
    assert output["result"]["stop"] == "rerun"
    assert output["result"]["resume"]["from"] == 1


_LEAD_SCOUT = ["NODE a/lead ready todo lead", "SCOUT_LAST", "SCOUT_END"]


def _lead_wave(tmp_path: Path, outcome: str) -> dict[str, Any]:
    """Run build-plan.js with the real build-wave.js over one lead node."""
    scenario = {"shell": {"scout": _LEAD_SCOUT, "lead": [f"{outcome} a/lead"]}}
    return _run(tmp_path, "real", {}, scenario, to=1)


def test_a_passing_lead_node_is_done_with_no_agent(tmp_path: Path) -> None:
    """A lead node whose check passes is done and gets no setup or agent."""
    output = _lead_wave(tmp_path, "LEAD_DONE")
    assert output["result"]["stop"] == "done"
    assert [c["label"] for c in output["calls"]] == ["scout:wave-1", "lead:a/lead"]


def test_a_failing_lead_node_stops_the_loop(tmp_path: Path) -> None:
    """A lead node whose check is due stops build-plan with leadDue."""
    result = _lead_wave(tmp_path, "LEAD_DUE")["result"]
    assert result["stop"] == "leadDue"
    assert result["leadDue"] == ["a/lead"]


def test_a_due_pr_stops_the_loop(tmp_path: Path) -> None:
    """A PR that land-wave names as due stops the loop."""
    lands = {
        "1:finish": {"conflicts": [], "escalations": [], "due": ["PR_OPEN #12 feat"]}
    }
    output = _run(tmp_path, {"1": _built("a"), "2": _built("b")}, lands)
    assert output["result"]["stop"] == "due"
    assert output["result"]["due"] == ["PR_OPEN #12 feat"]


def test_a_stopped_merge_skips_the_finish(tmp_path: Path) -> None:
    """A merge pass that stops ends the loop with no finish."""
    stop = {"what": "merge", "reason": "merge state: dirty"}
    first = {"conflicts": [], "escalations": [stop], "due": [], "stopped": True}
    lands = {"1:first": first}
    output = _run(tmp_path, {"1": _built("a"), "2": _built("b")}, lands)
    assert output["result"]["stop"] == "escalation"
    assert _calls(output) == ["build-wave.js:1", "land-wave.js:1"]


def test_a_resolved_replay_merges_the_node(tmp_path: Path) -> None:
    """A conflict is replayed, landed with the resolver, then counts as merged."""
    conflict = {"conflicts": [_node("a")], "escalations": [], "due": []}
    output = _run(
        tmp_path,
        {"1": _built("a", "b", last=True), "replay:a": _built("a")},
        {"1:first": conflict},
        to=1,
    )
    assert output["result"]["stop"] == "done"
    assert _calls(output) == [
        "build-wave.js:1",
        "land-wave.js:1",
        "build-wave.js:1:replay",
        "land-wave.js:1:resolve",
        "land-wave.js:1:finish",
    ]
    replay, resolve, finish = (output["workflows"][i]["args"] for i in (2, 3, 4))
    assert replay["stamp"] == "t1-a"
    assert resolve["passed"][0]["id"] == "a"
    assert resolve["unmerged"] == ["a"]
    assert finish["merged"] == ["b", "a"]
    assert finish["unmerged"] == []


def test_a_replay_that_conflicts_again_escalates(tmp_path: Path) -> None:
    """A node still in conflict after the resolver escalates, its wave finishes."""
    conflict = {"conflicts": [_node("a")], "escalations": [], "due": []}
    output = _run(
        tmp_path,
        {"1": _built("a"), "2": _built("b"), "replay:a": _built("a")},
        {"1:first": conflict, "1:resolve": conflict},
    )
    result = output["result"]
    assert result["stop"] == "escalation"
    assert result["wave"] == 1
    assert result["escalations"] == ["a still conflicts after the resolver"]
    assert _calls(output)[-1] == "land-wave.js:1:finish"
    assert output["workflows"][-1]["args"]["unmerged"] == ["a"]
    assert "build-wave.js:2" not in _calls(output)


def test_a_replay_that_builds_no_commit_stops_the_loop(tmp_path: Path) -> None:
    """A replay with no commit and no escalation stops the loop after its wave."""
    conflict = {"conflicts": [_node("a")], "escalations": [], "due": []}
    builds = {"1": _built("a"), "2": _built("b"), "replay:a": _built()}
    output = _run(tmp_path, builds, {"1:first": conflict})
    assert output["result"]["stop"] == "escalation"
    assert output["result"]["escalations"] == ["replay of a built no commit"]
    assert "build-wave.js:2" not in _calls(output)


def test_a_resolver_escalation_stops_the_loop(tmp_path: Path) -> None:
    """An escalation from the resolve land stops the loop after its wave."""
    conflict = {"conflicts": [_node("a")], "escalations": [], "due": []}
    skipped = {"what": "a", "reason": "resolver skipped: unsafe"}
    resolve = {"conflicts": [], "escalations": [skipped], "due": []}
    builds = {"1": _built("a"), "2": _built("b"), "replay:a": _built("a")}
    output = _run(tmp_path, builds, {"1:first": conflict, "1:resolve": resolve})
    assert output["result"]["stop"] == "escalation"
    assert skipped in output["result"]["escalations"]
    assert "build-wave.js:2" not in _calls(output)


def test_a_failed_replay_runs_the_next_wave(tmp_path: Path) -> None:
    """A replay whose node fails its gate still lets the next wave build."""
    conflict = {"conflicts": [_node("a")], "escalations": [], "due": []}
    gate = {"what": "a", "reason": "replay gate: red"}
    builds = {
        "1": _built("a"),
        "2": _built("b"),
        "replay:a": _built(escalations=[gate], failed=["a"]),
    }
    output = _run(tmp_path, builds, {"1:first": conflict})
    assert "build-wave.js:2" in _calls(output)
    assert output["result"]["resume"]["from"] == 1
    assert output["workflows"][-1]["args"]["unmerged"] == ["a"]


def test_a_replay_probe_failure_stops_the_loop(tmp_path: Path) -> None:
    """A replay escalation that is no node failure stops the loop after its wave."""
    conflict = {"conflicts": [_node("a")], "escalations": [], "due": []}
    probe = {"what": "a", "reason": "replay probe failed: red"}
    builds = {
        "1": _built("a"),
        "2": _built("b"),
        "replay:a": _built(escalations=[probe]),
    }
    output = _run(tmp_path, builds, {"1:first": conflict})
    assert output["result"]["stop"] == "escalation"
    assert "build-wave.js:2" not in _calls(output)


def test_a_child_throw_stops_with_its_message(tmp_path: Path) -> None:
    """A child throw stops the loop with the path text and the child's message."""
    output = _run(
        tmp_path,
        {"1": _built("a"), "2": _built("b")},
        {},
        scenario={"workflow_error": {"land-wave.js": "boom"}},
    )
    result = output["result"]
    assert result["stop"] == "error"
    assert result["wave"] == 1
    assert result["error"] == "land-wave.js: boom"
    unreadable = _NOT_READABLE.format(path=f"{tmp_path}/land-wave.js")
    assert result["escalations"] == [
        f"land-wave.js: boom (if it could not be read: {unreadable})"
    ]


def test_probe_only_builds_one_probe_and_stops(tmp_path: Path) -> None:
    """ProbeOnly passes through to build-wave and lands nothing."""
    output = _run(tmp_path, {"1": _built("a")}, {}, probeOnly=True)
    assert output["result"]["stop"] == "probe"
    assert _calls(output) == ["build-wave.js:1"]
    assert output["workflows"][0]["args"]["probeOnly"] is True


def _land(
    tmp_path: Path, scenario: dict[str, Any] | None = None, **args: Any
) -> dict[str, Any]:
    """Run the real land-wave.js in the harness with the scenario's agents."""
    config = tmp_path / "land.json"
    config.write_text(
        json.dumps(
            {
                "script": str(ev_scripts(tmp_path) / "land-wave.js"),
                "args": {
                    "plan": _PLAN,
                    "skill": _SKILL,
                    "stamp": "t1",
                    "wave": 1,
                    **args,
                },
                "scenario": scenario or {},
            }
        )
    )
    done = subprocess.run(
        [str(shutil.which("node")), str(_HARNESS), str(config)],
        check=True,
        capture_output=True,
        text=True,
    )
    output: dict[str, Any] = json.loads(done.stdout)
    return output


@pytest.mark.parametrize(
    "args",
    [
        {"passed": [{"id": "Bad id", "branch": "b", "pkgDir": "/p"}]},
        {"passed": [{"id": "a", "branch": "b", "pkgDir": "p; rm -r /"}]},
        {"merged": ["a b"]},
        {"unmerged": ["a;b"]},
        {"probeDirs": ["../x"]},
    ],
)
def test_land_wave_throws_on_a_bad_id_or_path(
    tmp_path: Path, args: dict[str, Any]
) -> None:
    """An id, path or dir that could carry shell syntax stops land-wave."""
    output = _land(tmp_path, **args)
    assert "invalid node ids, branches, paths or dirs" in output["error"]
    assert output["calls"] == []


def test_land_wave_with_nothing_to_land_returns_the_empty_shape(
    tmp_path: Path,
) -> None:
    """Without passed nodes or a finish, land-wave runs no agent."""
    output = _land(tmp_path, passed=[], escalated=["gate red", {"what": "a"}])
    assert output["result"] == {
        "conflicts": [],
        "escalations": [],
        "due": [],
        "stopped": False,
    }
    assert output["calls"] == []


def test_the_loop_keeps_string_and_object_escalations(tmp_path: Path) -> None:
    """Escalations from a build, as strings or {what, reason}, reach the stop."""
    gate = {"what": "a", "reason": "gate red"}
    output = _run(tmp_path, {"1": _built("a", escalations=[gate, "text"])}, {})
    assert output["result"]["escalations"] == [gate, "text"]
    assert output["workflows"][1]["args"]["escalated"] == [gate, "text"]


_REGRESSION = "TRIAGE regression workspace tests/test_a.py::test_x a"
_UNMAPPED = "TRIAGE_UNMAPPED workspace tests/test_z.py::test_y"


def _finish(tmp_path: Path, lines: list[str], **scenario: Any) -> dict[str, Any]:
    """Finish wave 1 with a red workspace check and focus.py printing the lines."""
    shell = {
        "checks": ["CHECK_FAIL workspace /log", "CHECK_OK . /log"],
        "cleanup": ["CLEANUP_STEP ev1-a"],
        "triage": lines,
    }
    return _land(
        tmp_path, {"shell": shell, **scenario}, finish=True, merged=["a"], last=False
    )


def _reasoner(output: dict[str, Any]) -> list[str]:
    """The labels of the reasoner calls."""
    return [c["label"] for c in output["calls"] if c["label"].startswith("triage-")]


def test_a_mapped_regression_escalates_without_the_reasoner(tmp_path: Path) -> None:
    """A TRIAGE regression line escalates verbatim and no reasoner runs."""
    output = _finish(tmp_path, [_REGRESSION, "TRIAGE unbuilt workspace t b"])
    assert output["result"]["escalations"] == [_REGRESSION]
    assert _reasoner(output) == []


def test_only_unmapped_failures_reach_the_reasoner(tmp_path: Path) -> None:
    """The reasoner sees the TRIAGE_UNMAPPED test and not the mapped regression."""
    verdict = {
        "failures": [
            {
                "dir": "workspace",
                "test": "t",
                "kind": "lint-gap",
                "node": "a",
                "fix": "f",
            }
        ]
    }
    output = _finish(tmp_path, [_REGRESSION, _UNMAPPED], triage=verdict)
    prompt = next(
        c["prompt"] for c in output["calls"] if c["label"].startswith("triage-")
    )
    assert "tests/test_z.py::test_y" in prompt
    assert "tests/test_a.py" not in prompt
    assert output["result"]["escalations"] == [
        _REGRESSION,
        {"what": "a", "reason": "lint-gap in workspace t: f"},
    ]


def test_a_failed_triage_is_a_runner_error(tmp_path: Path) -> None:
    """A TRIAGE_STATE line from a non-zero exit escalates and runs no reasoner."""
    output = _finish(tmp_path, ["TRIAGE_STATE no nodes or no check logs in /x"])
    assert [e["what"] for e in output["result"]["escalations"]] == ["triage"]
    assert _reasoner(output) == []


def test_a_wave_with_nothing_merged_still_lists_due_prs_and_cleans_probes(
    tmp_path: Path,
) -> None:
    """With no merged node the finish still lists due PRs and cleans the probes."""
    shell = {
        "triage": ["PR_OPEN pkg feat"],
        "cleanup-probes": ["CLEANUP_STEP ev-probe"],
    }
    output = _land(
        tmp_path,
        {"shell": shell},
        finish=True,
        merged=[],
        last=True,
        probeDirs=["."],
    )
    assert [c["label"] for c in output["calls"]] == [
        "triage:wave-1",
        "cleanup-probes:wave-1",
    ]
    assert f'prs "{_PLAN}" --due' in output["calls"][0]["prompt"]
    assert output["result"]["due"] == ["PR_OPEN pkg feat"]


def test_the_land_runner_line_makes_the_logs_dir_before_entering_a_missing_state_dir(
    tmp_path: Path,
) -> None:
    """The runner line of a land step runs in bash with no state dir yet."""
    plan = tmp_path / "plan"
    output = _land(
        tmp_path,
        {"shell": {"triage": []}},
        plan=str(plan),
        finish=True,
        merged=[],
        last=True,
    )
    prompt = output["calls"][0]["prompt"]
    assert_runner_line_makes_state_dir(prompt, plan)


def test_due_prs_come_back_verbatim(tmp_path: Path) -> None:
    """The PR_OPEN and PR_MERGE lines of focus.py prs --due are the due list."""
    lines = ["PR_OPEN pkg feat", "PR_MERGE #3"]
    output = _finish(tmp_path, lines)
    assert output["result"]["due"] == lines
