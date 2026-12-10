// Small value helpers shared by the pi extensions: whether a value is a plain record and the message of a caught error. Keep it free of pi, Claude Code and node: imports.
/** @param {unknown} value @returns {value is Record<string, unknown>} */
export const isRecord = (value) => typeof value === "object" && value !== null && !Array.isArray(value);
/** @type {(error: unknown) => string} */
export const errorMessage = (error) => (error instanceof Error ? error.message : String(error));
