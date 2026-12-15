// A node:test reporter that prints each failure and one summary line.
export default async function* quietReporter(source) {
	let passed = 0;
	let failed = 0;
	let skipped = 0;
	const started = Date.now();
	for await (const { type, data } of source) {
		if (type === "test:pass" && data.details?.type !== "suite") {
			if (data.skip || data.todo) skipped += 1;
			else passed += 1;
		} else if (type === "test:fail" && data.details?.type !== "suite") {
			failed += 1;
			const error = data.details?.error;
			yield `not ok - ${data.name} (${data.file ?? ""}:${data.line ?? ""})\n${error?.cause?.stack ?? error?.stack ?? error ?? ""}\n`;
		} else if (type === "test:stderr" || type === "test:stdout") {
			if (failed > 0 && type === "test:stderr") yield data.message;
		}
	}
	const seconds = ((Date.now() - started) / 1000).toFixed(1);
	yield `node tests: ${passed} passed, ${failed} failed, ${skipped} skipped in ${seconds}s\n`;
}
