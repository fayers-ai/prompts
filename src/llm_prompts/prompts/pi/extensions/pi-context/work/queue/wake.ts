// The wake text of a PR that left or failed in the merge queue.
import { installedValue } from "../../installed.ts";

/** The command that marks the PR `ref` ready, from the installed `contribute` setting, or undefined where the PR is in no repo it names. */
function readyCommand(ref: string): string | undefined {
	const contribute = installedValue("contribute") as { repos?: string[]; ready?: string } | undefined;
	const [, repo, number] = /^([\w.-]+\/[\w.-]+)#(\d+)$/.exec(ref) ?? [];
	if (!contribute?.ready || !repo || !contribute.repos?.some((name) => name.toLowerCase() === repo.toLowerCase())) return undefined;
	return contribute.ready.replace("{repo}", repo).replace("{number}", number);
}

/** `what` of the PR `ref`, then the fix: the ready command where the repo has one, else a plain ask to mark it ready. */
export function queueWake(what: string, ref: string): string {
	const ready = readyCommand(ref);
	return ready ? `${what}: fix the cause, then run \`${ready}\`` : `${what}: fix the cause and mark it ready again`;
}
