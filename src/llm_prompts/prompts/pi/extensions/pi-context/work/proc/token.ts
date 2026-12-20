import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { sendNote } from "../../wake.ts";

const CLI_REJECTED = /GitHub token rejected: (.+)/;
const GH_REJECTED = /HTTP 401|gh auth login/;
let rejected: string | undefined;

/** GitHub rejected the token. `reason` is the line GitHub or the watch CLI gave. */
export class AuthRejected extends Error {
	constructor(readonly reason: string) {
		super(`GitHub token rejected: ${reason}`);
	}
}

/** The `AuthRejected` a failed `gh` call (HTTP 401) or `fai-prompts watch` call (its "GitHub token rejected" line) shows, else undefined. */
export const asAuthRejected = (error: unknown): AuthRejected | undefined => {
	if (error instanceof AuthRejected) return error;
	const { stderr, stdout } = (error ?? {}) as { stderr?: string; stdout?: string };
	const cli = CLI_REJECTED.exec(`${stderr}\n${stdout}`)?.[1];
	if (cli) return new AuthRejected(cli.trim().slice(0, 200));
	return GH_REJECTED.test(String(stderr)) ? new AuthRejected(String(stderr).trim().split("\n")[0].slice(0, 200)) : undefined;
};

/** Why GitHub rejected the token on the latest read, or undefined where the latest read worked. */
export const tokenRejected = () => rejected;
/** Records the reason GitHub rejected the token. */
export const setRejected = (reason: string) => {
	rejected = reason;
};
/** Clears the rejection after a read that worked. */
export const clearRejected = () => {
	rejected = undefined;
};

/** Returns a function that, when GitHub starts or stops rejecting the token, calls `onChange` and, on a start, wakes the lead once. */
export function useTokenNote(pi: ExtensionAPI, customType: string, onChange: (ctx: ExtensionContext) => void): (ctx: ExtensionContext) => void {
	let told = false;
	return (ctx) => {
		const reason = tokenRejected();
		if (Boolean(reason) === told) return;
		told = Boolean(reason);
		onChange(ctx);
		if (reason) sendNote(pi, { customType, content: `GitHub token rejected: ${reason}. Work links are not updating: fix the token.`, display: false }, true);
	};
}
