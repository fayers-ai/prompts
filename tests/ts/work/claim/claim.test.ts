import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { describe, test } from "vitest";
import { tempDir, useEnv } from "../../helpers.ts";
import { load, storedFile } from "../helpers.ts";

describe("work link claim", () => {
	const bin = tempDir("work-claim-bin");
	fs.writeFileSync(path.join(bin, "fai-prompts"), "#!/bin/sh\nexit 124\n", { mode: 0o755 });
	fs.writeFileSync(path.join(bin, "gh"), "#!/bin/sh\necho ok\n", { mode: 0o755 });
	useEnv(() => ({ PI_CONTEXT_CHILD: undefined, PATH: `${bin}${path.delimiter}${process.env.PATH}` }));

	const REF = "acme/widgets#3";
	const setup = async () => {
		const loaded = await load();
		const other = loaded.ctxFor("s2");
		await loaded.work({ action: "add", key: "a", text: "fix a", type: "chore" });
		await loaded.work({ action: "add", key: "b", text: "fix b", type: "chore" }, other);
		return { ...loaded, other, edit: (change: (stored: any) => void) => {
			const file = storedFile(loaded.agentDir, "s1");
			const stored = JSON.parse(fs.readFileSync(file, "utf8"));
			change(stored);
			fs.writeFileSync(file, JSON.stringify(stored));
		} };
	};

	test("a second session linking the same issue is refused, naming the holder", async () => {
		const { work, other, edit } = await setup();
		await work({ action: "link", key: "a", ref: REF, kind: "issue" });
		edit((stored) => (stored.pid = process.ppid));
		await assert.rejects(work({ action: "link", key: "b", ref: REF, kind: "issue" }, other), /acme\/widgets#3 is already held by session s1, ask a\. Pick another issue/);
	});

	test("adopting the linked ask of an earlier session of this process is allowed", async () => {
		const { work, other } = await setup();
		await work({ action: "link", key: "a", ref: REF, kind: "issue" });
		assert.match(await work({ action: "start", key: "a" }, other), /^started a/);
	});

	test("a done ask or a dead session does not hold the issue", async () => {
		const { work, other, edit } = await setup();
		await work({ action: "link", key: "a", ref: REF, kind: "issue" });
		edit((stored) => (stored.rows[0].status = "done"));
		assert.match(await work({ action: "link", key: "b", ref: REF, kind: "issue" }, other), /^linked b/);
		await work({ action: "unlink", key: "b", ref: REF }, other);
		edit((stored) => { stored.rows[0].status = "doing"; stored.pid = 2 ** 22 + 12345; });
		assert.match(await work({ action: "link", key: "b", ref: REF, kind: "issue" }, other), /^linked b/);
	});

	test("a session in another checkout of the repo is refused too", async () => {
		const { work, other, edit, agentDir } = await setup();
		await work({ action: "link", key: "a", ref: REF, kind: "issue" });
		edit((stored) => (stored.pid = process.ppid));
		const holder = path.dirname(storedFile(agentDir, "s1"));
		const sibling = path.join(path.dirname(holder), "othercheckout");
		fs.mkdirSync(sibling);
		fs.renameSync(storedFile(agentDir, "s1"), path.join(sibling, "s1.json"));
		await assert.rejects(work({ action: "link", key: "b", ref: REF, kind: "issue" }, other), /already held by session s1/);
	});

	test("a queued ask holds no issue, and starting it is refused while another session works the issue", async () => {
		const { work, other, edit, agentDir } = await setup();
		await work({ action: "link", key: "a", ref: REF, kind: "issue" });
		edit((stored) => { stored.rows[0].status = "queued"; stored.pid = process.ppid; });
		assert.match(await work({ action: "link", key: "b", ref: REF, kind: "issue" }, other), /^linked b/);
		const own = storedFile(agentDir, "s2");
		const stored = JSON.parse(fs.readFileSync(own, "utf8"));
		stored.rows[0].status = "queued";
		fs.writeFileSync(own, JSON.stringify(stored));
		edit((holder) => (holder.rows[0].status = "waiting"));
		await assert.rejects(work({ action: "start", key: "b" }, other), /acme\/widgets#3 is already held by session s1, ask a/);
		assert.match(await work({ action: "list" }, other), /queued[^]*b/i);
	});
});
