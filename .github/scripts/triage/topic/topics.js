// Topic parents for the daily triage (triage-issues.js): plans and writes the parent issue of each topic group.
const { refOf, urlOf, hasComment } = require('./refs.js');

const TOPIC_MARKER = '<!-- triage-topic -->';
// The org project that new topic parents join.
const PROJECT_NUMBER = '1';

const isEpic = (issue) => Boolean(issue.subIssuesSummary && issue.subIssuesSummary.total);

// Whether the direct parent of an issue is open. A parent that is not in the listing is read once.
function parentIsOpen(issue, byUrl, views, run) {
  const { url } = issue.parent;
  if (byUrl.has(url)) return true;
  if (!views.has(url)) views.set(url, JSON.parse(run(['issue', 'view', url, '--json', 'state'])));
  return views.get(url).state === 'OPEN';
}

// Each group of two or more issues gets a home. An epic member, or the open parent of a member, that holds more than half of the members is reused,
// and only the loose members (no parent, no sub-issues) join it. Otherwise 2+ loose members get a new parent in the repo holding most of them.
function plannedTopics(groups, issues, closed, run, dissolved = []) {
  const gone = new Set(dissolved.map((d) => urlOf(d.issue)));
  const byRef = new Map(issues.map((i) => [refOf(i), i]));
  const byUrl = new Map(issues.map((i) => [urlOf(i), i]));
  const views = new Map();
  const topics = [];
  for (const g of groups) {
    const members = g.items.map((it) => ({ issue: byRef.get(it.ref), reason: it.reason })).filter((m) => m.issue && !closed.has(m.issue));
    if (members.length < 2) continue;
    const kept = (issue) => issue.parent && !gone.has(issue.parent.url);
    const homes = new Map();
    const hold = (url) => homes.set(url, (homes.get(url) || 0) + 1);
    for (const { issue } of members) {
      if (isEpic(issue)) hold(urlOf(issue));
      if (kept(issue) && parentIsOpen(issue, byUrl, views, run)) hold(issue.parent.url);
    }
    const loose = members.filter((m) => !kept(m.issue) && !isEpic(m.issue));
    const [home, count] = [...homes].sort((a, b) => b[1] - a[1])[0] || [];
    const reuse = count > members.length / 2;
    if (!reuse && loose.length < 2) continue;
    const repos = new Map();
    for (const m of loose) repos.set(m.issue.repo, (repos.get(m.issue.repo) || 0) + 1);
    const repo = [...repos].sort((a, b) => b[1] - a[1])[0];
    const links = loose.map((m) => urlOf(m.issue));
    const joined = reuse ? members.filter((m) => links.includes(urlOf(m.issue)) || urlOf(m.issue) === home || (m.issue.parent && m.issue.parent.url === home)) : loose;
    topics.push({ title: g.title, description: g.description.join(' '), members: joined, links, repo: repo && repo[0], parent: reuse ? home : null });
  }
  return topics;
}

// The topic parents (made by the triage, holding TOPIC_MARKER) with fewer than 2 open children that are not epics, each with its listed children.
// The open count comes from the parent's own sub-issue summary, so children the listing drops still count.
function plannedDissolves(issues) {
  const children = new Map();
  for (const i of issues) if (i.parent) children.set(i.parent.url, [...(children.get(i.parent.url) || []), i]);
  return issues.filter((i) => (i.body || '').includes(TOPIC_MARKER)).map((issue) => ({ issue, children: children.get(urlOf(issue)) || [] }))
    .filter((d) => {
      const summary = d.issue.subIssuesSummary || {};
      const open = Math.max((summary.total || 0) - (summary.completed || 0), d.children.length);
      return open - d.children.filter(isEpic).length < 2;
    });
}

// Removes the sub-issue links of each plan and closes the parent as not planned.
function applyDissolves(plans, run) {
  for (const { issue, children } of plans) {
    if (children.length) run(['issue', 'edit', urlOf(issue), '--remove-sub-issue', children.map(urlOf).join(',')]);
    run(['issue', 'close', urlOf(issue), '--reason', 'not planned', '--comment', '[LLM] The triage job closed this topic: it holds fewer than 2 open issues that are not epics. Its sub-issues stay open.']);
  }
}

// Creates the missing parents, links each loose member once, and comments once on each issue the first time it joins a topic.
function applyTopics(topics, org, run) {
  const linked = new Set();
  for (const t of topics) {
    if (!t.parent) {
      t.created = true;
      t.parent = run(['issue', 'create', '-R', t.repo, '--title', t.title, '--body', `[LLM] ${t.description}\n\n${TOPIC_MARKER}`]).trim();
      try {
        run(['project', 'item-add', PROJECT_NUMBER, '--owner', org, '--url', t.parent]);
      } catch (error) {
        console.log(`::warning::Could not add ${t.parent} to project ${PROJECT_NUMBER}: ${error.message}`);
      }
    }
    const links = t.links.filter((u) => u !== t.parent && !linked.has(u));
    if (links.length) run(['issue', 'edit', t.parent, '--add-sub-issue', links.join(',')]);
    for (const u of links) linked.add(u);
    for (const m of t.members) {
      if (urlOf(m.issue) === t.parent || hasComment(m.issue, TOPIC_MARKER)) continue;
      run(['issue', 'comment', urlOf(m.issue), '--body', `[LLM] The triage job grouped this issue under ${t.parent}: ${m.reason}\n\n${TOPIC_MARKER}`]);
    }
  }
}

// The parents applyTopics created, as issues the tidy pass can read.
function createdParents(topics) {
  const found = topics.filter((t) => t.created).map((t) => [t, t.parent.match(/github\.com\/([^/]+\/[^/]+)\/issues\/(\d+)/)]);
  return found.filter(([, m]) => m).map(([t, m]) => ({ repo: m[1], number: Number(m[2]), title: t.title, body: `[LLM] ${t.description}\n\n${TOPIC_MARKER}`, labels: [] }));
}

module.exports = { TOPIC_MARKER, plannedTopics, applyTopics, createdParents, plannedDissolves, applyDissolves };
