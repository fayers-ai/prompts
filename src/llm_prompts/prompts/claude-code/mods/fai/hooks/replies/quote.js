// Shows a one-line `>` quote of the typed prompt a reply answers atop the first reply of its turn, once per prompt. Each typed prompt gets an id, such as `[#u7]`, that the model reads as context. A `> #u7` line outside code fences shows as that prompt's quote, or is hidden when no prompt has that id.
const MAX_QUOTE_CHARS = 80
const TYPED = ['composer', 'bridge']
const LEADING_QUOTE = /^\s*(\p{Extended_Pictographic}[^\s>]*\s*)?>/u
const ID_LINE = /^ {0,3}> ?#u(\d+)[ \t]*(?:\n|$)/gm
const FENCED = /(^ {0,3}```[^\n]*$[\s\S]*?(?:^ {0,3}```[ \t]*$|(?![\s\S])))/m

const quotes = new Map()
const replies = []
let asked

function oneLine(text) {
  const line = text.replace(/\s+/g, ' ').trim()
  return line.length > MAX_QUOTE_CHARS ? `${line.slice(0, MAX_QUOTE_CHARS - 3).trimEnd()}...` : line
}

/** The prompt event with the next id added to its context, for a prompt the user typed. */
export function tagPrompt(e) {
  if (e.command || e.isMeta || !TYPED.includes(e.origin?.kind)) return e
  const id = quotes.size + 1
  asked = { quote: oneLine(e.text) }
  quotes.set(String(id), asked.quote)
  return { ...e, context: [...(e.context ?? []), `[#u${id}]`] }
}

/** The quote atop a reply's first block: the asked prompt's for the block that first opened a reply after it, matched by text as the block streams. */
function defaultQuote(text) {
  const same = replies.find((seen) => seen.text === text)
  if (same) return same.quote
  if (asked && !asked.isShown) {
    asked.isShown = true
    replies.push({ text, quote: asked.quote })
    return asked.quote
  }
  const reply = replies.findLast((seen) => text.startsWith(seen.text) || seen.text.startsWith(text))
  if (!reply) replies.push({ text })
  else if (text.length > reply.text.length) reply.text = text
  return reply?.quote
}

const expandIds = (text) =>
  text
    .split(FENCED)
    .map((part, i) => (i % 2 ? part : part.replace(ID_LINE, (_line, id) => (quotes.has(id) ? `> ${quotes.get(id)}\n` : ''))))
    .join('')

/** The text an assistant block shows: its `> #uN` lines expanded, led by the default quote where it opens a reply without a quote of its own. */
function quoted({ text, isFirstOfReply, isSummary }) {
  const quote = isFirstOfReply && !isSummary && !LEADING_QUOTE.test(text) ? defaultQuote(text) : undefined
  const body = expandIds(text)
  return quote ? `> ${quote}\n\n${body}` : body
}

export function register(on) {
  on('ui.render', { component: 'AssistantMessage' }, async ($, e, next) => next({ ...e, props: { ...e.props, text: quoted(e.props) } }))
}
