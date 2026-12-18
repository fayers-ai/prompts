import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { describe, test } from "vitest";
import { refreshOwnCheckout } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/git/fresh-checkout.ts";
import { commit, git, pushedRepo } from "../merge-helpers.ts";

const run = async (cwd: string, ...args: string[]) => {
	try {
		return { code: 0, out: git(cwd, ...args) };
	} catch (error) {
		return { code: 1, out: String(error) };
	}
};

/** An own repo with an origin remote that is one commit ahead of the checkout. */
function behindRepo(name: string) {
	const { repo, remote } = pushedRepo(name);
	git(repo, "remote", "set-url", "origin", `git@git.example.com:team/${name}.git`);
	git(repo, "config", `url.${remote}.insteadOf`, `git@git.example.com:team/${name}.git`);
	const other = `${repo}-other`;
	git(path.dirname(repo), "clone", "-q", "-b", "main", remote, other);
	commit(other, "new.txt", "new");
	git(other, "push", "-q", "origin", "HEAD:main");
	return repo;
}

describe("refreshOwnCheckout", () => {
	test("fast-forwards a clean own checkout on its default branch", async () => {
		const repo = behindRepo("clean");
		assert.deepEqual(await refreshOwnCheckout(repo, ["git.example.com/team/*"], run), { own: true });
		assert.ok(fs.existsSync(path.join(repo, "new.txt")));
	});

	test("names how far a dirty own checkout is behind and leaves it alone", async () => {
		const repo = behindRepo("dirty");
		fs.writeFileSync(path.join(repo, "shared.txt"), "edited");
		assert.match((await refreshOwnCheckout(repo, ["git.example.com/team/*"], run)).note ?? "", /1 commit behind/);
		assert.ok(!fs.existsSync(path.join(repo, "new.txt")));
	});

	test("leaves a repo outside the own repos alone", async () => {
		const repo = behindRepo("foreign");
		assert.deepEqual(await refreshOwnCheckout(repo, ["git.example.com/other/*"], run), { own: false });
		assert.ok(!fs.existsSync(path.join(repo, "new.txt")));
	});
});
