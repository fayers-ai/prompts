// Small value helpers shared by the pi extensions: whether a value is a plain record, the message of a caught error and the text of a message content array. Keep it free of pi, Claude Code and node: imports.
/** @param {unknown} value @returns {value is Record<string, unknown>} */
export const isRecord = (value) => typeof value === "object" && value !== null && !Array.isArray(value);
/** @type {(error: unknown) => string} */
export const errorMessage = (error) => (error instanceof Error ? error.message : String(error));
/** The non-empty text blocks of a message content array, joined by newlines. @param {{ type: string, text?: string }[]} content @returns {string} */
export const textOf = (content) => content.flatMap((block) => (block.type === "text" && block.text ? [block.text] : [])).join("\n");
