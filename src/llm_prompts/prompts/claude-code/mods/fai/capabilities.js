// Declares what Claude Code's own status line can show, so the footer rows leave it out. The status line gets it from the JSON on its stdin: context_window.used_percentage, prompt_cache and cost.total_cost_usd.
export const NATIVE_STATUS = Object.freeze(['context', 'cache', 'cost'])
