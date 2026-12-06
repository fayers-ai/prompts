import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { ROLES, decide } from "../../../src/llm_prompts/prompts/pi/extensions/pi-context/roles.ts";

describe("decide on a background run", () => {
	test("a delegate may start a server in the background, but not a test or build run", () => {
		for (const command of ["just", "uv run pytest -q > /tmp/log 2>&1", "cd /wt && npm test", "timeout 540 just", "env CI=1 nice make test", "time ./gradlew test", "mvn -q verify", "just lint > /tmp/log"]) {
			assert.match(decide(ROLES.writer, "process", { action: "start", name: "t", command, cwd: "/wt" }, "/wt")?.reason ?? "", /Run it in the foreground with bash/);
		}
		for (const command of ["npm run dev", "just dev", "make serve"]) {
			assert.equal(decide(ROLES.writer, "process", { action: "start", name: "srv", command, cwd: "/wt" }, "/wt"), undefined);
		}
	});
});
