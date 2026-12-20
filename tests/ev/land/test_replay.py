"""Tests for the eagle-vision replay of a node whose rebase conflicts."""

from __future__ import annotations

import shutil

import pytest
from test_build_wave import (
    _SHA,
    _SKILL,
    _STUBBED_LABELS,
    Project,
    bare,
    fast_bin_dir,
    merged,
    project,
    scripted_shell,
    template_root,
)

__all__ = ["bare", "fast_bin_dir", "project", "template_root"]

pytestmark = [
    pytest.mark.skipif(shutil.which("node") is None, reason="node missing"),
    pytest.mark.real_io,
]


def test_a_node_whose_rebase_conflicts_is_replayed_on_the_merged_target_and_lands(
    project: Project,
) -> None:
    """A conflicting node is rebuilt on the merged target and lands before its gate."""
    for node in ("alpha", "beta"):
        project.add_node(node, [f"tests/test_{node}.py", f"src/shared.txt/{node}"])
    project.focus("join")
    project.commit_on_checkout("shared", {"src/shared.txt": "base\n"})
    project.build_sh(
        'ev_deps() { local fp; fp=$(ev_fp "$1" "$2"); mkdir -p "$EV_ROOT/lint-base"; '
        'echo 0 > "$EV_ROOT/lint-base/$fp.rc"; : > "$EV_ROOT/lint-base/$fp.txt"; }\n'
    )
    stubbed = scripted_shell(project, "alpha", "beta")["shell"]
    both = {"tests/test_beta.py": "ok\n", "src/shared.txt": "alpha\nbeta\n"}
    impl = {n: {"files": {"src/shared.txt": f"{n}\n"}} for n in ("alpha", "beta")}
    out = project.run(
        {
            "stub": {k: stubbed[k] for k in _STUBBED_LABELS},
            "impl": impl,
            "replay": {"beta": {"files": both}},
        },
        skill=str(_SKILL),
    )
    assert out["result"]["escalations"] == []
    assert merged(out) == ["alpha", "beta"]
    assert project.git("show", "main:src/shared.txt") == "alpha\nbeta"
    labels = [c["label"] for c in out["calls"]]
    assert labels.index("replay:beta") < labels.index("gate4:beta")


def test_a_blocked_replay_escalates_the_conflict_and_merges_the_rest(
    bare: Project,
) -> None:
    """A blocked replay escalates the conflicting files and the rest still merge."""
    conflict = [
        "MERGE_TARGET main",
        f"MERGED alpha {_SHA}",
        "MERGE_CONFLICT beta src/shared.txt",
        "MERGE_STEP join",
        "MERGE_STEP pkg-.",
    ]
    patch = f"/tmp/eagle-vision{bare.plan}/wave-1/t1/replay-ev1-beta.patch"  # ruff: ignore[hardcoded-temp-file]
    shell = scripted_shell(
        bare,
        "alpha",
        "beta",
        merge1=conflict,
        merge2=conflict,
        replayprep=[f"REPLAY_READY {patch}"],
    )
    blocked = {"status": "blocked", "note": "both nodes rewrite the same function"}
    out = bare.run(shell | {"replay": {"beta": blocked}})
    assert "error" not in out
    (escalation,) = out["result"]["escalations"]
    assert escalation["what"] == "beta"
    assert "src/shared.txt" in escalation["reason"]
    assert "both nodes rewrite the same function" in escalation["reason"]
    assert merged(out) == ["alpha"]
    assert out["result"]["stop"] == "escalation"
    labels = [c["label"] for c in out["calls"]]
    assert "replay:beta" in labels
    assert not [label for label in labels if label.startswith(("gate4", "merge3"))]
