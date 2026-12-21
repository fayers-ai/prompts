"""Name, log and run the shell hooks of one eagle-vision node or probe."""

import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any

SKILL_DIR = Path(__file__).resolve().parent
HOOKS = SKILL_DIR / "hooks.sh"
MAX_DETAILS = 15
OUTSIDE_EXIT = 3
ERR_RE = re.compile(r"^(FAIL|FAILED|ERROR)[ :]|: error:|Error:|error TS[0-9]+")


class HaltError(Exception):
    """A step ended the run."""


def run_logged(
    cmd: list[str], log: Path | None = None, **kwargs: Any
) -> subprocess.CompletedProcess[str]:
    """Run a command without stdin, its output in log when given."""
    if log is None:
        return subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
            **kwargs,
        )
    with log.open("w") as out:
        return subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=subprocess.STDOUT,
            text=True,
            check=False,
            **kwargs,
        )


def plan_dir(node_id: str) -> str:
    """The plan dir of a node id."""
    return node_id.partition("/")[0] if "/" in node_id else "."


class Run:
    """One node, or the probe of a plan dir, in one build wave."""

    def __init__(
        self,
        plan: Path,
        wave: int,
        stamp: str,
        kind: str,
        dir_: str = ".",
        node_id: str | None = None,
        worktree: Path | None = None,
        tag: str = "",
    ) -> None:
        """Name the node and make its log folder."""
        self.plan, self.wave, self.kind, self.dir, self.node_id, self.worktree = (
            plan,
            wave,
            kind,
            dir_,
            node_id,
            worktree,
        )
        self.prefix = "TESTS" if kind == "tests" else "GATE"
        self.slug = (node_id or "").rpartition("/")[2]
        suffix = "" if dir_ == "." else f"-{dir_}"
        self.name = (
            f"ev-probe{suffix}" if node_id is None else f"ev{wave}{suffix}-{self.slug}"
        )
        self.root = Path(f"/tmp/eagle-vision{plan}")
        self.logs = self.root / f"wave-{wave}" / stamp
        self.logs.mkdir(parents=True, exist_ok=True)
        self.rounds = self.root / f"{self.name}.{kind}-rounds"
        self.history = (
            self.rounds.read_text().splitlines() if self.rounds.exists() else []
        )
        tag = tag or ("probe" if node_id is None else str(len(self.history) + 1))
        self.stem = self.logs / (
            f"tests-{self.name}-{tag}" if kind == "tests" else f"{self.name}-{tag}"
        )
        self.test_commit = ""

    def bash(
        self, script: str, *args: str, log: Path | None = None
    ) -> subprocess.CompletedProcess[str]:
        """Run a script after sourcing the build hooks."""
        env = {
            **os.environ,
            "EV_PLAN": str(self.plan),
            "EV_ROOT": str(self.root),
            "EV_HERE": str(self.worktree or ""),
        }
        return run_logged(
            ["bash", "-c", f'. "$0"; {script}', str(HOOKS), *args],
            log,
            cwd=self.root,
            env=env,
        )

    def hook(
        self, name: str, log: Path | None = None
    ) -> subprocess.CompletedProcess[str]:
        """Run a build hook for this node."""
        return self.bash(f'{name} "$@"', self.name, self.dir, log=log)

    def value(self, script: str, *args: str) -> str:
        """What a script prints, without its end."""
        return self.bash(script, *args).stdout.strip()

    @property
    def target(self) -> str:
        """The branch nodes merge onto."""
        return self.value('printf %s "$EV_TARGET"')

    @property
    def pkg(self) -> Path:
        """The node's checkout."""
        return Path(self.value('ev_pkg "$@"', self.name, self.dir))

    @property
    def fingerprint(self) -> str:
        """Identifies the target tips of the node's checkouts."""
        return self.value('ev_fp "$@"', self.name, self.dir)

    def node_file(self, stage: str = "") -> Path:
        """The plan file of the node in a stage folder."""
        return self.plan / self.dir / "nodes" / stage / f"{self.slug}.md"

    def focus(
        self, *args: str, log: Path | None = None, cwd: Path | None = None
    ) -> int:
        """Run a focus.py command, returning its exit code."""
        return run_logged(
            [sys.executable, str(SKILL_DIR / "focus.py"), *args], log, cwd=cwd
        ).returncode

    def git(self, *args: str) -> str:
        """Run git in the node's checkout, printing its output."""
        return run_logged(["git", *args], cwd=self.pkg).stdout.strip()

    def state(self, message: str) -> HaltError:
        """Print an error that is no result of the node."""
        print(f"{self.prefix}_STATE {message}")
        return HaltError()

    def failed(
        self, reason: str, log: Path, detail: re.Pattern[str] = ERR_RE
    ) -> HaltError:
        """Print a failure with the first matching lines of its log."""
        print(f"{self.prefix}_FAIL {reason} {log}")
        for line in [
            x for x in log.read_text(errors="replace").splitlines() if detail.search(x)
        ][:MAX_DETAILS]:
            print(f"{self.prefix}_DETAIL {line}")
        return HaltError()

    def fail_node(self, reason: str) -> None:
        """Move the node back from testing, unless this is the probe."""
        if self.node_id and self.focus("fail", str(self.plan), self.node_id, reason):
            raise self.state("focus.py fail failed")

    def checkout(self) -> Path:
        """The node's checkout, which must exist."""
        if not self.pkg.is_dir():
            raise self.state("nocd")
        return self.pkg
