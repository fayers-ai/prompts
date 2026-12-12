// Shared by the pi extension and the Claude Code mod: the notice that switches AFK and the fork limit scaled while the user is AFK. Keep it free of pi and Claude Code imports.

/**
 * The notice that tells the model the user went AFK, with their note, or came back.
 * @param {boolean} on
 * @param {string} [note]
 */
export const afkNotice = (on, note = "") =>
	on ? `The user is AFK. MUST read and follow the afk skill.${note ? ` Their note: ${note}` : ""}` : "The user is back. MUST follow the afk skill's Handover section and give the user a summary of what happened while they were away, then stop following the afk skill.";

/**
 * `base` scaled by `factor` while `afk`, rounded down to at least 1, else `base`. Ignores a `factor` that is not a positive number.
 * @param {number} base
 * @param {unknown} factor
 * @param {boolean} afk
 */
export const afkScaled = (base, factor, afk) => (typeof factor === "number" && factor > 0 && afk ? Math.max(1, Math.floor(base * factor)) : base);
