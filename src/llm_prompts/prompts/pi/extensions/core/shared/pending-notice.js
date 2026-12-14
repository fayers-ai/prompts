// Shared by pi extensions that hold one pending note: delivers it once, as a message at the next run start or as text on the next top-level tool result. Keep it free of pi imports.

/**
 * @param {any} pi the pi extension API
 * @param {string} customType
 * @param {{ take: () => string | undefined }} source `take` returns the pending note and clears it
 */
export function deliverPendingNotice(pi, customType, source) {
	pi.on("before_agent_start", () => {
		const content = source.take();
		if (!content) return;
		return { message: { customType, content, display: false } };
	});
	pi.on("tool_result", (/** @type {any} */ event) => {
		if (event.parentToolCallId) return;
		const text = source.take();
		if (!text) return;
		return { content: [...event.content, { type: "text", text }], structuredContent: event.structuredContent };
	});
}
