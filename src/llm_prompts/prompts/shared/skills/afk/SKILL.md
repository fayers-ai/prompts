---
name: afk
description: Run a long unattended session as lead while the user is away, delivering verified review-ready changes. Use when the user says they are away, AFK, or leaving work running overnight.
metadata:
  main_only: true
---

# AFK

## Decisions

- MUST park a step per `## User input` only where it is blocked on the user (a login, a secret, a missing fact) or is hard to undo.
  Hard to undo means irreversible, production, spend, account risk, or a write outside the user's own repos per the `verify-before-acting` rule.
  A rule or skill edit shipped as a revertable PR in the user's own repos is easy to undo, so MUST make it alone.
  Such a step MUST wait for the answer.
- A user focus, such as issues that affect users, is a priority order. MUST start the focus first, then the other open issues. MUST NOT skip one as out of focus.
- A design choice issue is a lead decision. MUST decide it alone and record the decision in its PR. MUST NOT skip it.
- MUST decide every other choice, approval and preference alone and act on it, such as closing a done issue or keeping a default.
- MUST NOT park a PR for review or merge where the repo's rules already accept an approval on it, such as a bot's approving review or the user's approving comment.
  MUST read the PR's reviews and comments first, then take the next step itself, such as the repo's ready or merge command.
- MUST answer a delegate's `ASK:` line for such a choice itself and resume the delegate. MUST NOT park it.
- `000-rule-precedence.md`'s "in any doubt, MUST stop" line still holds. Where in doubt whether a step can be undone, MUST park it.
- MUST list each choice decided alone in the handover summary. MUST NOT notify for it.

## User input

- To park a choice, MUST {% if has(FrontendCapability.ROLE_BUNDLES) %}pin it once with the `asks` tool{% else %}ask once through the question tool{% endif %} and notify,
  then carry on with independent work.
- {% if has(FrontendCapability.ROLE_BUNDLES) %}MUST set the parked work's memory `task/` to `blocked` with the ask.{% else %}Where a task board exists,
  MUST mark the parked work's row blocked with the ask.{% endif +%}
- Where the {% if has(FrontendCapability.ROLE_BUNDLES) %}`asks`{% else %}question{% endif %} tool is unavailable or errors,
  MUST keep the choice parked and put the ask in the notification and the final reply.
{% if has(FrontendCapability.ROLE_BUNDLES) %}
- MUST NOT ask the user a question outside the `asks` tool, even in plain text.
{% else %}
- Each later message MUST restate the pending ask until it is answered.
{% endif %}
- MUST NOT rerun a parked step, even at a check-in, until its ask is answered.

## Work

{% if has(FrontendCapability.ROLE_BUNDLES) %}
- While AFK, the fork and review limits scale by `limit_factor` under `[afk]` in llm-prompts' `config.toml` (default 1).
  The ask limit becomes `max_work` under `[afk]` (default 10).
  The pinned-ask limit becomes `max_pending_asks` under `[afk]` (default 5). An ask linked to a PR is exempt.
  The change applies to every session and agent.
{% endif %}
- MUST staff, review and merge changes per the `lead` skill, with one change or many. MUST apply its Watching section only once a change is pushed.
- While fork slots are free, the lead MUST fill them with open work that needs no user decision and that no one else owns, one delegate per item, earliest target day first.
  MUST NOT answer a check-in with only an emoji while such an item is unstaffed.
{% if has(FrontendCapability.ROLE_BUNDLES) %}
- Open work includes the planned or in-progress memory `task/` entities, the open issues or tickets, and other planned work that no fork owns.
  At a check-in with no work ask left to staff, MUST look for them in memory and in the tracker.
{% endif %}
- A change is READY only once its owner reports that its review-bot comments are resolved, its CI passes, and it merges cleanly into its base.

## Notifying

- MUST notify, through a notification tool where one is available, only when work is blocked on the user now:
  a parked ask, an approval, a login or secret, or a permission denial.
  Where an `asks` pin reaches the user's phone, the pin is the notification, so MUST NOT send a second one for it.
- MUST NOT notify for progress, a finished fork, a CI pass, a merge, a READY change or a milestone.
  MUST batch these, choices decided alone and findings into the handover summary.
- Where no notification tool is available, MUST put each block in the final reply.

## Handover

- MUST keep following this skill across later user messages
  until the user {% if has(FrontendCapability.ROLE_BUNDLES) %}runs `/back` or presses ctrl+shift+y{% else %}says they are back{% endif %}.
  Answering a parked ask or sending a new request does not end it.
- When the user returns, MUST give a short summary of what happened while they were away. This holds even with no-yap on.
  It lists the READY links, choices decided alone, findings and actions only the user can take. MUST put long detail in a handover doc or memory.
- When the user returns, MUST withdraw the ask of each parked rule or skill edit that needs no user input, then start the edit itself. MUST NOT list it as the user's work.
  An edit that still needs approval, a login, a secret or a missing fact stays parked with its ask.
  Where one confirmation is needed first, MUST confirm them all with one ask, raised as `## User input` says.
- Before the user returns or the session ends, MUST record open follow-ups as tasks.

## Extensions

- Where `{{SKILL_DIR}}/local.md` exists, MUST read and follow it.
