const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {test} = require('node:test');
const {createContext, runInContext} = require('node:vm');

const read = name => readFileSync(join(__dirname, '../src/next_chapter/web', name), 'utf8');
const source = read('static/preparations.js');
const css = read('static/app.css');
const html = read('templates/index.html');
const app = read('static/app.js');
const helpers = app.slice(app.indexOf('function element('), app.indexOf('let toastTimer'));
const safeLink = read('static/workspace.js').match(/^function isSafeLink.*$/m)[0];
const markup = html.slice(html.indexOf('<dialog id="preparation-dialog"'), html.indexOf('<div id="toast"'));

/** As much of a DOM element as the window's script uses. */
class Node {
  constructor(tag) {
    Object.assign(this, {tag, children: [], attributes: {}, dataset: {}, listeners: {}, parent: null,
      className: '', value: '', hidden: false, disabled: false});
  }
  append(...nodes) {
    for (const node of nodes) {
      if (node instanceof Node) { node.parent?.children.splice(node.parent.children.indexOf(node), 1); node.parent = this; }
      this.children.push(node);
    }
  }
  replaceChildren(...nodes) {
    for (const child of this.children) if (child instanceof Node) child.parent = null;
    this.children = [];
    this.append(...nodes);
  }
  get textContent() { return this.children.map(child => child instanceof Node ? child.textContent : String(child)).join(''); }
  set textContent(value) { this.replaceChildren(...(value === '' ? [] : [String(value)])); }
  get classList() {
    return {toggle: (name, on) => {
      const names = new Set(this.className.split(' ').filter(Boolean));
      if (on) names.add(name); else names.delete(name);
      this.className = [...names].join(' ');
    }};
  }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  addEventListener(type, listener) { (this.listeners[type] ||= []).push(listener); }
  fire(type) { return Promise.all((this.listeners[type] || []).map(listener => listener({preventDefault() {}}))); }
  click() { return this.fire('click'); }
  focus() { this.focused = true; }
  scrollIntoView(options) { this.scrolled = options.block; }
  closest(selector) { return '#' + this.id === selector ? this : this.parent?.closest(selector) ?? null; }
}

const walk = node => [node, ...node.children.filter(child => child instanceof Node).flatMap(walk)];
const byTag = (node, tag) => walk(node).filter(child => child.tag === tag);
const byText = (node, tag, text) => byTag(node, tag).find(child => child.textContent === text);
const inside = (node, role) => node !== null && (node.attributes.role === role || inside(node.parent, role));

/** The window as index.html writes it. */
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

/** The page's own script on that markup, with job 1 opened. `packets` answers the reads, by job; `packets.fail` refuses the writes, `packets.hold` delays them. */
async function open(packets) {
  const root = parse(markup), timers = [];
  const $ = selector => walk(root).find(node => '#' + node.id === selector) || assert.fail('not in the window: ' + selector);
  const dialog = $('#preparation-dialog');
  dialog.showModal = () => { dialog.open = true; };
  const context = createContext({$, URL,
    document: {createElement: tag => new Node(tag)}, window: new Node('window'), location: {hash: '#jobs'},
    api: async (path, options) => {
      if (options) await packets.hold;
      if (options && packets.fail) throw new Error(packets.fail);
      return structuredClone(packets[path.split('/')[3]]);
    },
    setTimeout: refresh => timers.push(refresh), clearTimeout() {},
    formatTimestamp: value => 'at ' + value, formatDate: value => 'on ' + value, toast() {}, loadJobs() {}, loadApplications() {},
    Option: function (text, value) { const option = new Node('option'); option.value = value; option.textContent = text; return option; },
    navigator: {clipboard: {writeText: async () => {}}}});
  runInContext(helpers + safeLink + source, context);
  await context.openPreparation(1);
  const tabs = walk(root).filter(node => node.attributes.role === 'tab');
  return {$, root, context, timers, tabs,
    tab: label => tabs.find(node => node.textContent.startsWith(label)),
    selected: () => tabs.filter(node => node.attributes['aria-selected'] === 'true').map(node => node.textContent.replace(/\d+$/, ''))};
}

const resumeBody = (gaps = ['Kafka'], headline = 'Backend developer') => ({
  assessment: {score: 78, strengths: ['Python APIs'], gaps, blockers: ['Needs a permit'], responsibilities: ['Build APIs'],
    changes: ['Moved APIs up'], audit_notes: ['One claim softened']},
  resume: {headline, summary: 'Summary', skills: ['Python'], experience: [{heading: 'Example Co', context: '', bullets: ['Built APIs']}],
    projects: [], education: ['Example University'], languages: ['English']},
  connection_note: 'Hello Dana', outreach_message: 'A longer note',
  posting_questions: [{question: 'Why this team?', answer: 'Learning tools.'}, {question: 'Which shift?', answer: ''}],
});
const pdf = id => ({download_url: `/api/materials/${id}/download`, preview_url: `/api/materials/${id}/preview`, file_path: 'a.pdf'});
const revision = (id, kind, body, extra = pdf(id)) => ({id, kind, body, created_at: `2026-01-0${id}`, ...extra});
const revisions = () => [revision(3, 'cover_letter', {letter: 'Dear team'}), revision(2, 'resume', resumeBody()),
  revision(1, 'resume', resumeBody(['Go'], 'First draft'))];
const result = (extra = {}) => ({resume_revision_id: 2, cover_letter_revision_id: 3,
  form_answers: {Sponsorship: 'No sponsorship is needed.', Relocation: 'I am ready to relocate.'},
  research: {domain: 'example.com', facts: [{quote: 'We build reading software.', url: 'https://example.com/about'}]},
  questions: ['Which start date?'], input_questions: {notice: 'What notice period should be used?'}, ...extra});
const done = (extra) => ({id: 9, kind: 'packet', status: 'done', result: result(extra)});
const failed = (id, error) => ({id, kind: 'resume', status: 'failed', error});
const packet = (extra = {}) => ({job_id: 1, job: {company: 'Acme Learning', title: 'Backend Developer', url: 'https://example.com/job', description: 'Build APIs'},
  context: '', company_domain: '', offer_company_domain: false, decided_claims: [], inputs: {},
  people_searches: {Recruiters: 'https://example.com/people'}, revisions: revisions(), tasks: [done()], ...extra});
const empty = () => packet({revisions: [], tasks: [], people_searches: {}});

test('the materials window has no fold-out list, in the page or built by the script', async () => {
  assert.doesNotMatch(markup, /<(details|summary)\b/);
  assert.doesNotMatch(source, /'(details|summary)'|closest\('details'\)/);
  const {root} = await open({1: packet({tasks: [done(), failed(8, 'Timed out'), failed(7, 'No network')]})});
  assert.deepEqual(walk(root).filter(node => ['details', 'summary'].includes(node.tag)), []);
});

test('the top stays in view: state, the questions with their buttons, both cards, then the tabs', async () => {
  const {$, root, tabs} = await open({1: packet()});
  const order = walk(root);
  const top = ['#preparation-title', '#preparation-state', '#preparation-model', '#preparation-blockers', '#preparation-check-website',
    '#preparation-kit', '#preparation-kit-note', '#preparation-error', '#preparation-tasks', '#preparation-answers-form',
    '#preparation-save-answers', '#preparation-application', '#preparation-resume', '#preparation-letter'].map($);
  const places = [...top, tabs[0]].map(node => order.indexOf(node));
  assert.deepEqual(places, [...places].sort((a, b) => a - b));
  for (const node of top) assert.equal(inside(node, 'tabpanel'), false, node.id);
  // The form is the last thing before its two buttons.
  const box = $('#preparation-packet'), form = $('#preparation-answers-form');
  assert.equal(box.children.at(-1), form);
  assert.equal(box.parent.children[box.parent.children.indexOf(box) + 1], $('#preparation-save-answers').parent);
  assert.equal($('#preparation-application').parent, $('#preparation-save-answers').parent);
  assert.equal(byTag(form, 'h3')[0].textContent, 'Needs your answer');
  assert.equal($('#preparation-save-answers').hidden, false);

  const quiet = await open({1: packet({tasks: [done({questions: [], input_questions: {}})]})});
  assert.deepEqual(byTag(quiet.$('#preparation-packet'), 'form'), []);
  assert.equal(quiet.$('#preparation-save-answers').hidden, true);
  assert.equal(quiet.$('#preparation-application').hidden, false);
});

test('five tabs, shown open, the first one selected, and each holds its part', async () => {
  const {$, tabs, selected} = await open({1: packet()});
  assert.deepEqual(tabs.map(node => node.textContent), ['Form answers3', 'Ask a question', 'Company facts', 'Outreach', 'Job details']);
  assert.equal(tabs[0].parent.attributes.role, 'tablist');
  assert.match(tabs[0].parent.className, /\bseg\b/);
  const panes = tabs.map(node => $('#' + node.attributes['aria-controls']));
  for (const [index, pane] of panes.entries()) {
    assert.equal(pane.attributes.role, 'tabpanel');
    assert.equal(pane.attributes['aria-labelledby'], tabs[index].id);
  }
  assert.deepEqual(selected(), ['Form answers']);
  for (const [index, node] of tabs.entries()) {
    await node.click();
    assert.deepEqual(panes.map(pane => pane.hidden), panes.map((pane, other) => other !== index));
    assert.deepEqual(tabs.map(tab => tab.attributes['aria-selected']), tabs.map((tab, other) => String(other === index)));
    assert.deepEqual(tabs.map(tab => tab.className === 'on'), tabs.map((tab, other) => other === index));
  }
  const [answers, ask, company, outreach, details] = panes;
  for (const text of ['Sponsorship', 'No sponsorship is needed.', 'Why this team?', 'Learning tools.', 'Which shift?', 'Needs your answer']) assert.ok(answers.textContent.includes(text), text);
  for (const id of ['#preparation-question', '#preparation-words', '#preparation-answer', '#preparation-answer-status', '#preparation-answer-latest']) assert.ok(walk(ask).includes($(id)), id);
  assert.equal(byTag(company, 'blockquote')[0].textContent, 'We build reading software.');
  assert.equal(byText(company, 'a', 'Source').href, 'https://example.com/about');
  assert.equal(byText(outreach, 'a', 'Recruiters on LinkedIn').href, 'https://example.com/people');
  for (const text of ['Connection note', 'Hello Dana', 'Message', 'A longer note']) assert.ok(outreach.textContent.includes(text), text);
  for (const id of ['#preparation-description', '#preparation-context', '#preparation-company-domain', '#preparation-save']) assert.ok(walk(details).includes($(id)), id);
});

test('the latest answer to a question is shown open with "Copy text"', async () => {
  const answer = revision(4, 'answer', {answer: 'Because of the product.'}, {question: 'Why us?'});
  const {$} = await open({1: packet({revisions: [answer, ...revisions()]})});
  const latest = $('#preparation-answer-latest');
  for (const text of ['Latest answer', 'Why us?', 'Because of the product.']) assert.ok(latest.textContent.includes(text), text);
  assert.ok(byText(latest, 'button', 'Copy text'));
});

test('the latest answer has its review button in one row with "Copy text"', async () => {
  const answer = revision(4, 'answer', {answer: 'Because of the product.'}, {question: 'Why us?'});
  const {$} = await open({1: packet({revisions: [answer, ...revisions()]})});
  const latest = $('#preparation-answer-latest');
  const copy = byText(latest, 'button', 'Copy text'), review = byText(latest, 'button', 'I reviewed the content');
  assert.equal(review.parent, copy.parent);
  assert.equal(copy.parent.className, 'preparation-actions');
  assert.equal(declared('#preparation-answer-latest>.preparation-actions', 'margin-top'), 'var(--gap-actions)');
});

const sentRevisions = (...newer) => [...newer, ...revisions().map(entry => ({...entry, at_submission: entry.id > 1}))];
const applied = (list) => packet({revisions: list, application_id: 7, submission: {date_applied: '2026-02-03'}});

test('a card names the version you sent: with its links beside a newer draft, without them when it is the current one', async () => {
  const same = await open({1: applied(sentRevisions())});
  for (const kind of ['resume', 'letter']) {
    const line = same.$(`#preparation-${kind}-sent`);
    assert.equal(line.hidden, false);
    assert.equal(line.textContent, 'This is the version you sent on on 2026-02-03.');
    assert.deepEqual(byTag(line, 'a'), []);
    assert.equal(line.parent, same.$(`#preparation-${kind}-latest`).parent.parent, 'in the card');
    const card = line.parent.children;
    assert.equal(card.indexOf(line), card.indexOf(same.$(`#preparation-${kind}-latest`).parent) + 1, 'under the buttons');
  }
  const newer = await open({1: applied(sentRevisions(revision(5, 'resume', resumeBody()), revision(4, 'cover_letter', {letter: 'Newer'})))});
  for (const [kind, id] of [['resume', 2], ['letter', 3]]) {
    const line = newer.$(`#preparation-${kind}-sent`);
    assert.equal(line.textContent, 'Sent with your application on on 2026-02-03: View PDF · Download');
    assert.deepEqual(byTag(line, 'a').map(link => [link.textContent, link.href, link.target, link.rel]),
      [['View PDF', `/api/materials/${id}/preview`, '_blank', 'noopener noreferrer'],
        ['Download', `/api/materials/${id}/download`, '_blank', 'noopener noreferrer']]);
  }
  // A kind that was not sent, and a job that was not applied for, have no line.
  const onlyResume = await open({1: applied(revisions().map(entry => ({...entry, at_submission: entry.id === 2})))});
  assert.equal(onlyResume.$('#preparation-letter-sent').hidden, true);
  const nothing = await open({1: packet()});
  for (const kind of ['resume', 'letter']) {
    assert.deepEqual([nothing.$(`#preparation-${kind}-sent`).hidden, nothing.$(`#preparation-${kind}-sent`).textContent], [true, '']);
  }
  // Another job takes the line away, also when it cannot be read.
  await newer.context.openPreparation(2);
  assert.deepEqual([newer.$('#preparation-resume-sent').hidden, newer.$('#preparation-resume-sent').textContent], [true, '']);
});

const answered = (id, question, answer) => revision(id, 'answer', {answer}, {question, resume_revision_id: 2});

test('earlier questions are listed once each, newest first, and open one at a time with "Copy text"', async () => {
  const list = [answered(8, 'Why us?', 'Newest.'), answered(7, 'Notice?', 'Two weeks.'), answered(6, 'Why us?', 'Old why.'),
    answered(5, 'Salary?', 'Open.'), answered(4, 'Notice?', 'One month.'), ...revisions()];
  const packets = {1: packet({revisions: list})};
  const {$, context, selected} = await open(packets);
  const box = $('#preparation-answer-earlier');
  const rows = () => byTag(box, 'button').filter(node => node.className.includes('preparation-earlier'));
  const state = () => rows().map(row => row.attributes['aria-expanded']);
  const texts = () => walk(box).filter(node => node.id?.startsWith('preparation-earlier-'));
  assert.equal(box.hidden, false);
  // The shared button style keeps one line; a long question has to wrap.
  assert.equal(declared('.preparation-workspace .preparation-earlier', 'white-space'), 'normal');
  assert.equal(box.parent.id, 'preparation-pane-ask');
  assert.equal(box.parent.children[box.parent.children.indexOf(box) - 1], $('#preparation-answer-latest'));
  assert.equal(byTag(box, 'h4')[0].textContent, 'Earlier questions');
  assert.deepEqual(rows().map(row => row.textContent), ['Notice?at 2026-01-07', 'Salary?at 2026-01-05']);
  assert.deepEqual(rows().map(row => row.attributes['aria-controls']), texts().map(node => node.id));
  assert.doesNotMatch(box.textContent, /Old why|One month/);
  assert.deepEqual([state(), texts().map(node => node.hidden)], [['false', 'false'], [true, true]]);
  await rows()[0].click();
  assert.deepEqual([state(), texts().map(node => node.hidden)], [['true', 'false'], [false, true]]);
  await byText(texts()[0], 'button', 'Copy text').click();
  await rows()[1].click();
  assert.deepEqual([state(), texts().map(node => node.hidden)], [['false', 'true'], [true, false]]);
  // Open through the refresh that a new question brings.
  packets[1] = packet({revisions: [answered(9, 'Start date?', 'May.'), ...list]});
  await context.loadPreparation();
  assert.deepEqual(rows().map(row => row.textContent.split('at ')[0]), ['Why us?', 'Notice?', 'Salary?']);
  assert.deepEqual(state(), ['false', 'false', 'true']);
  await rows()[2].click();
  assert.deepEqual(state(), ['false', 'false', 'false']);
  assert.deepEqual(selected(), ['Form answers']);

  const one = await open({1: packet({revisions: [answered(8, 'Why us?', 'Newest.'), answered(6, 'Why us?', 'Old why.')]})});
  assert.deepEqual([one.$('#preparation-answer-earlier').hidden, one.$('#preparation-answer-earlier').textContent], [true, '']);
});

test('the latest answer has its date, its résumé version and whether it left with the application', async () => {
  for (const [at_submission, words] of [[false, 'Draft / not captured at submission'], [true, 'Available when you confirmed submission (upload not verified)']]) {
    const {$} = await open({1: packet({revisions: [{...answered(8, 'Why us?', 'Newest.'), at_submission}, ...revisions()]})});
    assert.ok($('#preparation-answer-latest').textContent.includes(`at 2026-01-08 · ${words} · based on resume version 2`), words);
  }
});

test('fact-check notes stand under the text of the current résumé and letter, only when there are any', async () => {
  const noted = [revision(3, 'cover_letter', {letter: 'Dear team', assessment: {audit_notes: ['The date is approximate', 'Check the title']}}),
    revision(2, 'resume', resumeBody())];
  const {$} = await open({1: packet({revisions: noted})});
  for (const [kind, text, notes] of [['resume', 'Backend developer', 'One claim softened'], ['letter', 'Dear team', 'The date is approximate\nCheck the title']]) {
    const box = $(`#preparation-${kind}-text`), head = byTag(box, 'h4')[0], at = box.children.indexOf(head);
    assert.equal(head.textContent, 'Fact-check notes (not on the PDF)');
    assert.match(box.children[at - 1].textContent, new RegExp(text));
    assert.equal(box.children[at + 1].textContent, notes);
  }
  const clean = await open({1: packet({revisions: [revision(3, 'cover_letter', {letter: 'Dear team'}),
    revision(2, 'resume', {...resumeBody(), assessment: {...resumeBody().assessment, audit_notes: []}})]})});
  for (const kind of ['resume', 'letter']) assert.doesNotMatch(clean.$(`#preparation-${kind}-text`).textContent, /Fact-check/);
});

test('a stored letter does not show the fact-check notes it holds from its résumé', async () => {
  const resume = (id, notes) => revision(id, 'resume', {...resumeBody(), assessment: {...resumeBody().assessment, audit_notes: notes}});
  const noted = notes => revision(3, 'cover_letter', {letter: 'Dear team', assessment: {audit_notes: notes}}, {...pdf(3), resume_revision_id: 2});
  for (const [notes, shown] of [[['One claim softened'], false], [['Check the title'], true], [['One claim softened', 'Check the title'], true]]) {
    const {$} = await open({1: packet({revisions: [noted(notes), resume(2, ['One claim softened'])]})});
    const text = $('#preparation-letter-text').textContent;
    assert.equal(text.includes('Fact-check notes'), shown, notes.join());
    assert.equal(text.includes(notes.join('\n')), shown, notes.join());
    assert.match($('#preparation-resume-text').textContent, /One claim softened/);
  }
  // The résumé the letter is based on counts, not the newest one.
  const {$} = await open({1: packet({revisions: [resume(4, ['A newer note']), noted(['One claim softened']), resume(2, ['One claim softened'])]})});
  assert.doesNotMatch($('#preparation-letter-text').textContent, /Fact-check/);
});

test('"Replace the job description" shows the stored text, and Save then stores what the box holds', async () => {
  const stored = 'Build and run the reading service for learners. '.repeat(3).trim();
  const typed = 'Teach and run the writing service for everyone. '.repeat(3).trim();
  const sent = [];
  const packets = {1: packet({job: {...packet().job, description: stored}}), 2: packet({job_id: 2, job: {...packet().job, description: stored}})};
  const {$, context} = await open(packets);
  const api = context.api;
  context.api = async (path, options) => { if (options) sent.push(JSON.parse(options.body).description); return api(path, options); };
  const link = () => $('#preparation-replace'), box = () => $('#preparation-description-field');
  assert.deepEqual([link().hidden, link().textContent, box().hidden], [false, 'Replace the job description', true]);
  $('#preparation-description').value = 'An older draft';
  await link().click();
  assert.deepEqual([link().hidden, box().hidden, $('#preparation-description').value, $('#preparation-description').focused],
    [true, false, stored, true]);
  assert.match(box().textContent, /at least 80 characters/);
  assert.doesNotMatch(box().textContent, /missing or too short/);
  $('#preparation-description').value = typed;
  await context.loadPreparation();
  assert.equal(box().hidden, false, 'still open after a refresh');
  // Another job starts closed; back again, the box and the typed text are there.
  await context.openPreparation(2);
  assert.deepEqual([link().hidden, box().hidden], [false, true]);
  await context.openPreparation(1);
  assert.deepEqual([box().hidden, $('#preparation-description').value], [false, typed]);
  packets.fail = 'Paste a complete job description.';
  await $('#preparation-save').click();
  assert.equal(box().hidden, false, 'a refused save keeps the box');
  delete packets.fail;
  packets[1] = packet({job: {...packet().job, description: typed}});
  await $('#preparation-save').click();
  assert.deepEqual(sent, [typed, typed]);
  assert.deepEqual([link().hidden, box().hidden], [false, true]);

  const short = await open({1: packet()});
  assert.equal(short.$('#preparation-replace').hidden, true, 'a short text already has its box');
});

test('the selected tab and typed text survive the refresh, and another job starts on the first tab', async () => {
  const running = {id: 10, kind: 'answer', status: 'running'};
  const second = packet({job_id: 2, context: 'Second job'});
  const {$, context, timers, tab, selected} = await open({1: packet({tasks: [running, done()]}), 2: second});
  await tab('Job details').click();
  const typed = {'#preparation-description': 'Typed description', '#preparation-context': 'Typed facts',
    '#preparation-company-domain': 'example.org', '#preparation-question': 'Typed question', '#preparation-words': '90'};
  for (const [id, value] of Object.entries(typed)) $(id).value = value;
  assert.equal(timers.length, 1);
  await timers.at(-1)();
  assert.equal(timers.length, 2);
  assert.deepEqual(selected(), ['Job details']);
  assert.equal($('#preparation-pane-posting').hidden, false);
  for (const [id, value] of Object.entries(typed)) assert.equal($(id).value, value, id);
  await context.openPreparation(2);
  assert.deepEqual(selected(), ['Form answers']);
  assert.equal($('#preparation-pane-posting').hidden, true);
  assert.equal($('#preparation-context').value, 'Second job');
});

test('another job starts with its newest version and shows nothing of the job before it', async () => {
  const {$, context, tabs} = await open({1: packet(), 2: packet({job_id: 2})});
  await textLink($, 'resume').click();
  await context.openPreparation(2);
  assert.equal($('#preparation-resume-text').hidden, true);
  assert.match($('#preparation-resume-text').textContent, /Backend developer/);
  assert.doesNotMatch($('#preparation-resume-text').textContent, /First draft/);
  // Job 3 cannot be read.
  await context.openPreparation(3);
  for (const id of ['#preparation-pane-answers', '#preparation-pane-company', '#preparation-pane-outreach', '#preparation-resume-text', '#preparation-letter-text']) assert.equal($(id).textContent, '', id);
  assert.equal(tabs[0].textContent, 'Form answers');
  assert.equal($('#preparation-resume-fit').hidden, true);
});

test('inside a job in Matches the same window works, and keeps its tab when the job is drawn again', async () => {
  const {$, root, context, tab, selected} = await open({1: packet(), 2: packet({job_id: 2})});
  const jobPane = () => { const pane = new Node('article'); pane.id = 'jobs-detail'; root.append(pane); return pane; };
  $('#preparation-dialog').open = false;
  const first = jobPane();
  context.mountPreparation(2, first);
  await new Promise(setImmediate);
  assert.ok(walk(first).includes($('#preparation-workspace')));
  assert.equal($('#preparation-title').textContent, 'Acme Learning · Backend Developer');
  await tab('Outreach').click();
  await textLink($, 'letter').click();
  first.id = '';
  const again = jobPane();
  context.mountPreparation(2, again);
  assert.ok(walk(again).includes($('#preparation-workspace')));
  assert.deepEqual(selected(), ['Outreach']);
  assert.equal($('#preparation-letter-text').hidden, false);
});

test('"Check visa support" opens the Job details tab with the cursor in the company domain', async () => {
  const {$, selected} = await open({1: packet({offer_company_domain: true})});
  assert.equal($('#preparation-check-website').hidden, false);
  await $('#preparation-check-website').click();
  assert.deepEqual(selected(), ['Job details']);
  assert.equal($('#preparation-company-domain').focused, true);
});

const textLink = ($, kind) => byText($(`#preparation-${kind}-latest`), 'button', 'Read the text');

test('"Read the text" opens and closes the current version inside its own card', async () => {
  const {$, selected} = await open({1: packet()});
  for (const [kind, words, other] of [['resume', 'Backend developer', 'letter'], ['letter', 'Dear team', 'resume']]) {
    const shown = $(`#preparation-${kind}-text`), link = textLink($, kind);
    assert.equal(shown.parent, $(`#preparation-${kind}-latest`).parent.parent, 'in the same card');
    assert.equal(link.attributes['aria-controls'], shown.id);
    assert.deepEqual([shown.hidden, link.attributes['aria-expanded']], [true, 'false']);
    await link.click();
    assert.deepEqual([shown.hidden, link.attributes['aria-expanded']], [false, 'true']);
    assert.ok(shown.textContent.includes(words), words);
    assert.equal($(`#preparation-${other}-text`).hidden, true);
    await link.click();
    assert.deepEqual([shown.hidden, link.attributes['aria-expanded']], [true, 'false']);
  }
  assert.deepEqual(selected(), ['Form answers']);
});

test('the text of a card holds "Copy text" for the letter and the review button until it is reviewed', async () => {
  const reviewed = revisions();
  reviewed[1].reviewed_at = '2026-02-01';
  const {$} = await open({1: packet({revisions: reviewed})});
  const letter = $('#preparation-letter-text'), resume = $('#preparation-resume-text');
  for (const text of ['at 2026-01-03 · Draft / not captured at submission', 'Dear team']) assert.ok(letter.textContent.includes(text), text);
  assert.ok(byText(letter, 'button', 'Copy text'));
  const review = byText(letter, 'button', 'I reviewed the content and PDF layout');
  assert.equal(review.parent, byText(letter, 'button', 'Copy text').parent);
  assert.equal(review.parent.className, 'preparation-actions', 'one row, with its gap');
  assert.equal(byText(resume, 'button', 'Copy text'), undefined);
  assert.ok(resume.textContent.includes('Marked reviewed by you · at 2026-02-01'));
  assert.equal(byTag(resume, 'button').some(node => node.textContent.startsWith('I reviewed')), false);
  // The fit assessment is not part of the text.
  assert.doesNotMatch(resume.textContent, /Strengths|Moved APIs up/);
});

test('an opened text stays open through the refresh and the review, and a new version starts closed', async () => {
  const packets = {1: packet()};
  const {$, context} = await open(packets);
  await textLink($, 'resume').click();
  const link = textLink($, 'resume');
  await context.loadPreparation();
  assert.equal(textLink($, 'resume'), link, 'an unchanged version keeps its button, and so the keyboard focus');
  const reviewed = revisions();
  reviewed[1].reviewed_at = '2026-02-01';
  packets[1] = packet({revisions: reviewed});
  await context.loadPreparation();
  assert.equal($('#preparation-resume-text').hidden, false);
  assert.equal(textLink($, 'resume').attributes['aria-expanded'], 'true');
  packets[1] = packet({revisions: [revision(4, 'resume', resumeBody([], 'Newer résumé')), ...reviewed]});
  await context.loadPreparation();
  assert.equal($('#preparation-resume-text').hidden, true);
  assert.ok($('#preparation-resume-text').textContent.includes('Newer résumé'));
});

test('the résumé card shows the fit and at most the first three gaps', async () => {
  for (const [gaps, line] of [[[], 'Fit 78/100'], [['Kafka', 'Kubernetes'], 'Fit 78/100 · Gaps: Kafka, Kubernetes'],
    [['Go', 'Kafka', 'Kubernetes', 'Rust', 'Scala'], 'Fit 78/100 · Gaps: Go, Kafka, Kubernetes']]) {
    const {$} = await open({1: packet({revisions: [revision(2, 'resume', resumeBody(gaps))]})});
    assert.equal($('#preparation-resume-fit').hidden, false);
    assert.equal($('#preparation-resume-fit').textContent, line);
  }
  const none = await open({1: empty()});
  assert.equal(none.$('#preparation-resume-fit').hidden, true);
});

test('"View PDF" and "Download" are two links that open safely in a new tab', async () => {
  const {$} = await open({1: packet()});
  const links = (node, names) => assert.deepEqual(byTag(node, 'a').map(link => [link.textContent, link.href, link.target, link.rel]),
    names.map(([name, href]) => [name, href, '_blank', 'noopener noreferrer']));
  for (const [id, number] of [['#preparation-resume-latest', 2], ['#preparation-letter-latest', 3]]) {
    links($(id), [['View PDF', `/api/materials/${number}/preview`], ['Download', `/api/materials/${number}/download`]]);
    assert.equal($(id).parent.className, 'preparation-actions', 'a row with a gap');
  }
});

test('an empty tab says why', async () => {
  const notYet = 'Nothing yet. Prepare this job first.';
  const bare = await open({1: empty()});
  for (const id of ['#preparation-pane-answers', '#preparation-pane-company', '#preparation-pane-outreach']) assert.equal(bare.$(id).textContent, notYet, id);
  assert.equal(bare.tabs[0].textContent, 'Form answers');

  const noWebsite = await open({1: packet({tasks: [done({research: {facts: [], support: null}})]})});
  assert.equal(noWebsite.$('#preparation-pane-company').textContent, 'No company website is known for this job. Add its domain in the Job details tab, then prepare again.');
  const noSupport = await open({1: packet({tasks: [done({research: {domain: 'example.com', facts: []}})]})});
  assert.equal(noSupport.$('#preparation-pane-company').textContent, 'No verified visa or relocation support found on the checked company pages.');
});

test('the current attempt is on top with its error open and its retry, and the earlier ones are not shown', async () => {
  const {$, root} = await open({1: packet({tasks: [done(), failed(8, 'Timed out'), failed(7, 'No network')]})});
  const error = walk($('#preparation-tasks')).find(node => node.className === 'error' && node.textContent === 'Timed out');
  assert.equal(error.parent.className, 'preparation-task');
  assert.ok(byText($('#preparation-tasks'), 'button', 'Retry resume'));
  assert.doesNotMatch(root.textContent, /No network/);
});

test('the sentences that point to the tab name "Job details"', async () => {
  const {$} = await open({1: packet({tasks: [done(), {id: 8, kind: 'resume', status: 'needs_info', result: {questions: ['Start date?']}}]})});
  assert.ok($('#preparation-packet').textContent.includes('Use the Job details tab to supply the description or role information.'));
  assert.ok($('#preparation-tasks').textContent.includes('Add your factual answer in the Job details tab, save, and retry the requested action.'));
});

test('the tab row holds five tabs, nothing of History is left, and an old pick of it shows the first tab', async () => {
  const {$, context, tabs, selected} = await open({1: packet()});
  assert.deepEqual(tabs.map(node => node.id), ['answers', 'ask', 'company', 'outreach', 'posting'].map(id => 'preparation-tab-' + id));
  assert.doesNotMatch(markup + source, /preparation-(tab-history|pane-history|history|task-history)/);
  context.showPreparationTab('posting');
  assert.deepEqual(selected(), ['Job details']);
  context.showPreparationTab('history');
  assert.deepEqual(selected(), ['Form answers']);
  assert.equal($('#preparation-pane-answers').hidden, false);
});

test('the description box shows only for a missing or too short text, and hidden it saves the stored one', async () => {
  const long = 'Build and run the reading service for learners. '.repeat(3).trim();
  for (const [description, shown] of [[undefined, true], ['', true], ['x'.repeat(79), true], ['  ' + 'x'.repeat(79) + '  ', true],
    ['😀'.repeat(79), true], ['x'.repeat(80), false], [long, false]]) {
    const {$} = await open({1: packet({job: {...packet().job, description}})});
    assert.equal($('#preparation-description-field').hidden, !shown, String(description));
    assert.ok(walk($('#preparation-description-field')).includes($('#preparation-description')));
    assert.match($('#preparation-description-field').textContent, /missing or too short to use.*at least 80 characters/);
  }
  const sent = [];
  const packets = {1: packet({job: {...packet().job, description: long}})};
  const {$, context} = await open(packets);
  const api = context.api;
  context.api = async (path, options) => { if (options) sent.push(JSON.parse(options.body)); return api(path, options); };
  // An older draft, left in the box, must not come back over the stored text.
  $('#preparation-description').value = 'An older draft';
  $('#preparation-context').value = 'I can start in May.';
  await $('#preparation-save').click();
  assert.deepEqual(sent, [{description: long, context: 'I can start in May.'}]);
});

/** Splits a selector list at its own commas, not at those inside :is() or :has(). */
function parts(selectors) {
  const found = [''];
  let depth = 0;
  for (const letter of selectors) {
    if (letter === '(') depth++;
    if (letter === ')') depth--;
    if (letter === ',' && !depth) found.push('');
    else found[found.length - 1] += letter;
  }
  return found;
}
const rules = [...css.replace(/\/\*[\s\S]*?\*\//g, '').matchAll(/([^{}]+)\{([^{}]*)\}/g)]
  .map(([, selector, body]) => [selector.trim(), body.split(';').filter(Boolean).map(line => line.split(':').map(part => part.trim()))]);
const declared = (selector, property) => rules.filter(([found]) => parts(found).includes(selector))
  .flatMap(([, body]) => body.filter(([name]) => name === property).map(([, value]) => value)).at(-1);

test('the window keeps to four distances, five text sizes and three weights', () => {
  assert.match(css, /--gap-label:6px;--gap-field:16px;--gap-actions:20px;--gap-section:24px;/);
  const own = rules.filter(([selector]) => parts(selector).every(part => part.includes('preparation')));
  assert.ok(own.length > 30);
  for (const [selector, body] of own) {
    for (const [name, value] of body) {
      if (name === 'font-size') assert.ok(['12px', '13px', '14px', '16px', '20px'].includes(value), `${selector}: ${value}`);
      if (name === 'font-weight') assert.ok(['400', '500', '650'].includes(value), `${selector}: ${value}`);
      if (name.startsWith('margin')) assert.match(value, /^(0|var\(--gap-(label|field|actions|section)\))( (0|var\(--gap-(label|field|actions|section)\)))*$/, selector);
    }
  }
  assert.equal(declared('.preparation-workspace h2', 'font-size'), '20px');
  assert.equal(declared('.preparation-workspace h3', 'font-size'), '16px');
  assert.equal(declared('.preparation-workspace label', 'gap'), 'var(--gap-label)');
  assert.equal(declared('.preparation-section', 'border-top'), '1px solid var(--border)');
  assert.equal(declared('.preparation-actions', 'gap'), '8px');
  // Without :where() the quote's own margin would beat the distance from the block above it.
  assert.equal(declared(':where(.preparation-workspace) blockquote', 'margin'), '0');
});

test('a long search word breaks in the LinkedIn window and the link keeps its size', () => {
  assert.equal(declared('.linkedin-list li>span', 'min-width'), '0');
  assert.equal(declared('.linkedin-list li>span', 'overflow-wrap'), 'anywhere');
  assert.equal(declared('.linkedin-list li>a', 'flex'), 'none');
});

const asked = (inputs = {notice: 'Notice period?', salary: 'Salary?'}) => ({id: 9, kind: 'packet', status: 'needs_info',
  result: {input_questions: inputs, claim_questions: [{key: 'claim:a', claim: 'Built a queue'}]}});
const asks = (extra = {}) => packet({tasks: [asked()], ...extra});
const controls = $ => [...byTag($('#preparation-answers-form'), 'input'), ...byTag($('#preparation-answers-form'), 'select')];
const values = $ => controls($).map(node => node.value);
const fill = ($, ...typed) => controls($).forEach((node, index) => { node.value = typed[index]; });

test('typed answers and the claim choice come back, for their own job only', async () => {
  const running = {id: 10, kind: 'resume', status: 'running'};
  const packets = {1: asks(), 2: asks({job_id: 2})};
  const {$, context} = await open(packets);
  fill($, 'Two weeks', 'Open', 'drop');
  // A task takes the form away, and it comes back filled.
  packets[1].tasks.unshift(running);
  await context.loadPreparation();
  assert.deepEqual(byTag($('#preparation-packet'), 'form'), []);
  packets[1].tasks[0] = {...running, status: 'done'};
  await context.loadPreparation();
  assert.deepEqual(values($), ['Two weeks', 'Open', 'drop']);
  await context.openPreparation(2);
  assert.deepEqual(values($), ['', '', '']);
  await context.openPreparation(1);
  assert.deepEqual(values($), ['Two weeks', 'Open', 'drop']);
  // A question that is gone gives its value to no other one.
  packets[1] = packet({tasks: [asked({salary: 'Salary?'})]});
  await context.loadPreparation();
  assert.deepEqual(values($), ['Open', 'drop']);
  // Asked again, it has its value again.
  packets[1] = asks();
  await context.loadPreparation();
  assert.deepEqual(values($), ['Two weeks', 'Open', 'drop']);
});

test('a saved answer is not put back over the saved one, and a failed save keeps what was typed', async () => {
  const packets = {1: asks()};
  const {$, context} = await open(packets);
  fill($, 'Two weeks', '', 'drop');
  packets.fail = 'No network';
  await $('#preparation-answers-form').fire('submit');
  assert.deepEqual(values($), ['Two weeks', '', 'drop']);
  delete packets.fail;
  await $('#preparation-answers-form').fire('submit');
  // The server now holds both, so neither is asked. Later both are asked again.
  packets[1] = asks({inputs: {notice: 'Two weeks'}, decided_claims: ['claim:a']});
  await context.loadPreparation();
  assert.deepEqual(values($), ['']);
  packets[1] = asks();
  await context.loadPreparation();
  assert.deepEqual(values($), ['', '', '']);
});

test('an error from a button further down is brought into view', async () => {
  const packets = {1: asks({tasks: [failed(10, 'Stopped'), asked()]})};
  const {$, root} = await open(packets);
  const error = $('#preparation-error');
  assert.equal(error.scrolled, undefined, 'opening does not scroll');
  packets.fail = 'The tool is not signed in.';
  const button = start => byTag(root, 'button').find(node => node.textContent.startsWith(start));
  const actions = {save: () => $('#preparation-save').click(), generate: () => $('#preparation-answer').click(),
    prepare: () => $('#preparation-kit').click(), retry: () => button('Retry').click(), review: () => button('I reviewed').click(),
    answers: () => $('#preparation-answers-form').fire('submit')};
  for (const [name, act] of Object.entries(actions)) {
    error.scrolled = undefined;
    await act();
    assert.deepEqual([error.hidden, error.textContent, error.scrolled], [false, packets.fail, 'nearest'], name);
  }
});

test('a save that ends on a rebuilt form empties it at once, and only what was sent', async () => {
  let finish;
  const packets = {1: asks(), hold: new Promise(resolve => { finish = resolve; })};
  const {$, context} = await open(packets);
  fill($, 'Two weeks', '', 'keep');
  const saving = $('#preparation-answers-form').fire('submit');
  const more = asked();
  more.result.questions = ['Anything else?'];
  packets[1] = packet({tasks: [more]});
  await context.loadPreparation();
  controls($)[1].value = 'Typed after the send';
  delete packets[1]; // The read after the save fails, so only the save itself can empty the form.
  finish();
  await saving;
  assert.deepEqual(values($), ['', 'Typed after the send', '']);
});

test('a decision for a claim that is not asked at the moment is forgotten too', async () => {
  const unclaimed = asked();
  delete unclaimed.result.claim_questions;
  const packets = {1: asks()};
  const {$, context} = await open(packets);
  fill($, '', '', 'drop');
  for (const next of [packet({tasks: [unclaimed]}), packet({tasks: [unclaimed], decided_claims: ['claim:a']}), asks()]) {
    packets[1] = next;
    await context.loadPreparation();
  }
  assert.deepEqual(values($), ['', '', '']);
});
