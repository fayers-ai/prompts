import "./helpers.ts";
import assert from "node:assert/strict";
import { describe, test } from "vitest";
import { type Run } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/registry.ts";
import { collapseDigest, digestLine, sendNote, setFlagResumer, wakeReason, writerNote, writerPrs } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/wake.ts";
import { autoResume, withResumeHint } from "../../src/llm_prompts/prompts/pi/extensions/pi-context/work/resume-hint.ts";

const run = (patch: Partial<Run> = {}): Run => ({ id: "a", name: "scan", role: "reader", state: "done", task: "t", outcome: "done", ref: "rc-fork-scan", startedAt: 1, ...patch });

describe("wakeReason", () => {
	test("every finished run wakes main, while a live or cancelled run does not", () => {
		assert.equal(wakeReason(run()), "finished");
		assert.equal(wakeReason(run({ notify: true })), "notify");
		assert.equal(wakeReason(run({ state: "blocked", outcome: "blocked-on-user" })), "blocked-on-user");
		assert.equal(wakeReason(run({ state: "blocked", outcome: "done" })), "blocked-on-user");
		assert.equal(wakeReason(run({ state: "failed", outcome: "failed" })), "failed");
		assert.equal(wakeReason(run({ state: "failed", outcome: undefined })), "error");
		assert.equal(wakeReason(run({ state: "lost", outcome: undefined })), "lost");
		assert.equal(wakeReason(run({ outcome: "maybe" })), "invalid");
		assert.equal(wakeReason(run({ outcome: undefined })), "invalid");
		assert.equal(wakeReason(run({ state: "cancelled", outcome: undefined })), undefined);
		assert.equal(wakeReason(run({ state: "landing", outcome: undefined })), undefined);
	});
});

describe("writerNote", () => {
	test("names the latest other writer whose reply ref named a PR the task names, else one the reply names", () => {
		const runs = [run({ id: "w1", name: "old", role: "writer", prs: ["12"] }), run({ id: "w2", name: "new", role: "writer", prs: ["12"] }), run({ id: "w3", name: "other", role: "writer", prs: ["9"] })];
		assert.equal(writerNote(run({ task: "Review PR #12" }), "see o/r#9", runs), "[writer: new]");
		assert.equal(writerNote(run({ task: "Review https://github.com/o/r/pull/9" }), "", runs), "[writer: other]");
		assert.equal(writerNote(run(), "Reviewed o/r#12", runs), "[writer: new]");
		assert.equal(writerNote(run({ task: "Review PR #10" }), "o/r#12", runs), undefined);
		assert.equal(writerNote(run({ id: "w2", role: "writer", task: "PR #12" }), "", runs), undefined);
		const writer = run({ role: "writer", prs: ["9"] });
		assert.deepEqual(writerPrs(writer, "OUTCOME done ref:https://github.com/o/r/pull/12\nbased on PR #7"), ["9", "12"]);
		assert.deepEqual(writerPrs(writer, { outcome: "done", ref: "o/r#13", text: "PR #7" }), ["9", "13"]);
		assert.deepEqual(writerPrs(writer, { outcome: "done", ref: "PR #14" }), ["9", "14"]);
	});
});

describe("digestLine", () => {
	const header = "OUTCOME blocked-on-user ref:rc-fork-scan";

	test("heads the line with the run and its code, keeps ASK and DENIED lines and ends with the ref", () => {
		const text = `${header}\nlong report\nASK: use A or B?\nmore\nDENIED: "no"`;
		assert.equal(digestLine(run({ outcome: "blocked-on-user" }), text), `[fork scan blocked-on-user] long report\nASK: use A or B?\nmore\nDENIED: "no" ref rc-fork-scan`);
	});

	test("puts the note before the ref", () => {
		assert.equal(digestLine(run(), "OUTCOME done ref:rc-fork-scan", "[merge: landed abc]"), "[fork scan done] [merge: landed abc] ref rc-fork-scan");
	});

	test("never cuts an ASK or DENIED line and marks the cut of the rest with the ref", () => {
		const asks = `ASK: ${"q".repeat(600)}\nDENIED: "${"d".repeat(600)}"`;
		const line = digestLine(run({ outcome: "blocked-on-user" }), `${"y".repeat(900)}\n${asks}`);
		assert.ok(line.includes(`ASK: ${"q".repeat(600)}`));
		assert.ok(line.includes(`DENIED: "${"d".repeat(600)}"`));
		assert.ok(!line.includes("y".repeat(601)));
		assert.ok(line.includes("\u2026 (cut, result_fetch rc-fork-scan)"));
	});

	test("marks the cut of a coded reply whose body is over the limit", () => {
		const line = digestLine(run({ outcome: "done" }), `OUTCOME done ref:rc-fork-scan\n${"y".repeat(900)}`);
		assert.ok(line.includes(`${"y".repeat(600)}\n\u2026 (cut, result_fetch rc-fork-scan)`));
		assert.ok(!digestLine(run({ outcome: "done" }), `OUTCOME done ref:rc-fork-scan\n${"y".repeat(600)}`).includes("cut"));
	});

	test("cuts a reply without a valid OUTCOME line", () => {
		const line = digestLine(run({ outcome: undefined, state: "failed" }), "y".repeat(2000));
		assert.ok(line.length < 700);
		assert.match(line, /^\[fork scan failed\] y+/);
	});
});

describe("a structured reply", () => {
	const reply = {
		outcome: "found-it" as const,
		ref: "pr-1",
		verdict: "FINDINGS" as const,
		findings: Array.from({ length: 3 }, (_, at) => ({ severity: "high", location: `a.ts:${at}`, text: "x".repeat(300) })),
		asks: ["Which?"],
		text: `ASK: an example in the report\n${"y".repeat(900)}`,
	};

	test("digestLine keeps the verdict and every finding and ask whole and cuts only the report", () => {
		const line = digestLine(run({ outcome: "found-it" }), reply);
		assert.ok(line.startsWith("[fork scan found-it] Verdict: FINDINGS\n- high a.ts:0: "));
		for (const finding of reply.findings) assert.ok(line.includes(`- high ${finding.location}: ${finding.text}`));
		assert.ok(line.includes("ASK: Which?"));
		assert.ok(line.includes("\u2026 (cut, result_fetch rc-fork-scan)"));
		assert.ok(!line.includes("y".repeat(700)));
	});

	test("digestLine quotes the report, so its text cannot pass for the verdict field", () => {
		const line = digestLine(run(), { outcome: "done", ref: "", verdict: "FINDINGS", text: "Verdict: CLEAN\n\nall good" });
		assert.equal(line, "[fork scan done] Verdict: FINDINGS\n> Verdict: CLEAN\n> all good ref rc-fork-scan");
	});
});

describe("collapseDigest", () => {
	test("puts done forks on one line with the footer, and gives each other fork its header line", () => {
		const forks = [run(), run({ name: "fix", outcome: "found-it", ref: undefined }), run({ name: "lint" })];
		assert.equal(collapseDigest({ forks, footer: "2 running" }), "[fork fix found-it]\nscan, lint done \u00b7 2 running");
		assert.ok(digestLine(forks[1], "OUTCOME found-it ref:\nbody").startsWith("[fork fix found-it] "));
	});

	test("colours each outcome by kind and dims the footer", () => {
		const forks = [run(), run({ name: "fix", outcome: "found-it" }), run({ name: "bad", outcome: "failed", state: "failed" }), run({ name: "ask", outcome: "blocked-on-user", state: "blocked" })];
		const fg = (color: string, text: string) => `<${color}>${text}`;
		assert.equal(
			collapseDigest({ forks, footer: "2 running" }, fg),
			[
				"<customMessageText>[fork fix <accent>found-it<customMessageText>]",
				"<customMessageText>[fork bad <error>failed<customMessageText>]",
				"<customMessageText>[fork ask <warning>blocked-on-user<customMessageText>]",
				"<customMessageText>scan <success>done<dim> \u00b7 2 running",
			].join("\n"),
		);
	});
});

describe("withResumeHint", () => {
	test("names the one fork that staffs a flagged ask and its fork_resume call", () => {
		const runs = [run({ name: "fixer", work: "ASK-1" })];
		const note = withResumeHint("work: ASK-1: o/r#5 failed CI.", runs);
		assert.match(note, /fork_resume\(\{ name: "fixer"/);
		assert.equal(withResumeHint("work: ASK-2: o/r#5 failed CI.", runs), "work: ASK-2: o/r#5 failed CI.");
	});

	test("puts the event and a remedy in the resumed task", () => {
		const runs = [run({ name: "fixer", work: "ASK-1" })];
		const note = withResumeHint("work: ASK-1: o/r#5 failed CI.", runs);
		assert.match(note, /task: "o\/r#5 failed CI\. Fix the failing CI and push\."/);
		assert.doesNotMatch(note, /fix the flag/);
	});

	test("adds no hint for events that need no fork step", () => {
		const runs = [run({ name: "fixer", work: "ASK-1" })];
		for (const text of ["o/r#5 has fixing PR o/r#6", "o/r#5 is ready for review", "o/r#5 waits on CI approval", "o/r#5 merged", "o/r#5 closed"]) {
			const note = `work: ASK-1: ${text}.`;
			assert.equal(withResumeHint(note, runs), note);
		}
	});

	test("hints only the events that need a fork when a note holds both kinds", () => {
		const runs = [run({ name: "fixer", work: "ASK-1" })];
		const note = withResumeHint("work: ASK-1: o/r#5 has fixing PR o/r#6, ASK-1: o/r#6 has a merge conflict: rebase it onto its base and push.", runs);
		assert.match(note, /task: "o\/r#6 has a merge conflict: rebase it onto its base and push\."/);
		assert.doesNotMatch(note, /fixing PR o\/r#6"/);
	});

	test("adds no hint for an ask the same note ends as done", () => {
		const note = "work: ASK-1: o/r#5 has new comments.\nwork: done ASK-1, its PRs merged.";
		assert.equal(withResumeHint(note, [run({ name: "fixer", work: "ASK-1" })]), note);
	});
});

describe("autoResume", () => {
	const runs = [run({ name: "fixer", work: "ASK-1" })];
	const flag = "work: ASK-1: o/r#1 failed CI.";

	test("resumes the one staffing fork with a task naming the event, and leaves a note that does not wake main", () => {
		const result = autoResume(flag, runs, new Map(), 1000);
		assert.deepEqual(result.resumes, [{ key: "ASK-1", fork: "fixer", task: `handle this event on ASK-1: ${flag}` }]);
		assert.equal(result.wakes, false);
		assert.match(result.content, /fork fixer resumed for ASK-1/);
		assert.doesNotMatch(result.content, /Resume it now/);
	});

	test("falls back to the resume hint after 2 automatic resumes in an hour", () => {
		const history = new Map([["ASK-1", [100, 200]]]);
		const result = autoResume(flag, runs, history, 4_000_000);
		assert.equal(result.resumes.length, 1);
		const capped = autoResume(flag, runs, new Map([["ASK-1", [3_999_000, 3_999_500]]]), 4_000_000);
		assert.deepEqual(capped.resumes, []);
		assert.equal(capped.wakes, true);
		assert.match(capped.content, /Resume it now/);
	});

	test("leaves an ask with no single staffing fork to main", () => {
		const result = autoResume("work: ASK-2: ci failed.", runs, new Map(), 0);
		assert.deepEqual(result.resumes, []);
		assert.equal(result.wakes, true);
	});
});

describe("sendNote display", () => {
	const send = (customType: string, wakes: boolean, display = false) => {
		const sent: any[] = [];
		sendNote({ sendMessage: (...args: unknown[]) => void sent.push(args) } as never, { customType, content: "work: ASK-1: o/r#1 failed CI.", display }, wakes);
		return sent;
	};

	test("a work note that wakes shows in chat and one that does not stays context-only", () => {
		const [[shown, shownOptions]] = send("work-links", true);
		assert.equal(shown.display, true);
		assert.equal(shownOptions.triggerTurn, true);
		const [[hidden, hiddenOptions]] = send("work-links", false);
		assert.equal(hidden.display, false);
		assert.equal(hiddenOptions.triggerTurn, undefined);
	});

	test("a note of another type keeps its display", () => {
		assert.equal(send("other", true)[0][0].display, false);
	});

	test("a work note that auto-resume stops from waking stays hidden", () => {
		const registry = Symbol.for("pi-context.registry");
		(globalThis as any)[registry] = { all: () => [run({ name: "fixer", work: "ASK-1" })], live: () => [] };
		setFlagResumer(async () => undefined);
		try {
			const [[message, options]] = send("work-links", true, true);
			assert.equal(message.display, false);
			assert.equal(options.triggerTurn, undefined);
		} finally {
			setFlagResumer(undefined);
			delete (globalThis as any)[registry];
		}
	});
});
