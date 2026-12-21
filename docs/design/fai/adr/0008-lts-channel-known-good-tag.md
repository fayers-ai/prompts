# 0008 lts channel follows a known-good tag

## Status

Proposed

## Context

- Issue [#3341](https://github.com/fayers-ai/prompts/issues/3341) asks for an `lts` channel that marks a release known stable because it has run and its problems were fixed.
- PR [#3346](https://github.com/fayers-ai/prompts/pull/3346) added the first version. With
  `update.channel = lts`, the client installs the newest `vX.Y.Z` tag that is at least 7 days old.
  `LTS_MIN_AGE_DAYS` in `src/llm_prompts/git/channel/age.py` sets the 7. `latest_release_tag()`
  filters tags with `tags_aged()` and `point_upstream()` in `src/llm_prompts/git/main_sync.py` picks
  the tag.
- With no tag 7 days old, `point_upstream()` falls back to the upstream branch tip. That is newer than `latest`, not older.
- Age alone does not show stability. A release can be old and still broken, and nobody checks it.
- A client cannot judge a release. A scheduled job can read issues, telemetry and test results, then publish one answer.
- Telemetry events carry `llm_prompts_release`. Each event holds the outcome. A failure sends a
  separate exception event, but a failed command otherwise records only its exit status. See
  `docs/telemetry.md` and `src/llm_prompts/common/telemetry.py`.
- CI, dev runs and opted-out users send no telemetry, so rates come from a small group.
- No `regression` label exists today. No sender records a failed tool call. `upgrade-smoke` in
  `.github/workflows/ci.yml` covers claude-code only, with no model session. The benchmark harness
  has adapters for claude and pi only. The only scheduled workflow is `project-automation.yml`.

| Option | Known stable | Cost | Safe when data is missing |
| --- | --- | --- | --- |
| Keep the 7-day client filter | No | None | Falls back to the branch tip |
| Rolling tag, age and gate 1 only | Partly | Low | Yes, if it fails closed |
| Rolling tag, age and all three gates | Yes | High | Yes, if it fails closed |
| Rolling tag, fail open | Partly | High | No |
| Auto move back on regression | Yes | High | Needs a rule for the older release |
| Gate 3 on every PR | Yes, for tests | Highest | Yes |
| PostHog alone | No | Medium | No, samples are small |

## Decision

A daily scheduled CI workflow moves a rolling `lts` git tag. It walks back from the newest release
at least N days old, but only through releases newer than the current `lts`. It picks the first that
passes all three gates. If none pass, the tag stays unchanged. N is a setting the workflow reads.
The default is 4.

The gates:

1. No open issue with a `regression` label names the version.
2. After 4 or more days of use, the error rate, the failed-tool-call rate and the prompt cache hit
   rate of the version (`cache_read_share` on the `pi_session` event, so pi sessions only), from
   PostHog, are no worse than the current or last gate-passing `lts` release.
   With no `lts` tag yet, gate 2 compares against the newest release that is strictly older than the
candidate, is older than N days, passes gate 1 and passes the gate 3 smoke test. This gives the rule
a base case.
   If no such release exists, gate 2 fails closed.
3. A strict model-free smoke test passes on the candidate for every frontend: antigravity,
   claude-code, codex, kiro, opencode and pi. It installs the candidate and checks the install. It
   makes no model calls, because free OpenRouter models allow only 50 to 1,000 calls a day and one
   benchmark run needs 770 or more.

Rules:

- The workflow never moves the tag to a release older than the current `lts`.
- If a regression is found on the current `lts`, the workflow opens or updates the tracking issue. A
  maintainer then either moves the tag back by hand to the last good release, or ships a fix that
  the next run promotes. Automatic rollback stays an open question.
- Fail closed. A gate that cannot run never counts as passed. The tag stays where it is. The workflow opens or updates one tracking issue that names the gate and the error.
- The workflow pushes the tag with the existing bot app secrets `APP_CLIENT_ID` and
  `APP_PRIVATE_KEY`. It needs `contents: write`. It also needs `issues: write`, or the app's
  equivalent, for the tracking issue.
- On `lts`, `point_upstream()` follows `refs/tags/lts`. An explicit `ref` still wins.
- The fetch paths already run `git fetch --tags --force` (`update_messages.py`, `fetch_auth.py`). A
  moved `lts` tag updates with no fetch change. The client change is in `point_upstream()`, which
  must target `refs/tags/lts` on `lts`.
- With no `lts` tag, the client keeps its current checkout. It does not fall back to the branch tip.

What the new design replaces in the merged code:

- `LTS_MIN_AGE_DAYS`, `min_age_days()` and `tags_aged()` go. The age moves to the workflow setting.
- The `lts` use of `latest_release_tag()` with an age goes.
- The branch-tip fallback goes for `lts`.

What exists and what to build per gate:

| Gate | Exists | To build |
| --- | --- | --- |
| 1 Regression issue | `bug` label, `gh issue list` with the workflow token | The `regression` label and one way to name a version, such as `vX.Y.Z` in the title or a form field |
| 2 PostHog rates | Per-version command error events. A query for the rate is not written | A failed-tool-call count in the pi extension and the Claude Code `session_end` sender. A query script, a threshold and a minimum sample size. A personal API key with query read access as a new secret. Its scope may differ from `POSTHOG_CLI_API_KEY` |
| 3 Integration test | `upgrade-smoke` for claude-code | Model-free install smoke for codex, opencode, antigravity, kiro and pi. `upgrade-smoke` stays for claude-code. CI jobs that install each CLI |

Cost:

- Gate 1 costs seconds of CI and needs no new secret.
- Gate 2 needs one new secret and some upkeep.
- Gate 3 needs no model API keys. It needs CI minutes for six jobs a day. Upkeep grows as each CLI changes. This is an assumption.

Open questions:

- Does a regression in one version also block later versions until a fix ships?
- Who adds the `regression` label, and how fast after a report?
- Which events count as an error, and what margin counts as "worse"?
- What happens when a version has too few sessions?
- Do antigravity and kiro have a headless CLI that runs in CI?
- Should gate 3 run once per candidate and cache its result by tag?
- Should a new regression on the current `lts` move the tag back?

Options rejected or left open:

- **Keep the 7-day client filter.** Rejected. It marks a release by age only, so it does not show that problems were fixed. It also falls back to the branch tip, which is less stable than `latest`.
- **Fail open.** Rejected. A broken gate would then promote an untested release, which defeats the channel.
- **Age and gate 1 only.** Kept as the first step. It is cheap and fails closed. It does not catch silent failures or a broken frontend.
- **Auto move back on regression.** Left open. It needs a rule for which older release is safe, and the workflow never moves the tag to an older release. Only a maintainer does, by hand.
- **Gate 3 on every PR.** Rejected for now. Six frontend smoke jobs on each PR cost far more than one run per candidate a day.
- **PostHog alone.** Rejected. Opted-out users, CI and dev runs send nothing, so samples are small and noisy. Without a regression issue or an install test, a quiet failure goes unseen.

## Consequences

- Users on `lts` get a release that passed three checks, not just one that is old.
- The client code gets smaller. The age logic and the branch-tip fallback go.
- A new workflow, a label, a PostHog query, a failed-tool-call event and five new frontend smoke
  tests need building. Each gate can ship alone, because a gate that cannot run keeps the tag where
  it is.
- Until the tag exists, `lts` users stay on their current checkout and do not update.
- Gate 3 adds a daily CI cost, and each frontend CLI change can break it.
- The tracking issue gives a person a place to see why the tag did not move.
