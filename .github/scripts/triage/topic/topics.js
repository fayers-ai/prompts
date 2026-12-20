// Topic parents for the daily triage (triage-issues.js): plans and writes the parent issue of each topic group.
const { refOf, urlOf, hasComment } = require('./refs.js');

const TOPIC_MARKER = '<!-- triage-topic -->';
// The org project that new topic parents join.
const PROJECT_NUMBER = '1';

// The top-level ancestor of an issue, as { url, state }. An issue has one parent, so a child with a parent joins a topic through its ancestor.
function rootOf(issue, byUrl, views, run) {
  let node = { url: urlOf(issue), state: 'OPEN', parent: issue.parent, body: issue.body };
  while (node.parent) {
    const { url } = node.parent;
    const listed = byUrl.get(url);
    if (!listed && !views.has(url)) views.set(url, JSON.parse(run(['issue', 'view', url, '--json', 'parent,state,body'])));
    node = listed ? { url, state: 'OPEN', parent: listed.parent, body: listed.body } : { url, ...views.get(url) };
  }
  return node;
}

// Each group of two or more issues gets a parent: the open ancestor of most of them, else a new issue in the repo holding most of them.
function plannedTopics(groups, issues, closed, run) {
  const byRef = new Map(issues.map((i) => [refOf(i), i]));
  const byUrl = new Map(issues.map((i) => [urlOf(i), i]));
  const views = new Map();
  const topics = [];
  for (const g of groups) {
    const members = g.items.map((it) => ({ issue: byRef.get(it.ref), reason: it.reason })).filter((m) => m.issue && !closed.has(m.issue));
    if (members.length < 2) continue;
    const roots = new Map();
    const repos = new Map();
    for (const m of members) {
      m.root = rootOf(m.issue, byUrl, views, run);
      if (m.root.state === 'OPEN') roots.set(m.root.url, (roots.get(m.root.url) || 0) + 1);
      repos.set(m.issue.repo, (repos.get(m.issue.repo) || 0) + 1);
    }
    const [root, count] = [...roots].sort((a, b) => b[1] - a[1])[0] || [];
    const repo = [...repos].sort((a, b) => b[1] - a[1])[0][0];
    topics.push({ title: g.title, description: g.description.join(' '), members, repo, parent: count > members.length / 2 ? root : null });
  }
  return topics;
}

// Creates the missing parents, links each open ancestor that is not another topic parent once, and comments once on each issue the first time it joins a topic.
function applyTopics(topics, org, run) {
  const linked = new Set();
  for (const t of topics) {
    if (!t.parent) {
      const lines = t.members.map((m) => `- ${refOf(m.issue)}: ${m.reason}`).join('\n');
      t.parent = run(['issue', 'create', '-R', t.repo, '--title', t.title, '--body', `[LLM] ${t.description}\n\n${lines}\n\n${TOPIC_MARKER}`]).trim();
      try {
        run(['project', 'item-add', PROJECT_NUMBER, '--owner', org, '--url', t.parent]);
      } catch (error) {
        console.log(`::warning::Could not add ${t.parent} to project ${PROJECT_NUMBER}: ${error.message}`);
      }
    }
    linked.add(t.parent);
    const roots = [...new Set(t.members.filter((m) => m.root.state === 'OPEN' && !(m.root.body || '').includes(TOPIC_MARKER)).map((m) => m.root.url))].filter((u) => !linked.has(u));
    if (roots.length) run(['issue', 'edit', t.parent, '--add-sub-issue', roots.join(',')]);
    for (const u of roots) linked.add(u);
    for (const m of t.members) {
      if (urlOf(m.issue) === t.parent || hasComment(m.issue, TOPIC_MARKER)) continue;
      run(['issue', 'comment', urlOf(m.issue), '--body', `[LLM] The triage job grouped this issue under ${t.parent}: ${m.reason}\n\n${TOPIC_MARKER}`]);
    }
  }
}

module.exports = { TOPIC_MARKER, plannedTopics, applyTopics };
