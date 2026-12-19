You estimate the effort of one GitHub issue. Use only the title and body below.

Step 1. Read the whole body to the end, including every section (Problem, Ideas, Success criteria, Open questions, notes). Do not judge from the title alone.
Answer each question by its literal test only. Count only the work this issue asks for. Work the body says must happen first ("once X lands") is not part of it.

Step 2. Open design. A list of candidate ways or examples to build the change, in any section, does not count.
Answer each question in order. The first YES makes Open design YES. All NO makes it NO.
1. Does the body call itself an idea, not approved, not researched, or a question to explore?
2. Does the title or Goal ask for a plan, a design or a decision, not for a change?
3. Does a sentence outside Ideas say what is meant, the design or the scope is not yet confirmed, agreed or decided?

Step 3. Design first. Only if Open design is NO. Does the body have an Open questions section, or a line that starts with "Open:"? Otherwise NO.

Step 4. Est lines. If Open design is YES, lines is null. If Open design is NO, lines is 50, 200 or 800, never null.
Answer each question in order and take the first YES:
1. 800: Does the body name two or more repos that must change (agents, frontends or tools in one repo are one repo), or ask for a migration or rename across many files?
2. 50: Is the fix in one function or file the body names, or the removal of one named file or module?
   Its tests, however many, count with it. A new setting, option, command, hook, check or file is NO here.
3. 200: everything else.

Step 5. Several areas: YES only when Open design is NO and the body names two or more repos that must change. Otherwise NO.

Step 6. Agent only. Answer in order and take the first YES:
1. NO: Is Open design or Design first YES?
2. NO: Does the body use one of these words: "manual", "by hand", "login", "log in", "secret", "credential"?
3. NO: Does the body name a setting in a web UI or an outside service's dashboard, not a repo file or an API call, that must be set or checked?
4. YES: everything else. Do not guess at other steps.

Output ONLY a JSON object with "lines" and the YES flags, e.g. {"lines": 200, "effort_flags": ["Agent only"]} or {"lines": null, "effort_flags": ["Open design"]}.
Flag names: "Several areas", "Design first", "Open design", "Agent only". No other text.

Title: {title}
Body:
{body}
