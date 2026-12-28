// No list with an arrow: what used to fold out stands open or has a tab.
const assert = require('node:assert/strict');
const {readFileSync, readdirSync} = require('node:fs');
const {join} = require('node:path');
const {test} = require('node:test');
const {createContext, runInContext} = require('node:vm');

const web = join(__dirname, '../src/next_chapter/web');
const read = name => readFileSync(join(web, name), 'utf8');
const html = read('templates/index.html');
const css = read('static/app.css');
const scripts = readdirSync(join(web, 'static')).filter(name => name.endsWith('.js'));
const safeLink = read('static/workspace.js').match(/^function isSafeLink.*$/m)[0];
const settle = () => new Promise(resolve => setImmediate(resolve));

/** As much of a DOM element as these scripts use. */
class Node {
  constructor(tag) {
    Object.assign(this, {tag, children: [], attributes: {}, dataset: {}, style: {}, listeners: {},
      className: '', value: '', hidden: false});
  }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.children = nodes; }
  get textContent() { return this.children.map(child => child instanceof Node ? child.textContent : String(child)).join(''); }
  set textContent(value) { this.children = [String(value)]; }
  get classList() {
    return {toggle: (name, on) => {
      const names = new Set(this.className.split(' ').filter(Boolean));
      if (on) names.add(name); else names.delete(name);
      this.className = [...names].join(' ');
    }};
  }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  querySelector(tag) { return walk(this).find(node => node !== this && node.tag === tag); }
  addEventListener(type, listener) { (this.listeners[type] ||= []).push(listener); }
  fire(type) { return Promise.all((this.listeners[type] || []).map(listener => listener({preventDefault() {}}))); }
  click() { return this.fire('click'); }
}

const walk = node => [node, ...node.children.filter(child => child instanceof Node).flatMap(walk)];
const byTag = (node, tag) => walk(node).filter(child => child.tag === tag);
const byClass = (node, name) => walk(node).filter(child => child.className.split(' ').includes(name));
const byRole = (node, role) => walk(node).filter(child => child.attributes.role === role);
const element = (tag, className, text) => {
  const node = new Node(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
};

/** A part of the page as index.html writes it. */
function parse(text) {
  const root = new Node('root'), stack = [root];
  for (const [, closing, tag, attributes, selfClosed, words] of text.matchAll(/<(\/?)([a-z][\w-]*)((?:\s+[\w-]+(?:="[^"]*")?)*)\s*(\/?)>|([^<]+)/g)) {
    if (words !== undefined) { if (words.trim()) stack.at(-1).append(words); continue; }
    if (closing) { stack.pop(); continue; }
    const node = new Node(tag);
    for (const [, name, value = ''] of attributes.matchAll(/([\w-]+)(?:="([^"]*)")?/g)) {
      node.attributes[name] = value;
      if (name === 'class') node.className = value;
      else if (name === 'hidden') node.hidden = true;
      else node[name] = value;
    }
    stack.at(-1).append(node);
    if (!selfClosed && !['input', 'br', 'img'].includes(tag)) stack.push(node);
  }
  return root;
}

/** Finds an id in the parsed part; any other selector gets an element of its own. */
function lookup(root) {
  const made = {};
  return selector => walk(root).find(node => '#' + node.id === selector) || (made[selector] ||= new Node('div'));
}

test('the only fold-outs left are the four that show no arrow', () => {
  assert.deepEqual([...html.matchAll(/<details\b[^>]*>/g)].map(([tag]) => tag),
    ['<details class="card jobs-more-filters" id="jobs-more-filters">']);
  for (const name of scripts) {
    const source = read('static/' + name);
    for (const found of source.matchAll(/<details\b|(['"`])details\1/g)) {
      assert.match(source.slice(found.index + found[0].length, found.index + found[0].length + 30),
        /^\s*,\s*['"](job-confirm|prep-qa|daily-reading)\b/, name + ': ' + source.slice(found.index - 40, found.index + 40));
    }
  }
});

test('app.css draws no arrow for a fold-out and hides the one of the browser', () => {
  const marks = [...css.matchAll(/([^\n{}]*summary::(?:before|after)[^\n{}]*)\{/g)].map(([, selector]) => selector.trim());
  assert.deepEqual(marks, ['.prep-qa summary::before']);
  assert.match(css, /^details>summary\{[^}]*list-style:none/m);
  assert.match(css, /^details>summary::-webkit-details-marker\{display:none\}/m);
  assert.doesNotMatch(css, /(followup-draft|task-description|report-rejections|jobs-retired-group)[^{\n]*summary/);
});

test('the rejections of the weekly report stand open under a small heading, and are hidden when there are none', () => {
  const root = parse(html.match(/<div class="report-rejections".*<\/ul><\/div>/)?.[0] ?? '');
  const $ = lookup(root);
  const context = createContext({$, element});
  runInContext(read('static/report.js'), context);
  const show = (statuses, rejections) => {
    const review = {totals: {applications: 4, responses: 1, statuses}, rejections, segments: {eligibility: {}}, proposals: []};
    context.review = review;
    runInContext('reportReview = review; renderReportReview(review, "month")', context);
  };
  show({Rejected: 2, Applied: 2}, {stages: {cv_screen: 2}, reasons: {'Position filled': 1}});
  const block = $('#job-review-rejections');
  assert.equal(block.hidden, false);
  assert.equal(byTag(block, 'h3')[0].textContent, 'Rejections · 2');
  assert.deepEqual(byTag(block, 'li').map(item => item.textContent), ['CV screen · 2', 'Position filled · 1']);
  show({Applied: 4}, {stages: {}, reasons: {}});
  assert.equal(block.hidden, true);
});

async function criteriaCard() {
  const root = parse(html.match(/<section class="card" id="criteria-panel">.*?<\/section>/)[0]);
  const $ = lookup(root), sent = [];
  const rules = {stacks: {}, exclude_title_pattern: '', location: {country: '', visa_free: []}};
  runInContext(read('static/settings-panels.js'), createContext({$, element: () => new Node('li'), confirm: () => true,
    document: {addEventListener() {}}, linkSettings: (node, text) => Object.assign(node, {textContent: text}),
    api: async (url, options) => { if (options?.method === 'PUT') sent.push(JSON.parse(options.body)); return {criteria: rules, revision: 'a'}; }}));
  await settle();
  return {$, root, sent};
}

test('the search criteria have two tabs with the summary picked first, and the buttons stay under both', async () => {
  const {$, root} = await criteriaCard();
  const tabs = byRole(root, 'tab'), panes = byRole(root, 'tabpanel');
  assert.deepEqual(tabs.map(tab => tab.textContent), ['Summary', 'Every rule (JSON)']);
  assert.equal(byRole(root, 'tablist')[0].className, 'seg criteria-tabs');
  const state = () => [tabs.map(tab => tab.attributes['aria-selected']), tabs.map(tab => tab.className === 'on'), panes.map(pane => pane.hidden)];
  assert.deepEqual(state(), [['true', 'false'], [true, false], [false, true]]);
  for (const [tab, pane] of [[tabs[0], panes[0]], [tabs[1], panes[1]]]) {
    assert.equal(tab.attributes['aria-controls'], pane.id);
    assert.equal(pane.attributes['aria-labelledby'], tab.id);
  }
  await tabs[1].click();
  assert.deepEqual(state(), [['false', 'true'], [false, true], [true, false]]);
  await tabs[0].click();
  assert.deepEqual(state(), [['true', 'false'], [true, false], [false, true]]);
  const holds = (pane, id) => walk(pane).some(node => node.id === id);
  assert.deepEqual(['criteria-summary', 'criteria-interns'].map(id => holds(panes[0], id)), [true, true]);
  assert.equal(holds(panes[1], 'criteria-json'), true);
  assert.match(panes[1].textContent, /Edit role, stack, score and country rules\./);
  for (const id of ['criteria-save', 'criteria-reload', 'criteria-reset', 'criteria-message']) {
    assert.equal(panes.some(pane => holds(pane, id)), false, id);
    assert.equal(holds(root, id), true, id);
  }
});

test('what was typed into the box of the rules is kept when the tab changes, and is what gets saved', async () => {
  const {$, root, sent} = await criteriaCard();
  const [summary, json] = byRole(root, 'tab');
  await json.click();
  const typed = JSON.stringify({...JSON.parse($('#criteria-json').value), exclude_title_pattern: 'praktikum'});
  $('#criteria-json').value = typed;
  await summary.click();
  await json.click();
  assert.equal($('#criteria-json').value, typed);
  await summary.click();
  await $('#criteria-save').click();
  await settle();
  assert.equal(sent[0].exclude_title_pattern, 'praktikum');
});

test('the retired sources stand open under a small heading, and are hidden until there are some', () => {
  assert.match(html, /<div id="jobs-retired-group" hidden><h3>Retired sources<\/h3><div id="jobs-retired-sources" class="jobs-sources"><\/div><\/div>/);
  assert.match(read('static/jobs.js'), /\$\('#jobs-retired-group'\)\.hidden=!retired\.childElementCount;/);
});

/** application-workflow.js with the interview window of the page. `answers` holds what the API returns. */
function workflow(answers) {
  const root = parse(html.match(/<dialog id="interview-pack-dialog".*?<\/dialog>/)[0]);
  const $ = lookup(root), timers = [], posts = [];
  const dialog = $('#interview-pack-dialog');
  dialog.showModal = () => { dialog.open = true; };
  $('#view-dashboard').hidden = true;
  const context = createContext({$, element, URL, state: {rows: []}, activities: [],
    api: async (path, options) => {
      if (options) { posts.push([path, JSON.parse(options.body)]); return answers.post?.(path) ?? {}; }
      return structuredClone(path.endsWith('/due') ? answers.due : answers.packs);
    },
    errorAt: (selector, message) => { $(selector).textContent = message; },
    Option: function (text, value) { const option = element('option', '', text); option.value = value; return option; },
    document: {addEventListener() {}}, window: {addEventListener() {}, confirm: () => true},
    setTimeout: refresh => timers.push(refresh), clearTimeout() {}, formatDate: day => day,
    navigator: {clipboard: {writeText: async () => {}}}, toast() {}, loadApplications: async () => {}});
  runInContext(safeLink + '\n' + read('static/application-workflow.js'), context);
  return {$, root, context, timers, posts, target: $('#interview-packs'),
    rounds: () => byClass($('#interview-packs'), 'pack-round'),
    pressed: () => byClass($('#interview-packs'), 'pack-round').filter(node => node.attributes['aria-pressed'] === 'true').map(node => node.textContent),
    tabs: () => byRole($('#interview-packs'), 'tab'),
    tab: label => byRole($('#interview-packs'), 'tab').find(node => node.textContent.startsWith(label)),
    shown: () => byRole($('#interview-packs'), 'tabpanel').filter(pane => !pane.hidden)};
}

const fact = line => ({line, quote: 'Profile line ' + line});
const body = (extra = {}) => ({material_ids: [1], likely_questions: ['Why us?'], questions_to_ask: ['Who is on the team?'],
  stories: ['First story', 'Second story'].map(title => ({title, situation: 'A', task: 'B', action: 'C', result: 'D', evidence: [fact(3)]})),
  gaps: [{question: 'Kafka?', answer: 'Not yet.', evidence: [fact(4)]}],
  claims: [{claim: 'Built APIs', evidence: [fact(5)], note: 'Say which.'}],
  company_facts: [{quote: 'We build reading software.', url: 'https://example.com/about'}, {quote: 'Unsafe source.', url: 'javascript:alert(1)'}],
  ...extra});
const pack = (id, name, extra = {}) => ({id, round_key: id, round_name: name, status: 'ready', error: '', reviewed_at: '', body: body(), ...extra});
const rounds = () => [pack(3, 'Final', {status: 'running', body: null}), pack(2, 'Technical'), pack(1, 'Screening', {status: 'failed', error: 'Timed out', body: null})];

test('a follow-up draft stands open with its line as a heading, the draft and both buttons', async () => {
  const app = workflow({due: [{application_id: 1, kind: 'followup', sequence: 1, words: 120, draft: 'Hello', company: 'Acme', role: 'Developer'}]});
  app.$('#view-dashboard').hidden = false;
  await app.context.loadApplicationDue();
  const [card] = app.$('#application-due-list').children;
  const draft = card.children.at(-1);
  assert.deepEqual([draft.tag, draft.className], ['div', 'followup-draft']);
  assert.deepEqual(draft.children.map(node => node.tag), ['h3', 'textarea', 'button', 'button']);
  assert.equal(draft.children[0].textContent, 'Follow-up 1 · 120 words');
  assert.equal(draft.children[1].value, 'Hello');
  assert.deepEqual(draft.children.slice(2).map(node => node.textContent), ['Copy draft', 'Mark sent']);
  await draft.children[3].click();
  assert.deepEqual(app.posts, [['/api/applications/1/followup', {action: 'sent', sequence: 1}]]);
});

test('each round is a button, and the window opens on the round it was asked for, else on the first', async () => {
  const app = workflow({packs: rounds()});
  await app.context.openInterviewPacks(1, 2);
  assert.deepEqual(app.rounds().map(node => node.textContent), ['Final · running', 'Technical · ready', 'Screening · failed']);
  assert.deepEqual(app.pressed(), ['Technical · ready']);
  assert.equal(byClass(app.target, 'pack-shown').length, 1);
  await app.rounds()[2].click();
  assert.deepEqual(app.pressed(), ['Screening · failed']);
  assert.match(byClass(app.target, 'pack-shown')[0].textContent, /^Timed outRetry pack$/);
  await app.context.openInterviewPacks(1);
  assert.deepEqual(app.pressed(), ['Final · running']);
  assert.equal(byClass(app.target, 'pack-shown')[0].children.length, 0);
  assert.match(css, /^\.pack-shown:empty\{display:none\}/m);
  await app.context.openInterviewPacks(1, 99);
  assert.deepEqual(app.pressed(), ['Final · running']);
});

test('a pack shows its parts in tabs, with every story open and nothing left out', async () => {
  const app = workflow({packs: [pack(2, 'Technical')]});
  await app.context.openInterviewPacks(1, 2);
  assert.deepEqual(app.tabs().map(node => node.textContent), ['Questions', 'STAR stories', 'Gaps', 'Claims1', 'Company sources']);
  assert.equal(byRole(app.target, 'tablist')[0].className, 'seg pack-tabs');
  const open = async label => {
    await app.tab(label).click();
    assert.equal(app.shown().length, 1);
    assert.deepEqual(app.tabs().filter(node => node.attributes['aria-selected'] === 'true'), [app.tab(label)]);
    assert.equal(app.tab(label).attributes['aria-controls'], app.shown()[0].id);
    assert.equal(app.shown()[0].attributes['aria-labelledby'], app.tab(label).id);
    return app.shown()[0].textContent;
  };
  assert.equal(app.shown()[0].attributes['aria-labelledby'], app.tab('Questions').id);
  assert.equal(await open('Questions'), 'Likely questionsWhy us?Questions to askWho is on the team?');
  const stories = await open('STAR stories');
  for (const title of ['First story', 'Second story']) assert.ok(stories.includes(title + 'Situation · ATask · BAction · CResult · DMaster profile, line 3 · Profile line 3'), title);
  assert.equal(await open('Gaps'), 'Answering gapsKafka?Not yet.Master profile, line 4 · Profile line 4');
  assert.equal(await open('Claims'), 'Built APIsMaster profile, line 5 · Profile line 5Say which.');
  assert.equal(await open('Company sources'), 'We build reading software.SourceUnsafe source.');
  const links = byTag(app.target, 'a');
  assert.deepEqual(links.map(link => [link.href, link.target, link.rel]), [['https://example.com/about', '_blank', 'noopener noreferrer']]);
  // The note about the versions stands above the tabs, and the buttons under them.
  const card = byClass(app.target, 'pack-shown')[0];
  assert.equal(card.children[0].children[0].textContent, 'Uses the versions recorded when you confirmed submission.');
  assert.equal(card.children[0].children[1].className, 'seg pack-tabs');
  assert.deepEqual(card.children.slice(1).map(node => node.textContent), ['Mark reviewed', 'Replace pack']);
});

test('a pack without gaps or company sources has no tab for them', async () => {
  const app = workflow({packs: [pack(2, 'Technical', {body: body({gaps: [], company_facts: []})})]});
  await app.context.openInterviewPacks(1);
  assert.deepEqual(app.tabs().map(node => node.textContent), ['Questions', 'STAR stories', 'Claims1']);
});

test('the picked round and the picked tab survive the refresh of a pack that is being made', async () => {
  const answers = {packs: rounds().concat(pack(0, 'Intro', {body: body({gaps: []})}))};
  const app = workflow(answers);
  await app.context.openInterviewPacks(1, 3);
  await app.rounds()[1].click();
  await app.tab('Claims').click();
  const tab = app.tab('Claims');
  await app.timers.at(-1)();
  assert.equal(app.tab('Claims'), tab, 'nothing changed, so nothing was drawn again');
  answers.packs[0] = pack(3, 'Final');
  await app.timers.at(-1)();
  assert.deepEqual(app.rounds()[0].textContent, 'Final · ready');
  assert.deepEqual(app.pressed(), ['Technical · ready']);
  assert.equal(app.shown()[0].id, 'pack-pane-claims');
  // A round without the picked tab shows its first one, and the pick stays for the next round.
  await app.tab('Gaps').click();
  await app.rounds()[3].click();
  assert.equal(app.shown()[0].id, 'pack-pane-questions');
  await app.rounds()[1].click();
  assert.equal(app.shown()[0].id, 'pack-pane-gaps');
  await app.context.openInterviewPacks(1, 2);
  assert.equal(app.shown()[0].id, 'pack-pane-questions', 'a new visit starts at the first tab');
});

test('"Prepare interview" shows the round it was asked for, also when its pack was there already', async () => {
  const app = workflow({packs: [pack(2, 'Technical'), pack(1, 'Screening')], post: () => ({id: 1, existing: true})});
  await app.context.openInterviewPacks(1);
  assert.deepEqual(app.pressed(), ['Technical · ready']);
  await app.context.generateInterviewPack('1');
  assert.deepEqual(app.pressed(), ['Screening · ready']);
});

test('the description of a task stands open as a muted paragraph under it', () => {
  const source = read('static/workspace.js');
  const list = new Node('div');
  runInContext(source.slice(source.indexOf('function renderTasks(){'), source.indexOf('function renderConnection(')) + 'renderTasks();', createContext({
    $: () => list, element, taskProgress() {}, selectedDashboardDate: '2000-01-01', localDate: () => '2000-01-02', timeText: () => '10:00',
    tasks: [{key: 'a', title: 'Call', start: '2000-01-01T10:00:00', description: 'Bring the notes'}, {key: 'b', title: 'Walk', start: '2000-01-01T11:00:00'}]}));
  assert.deepEqual(byClass(list, 'task-detail').map(detail => detail.children.map(node => [node.tag, node.className, node.textContent])), [
    [['label', 'task-title', 'Call'], ['p', 'task-description', 'Bring the notes']], [['label', 'task-title', 'Walk']]]);
  assert.match(css, /^\.task-description\{[^}]*color:var\(--text2\)/m);
});

test('the round buttons are spaced with a spacing variable', () => {
  assert.match(css, /^\.pack-rounds\{[^}]*gap:var\(--gap-label\)/m);
});

test('a long description of a task scrolls within six lines and keeps its line breaks', () => {
  const rule = css.match(/^\.task-description\{([^}]*)\}/m)[1];
  assert.match(rule, /(^|;)max-height:9em(;|$)/);
  assert.match(rule, /(^|;)overflow-y:auto(;|$)/);
  assert.match(rule, /(^|;)white-space:pre-line(;|$)/);
});

test('blank lines around a description are not shown, and a blank description gives no paragraph', () => {
  const source = read('static/workspace.js');
  const list = new Node('div');
  runInContext(source.slice(source.indexOf('function renderTasks(){'), source.indexOf('function renderConnection(')) + 'renderTasks();', createContext({
    $: () => list, element, taskProgress() {}, selectedDashboardDate: '2000-01-01', localDate: () => '2000-01-02', timeText: () => '10:00',
    tasks: [{key: 'a', title: 'Call', start: '2000-01-01T10:00:00', description: '\nBring the notes\nand a pen\n\n'}, {key: 'b', title: 'Walk', start: '2000-01-01T11:00:00', description: ' \n '}]}));
  assert.deepEqual(byClass(list, 'task-description').map(node => node.textContent), ['Bring the notes\nand a pen']);
});

/** The requests that `isHeld` picks wait until the returned function refuses them; the others answer with one pack. */
function hold(app, isHeld) {
  let refuse;
  app.context.api = (path, options) => isHeld(path, options)
    ? new Promise((resolve, reject) => { refuse = () => reject(new Error('Application not found.')); })
    : Promise.resolve([pack(2, 'Technical')]);
  return () => refuse();
}

const stopped = () => Promise.reject(new Error('Server stopped.'));

test('a failed load for a window that was closed stays out of the one that is open now', async () => {
  const app = workflow({});
  const refuse = hold(app, path => path.includes('/applications/1/'));
  const first = app.context.openInterviewPacks(1);
  app.$('#interview-pack-dialog').open = false;
  await app.context.openInterviewPacks(3);
  refuse();
  await first;
  assert.equal(app.$('#interview-pack-error').textContent, '');
  app.context.api = stopped;
  await app.context.loadInterviewPacks();
  assert.equal(app.$('#interview-pack-error').textContent, 'Server stopped.', 'its own failure still shows');
});

test('a failed "Prepare interview" of a window that was closed stays out of the one that is open now', async () => {
  const app = workflow({});
  const refuse = hold(app, (path, options) => options && path.includes('/applications/1/'));
  await app.context.openInterviewPacks(1);
  const first = app.context.generateInterviewPack('1');
  app.$('#interview-pack-dialog').open = false;
  await app.context.openInterviewPacks(3);
  refuse();
  await first;
  assert.equal(app.$('#interview-pack-error').textContent, '');
  app.context.api = stopped;
  await app.context.generateInterviewPack('1');
  assert.equal(app.$('#interview-pack-error').textContent, 'Server stopped.', 'its own failure still shows');
});
