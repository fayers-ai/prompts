"""The files each v1 skill shipped beside its ``SKILL.md``, which v1 did not record."""

from __future__ import annotations

V1_SKILL_FILES: dict[str, frozenset[str]] = {
    "eagle-vision": frozenset(
        {
            "autonomy-check.js",
            "build-wave.js",
            "ev_cli.py",
            "ev_gate.py",
            "ev_run.py",
            "flows/build-plan.js",
            "flows/land-wave.js",
            "flows/shared.js",
            "focus.py",
            "hooks.sh",
            "judge-rules.md",
            "land/__init__.py",
            "land/merge.py",
            "land/prs.py",
            "land/wave.py",
            "live/__init__.py",
            "live/activity.py",
            "live/planning.py",
            "pi-build.md",
            "plan/criteria.md",
            "verify/__init__.py",
            "verify/briefs.py",
            "verify/scope.py",
            "verify/triage.py",
            "view.html",
        }
    ),
    "file-issue": frozenset({"effort-tagger.md", "priority-tagger.md"}),
    "git-tidy": frozenset({"inspect_range.py", "rewrite_range.py"}),
    "git-usage": frozenset(
        {"check_repos.py", "inspect_range.py", "rewrite_range.py", "tidy.md"}
    ),
    "handoff": frozenset({"live.md"}),
    "lead": frozenset({"watch.md"}),
    "llm-prompts-edit": frozenset({"pr.md"}),
    "llm-prompts": frozenset(
        {
            "contribute.md",
            "edit.md",
            "issue-rules.md",
            "report-issue.md",
            "request.md",
            "setup.md",
        }
    ),
    "pr-review": frozenset({"filter_findings.py", "review-loop.md"}),
    "pr-triage": frozenset({"pr_triage.py"}),
    "refine-plan": frozenset({"plan.md", "score.py"}),
    "retrospective": frozenset({"extract_signals.py"}),
    "session-end": frozenset({"check_repos.py", "reflect.md"}),
    "session-start": frozenset({"checklist.py"}),
    "tdd": frozenset(
        {
            "deep-modules.md",
            "interface-design.md",
            "mocking.md",
            "refactoring.md",
            "tests.md",
        }
    ),
    "tidy-code": frozenset({"check_reduction.py"}),
    "todos": frozenset({"find_todos.py", "side-requests.md", "work-cap.md"}),
}
