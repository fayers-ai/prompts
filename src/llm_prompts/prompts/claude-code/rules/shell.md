# Shell

- MUST NOT pad a command with `&& echo <marker>` (e.g. `echo CLEAN`, `echo DONE`) when its exit code or output already answers the question.
  Add a marker only where the exit code or empty output is genuinely ambiguous between two real outcomes (e.g. `grep` exiting non-zero for both "no matches" and "grep errored").
- MUST NOT echo a command's exit status (`; echo "EXIT_CODE=$?"`, `echo $?`). The tool result already reports it.
- MUST NOT pre-check that a command, file, or directory exists before using it (`which <tool> && <tool>`, `ls <path>` before reading it, `test -f`, a check before `cd`).
  Run the real command. A missing target returns an error that says so. Handle that error per `stop-on-fail.md` instead of spending a call to predict it.
- SHOULD prefer a built-in over an external tool where either does the job. This is a choice made when writing the command, NOT licence to probe for the tool first.
- The Bash tool's working directory PERSISTS across invocations, but only within the project directory or a path added via `additionalDirectories`/`--add-dir`.
  A relative path in a later command can silently resolve against a directory an earlier `cd` left you in, giving a false result that looks like a real bug
  (a "file not found", or a compare that reports spurious differences or false matches).
  A `cd` outside that scope does not error. Claude Code resets the shell to the project directory and appends `Shell cwd was reset to <dir>` to the tool result.
  So check the result or `pwd` rather than assuming the `cd` failed or landed where requested.
- Where a command's result depends on the working directory, MUST make that directory explicit: `cd <abs-path> && <command>` in one call, absolute paths,
  or a `cd` whose landing spot you confirmed with `pwd` in the next call. If `pwd` is not where you expected, chain the `cd` into each command with `&&` from then on.
  MUST NOT use a path flag like `git -C <abs-path>` - permission allowlists do not match it, so it prompts every time.
  A wrong-cwd command usually SUCCEEDS with plausible output rather than failing. MUST state this in any delegate's contract for git or filesystem work.
