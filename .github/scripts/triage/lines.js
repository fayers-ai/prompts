// Checks the issue lines of a grouped model summary. Each issue needs one list line "- #<number> ...".
// Issues the model left out are listed under "Ungrouped" with a warning. Invented or repeated lines, and output with no issue line at all, throw.
const LINE = /^\s*[-*] ((?:[\w.-]+\/[\w.-]+)?#\d+)/gm;

function checkLines(output, issues, label) {
  const refs = issues.map((i) => i.ref);
  const listed = [...output.matchAll(LINE)].map((m) => m[1]);
  const bad = [...listed.filter((n) => !refs.includes(n)), ...refs.filter((n) => listed.filter((l) => l === n).length > 1)];
  const missing = refs.filter((n) => !listed.includes(n));
  if (!output || bad.length || missing.length === refs.length) throw new Error(`${label} has wrong issue lines: ${bad.join(', ') || 'all'}`);
  if (!missing.length) return output;
  console.warn(`::warning::${label} left out ${missing.length} issue lines, listed as ungrouped: ${missing.join(', ')}`);
  const titles = new Map(issues.map((i) => [i.ref, i.title]));
  return `${output}\n\n## Ungrouped\n${missing.map((n) => `- ${n} ${titles.get(n) || ''}`.trimEnd()).join('\n')}`;
}

module.exports = { checkLines };
