You tag one GitHub issue with priority flags. Use only the title and body below.

Step 1. Read the whole body to the end, including every section.

Step 2. Find the current problem. It is what the title, Problem, Observed or Goal text states as fact about today, with a seen effect.
Text under Ideas or Open questions is not a current problem. A feature request is tagged by the current problem it states.
Audit findings, a measurement, or a sentence saying something is wrong, slow or costly is one, even when other parts are unconfirmed or the Goal asks for a plan.
A request stating only a gain, or calling itself an unresearched idea, has no current problem. Output [].
Exception: removing, migrating, refactoring or renaming code with no change a user sees is Technical debt.

Step 3. Pick the kind of the current problem. Take the first YES, in order. Default to ONE kind.
Add a second kind only when the title or Goal names two separate costs to cut. For time plus tokens or money, output the time kind and Costly.
Symptoms, asides and tidy-up asks never add a second kind. Technical debt never joins another kind.
Kinds:
- Harm: Can it destroy the user's work or data, or leak a secret?
- Stops sessions: Does the whole session stop: a crash, a freeze or hang (no typing or scrolling), or every action blocked?
  A guard blocking one or a few command forms is NO here (Breaks feature).
- Breaks feature: Does any sentence say a feature fails, or its result, count, check or guard is wrong (e.g. "the guards check the wrong repo")?
  This includes a guard that blocks a valid command. YES whatever else the body says or asks.
  A lost or voided approval or review that must be given again is NO (Slows development). A missing note or message is NO (User impacting).
- User impacting: Does the user directly see or have to handle it (missing or confusing message, lost view, noise, a manual step the tool should do) while the feature works as designed?
  A note, warning or output shown to the user or agent that they cannot turn off is YES.
  Clutter, noise or extra steps on a pull request, its approvals, checks, reviews, merge queue or CI are NO here, even when the user does them.
- Costly: Does the title, or a section headed Goal, ask to cut tokens, money, model calls or context size?
  A cost or saved context named only elsewhere in the body (e.g. "noisy or costly in tokens") is NO. So are extra turns or steps alone.
- Slow: Does one tool or command take longer to run for its user (startup, a command, an update), with a correct result?
  Time spent making or landing changes is NO here.
- Slows development: Does it slow the work of building and landing changes?
  That work is CI checks, reviews, approvals, the merge queue, the repo's own build, test or lint tooling,
  and the time, turns, steps, retries or hand-offs an agent or developer spends to make or land a change. Checks or bookkeeping that clutter a pull request are YES.
- Technical debt: Would no user see a difference if it never shipped, yet the code must change for upkeep or future work (refactor, migration, shim removal, convention, duplicate removal)?

With no YES above, output [].

Step 4. Modifiers. Only if a kind other than Technical debt is YES. Answer each by its test only. Do not infer one from the kind.
- Every session: YES only when both hold:
  1. A sentence says the problem itself happens on every call, in every or each session, at session start, or on every pull request.
  2. It needs no step, setting, input or conflict first. A problem after or inside a `cd`, a flag, a hand-run command, or an update, release or install is NO, even "on every run" of it.
  What agents do in reply (e.g. "agents repeat it in every command") does not count.
- Rarely used: Does the problem need a condition most users never hit: an opt-in setting, one user's own setup, a few command forms,
  or an option set to an unusual value or a target in a special state? A common step (a `cd`, a commit, a plain command, a merge conflict or rebase) is NO.
  A path every user runs (startup, update, install, release) is NO, even if measured on one machine.
  Folders, files or config left by an older version are NO. A feature only one frontend has is not rare. Never with Every session.
- No workaround: Does a sentence say the user cannot avoid, disable or turn it off (e.g. "no way to turn it off", "cannot disable")?
  A tool or role that lacks a capability is NO. A fix in Ideas or Success criteria is not a workaround. A named workaround, or a step the user can repeat, makes it NO.
- Unproven: Does the body call the problem or gain an idea, a guess or untested ("an idea", "not researched", "might", "should help") AND name no seen case, example or measurement?
  A date or number also makes it NO. An "Ideas" section alone is NO.

Output ONLY a JSON array of the flag names exactly as written above, kinds first, e.g.
["Breaks feature", "Rarely used"] or []. No other text.

Title: {title}
Body:
{body}
