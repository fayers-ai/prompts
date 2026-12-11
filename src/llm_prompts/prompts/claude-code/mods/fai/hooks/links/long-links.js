// Draws each markdown link or URL in a reply that is too long for the terminal to open as its label and the path of a file holding the URL.
import { shortenLongLinks } from '../../core/links/long-links.js'

const files = new Map()

/** The path under HOME of the file that holds the URL, named by its hash. */
async function urlFile(home, url) {
  const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(url)))
  const hex = [...hash].map((byte) => byte.toString(16).padStart(2, '0')).join('').slice(0, 12)
  return `${home}/.claude/long-links/${hex}.url`
}

/** Writes the URL to its file, readable by its owner only, and resolves whether both steps worked. $.fs.write takes no file mode. */
async function saveUrl($, file, url) {
  try {
    await $.fs.write(file, url)
    return (await $.process.run(['chmod', '600', file])).exitCode === 0
  } catch {
    return false
  }
}

/** The markdown with its long links shortened, after writing each new long URL to its file. */
export async function shortenText($, markdown) {
  const fresh = new Set()
  shortenLongLinks(markdown, (url) => files.get(url) ?? void fresh.add(url))
  if (fresh.size) {
    const home = await $.env.get('HOME')
    for (const url of fresh) {
      const file = await urlFile(home, url)
      if (await saveUrl($, file, url)) files.set(url, file)
    }
  }
  return shortenLongLinks(markdown, (url) => files.get(url))
}

export function register(on) {
  on('ui.render', { component: 'AssistantMessage' }, async ($, e, next) =>
    next({ ...e, props: { ...e.props, text: await shortenText($, e.props.text) } }))
}
