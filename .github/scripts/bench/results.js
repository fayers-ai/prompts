const SCENARIO_DIR = 'src/llm_prompts/benchmark/scenarios/';
const HEADING = 'Benchmark results';

function touchesScenarios(filenames) {
  return filenames.some((f) => f.startsWith(SCENARIO_DIR));
}

function hasResults(prBody) {
  const lines = (prBody ?? '').replace(/<!--[\s\S]*?-->/g, '').split('\n');
  const start = lines.findIndex((l) => l.match(/^##\s+(.*?)\s*$/)?.[1] === HEADING);
  if (start === -1) return false;
  const rest = lines.slice(start + 1);
  const end = rest.findIndex((l) => /^##\s/.test(l));
  return rest.slice(0, end === -1 ? undefined : end).join('\n').trim() !== '';
}

function findProblem(filenames, prBody) {
  if (!touchesScenarios(filenames) || hasResults(prBody)) return null;
  return `This PR changes a benchmark scenario. Add a "## ${HEADING}" section to the PR body with the run report.`;
}

if (require.main === module) {
  const { filenames, body } = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
  const problem = findProblem(filenames, body);
  if (problem) {
    process.stderr.write(`${problem}\n`);
    process.exit(1);
  }
}

module.exports = { touchesScenarios, hasResults, findProblem };
