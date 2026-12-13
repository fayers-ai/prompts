// Claude Code status line: context %, cache hit % and cost from the JSON on stdin. Installed to ~/.claude/llm-prompts-statusline.js, which install registers as statusLine only when none is set.
let raw = ''
process.stdin.setEncoding('utf8')
process.stdin.on('data', (chunk) => (raw += chunk))
process.stdin.on('end', () => {
  let data = {}
  try {
    data = JSON.parse(raw)
  } catch {}
  const parts = []
  const window = data.context_window ?? {}
  if (typeof window.used_percentage === 'number') parts.push(`ctx ${Math.round(window.used_percentage)}%`)
  const usage = window.current_usage
  if (usage) {
    const read = usage.cache_read_input_tokens ?? 0
    const total = read + (usage.cache_creation_input_tokens ?? 0) + (usage.input_tokens ?? 0)
    if (total > 0) parts.push(`cache ${Math.round((read / total) * 100)}%`)
  }
  const cost = data.cost?.total_cost_usd
  if (typeof cost === 'number') parts.push(`$${cost.toFixed(2)}`)
  console.log(parts.join(' | '))
})
