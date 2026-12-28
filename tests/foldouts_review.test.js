// Independent review of actions and asynchronous updates after removing fold-outs.
const assert = require('node:assert/strict');
const {readFileSync, readdirSync} = require('node:fs');
const {join} = require('node:path');
const {test} = require('node:test');
const {createContext, runInContext} = require('node:vm');

const read = name => readFileSync(join(__dirname, '../src/next_chapter/web/static', name), 'utf8');
const settle = () => new Promise(resolve => setImmediate(resolve));
const deferred = () => {
  let resolve, reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return {promise, resolve, reject};
};

class ReviewNode {
  constructor(tag = 'div', className = '', text) {
    Object.assign(this, {tag, className, children: [], dataset: {}, attributes: {}, listeners: {}, hidden: false, value: ''});
    if (text !== undefined) this.textContent = text;
  }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.children = nodes; }
  get childElementCount() { return this.children.filter(node => node instanceof ReviewNode).length; }
  set textContent(text) { this.children = [String(text)]; }
  get textContent() { return this.children.map(node => node instanceof ReviewNode ? node.textContent : String(node)).join(''); }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  addEventListener(name, fn) { (this.listeners[name] ||= []).push(fn); }
  async fire(name = 'click') { for (const fn of this.listeners[name] || []) await fn(); await settle(); }
  get classList() {
    return {toggle: (name, on) => {
      const classes = new Set(this.className.split(' ').filter(Boolean));
      if (on) classes.add(name); else classes.delete(name);
      this.className = [...classes].join(' ');
    }};
  }
  focus() { this.focused = true; }
  select() { this.selected = true; }
}
const element = (...args) => new ReviewNode(...args);
const walk = root => [root, ...root.children.filter(node => node instanceof ReviewNode).flatMap(walk)];
const classes = (root, name) => walk(root).filter(node => node.className.split(' ').includes(name));
const role = (root, name) => walk(root).filter(node => node.attributes.role === name);
const button = (root, name) => walk(root).find(node => node.tag === 'button' && node.textContent === name);
function nodes() {
  const all = new Map();
  return selector => {
    if (!all.has(selector)) all.set(selector, element());
    return all.get(selector);
  };
}
const packBody = extra => ({material_ids: [], likely_questions: ['Why this role?'], questions_to_ask: ['How does the team work?'],
  stories: [{title: 'A story', situation: 'S', task: 'T', action: 'A', result: 'R', evidence: []}],
  gaps: [], claims: [], company_facts: [], ...extra});
const pack = (id, extra) => ({id, round_key: id + 100, round_name: 'Round ' + id,
  status: 'ready', error: '', reviewed_at: '', body: packBody(), ...extra});

function workflow(answer) {
  const $ = nodes(), timers = new Map(), posts = [], copied = [], confirmations = [];
  let timerId = 0;
  $('#view-dashboard').hidden = true;
  const dialog = $('#interview-pack-dialog');
  dialog.showModal = () => { dialog.open = true; };
  dialog.close = () => { dialog.open = false; return dialog.fire('close'); };
  const context = createContext({$, element, URL, state: {rows: [{id: 1, company: 'Example One'}, {id: 2, company: 'Example Two'}]},
    activities: [], Option: function(text, value) { return Object.assign(element('option', '', text), {value}); },
    formatDate: value => value,
    api: async (path, options) => {
      if (options) {
        const data = JSON.parse(options.body); posts.push([path, data]);
        return await answer.post?.(path, data) || {};
      }
      if (path.endsWith('/due')) return structuredClone(answer.due || []);
      const value = answer.get ? await answer.get(path) : answer.packs;
      return structuredClone(value);
    },
    errorAt: (selector, text) => { $(selector).textContent = text; $(selector).hidden = !text; },
    document: {addEventListener() {}},
    window: {addEventListener() {}, confirm: text => { confirmations.push(text); return answer.confirm !== false; }},
    setTimeout: (fn, delay) => { timers.set(++timerId, {fn, delay}); return timerId; },
    clearTimeout: id => timers.delete(id),
    navigator: {clipboard: {writeText: async text => { if (answer.clipboardError) throw Error('Clipboard unavailable'); copied.push(text); }}},
    toast() {}, loadApplications: async () => {},
  });
  runInContext(read('workspace.js').match(/^function isSafeLink.*$/m)[0] + '\n' + read('application-workflow.js'), context);
  return {$, context, posts, copied, confirmations, timers, dialog, target: $('#interview-packs'),
    rounds: () => classes($('#interview-packs'), 'pack-round'),
    picked: () => classes($('#interview-packs'), 'pack-round').filter(node => node.attributes['aria-pressed'] === 'true').map(node => node.dataset.pack),
    tab: label => role($('#interview-packs'), 'tab').find(node => node.textContent.startsWith(label)),
    shown: () => role($('#interview-packs'), 'tabpanel').filter(node => !node.hidden),
    refresh: async () => {
      const entry = [...timers.entries()].find(([, value]) => value.delay === 3000);
      assert.ok(entry, 'a three-second pack refresh was scheduled');
      timers.delete(entry[0]); await entry[1].fn();
    }};
}

test('review: marking a pack reviewed preserves the round and tab and removes only that action', async () => {
  const answer = {packs: [pack(2, {status: 'running', body: null}), pack(1)]};
  answer.post = path => { assert.equal(path, '/api/interview-packs/1/review'); answer.packs[1].reviewed_at = '2000-01-01'; };
  const app = workflow(answer);
  await app.context.openInterviewPacks(1, 1);
  await app.tab('Claims').fire();
  await button(app.target, 'Mark reviewed').fire();
  assert.deepEqual(app.picked(), ['1']);
  assert.equal(app.shown()[0].id, 'pack-pane-claims');
  assert.equal(button(app.target, 'Mark reviewed'), undefined);
  assert.ok(button(app.target, 'Replace pack'));
  assert.equal(app.shown()[0].textContent, '');
  assert.match(app.target.textContent, /No materials were recorded at submission\./);
});

for (const action of ['Replace pack', 'Retry pack']) {
  test('review: ' + action + ' uses the recorded round key and keeps the picked tab through completion', async () => {
    const answer = {packs: [pack(3), pack(1, action === 'Retry pack' ? {status: 'failed', error: 'Try again', body: null} : {})]};
    answer.post = (path, data) => {
      assert.equal(path, '/api/applications/1/interview-packs');
      assert.equal(data.round_id, 101);
      assert.equal(data.replace, action === 'Replace pack');
      answer.packs[1] = {...answer.packs[1], status: 'queued', error: ''};
      return {id: 1};
    };
    const app = workflow(answer);
    await app.context.openInterviewPacks(1, 1);
    if (app.tab('Claims')) await app.tab('Claims').fire();
    await button(app.target, action).fire();
    assert.deepEqual(app.picked(), ['1']);
    assert.equal(button(app.target, action), undefined);
    assert.equal(app.confirmations.length, action === 'Replace pack' ? 1 : 0);
    answer.packs[1] = pack(1);
    await app.refresh();
    assert.deepEqual(app.picked(), ['1']);
    assert.equal(app.shown()[0].id, action === 'Replace pack' ? 'pack-pane-claims' : 'pack-pane-questions');
  });
}

test('review: cancelling replacement sends nothing and keeps the card', async () => {
  const app = workflow({packs: [pack(1)], confirm: false});
  await app.context.openInterviewPacks(1);
  const card = app.target.children[1];
  await button(app.target, 'Replace pack').fire();
  assert.equal(app.posts.length, 0);
  assert.equal(app.target.children[1], card);
});

test('review: Prepare selects a newly added round and retains it when the queued pack becomes ready', async () => {
  const answer = {packs: [pack(1)]};
  answer.post = (_, data) => {
    assert.equal(data.round_id, 205);
    answer.packs.unshift(pack(5, {round_key: 205, status: 'queued', body: null}));
    return {id: 5};
  };
  const app = workflow(answer);
  await app.context.openInterviewPacks(1);
  app.$('#interview-pack-round').value = '205';
  await app.$('#generate-interview-pack').fire();
  assert.deepEqual(app.picked(), ['5']);
  answer.packs[0] = pack(5);
  await app.refresh();
  assert.deepEqual(app.picked(), ['5']);
  assert.equal(app.shown()[0].id, 'pack-pane-questions');
});

test('review: closing then opening another application resets the signature and tab even for identical answers', async () => {
  const app = workflow({packs: [pack(2), pack(1)]});
  await app.context.openInterviewPacks(1, 1);
  await app.tab('Claims').fire();
  const oldCard = app.target.children[1];
  await app.dialog.close();
  await app.context.openInterviewPacks(2, 2);
  assert.deepEqual(app.picked(), ['2']);
  assert.equal(app.shown()[0].id, 'pack-pane-questions');
  assert.notEqual(app.target.children[1], oldCard);
  assert.equal(app.$('#interview-pack-title').textContent, 'Interview prep · Example Two');
});

test('review: a response for an old application cannot replace the reopened application', async () => {
  const pending = deferred();
  const app = workflow({get: path => path.includes('/1/') ? pending.promise : [pack(2)]});
  const first = app.context.openInterviewPacks(1, 1);
  await app.dialog.close();
  await app.context.openInterviewPacks(2, 2);
  pending.resolve([pack(1)]);
  await first;
  assert.deepEqual(app.picked(), ['2']);
  assert.equal(app.rounds().length, 1);
});

test('review: a vanished picked round falls back to the first and an empty answer has no stale card', async () => {
  const answer = {packs: [pack(2, {status: 'running', body: null}), pack(1)]};
  const app = workflow(answer);
  await app.context.openInterviewPacks(1, 1);
  answer.packs.pop();
  await app.refresh();
  assert.deepEqual(app.picked(), ['2']);
  answer.packs = [];
  await app.refresh();
  assert.deepEqual(app.picked(), []);
  assert.equal(app.target.textContent, 'Prepare for a round to see its study pack.');
});

for (const [tabName, field, entries] of [
  ['Gaps', 'gaps', [{question: 'A gap?', answer: 'Explain it', evidence: []}]],
  ['Company sources', 'company_facts', [{quote: 'Example fact', url: 'https://example.com'}]],
]) {
  test('review: removing the selected ' + tabName + ' on refresh leaves exactly Questions visible', async () => {
    const answer = {packs: [pack(1, {status: 'running', body: packBody({[field]: entries})})]};
    const app = workflow(answer);
    await app.context.openInterviewPacks(1);
    await app.tab(tabName).fire();
    answer.packs[0].body[field] = [];
    await app.refresh();
    assert.equal(app.tab(tabName), undefined);
    assert.equal(app.shown().length, 1);
    assert.equal(app.shown()[0].id, 'pack-pane-questions');
    assert.equal(role(app.target, 'tab').filter(node => node.attributes['aria-selected'] === 'true').length, 1);
  });
}

test('review: a round chosen while its refresh is pending stays chosen when that response arrives', async () => {
  const pending = deferred();
  const answer = {packs: [pack(2, {status: 'running', body: null}), pack(1)]};
  const app = workflow(answer);
  await app.context.openInterviewPacks(1, 2);
  answer.get = () => pending.promise;
  const refresh = app.refresh();
  await app.rounds()[1].fire();
  await app.tab('STAR stories').fire();
  pending.resolve([pack(2), pack(1)]);
  await refresh;
  assert.deepEqual(app.picked(), ['1']);
  assert.equal(app.shown()[0].id, 'pack-pane-stories');
});

test('review: review and generation failures leave their actions available with the error visible', async () => {
  const answer = {packs: [pack(1)], post: () => { throw Error('Example failure'); }};
  const app = workflow(answer);
  await app.context.openInterviewPacks(1);
  await button(app.target, 'Mark reviewed').fire();
  assert.equal(app.$('#interview-pack-error').hidden, false);
  assert.equal(app.$('#interview-pack-error').textContent, 'Example failure');
  await button(app.target, 'Replace pack').fire();
  assert.deepEqual(app.picked(), ['1']);
  assert.ok(button(app.target, 'Replace pack'));
  assert.ok(button(app.target, 'Mark reviewed'));
});

test('review: follow-up copy succeeds or selects the draft if clipboard access fails', async () => {
  for (const clipboardError of [false, true]) {
    const answer = {clipboardError, due: [{kind: 'followup', application_id: 1, sequence: 1, words: 2, draft: 'Example draft'}]};
    const app = workflow(answer);
    app.$('#view-dashboard').hidden = false;
    await app.context.loadApplicationDue();
    const list = app.$('#application-due-list');
    await button(list, 'Copy draft').fire();
    const textarea = walk(list).find(node => node.tag === 'textarea');
    assert.equal(textarea.readOnly, true);
    assert.equal(textarea.attributes['aria-label'], 'Follow-up draft');
    if (clipboardError) assert.deepEqual([textarea.focused, textarea.selected], [true, true]);
    else assert.deepEqual(app.copied, ['Example draft']);
  }
});

async function criteria() {
  const $ = nodes(), sent = [];
  const answer = {criteria: {stacks: {}, exclude_title_pattern: '', location: {country: ''}}, revision: 'a', changed: 1, rescored: 2};
  $('#criteria-pane-json').hidden = true;
  const context = createContext({$, element, document: {addEventListener() {}}, confirm: () => true,
    linkSettings: (node, text) => { node.textContent = text; return node; },
    api: async (path, options) => {
      if (options) sent.push([path, options.method, JSON.parse(options.body)]);
      if (options?.method === 'PUT') answer.criteria = JSON.parse(options.body);
      return structuredClone(answer);
    }});
  runInContext(read('settings-panels.js'), context);
  await settle();
  return {$, sent, answer};
}

for (const selected of ['summary', 'json']) {
  test('review: criteria actions and messages work on ' + selected + ' without changing its tab', async () => {
    const app = await criteria(), $ = app.$;
    await $('#criteria-tab-' + selected).fire();
    $('#criteria-json').value = JSON.stringify({...app.answer.criteria, exclude_title_pattern: 'example'});
    await $('#criteria-save').fire();
    assert.match($('#criteria-message').textContent, /^Saved\. 1 of 2/);
    assert.equal($('#criteria-message').hidden, false);
    assert.equal($('#criteria-pane-' + selected).hidden, false);
    assert.equal($('#criteria-tab-' + selected).attributes['aria-selected'], 'true');
    assert.equal(app.sent[0][2].exclude_title_pattern, 'example');
    await $('#criteria-tab-summary').fire();
    $('#criteria-interns').checked = false;
    await $('#criteria-interns').fire('change');
    await $('#criteria-tab-' + selected).fire();
    assert.equal(JSON.parse($('#criteria-json').value).exclude_title_pattern, '');
    await $('#criteria-reload').fire();
    assert.equal(JSON.parse($('#criteria-json').value).exclude_title_pattern, 'example');
    assert.equal($('#criteria-message').hidden, true);
    await $('#criteria-reset').fire();
    assert.equal(app.sent.at(-1)[0], '/api/jobs/criteria/reset');
    assert.match($('#criteria-message').textContent, /^Defaults restored\./);
    assert.equal($('#criteria-tab-' + selected).attributes['aria-selected'], 'true');
  });
}

test('review: broken JSON while Summary is selected names the JSON tab and Reload recovers without switching', async () => {
  const {$, sent} = await criteria();
  await $('#criteria-tab-json').fire();
  $('#criteria-json').value = '{broken';
  await $('#criteria-tab-summary').fire();
  await $('#criteria-save').fire();
  assert.equal(sent.length, 0);
  assert.equal($('#criteria-message').className, 'error');
  assert.match($('#criteria-message').textContent, /under Every rule \(JSON\).*Fix it or press Reload/);
  await $('#criteria-tab-json').fire();
  assert.equal($('#criteria-json').value, '{broken');
  await $('#criteria-tab-summary').fire();
  await $('#criteria-reload').fire();
  assert.doesNotThrow(() => JSON.parse($('#criteria-json').value));
  assert.equal($('#criteria-message').hidden, true);
  assert.equal($('#criteria-tab-summary').attributes['aria-selected'], 'true');
});

test('review: source rendering shows a retired source and hides the group after it leaves', () => {
  const source = read('jobs.js');
  const start = source.indexOf("    const active=$('#jobs-sources')");
  const end = source.indexOf("    renderPreparationCounts();renderJobs();loadPreparationQueue()", start);
  assert.ok(start > 0 && end > start);
  const $ = nodes();
  const context = createContext({$, element, document: {}, jobMonitor: {sources: []}});
  const show = sources => {
    context.jobMonitor.sources = sources;
    runInContext('{\n' + source.slice(start, end) + '\n}', context);
  };
  show([]);
  assert.equal($('#jobs-retired-group').hidden, true);
  show([{source: 'Example source', status: 'blocked', detail: 'Retired'}]);
  assert.equal($('#jobs-retired-group').hidden, false);
  assert.match($('#jobs-retired-sources').textContent, /Example source/);
  show([{source: 'Example source', places: 'Example region', enabled: true, status: 'ok', detail: 'Restored'}]);
  assert.equal($('#jobs-retired-group').hidden, true);
  assert.equal($('#jobs-retired-sources').childElementCount, 0);
  assert.match($('#jobs-sources').textContent, /Example source/);
});

test('review: the practice Q remains, and explicit grid display cannot override hidden panes', () => {
  const css = read('app.css');
  const mark = css.match(/^\.prep-qa summary::before\{([^}]*)\}/m);
  assert.ok(mark);
  assert.match(mark[1], /content:"Q"/);
  assert.doesNotMatch(css, /details\[open\]>summary::before/);
  assert.match(css, /^\[hidden\]\{display:none!important\}/m);
  assert.match(css, /^\.criteria-pane\{display:grid;/m);
});

test('review: the page and every script reject unapproved details regardless of tag or quote case', () => {
  const html = readFileSync(join(__dirname, '../src/next_chapter/web/templates/index.html'), 'utf8');
  assert.deepEqual([...html.matchAll(/<details\b[^>]*>/gi)].map(([tag]) => tag),
    ['<details class="card jobs-more-filters" id="jobs-more-filters">']);
  const directory = join(__dirname, '../src/next_chapter/web/static');
  for (const name of readdirSync(directory).filter(name => name.endsWith('.js'))) {
    const source = read(name);
    for (const match of source.matchAll(/<details\b|(['"`])details\1/gi)) {
      const after = source.slice(match.index + match[0].length);
      assert.match(after, /^\s*,\s*['"](?:job-confirm|prep-qa|daily-reading)(?=\s|['"])/, name + ': ' + match[0]);
    }
  }
});
