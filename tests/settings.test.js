const test = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const vm = require('node:vm');
const {whereSentence, withSuggestions, resumeProblem, firstOpenStep, commandParts, commandLine, resumeName, placeText, languageText} = require('../src/next_chapter/web/static/settings.js');

const read = path => readFileSync(join(__dirname, '../src/next_chapter/web', path), 'utf8');
const between = (text, start, end) => text.slice(text.indexOf(start), text.indexOf(end));
// The real helpers and the real navigation, without the rest of the two files.
const helpers = between(read('static/app.js'), 'function element(', 'let toastTimer');
const navigation = between(read('static/workspace.js'), 'const views=', 'let activities') + between(read('static/workspace.js'), 'function navigate(', "window.addEventListener('hashchange'");
const source = read('static/settings.js');
const template = read('templates/index.html');

/* A small stand-in for the page */

class Item {
  constructor(tag, page) {
    Object.assign(this, {tagName: tag.toUpperCase(), page, childNodes: [], parentNode: null, attributes: {}, listeners: {}, dataset: {}, style: {},
      classes: new Set(), value: '', hidden: false, disabled: false});
    this.classList = {
      add: name => this.classes.add(name), remove: name => this.classes.delete(name), contains: name => this.classes.has(name),
      toggle: (name, on = !this.classes.has(name)) => { this.classes[on ? 'add' : 'delete'](name); }
    };
  }
  get className() { return [...this.classes].join(' '); }
  set className(names) { this.classes = new Set(names.split(' ').filter(Boolean)); }
  set innerHTML(_) { throw new Error('innerHTML is not allowed.'); }
  get children() { return this.childNodes.filter(node => node instanceof Item); }
  get firstElementChild() { return this.children[0] || null; }
  get childElementCount() { return this.children.length; }
  get textContent() { return this.childNodes.map(node => node instanceof Item ? node.textContent : node).join(''); }
  set textContent(text) { this.replaceChildren(...(text === '' ? [] : [String(text)])); }
  adopt(nodes) {
    for (const node of nodes) if (node instanceof Item) {
      if (node.parentNode) node.parentNode.childNodes = node.parentNode.childNodes.filter(other => other !== node);
      node.parentNode = this;
    }
    return nodes;
  }
  append(...nodes) { this.childNodes.push(...this.adopt(nodes)); }
  prepend(...nodes) { this.childNodes.unshift(...this.adopt(nodes)); }
  replaceChildren(...nodes) {
    for (const node of this.children) {
      node.parentNode = null;
      if ([node, ...node.all()].includes(this.page.activeElement)) this.page.activeElement = null;  // As in a browser.
    }
    this.childNodes = [];
    this.append(...nodes);
  }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  getAttribute(name) { return this.attributes[name] ?? null; }
  removeAttribute(name) { delete this.attributes[name]; }
  addEventListener(type, listener) { (this.listeners[type] ||= []).push(listener); }
  fire(type, values = {}) {
    const event = {type, target: this, preventDefault() {}, ...values};
    for (let node = this; node; node = node.parentNode) for (const listener of node.listeners[type] || []) listener(event);
  }
  click() { if (!this.disabled) this.fire('click'); }
  focus() { this.page.activeElement = this; }
  all() { return this.children.flatMap(child => [child, ...child.all()]); }
  find(tag, words) {
    return this.all().find(node => node.tagName === tag.toUpperCase()
      && [node.getAttribute('aria-label'), node.textContent].some(text => typeof words === 'string' ? text === words : words.test(text || '')));
  }
  field(label) { return this.all().find(node => node.tagName === 'LABEL' && node.firstElementChild.textContent === label).children[1]; }
}

const presets = [
  {id: 'backend', label: 'Backend', summary: 'APIs, services and databases', titles: ['Backend Developer', 'API Developer'], technologies: ['Python', 'Django', 'Go']},
  {id: 'frontend', label: 'Frontend', summary: 'Interfaces in the browser', titles: ['Frontend Developer', 'UI Engineer'], technologies: ['TypeScript', 'React']}
];
const aiNames = JSON.parse(readFileSync(join(__dirname, '../content/ai-technologies.json'), 'utf8'));
const account = (label, kind) => ({label, kind, home: '', enabled: true, model: '', effort: 'medium'});
const signedIn = {found: true, version: '2.1', signed_in: true, detail: 'Signed in.'};
const missing = {found: false, version: '', signed_in: false, detail: 'Not on the server PATH.'};
const signedOut = {found: true, version: '2.1', signed_in: false, detail: 'Codex is not signed in; run codex login in a terminal.', signing_in: false, sign_in_failed: false, sign_in_command: 'codex login'};
const timedOut = {found: true, version: '2.1', signed_in: false, detail: 'claude auth status did not respond.'};
const profile = {name: '', email: '', phone: '', city: '', country: '', links: []};
const done = {finished: false, cv: true, role: true, where: true};
const settle = async () => { for (let turn = 0; turn < 40; turn += 1) await new Promise(resolve => setImmediate(resolve)); };

const uploaded = {present: true, pages: 2, size: 1000, updated: '2026-01-05T10:00:00Z'};
const drafted = {
  status: 'done', text: '# Fact sheet\n- Built Atlas', questions: ['Were you the only lead of Atlas?'], error: '', generated_by: 'Claude Code',
  suggested_profile: {name: 'Alex Morgan', email: 'alex.morgan@example.com', phone: '', city: 'Lisbon', country: 'Portugal', links: [{label: 'Site', url: 'https://example.com'}]}
};

// Opens the page with the answers of a new user, changed by `answers`. An answer can be a function of the sent body.
async function openPage({hash = '', answers = {}} = {}) {
  const state = {
    '/api/setup': {finished: false, cv: false, role: false, where: false},
    '/api/profile': profile,
    '/api/role': {role: '', technologies: [], years: 0, level: ''},
    '/api/role/presets': presets,
    '/api/role/ai-technologies': aiNames,
    '/api/role/preview?role=backend': {news: ['Docker', 'Software'], connect: ['Backend lead', 'Recruiters'], prep: ['Coding patterns', 'Backend craft']},
    '/api/role/preview?role=frontend': {news: ['JavaScript', 'Web platform'], connect: ['Head of frontend'], prep: []},
    '/api/location': {country: '', cities: [], other_cities: 'remote_only', visa_free: [], look_in: [], languages: ['english']},
    '/api/location/options': {
      countries: [{code: 'PT', name: 'Portugal'}, {code: 'ES', name: 'Spain'}, {code: 'GB', name: 'United Kingdom'}],
      groups: [{code: 'EU', name: 'the EU', countries: ['ES', 'PT']}], languages: ['english', 'portuguese']},
    '/api/writing-rules': {rules: '', never_use: []},
    '/api/preferences/verse': {on: false},
    '/api/cv': {present: false},
    '/api/fact-sheet': {text: '', updated: null},
    '/api/fact-sheet/draft': {status: 'idle', text: '', questions: [], suggested_profile: profile, error: '', generated_by: ''},
    '/api/ai/providers': {custom: false, tasks: {}, config: {
      accounts: {claude: account('Claude Code', 'claude'), codex: account('Codex', 'codex')},
      tasks: {generation: 'claude', audit: 'claude', ranking: 'claude'}, fallback: {enabled: false, order: ['claude', 'codex']}}},
    '/api/ai/status': {accounts: {claude: signedIn, codex: missing}},
    '/api/sources': {watchlist: 0, sources: [
      {name: 'Himalayas', places: 'Remote jobs worldwide', on: true, available: true},
      {name: 'Kariyer.net', places: 'Türkiye', on: true, available: false},
      {name: 'Landing.jobs', places: 'Europe', on: false, available: true}]},
    '/api/jobs/search': {started: true},
    ...answers
  };
  const parts = {'/api/role': ['role', 'role'], '/api/location': ['where', 'country'], '/api/fact-sheet': ['cv', 'text']};
  const calls = [], log = [], waits = [], events = [], dialog = {asked: [], yes: true};
  const timers = new Map(), copied = [], toasts = [];  // `timers` holds what waits for a time that the test lets pass.
  const api = async (path, {method = 'GET', body} = {}) => {
    const sent = body && JSON.parse(body), key = method + ' ' + path;
    calls.push(key);
    if (method !== 'GET') log.push(sent && Object.keys(sent).length ? [key, sent] : [key]);
    const answer = state[key] ?? (method === 'PUT' && path !== '/api/cv' ? undefined : state[path]);
    if (answer !== undefined) return structuredClone(await (typeof answer === 'function' ? answer(sent) : answer));
    // Like the server: a saved object is the next answer, and it completes its part of the set-up.
    if (path === '/api/sources') state[path].sources.forEach(item => { item.on = !sent.off.includes(item.name); });
    else if (path === '/api/setup') state[path] = {...state[path], ...sent};
    else if (path === '/api/ai/providers') state[path] = {...state[path], custom: true, config: sent};
    else state[path] = path === '/api/fact-sheet' ? {...sent, updated: '2026-01-05T10:00:00Z'} : sent;
    if (parts[path]) state['/api/setup'] = {...state['/api/setup'], [parts[path][0]]: Boolean(sent[parts[path][1]])};
    return structuredClone(state[path]);
  };
  const page = {activeElement: null, title: '', createElement: tag => new Item(tag, page), createElementNS: (_, tag) => new Item(tag, page), dispatchEvent: event => events.push(event.type)};
  const nodes = {};
  for (const [, tag, rest] of template.matchAll(/<(\w+)((?:\s[^<>]*)?)>/g)) {
    const id = rest.match(/\sid="([\w-]+)"/)?.[1];
    if (id) nodes[id] = Object.assign(new Item(tag, page), {id, hidden: /\shidden(\s|$)/.test(rest)});
  }
  nodes['settings-search-side'].append(new Item('section', page));  // Sources, which index.html has in this stack.
  const views = Object.values(nodes).filter(node => node.id.startsWith('view-'));
  page.querySelectorAll = selector => selector === '.view' ? views : [];
  const $ = selector => nodes[selector.slice(1)] || null;
  const context = vm.createContext({
    $, api, document: page, structuredClone, btoa, confirm: words => { dialog.asked.push(words); return dialog.yes; }, Uint8Array,
    Event: class { constructor(type) { this.type = type; } },
    Option: function (text, value) { const node = new Item('option', page); node.textContent = text; node.value = value; return node; },
    setTimeout(action, time) { waits.push(time); if (time === 2000) setImmediate(action); else timers.set(waits.length, [action, time]); return waits.length; },
    clearTimeout: id => timers.delete(id),
    navigator: {clipboard: {async writeText(text) { copied.push(text); }}}, toast: words => toasts.push(words),
    loadReport() {}, loadNews() {}, loadJobs() {}, loadApplicationDue: () => calls.push('due items'),
    location: {get hash() { return hash; }, set hash(value) { hash = value; vm.runInContext('navigate()', context); }, replace() {}}
  });
  const Settings = vm.runInContext(`${helpers}\n${source}\n${navigation}\nnavigate();\nSettings;`, context);
  const shown = () => views.filter(node => !node.hidden).map(node => node.id).join();
  const early = shown();
  await settle();
  const steps = () => $('#setup-steps').children;
  const press = async (node, type = 'click', values) => { if (type === 'click') node.click(); else node.fire(type, values); await settle(); };
  return {
    $, Settings, state, calls, log, waits, events, dialog, page, early, shown, press, copied, toasts, hash: () => hash,
    waiting: time => [...timers.values()].filter(([, other]) => other === time).length,
    async pass(time) {
      for (const [id, [action, other]] of [...timers]) if (other === time) { timers.delete(id); action(); }
      await settle();
    },
    go: async value => { context.location.hash = value; await settle(); },
    run: code => vm.runInContext(code, context),
    pane: () => $(shown() === 'view-setup' ? '#setup-pane' : '#settings-pane'),
    step: () => steps().find(node => node.getAttribute('aria-selected') === 'true')?.children[1].textContent,
    ticked: () => steps().filter(node => node.classList.contains('done')).map(node => node.children[1].textContent),
    openStep: async name => press(steps().find(node => node.children[1].textContent === name)),
    next: () => press($('#setup-next')), skip: () => press($('#setup-skip')),
    type: async (node, value) => { node.value = value; node.fire('input'); await settle(); }
  };
}

// An answer of the server that arrives when the test says so.
function held(answer) {
  let release;
  const arrival = new Promise(resolve => { release = () => { resolve(typeof answer === 'function' ? answer() : answer); return settle(); }; });
  return {release, answer: () => arrival};
}
const refuse = words => () => { throw new Error(words); };

const pdf = (name = 'cv.pdf', text = '%PDF-1.7 resume') => new File([text], name, {type: 'application/pdf'});
async function chooseFile(app, file) {
  const picker = app.pane().all().find(node => node.type === 'file');
  picker.files = [file];
  await app.press(picker, 'change');
}

/* The set-up page */

test('a new user sees the set-up page, an existing one sees Home, and neither sees the wrong one first', async () => {
  const fresh = await openPage();
  assert.equal(fresh.early, '');
  assert.equal(fresh.shown(), 'view-setup');
  assert.equal(fresh.page.title, 'Next Chapter · Set up');
  const known = await openPage({answers: {'/api/setup': {...done, finished: true}}});
  assert.equal(known.early, '');
  assert.equal(known.shown(), 'view-dashboard');
  assert.equal(known.$('#setup-line').hidden, true);
  // Home was closed until the answer came, so its due items are asked for now.
  assert.ok(known.calls.includes('due items'));
  assert.ok(!known.calls.includes('GET /api/ai/status'));
});

test('without an answer about the set-up Home opens', async () => {
  const app = await openPage({answers: {'/api/setup': () => { throw new Error('Stopped.'); }}});
  assert.equal(app.shown(), 'view-dashboard');
  assert.equal(app.$('#setup-line').hidden, true);
});

test('the other pages stay reachable during the set-up, and the set-up is still there afterwards', async () => {
  const app = await openPage();
  await app.go('#jobs');
  assert.equal(app.shown(), 'view-jobs');
  await app.go('#dashboard');
  assert.equal(app.shown(), 'view-setup');
});

test('the page opens on the first of résumé, role and place that is not done', async () => {
  for (const [setup, expected] of [[{}, 'Résumé'], [{cv: true}, 'Role'], [{cv: true, role: true}, 'Where'], [{role: true}, 'Résumé']]) {
    const app = await openPage({answers: {'/api/setup': {finished: false, cv: false, role: false, where: false, ...setup}}});
    assert.equal(app.step(), expected);
  }
  assert.equal(firstOpenStep(done), 'sources');
});

test('every step opens at any time and shows its content', async () => {
  const app = await openPage();
  for (const [name, words] of [['AI tool', /your own sign-in/], ['Résumé', /Upload your full résumé/], ['Role', /What do you do\?/], ['Where', /Home country/], ['Job sites', /reads the sites that are switched on once a day/]]) {
    await app.openStep(name);
    assert.equal(app.step(), name);
    assert.match(app.pane().textContent, words);
  }
});

test('the AI status that arrives late changes only the AI step', async () => {
  let answer;
  const app = await openPage({answers: {'/api/ai/status': () => new Promise(resolve => { answer = resolve; })}});
  await app.type(app.pane().find('textarea', 'Your fact sheet'), '- Built Atlas');
  const pane = app.pane().firstElementChild;
  assert.deepEqual(app.ticked(), []);
  answer({accounts: {claude: signedIn, codex: missing}});
  await settle();
  assert.deepEqual(app.ticked(), ['AI tool']);
  assert.equal(app.step(), 'Résumé');
  assert.equal(app.pane().firstElementChild, pane);
  assert.equal(app.pane().find('textarea', 'Your fact sheet').value, '- Built Atlas');
});

// The row of a tool: its words, its dot, and the buttons and links that the open page shows in it.
function row(app, label) {
  const node = app.pane().all().find(other => other.classList.contains('set-tool') && other.all().some(item => item.tagName === 'B' && item.textContent === label));
  const skipped = app.shown() === 'view-setup' ? 'only-settings' : 'only-setup';
  const shown = node.all().filter(item => {
    for (let own = item; own !== node; own = own.parentNode) if (own.hidden || own.classList.contains(skipped)) return false;
    return true;
  });
  return {
    node, gone: node.classList.contains('gone'), words: node.children[0].children[1].textContent, dot: node.children[0].children[1].children[0].className,
    actions: shown.filter(item => ['BUTTON', 'A'].includes(item.tagName) || item.classList.contains('pill')).map(item => item.textContent),
    fields: shown.filter(item => ['INPUT', 'SELECT'].includes(item.tagName)).length,
    press: words => app.press(node.all().find(item => item.tagName === 'BUTTON' && item.textContent === words))
  };
}
const firstLine = app => { const node = app.pane().all().find(item => item.classList.contains('set-first')); return node.hidden ? '' : node.textContent; };
const tools = (claude, codex) => ({accounts: {claude, codex}});
const openAI = async (page, status, answers = {}) => {
  const app = await openPage({hash: page === 'settings' ? '#settings/ai' : '', answers: {'/api/ai/status': status, ...answers}});
  if (page !== 'settings') await app.openStep('AI tool');
  return app;
};
const saves = app => app.log.filter(([key]) => key === 'PUT /api/ai/providers').map(([, sent]) => sent.tasks);
const all = id => ({generation: id, audit: id, ranking: id});

test('each row says how its tool is and has one action for it', async () => {
  const unknown = {...missing, detail: 'This account could not be checked.'};
  const running = {...signedOut, signing_in: true}, failed = {...signedOut, sign_in_failed: true};
  for (const [state, words, dot, setup, settings, gone] of [
    [signedIn, 'Signed in · codex 2.1', 'set-dot on', ['Use this one'], ['Test']],
    [{...signedIn, version: ''}, 'Signed in · codex', 'set-dot on', ['Use this one'], ['Test']],
    // The tool can still be running for a moment after the sign-in worked.
    [{...signedIn, signing_in: true}, 'Signed in · codex 2.1', 'set-dot on', ['Use this one'], ['Test']],
    [signedOut, 'On this computer, not signed in', 'set-dot off', ['Sign in'], ['Sign in']],
    [running, 'Finish the sign-in in your browser…', 'set-dot off wait', ['Cancel'], ['Cancel']],
    [failed, 'The sign-in did not finish. Run codex login in a terminal, then press Check again.', 'set-dot off', ['Copy', 'Sign in'], ['Copy', 'Sign in']],
    [missing, 'Not on this computer', 'set-dot', ['How to install ↗'], ['How to install ↗'], true],
    [timedOut, 'Could not be checked. Press Check again.', 'set-dot', [], []],
    [unknown, 'Could not be checked. Press Check again.', 'set-dot', [], []]
  ]) {
    for (const [page, actions] of [['setup', setup], ['settings', settings]]) {
      const shown = row(await openAI(page, tools(signedIn, state)), 'Codex');
      assert.deepEqual([shown.words, shown.dot, shown.actions, shown.gone], [words, dot, actions, Boolean(gone)]);
      assert.equal(shown.fields, page === 'settings' && !gone ? 2 : 0);
    }
  }
});

test('the rows are Claude Code and Codex, with one button to check them all', async () => {
  const app = await openAI('setup', tools(missing, signedOut));
  assert.match(app.pane().textContent, /Your AI tools.*Claude Code.*Not on this computer.*Codex.*On this computer, not signed in/);
  assert.doesNotMatch(app.pane().textContent, /Neither found|Found on this computer/);
  assert.equal(app.pane().all().filter(node => node.tagName === 'BUTTON' && node.textContent === 'Check again').length, 1);
  assert.deepEqual(app.ticked(), []);
  assert.equal(app.$('#setup-hint').textContent, 'Nothing can be written until one tool is signed in.');
  const answer = held(tools(signedIn, missing));
  app.state['/api/ai/status'] = answer.answer;
  const check = app.pane().find('button', 'Check again');
  await app.press(check);
  assert.deepEqual([row(app, 'Codex').words, row(app, 'Codex').actions, check.disabled, firstLine(app)], ['Checking…', [], true, '']);
  await answer.release();
  assert.equal(check.disabled, false);
  assert.deepEqual(app.ticked(), ['AI tool']);
  assert.equal(app.$('#setup-hint').textContent, '');
  await app.next();
  assert.equal(app.step(), 'Résumé');
  assert.deepEqual(app.log, []);
});

test('the first line says whether a tool is connected', async () => {
  for (const [page, status, words] of [
    ['setup', tools(missing, signedOut), 'Connect one AI tool to go on.'],
    ['setup', tools(signedIn, signedIn), 'Claude Code is connected. You are ready.'],
    ['settings', tools(missing, signedOut), 'No AI tool is connected yet.'],
    ['settings', tools(missing, signedIn), 'Codex is connected.'],
    ['settings', tools(signedIn, signedIn), '2 tools are connected.'],
    ['setup', refuse('Stopped.'), ''], ['settings', refuse('Stopped.'), '']
  ]) {
    const app = await openAI(page, status), node = app.pane().all().find(item => item.classList.contains('set-first'));
    assert.equal(firstLine(app), words);
    if (words) assert.equal(node.classList.contains('todo'), /^(Connect|No)/.test(words));
    assert.equal(node.parentNode.children.indexOf(node), 0);
    assert.match(node.parentNode.children[1].textContent, /your own sign-in\. No API keys\.$/);
  }
});

test('the link about installing leads to the page of that tool, in a new tab', async () => {
  const app = await openAI('settings', tools(missing, missing));
  assert.deepEqual(['Claude Code', 'Codex'].map(label => row(app, label).node.find('a', /How to install/)).map(link => [link.href, link.target, link.rel]), [
    ['https://code.claude.com/docs/en/setup', '_blank', 'noopener noreferrer'],
    ['https://developers.openai.com/codex/cli', '_blank', 'noopener noreferrer']]);
});

test('on the set-up page the tool in use is marked and another ready one can take over', async () => {
  const app = await openAI('setup', tools(signedIn, signedIn));
  assert.deepEqual([row(app, 'Claude Code').actions, row(app, 'Codex').actions], [['In use'], ['Use this one']]);
  await row(app, 'Codex').press('Use this one');
  assert.deepEqual(saves(app), [all('codex')]);
  assert.deepEqual([row(app, 'Claude Code').actions, row(app, 'Codex').actions], [['Use this one'], ['In use']]);
  assert.equal(firstLine(app), 'Codex is connected. You are ready.');
});

test('the set-up page switches to the first ready tool by itself, and says so when that could not be saved', async () => {
  // The page opens on the résumé, which the tool for Writing reads.
  const app = await openPage({answers: {'/api/ai/status': tools(missing, signedIn), '/api/cv': uploaded}});
  assert.deepEqual(saves(app), [all('codex')]);
  assert.equal(app.pane().find('button', 'Read the résumé').disabled, false);
  assert.match(app.pane().textContent, /Codex reads it and drafts your fact sheet\./);
  await app.openStep('AI tool');
  assert.deepEqual([row(app, 'Claude Code').actions, row(app, 'Codex').actions], [['How to install ↗'], ['In use']]);
  assert.equal(saves(app).length, 1);
  const refused = await openAI('setup', tools(missing, signedIn), {'PUT /api/ai/providers': refuse('The file could not be written.')});
  assert.equal(refused.$('#setup-error').textContent, 'The file could not be written.');
  assert.deepEqual(row(refused, 'Codex').actions, ['Use this one']);
});

test('a set-up page that is opened from Settings switches then, and one that is finished never does', async () => {
  const app = await openPage({hash: '#settings/ai', answers: {'/api/ai/status': tools(missing, signedIn)}});
  assert.deepEqual(saves(app), []);
  await app.go('#dashboard');
  assert.deepEqual(saves(app), [all('codex')]);
  const known = await openPage({hash: '#settings/ai', answers: {'/api/setup': {...done, finished: true}, '/api/ai/status': tools(missing, signedIn)}});
  await known.go('#dashboard');
  assert.deepEqual(saves(known), []);
});

const offersTool = app => app.pane().all().some(node => node.tagName === 'BUTTON' && /for all tasks$/.test(node.textContent) && !node.parentNode.hidden);

test('Settings only offers the tool that is ready, and only the button sets it', async () => {
  const app = await openAI('settings', tools(missing, signedIn), {'/api/cv': uploaded});
  assert.deepEqual(app.log, []);
  await app.go('#settings/cv');
  // The résumé is read with the tool for Writing, so its button is off and the sentence leads to the AI tab.
  assert.equal(app.pane().find('button', 'Read the résumé').disabled, true);
  assert.match(app.pane().textContent, /Claude Code is set to read it and is not ready\. Set up your AI tool first/);
  await app.go('#settings/ai');
  const button = app.pane().find('button', 'Use Codex for all tasks');
  assert.equal(button.parentNode.hidden, false);
  assert.ok(button.parentNode.classList.contains('only-settings'));
  assert.match(button.parentNode.textContent, /^Writing is set to Claude Code, which is not ready\. Codex is ready\./);
  await app.press(button);
  assert.deepEqual(saves(app), [all('codex')]);
  const said = app.pane().find('p', 'Saved. Codex is now used for all tasks.');
  assert.deepEqual([said.hidden, said.getAttribute('role')], [false, 'status']);
  assert.equal(offersTool(app), false);
  await app.go('#settings/cv');
  assert.equal(app.pane().find('button', 'Read the résumé').disabled, false);
  assert.match(app.pane().textContent, /Codex reads it and drafts your fact sheet\./);
});

test('no other tool is offered or set when the one for Writing is ready, when none is, or when the check got no answer', async () => {
  const unknown = {...missing, detail: 'This account could not be checked.'};
  for (const [status, words] of [
    [tools(signedIn, signedIn), /Signed in/], [tools(missing, missing), /Not on this computer/],
    [tools(timedOut, signedIn), /Could not be checked\. Press Check again\./], [tools(unknown, signedIn), /Could not be checked\./]
  ]) {
    const app = await openPage({answers: {'/api/ai/status': status, '/api/cv': uploaded}});
    // Only an answer of the tool itself turns the button off.
    assert.equal(app.pane().find('button', 'Read the résumé').disabled, status.accounts.claude === missing);
    await app.openStep('AI tool');
    assert.match(app.pane().textContent, words);
    await app.go('#settings/ai');
    assert.equal(offersTool(app), false);
    assert.deepEqual(app.log, []);
  }
  const app = await openAI('settings', refuse('The app did not answer.'));
  assert.match(app.pane().textContent, /Could not be checked\. The app did not answer\./);
  assert.equal(offersTool(app), false);
  assert.deepEqual(app.log, []);
});

test('a sign-in is followed every three seconds until the tool is signed in, and only that long', async () => {
  const app = await openAI('setup', tools(missing, signedOut), {
    'POST /api/ai/providers/codex/sign-in': () => { app.state['/api/ai/status'] = tools(missing, {...signedOut, signing_in: true}); return {signing_in: true}; }});
  const asked = () => app.calls.filter(key => key === 'GET /api/ai/status').length;
  assert.equal(app.waiting(3000), 0);
  const button = row(app, 'Codex').node.find('button', 'Sign in');
  button.focus();
  await app.press(button);
  assert.deepEqual(app.log, [['POST /api/ai/providers/codex/sign-in']]);
  assert.deepEqual([row(app, 'Codex').words, row(app, 'Codex').actions], ['Finish the sign-in in your browser…', ['Cancel']]);
  assert.equal(app.page.activeElement.textContent, 'Cancel');
  for (let turn = 0; turn < 3; turn += 1) {
    const before = asked();
    assert.equal(app.waiting(3000), 1);
    await app.pass(3000);
    assert.equal(asked(), before + 1);
  }
  // A check that the user asks for replaces the one that waits.
  await app.press(app.pane().find('button', 'Check again'));
  assert.equal(app.waiting(3000), 1);
  // While the page asks by itself the rows keep their words.
  const answer = held(tools(missing, signedIn));
  app.state['/api/ai/status'] = answer.answer;
  await app.pass(3000);
  assert.equal(row(app, 'Codex').words, 'Finish the sign-in in your browser…');
  await answer.release();
  assert.deepEqual([row(app, 'Codex').words, row(app, 'Codex').actions, firstLine(app)], ['Signed in · codex 2.1', ['In use'], 'Codex is connected. You are ready.']);
  assert.deepEqual(saves(app), [all('codex')]);
  assert.equal(app.waiting(3000), 0);
});

test('an answer that was asked for before the sign-in started does not undo it', async () => {
  const app = await openAI('settings', tools(signedOut, {...signedOut, signing_in: true}));
  const old = held(tools(signedOut, signedOut));
  app.state['/api/ai/status'] = old.answer;
  await app.pass(3000);
  app.state['/api/ai/status'] = tools({...signedOut, signing_in: true}, signedOut);
  app.state['POST /api/ai/providers/claude/sign-in'] = {signing_in: true};
  await row(app, 'Claude Code').press('Sign in');
  await old.release();
  assert.deepEqual(row(app, 'Claude Code').actions, ['Cancel']);
  assert.equal(app.waiting(3000), 1);
});

test('a follow-up that fails keeps the sign-in in sight and asks again, up to five times in a row', async () => {
  const running = tools(signedIn, {...signedOut, signing_in: true}), down = refuse('The app did not answer.');
  const app = await openAI('settings', running);
  const waits = () => [row(app, 'Codex').words, row(app, 'Codex').actions, row(app, 'Claude Code').words, app.waiting(3000)];
  const kept = ['Finish the sign-in in your browser…', ['Cancel'], 'Signed in · claude 2.1', 1];
  const fail = async times => {
    app.state['/api/ai/status'] = down;
    for (let turn = 0; turn < times; turn += 1) { await app.pass(3000); assert.deepEqual(waits(), kept); }
  };
  await fail(4);
  // An answer starts the count again.
  app.state['/api/ai/status'] = running;
  await app.pass(3000);
  await fail(4);
  await app.pass(3000);
  const words = 'Could not be checked. The app did not answer.';
  assert.deepEqual(waits(), [words, [], words, 0]);
  app.state['/api/ai/status'] = running;
  await app.press(app.pane().find('button', 'Check again'));
  await fail(4);
  app.state['/api/ai/status'] = tools(signedIn, signedIn);
  await app.pass(3000);
  assert.deepEqual([row(app, 'Codex').words, app.waiting(3000)], ['Signed in · codex 2.1', 0]);
});

test('a check that the user asks for says at once that it failed, also during a sign-in', async () => {
  const app = await openAI('settings', tools(signedIn, {...signedOut, signing_in: true}));
  app.state['/api/ai/status'] = refuse('The app did not answer.');
  await app.press(app.pane().find('button', 'Check again'));
  assert.deepEqual([row(app, 'Codex').words, row(app, 'Codex').actions, app.waiting(3000)], ['Could not be checked. The app did not answer.', [], 0]);
});

test('Cancel stops the sign-in, and the page stops asking', async () => {
  const app = await openAI('settings', tools(signedIn, {...signedOut, signing_in: true}), {
    'DELETE /api/ai/providers/codex/sign-in': () => { app.state['/api/ai/status'] = tools(signedIn, signedOut); return {signing_in: false}; }});
  assert.equal(app.waiting(3000), 1);
  await row(app, 'Codex').press('Cancel');
  assert.deepEqual(app.log, [['DELETE /api/ai/providers/codex/sign-in']]);
  assert.deepEqual([row(app, 'Codex').words, row(app, 'Codex').actions], ['On this computer, not signed in', ['Sign in']]);
  assert.equal(app.waiting(3000), 0);
});

test('a sign-in that did not finish gives the command to copy, and one that cannot start says why', async () => {
  const failed = {...signedOut, sign_in_failed: true, sign_in_command: 'CODEX_HOME=~/.codex-work codex login'};
  const app = await openAI('settings', tools(signedIn, failed), {'POST /api/ai/providers/codex/sign-in': refuse('The sign-in could not start.')});
  await row(app, 'Codex').press('Copy');
  assert.deepEqual([app.copied, app.toasts], [['CODEX_HOME=~/.codex-work codex login'], ['Copied.']]);
  assert.equal(app.waiting(3000), 0);
  await row(app, 'Codex').press('Sign in');
  assert.equal(app.pane().find('p', 'The sign-in could not start.').getAttribute('role'), 'alert');
  assert.deepEqual(row(app, 'Codex').actions, ['Copy', 'Sign in']);
});

test('a tool that is switched off counts as not ready', async () => {
  const both = {accounts: {claude: signedIn, codex: signedIn}}, app = await openPage({hash: '#settings/cv', answers: {'/api/ai/status': both, '/api/cv': uploaded, '/api/ai/providers': {custom: true, tasks: {}, config: {
    accounts: {claude: {...account('Claude Code', 'claude'), enabled: false}, codex: account('Codex', 'codex')},
    tasks: {generation: 'claude', audit: 'claude', ranking: 'claude'}, fallback: {enabled: false, order: ['claude', 'codex']}}}}});
  assert.equal(app.pane().find('button', 'Read the résumé').disabled, true);
  await app.go('#settings/ai');
  assert.equal(offersTool(app), true);
  const options = app.pane().find('select', 'Checking').children.map(option => [option.textContent, option.disabled]);
  assert.deepEqual(options, [['Claude Code (switched off)', false], ['Codex', false]]);
});

test('an offer that could not be saved says so next to its button', async () => {
  const app = await openPage({hash: '#settings/ai', answers: {'/api/ai/status': {accounts: {claude: missing, codex: signedIn}}, 'PUT /api/ai/providers': refuse('The file could not be written.')}});
  const button = app.pane().find('button', 'Use Codex for all tasks');
  await app.press(button);
  const lines = app.pane().all().filter(node => node.classList.contains('error') && !node.hidden);
  assert.deepEqual(lines.map(node => node.textContent), ['The file could not be written.']);
  assert.equal(lines[0].parentNode, button.parentNode);
  assert.equal(button.parentNode.hidden, false);
  assert.doesNotMatch(app.pane().textContent, /now used for all tasks/);
});

test('the AI tick shows when the page opens on a later step, and Back goes one step back', async () => {
  const app = await openPage({answers: {'/api/setup': {...done, role: false, where: false}}});
  assert.equal(app.step(), 'Role');
  assert.deepEqual(app.ticked(), ['AI tool', 'Résumé']);
  await app.press(app.$('#setup-back'));
  assert.equal(app.step(), 'Résumé');
  assert.equal(app.$('#setup-back').hidden, false);
  await app.press(app.$('#setup-back'));
  assert.equal(app.step(), 'AI tool');
  assert.equal(app.$('#setup-back').hidden, true);
});

/* Résumé */

test('a résumé that is too large or not a PDF is refused before anything is sent', async () => {
  const app = await openPage();
  const large = Object.defineProperty(pdf(), 'size', {value: 1_400_001});
  for (const [file, words] of [[large, /at most 1\.4 MB/], [new File(['text'], 'cv.docx', {type: 'application/msword'}), /must be a PDF file/], [pdf('cv.pdf', 'no pdf'), /must be a PDF file/]]) {
    await chooseFile(app, file);
    assert.match(app.pane().textContent, words);
  }
  assert.deepEqual(app.log, []);
  assert.equal(resumeProblem({name: 'CV.PDF', type: '', size: 1_400_000}), '');
});

test('a résumé is sent as base64 and shown with its pages', async () => {
  const app = await openPage({answers: {'PUT /api/cv': {present: true, pages: 4, size: 212_000, updated: new Date().toISOString()}}});
  await chooseFile(app, pdf());
  assert.deepEqual(app.log, [['PUT /api/cv', {content: btoa('%PDF-1.7 resume')}], ['POST /api/fact-sheet/draft']]);
  assert.match(app.pane().textContent, /4 pages · 212 KB · added today/);
  assert.equal(app.pane().find('button', 'Read the résumé').disabled, false);
});

function draftAnswers(last, runs = 2) {
  let asked = -1;  // The first answer is the state before the draft.
  return {
    '/api/cv': uploaded,
    'POST /api/fact-sheet/draft': {status: 'running'},
    'GET /api/fact-sheet/draft': () => { asked += 1; return asked === 0 ? {status: 'idle'} : asked <= runs ? {status: 'running'} : last; }
  };
}

test('the draft is asked for every two seconds until it is done, and nothing is saved by it', async () => {
  const app = await openPage({answers: draftAnswers(drafted)});
  await app.press(app.pane().find('button', 'Read the résumé'));
  assert.deepEqual(app.waits, [2000, 2000, 2000]);
  const box = app.pane().find('textarea', 'Your fact sheet');
  assert.equal(box.value, drafted.text);
  assert.match(app.pane().textContent, /could not settle one thing.*Were you the only lead of Atlas\?.*Draft, not saved.*Read every line\./);
  assert.deepEqual(app.log, [['POST /api/fact-sheet/draft']]);
  await app.next();
  assert.deepEqual(app.log.slice(1), [['PUT /api/fact-sheet', {text: drafted.text}], ['PUT /api/profile', drafted.suggested_profile]]);
  assert.equal(app.step(), 'Role');
  assert.deepEqual(app.ticked(), ['AI tool', 'Résumé']);
});

test('a draft that failed shows its sentence and can be asked for again', async () => {
  const app = await openPage({answers: draftAnswers({status: 'failed', error: 'Claude Code reached its usage limit.'}, 0)});
  await app.press(app.pane().find('button', 'Read the résumé'));
  assert.match(app.pane().textContent, /Claude Code reached its usage limit\./);
  assert.equal(app.pane().find('button', 'Read the résumé').parentNode.hidden, false);
});

test('a draft that runs while the page loads is picked up', async () => {
  let asked = 0;
  const app = await openPage({answers: {'/api/cv': uploaded, 'GET /api/fact-sheet/draft': () => (asked += 1) < 3 ? {status: 'running'} : drafted}});
  assert.equal(app.pane().find('textarea', 'Your fact sheet').value, drafted.text);
  assert.deepEqual(app.log, []);
});

test('a suggestion never replaces a value that the user typed', async () => {
  const app = await openPage({answers: draftAnswers(drafted)});
  await app.type(app.pane().field('Name'), 'A. Morgan');
  await app.press(app.pane().find('button', 'Read the résumé'));
  assert.equal(app.pane().field('Name').value, 'A. Morgan');
  assert.equal(app.pane().field('E-mail').value, 'alex.morgan@example.com');
  const own = {...profile, city: 'Porto', links: [{label: 'Mine', url: 'https://example.com/me'}]};
  assert.deepEqual(withSuggestions(own, drafted.suggested_profile), {...drafted.suggested_profile, city: 'Porto', links: own.links});
});

test('a draft never replaces a fact sheet that the user typed and did not save', async () => {
  const app = await openPage({answers: draftAnswers(drafted)});
  const box = app.pane().find('textarea', 'Your fact sheet');
  await app.type(box, '- My own line');
  await app.press(app.pane().find('button', 'Read the résumé'));
  assert.equal(box.value, '- My own line');
  await app.press(app.pane().find('button', 'Replace the text in the box with the AI draft'));
  assert.equal(box.value, drafted.text);
});

test('without an AI tool the résumé is not read, the page points to step 1, and the fact sheet can be typed', async () => {
  const app = await openPage({answers: {'/api/cv': uploaded, '/api/ai/status': {accounts: {claude: missing, codex: missing}}}});
  assert.equal(app.pane().find('button', 'Read the résumé').disabled, true);
  assert.equal(app.$('#setup-next').disabled, true);
  await app.type(app.pane().find('textarea', 'Your fact sheet'), '- Built Atlas');
  await app.press(app.pane().find('a', 'Set up your AI tool first'));
  assert.equal(app.step(), 'AI tool');
  await app.openStep('Résumé');
  await app.next();
  assert.deepEqual(app.log, [['PUT /api/fact-sheet', {text: '- Built Atlas'}]]);
});

// Every GET of the draft is answered with `server.draft`, as by a server that keeps the last one.
async function openWithDrafts(answers = {}) {
  const server = {draft: {status: 'idle'}};
  const app = await openPage({answers: {'/api/cv': uploaded, 'POST /api/fact-sheet/draft': {status: 'running'}, 'GET /api/fact-sheet/draft': () => server.draft, ...answers}});
  app.server = server;
  app.readAs = async (draft, name = 'Read the résumé') => { server.draft = draft; await app.press(app.pane().find('button', name)); };
  app.box = () => app.pane().find('textarea', 'Your fact sheet');
  app.offer = () => app.pane().find('button', 'Replace the text in the box with the AI draft');
  return app;
}
const second = {...drafted, text: '# Fact sheet\n- Built Beacon', questions: ['When did Beacon start?']};

test('a second draft is offered when the first was changed in the box and not saved', async () => {
  const app = await openWithDrafts();
  await app.readAs(drafted);
  await app.type(app.box(), drafted.text + ' alone');
  await app.readAs(second, 'Read the résumé again');
  assert.equal(app.box().value, drafted.text + ' alone');
  assert.match(app.pane().textContent, /When did Beacon start\?.*Read every line\./);
  assert.equal(app.offer().hidden, false);
  // The text in the box is not saved, so replacing it asks first.
  app.dialog.yes = false;
  await app.press(app.offer());
  assert.deepEqual([app.dialog.asked.length, app.box().value], [1, drafted.text + ' alone']);
  app.dialog.yes = true;
  await app.press(app.offer());
  assert.equal(app.box().value, second.text);
  assert.equal(app.offer().hidden, true);
  // A draft from another tab is found when the pane is opened again, and it is offered too.
  await app.type(app.box(), 'My own text');
  app.server.draft = drafted;
  await app.openStep('Role');
  await app.openStep('Résumé');
  assert.deepEqual([app.box().value, app.offer().hidden], ['My own text', false]);
});

test('what the user emptied stays empty when the pane is opened again', async () => {
  const app = await openWithDrafts();
  await app.readAs(drafted);
  assert.equal(app.pane().field('City').value, 'Lisbon');
  await app.type(app.box(), '');
  await app.type(app.pane().field('City'), '');
  await app.openStep('Role');
  await app.openStep('Résumé');
  assert.deepEqual([app.box().value, app.pane().field('City').value], ['', '']);
  // A new draft fills the empty box, because the user asked for it, and still leaves the city alone.
  await app.readAs(second, 'Read the résumé again');
  assert.deepEqual([app.box().value, app.pane().field('City').value, app.pane().field('Country').value], [second.text, '', 'Portugal']);
});

test('an emptied fact sheet is not saved, and the server says why', async () => {
  const app = await openPage({answers: {'/api/setup': {finished: false, cv: true, role: true, where: true}, '/api/fact-sheet': {text: '- Built Atlas', updated: '2026-01-05T10:00:00Z'},
    'PUT /api/fact-sheet': refuse('The fact sheet must not be empty.')}});
  await app.openStep('Résumé');
  await app.type(app.pane().find('textarea', 'Your fact sheet'), '');
  assert.equal(app.$('#setup-next').disabled, false);
  await app.next();
  assert.deepEqual(app.log, [['PUT /api/fact-sheet', {text: ''}]]);
  assert.equal(app.$('#setup-error').textContent, 'The fact sheet must not be empty.');
  assert.equal(app.step(), 'Résumé');
});

test('the card with the contact details is there from the start and says where they come from', async () => {
  const app = await openWithDrafts({'/api/cv': {present: false}});
  assert.match(app.pane().textContent, /Your contact detailsThey go at the top of every document\. The AI fills them in from your résumé, or type them yourself\./);
  assert.doesNotMatch(app.pane().textContent, /Taken from your résumé/);
  app.state['/api/cv'] = uploaded;
  await app.openStep('Role');
  await app.openStep('Résumé');
  await app.readAs({...drafted, suggested_profile: profile});
  assert.doesNotMatch(app.pane().textContent, /Taken from your résumé/);
  await app.readAs(drafted, 'Read the résumé again');
  assert.match(app.pane().textContent, /Your contact detailsTaken from your résumé\. Check them\. They go at the top of every document\./);
});

test('Remove asks first and then takes the file away', async () => {
  const app = await openPage({answers: {'/api/cv': uploaded, 'DELETE /api/cv': {present: false}}});
  const remove = app.pane().find('button', 'Remove'), choose = app.pane().find('button', 'Choose a file');
  app.dialog.yes = false;
  await app.press(remove);
  assert.deepEqual([app.dialog.asked, app.log], [['Remove your résumé from the app? Your fact sheet stays.'], []]);
  app.dialog.yes = true;
  await app.press(remove);
  assert.deepEqual(app.log, [['DELETE /api/cv']]);
  assert.deepEqual([remove.parentNode.hidden, choose.parentNode.hidden], [true, false]);
});

test('a file that is dropped on the card is uploaded', async () => {
  const app = await openPage({answers: {'PUT /api/cv': uploaded}});
  let stopped = 0;
  const target = app.pane().find('b', 'Drop your résumé here'), values = {preventDefault() { stopped += 1; }, dataTransfer: {files: [pdf()]}};
  await app.press(target, 'dragover', values);
  await app.press(target, 'drop', values);
  assert.equal(stopped, 2);  // Without it the browser opens the file and leaves the page.
  assert.deepEqual(app.log, [['PUT /api/cv', {content: btoa('%PDF-1.7 resume')}], ['POST /api/fact-sheet/draft']]);
});

test('a new file drops the draft of the old one', async () => {
  const app = await openWithDrafts();
  await app.readAs(drafted);
  const again = app.pane().find('button', 'Read the résumé again').parentNode, start = app.pane().find('button', 'Read the résumé').parentNode;
  assert.deepEqual([again.hidden, start.hidden], [false, true]);
  app.state['POST /api/fact-sheet/draft'] = refuse('No reading of the new file.');  // So the pane shows no draft of its own.
  await chooseFile(app, pdf());
  assert.deepEqual([again.hidden, start.hidden], [true, false]);
  // Not even an answer that still holds the old draft brings it back.
  await app.openStep('Role');
  await app.openStep('Résumé');
  assert.deepEqual([again.hidden, start.hidden], [true, false]);
});

test('a new file or Remove ends a draft that is still running, without an error', async () => {
  for (const change of [app => chooseFile(app, pdf()), app => app.press(app.pane().find('button', 'Remove'))]) {
    const saving = held(uploaded), app = await openWithDrafts({'PUT /api/cv': saving.answer, 'DELETE /api/cv': saving.answer});
    // The server drops the draft together with the file.
    app.pane().find('button', 'Read the résumé').click();
    app.state['POST /api/fact-sheet/draft'] = {status: 'idle'};  // A new file is read too. Here that reading ends at once.
    app.server.draft = {status: 'running'};
    await new Promise(resolve => setImmediate(resolve));
    const busy = app.pane().all().find(node => node.classList.contains('run')).parentNode;
    assert.equal(busy.hidden, false);
    const changed = change(app);
    app.server.draft = {status: 'idle'};
    await saving.release();
    await changed;
    assert.equal(busy.hidden, true);
    assert.deepEqual(app.pane().all().filter(node => node.classList.contains('error') && !node.hidden), []);
    assert.equal(app.box().value, '');
  }
});

test('a draft that got lost on the server says why it can be missing', async () => {
  const app = await openWithDrafts();
  await app.readAs({status: 'idle'});
  assert.match(app.pane().textContent, /The draft was lost, because the app stopped or the résumé changed\. Read the résumé again\./);
});

test('a second read that is refused keeps the last draft', async () => {
  const app = await openWithDrafts();
  await app.readAs(drafted);
  await app.type(app.box(), 'My own text');
  await app.readAs(second, 'Read the résumé again');
  app.state['POST /api/fact-sheet/draft'] = refuse('Upload your CV before you ask for a draft.');
  app.server.draft = {status: 'idle'};  // Also when the app was started again and the server has none.
  await app.press(app.pane().find('button', 'Read the résumé again'));
  assert.match(app.pane().textContent, /Upload your CV before you ask for a draft\./);
  assert.equal(app.pane().find('li', 'When did Beacon start?').parentNode.parentNode.hidden, false);
  assert.equal(app.offer().hidden, false);
  await app.press(app.offer());
  assert.equal(app.box().value, second.text);
});

test('a draft that another tab started is followed', async () => {
  let asked = 0;
  const app = await openWithDrafts({'POST /api/fact-sheet/draft': refuse('A draft is already being written.'),
    'GET /api/fact-sheet/draft': () => (asked += 1) === 1 ? {status: 'idle'} : asked < 4 ? {status: 'running'} : drafted});
  await app.press(app.pane().find('button', 'Read the résumé'));
  assert.equal(app.box().value, drafted.text);
  assert.doesNotMatch(app.pane().textContent, /already being written/);
});

/* A new résumé is read at once */

const readings = app => app.calls.filter(key => key === 'POST /api/fact-sheet/draft').length;
const readLink = app => app.pane().find('button', 'Read the résumé');
const offersReading = app => [readLink(app).className, readLink(app).hidden || readLink(app).parentNode.hidden, readLink(app).disabled];
const dropNote = app => app.pane().find('b', 'Drop your résumé here').parentNode.children[1].textContent;
const errors = app => app.pane().all().filter(node => node.classList.contains('error') && !node.hidden).map(node => node.textContent);
const waitingSign = app => app.pane().all().find(node => node.classList.contains('run'));
const promise = 'PDF, up to 10 pages. The file stays on this computer.';

// Like the server: a new file drops the draft, and a started one is done at the third question about it.
function draftServer(...results) {
  let draft = {status: 'idle'}, left = 0, stored = {present: false};
  const change = cv => () => { draft = {status: 'idle'}; return stored = cv; };
  return {
    '/api/cv': () => stored, 'PUT /api/cv': change(uploaded), 'DELETE /api/cv': change({present: false}),
    'POST /api/fact-sheet/draft': () => { left = 2; return draft = {status: 'running'}; },
    'GET /api/fact-sheet/draft': () => draft.status === 'running' && !left-- ? draft = results.shift() : draft
  };
}

const bothPages = [
  ['set-up', '', {}, async app => { await app.openStep('Role'); await app.openStep('Résumé'); },
    async app => { await app.openStep('AI tool'); await app.press(app.pane().find('button', 'Check again')); await app.openStep('Résumé'); }],
  ['Settings', '#settings/cv', {'/api/setup': {...done, finished: true}}, async app => { await app.go('#settings/role'); await app.go('#settings/cv'); },
    async app => { await app.go('#settings/ai'); await app.press(app.pane().find('button', 'Check again')); await app.go('#settings/cv'); }]
];

for (const [where, hash, setup, reopen, checkTool] of bothPages) {
  const open = (answers = {}, ...results) => openPage({hash, answers: {...setup, ...draftServer(...(results.length ? results : [drafted, second])), ...answers}});

  test(`${where}: a résumé is read as soon as it is added, once, and a new file is read again`, async () => {
    const app = await open();
    assert.equal(dropNote(app), promise + ' The app then sends its text to Claude Code, which reads it and drafts your fact sheet.');
    assert.equal(readings(app), 0);
    await chooseFile(app, pdf());
    assert.equal(readings(app), 1);
    assert.equal(app.pane().find('textarea', 'Your fact sheet').value, drafted.text);
    assert.equal(readLink(app).parentNode.hidden, true);
    await reopen(app);
    assert.equal(readings(app), 1);
    await chooseFile(app, pdf('new.pdf'));
    assert.equal(readings(app), 2);
    assert.match(app.pane().textContent, /When did Beacon start\?/);
    // A check of the tool that got no answer says nothing about it, so the file is read then too.
    const unsure = await open({'/api/ai/status': {accounts: {claude: timedOut}}});
    await chooseFile(unsure, pdf());
    assert.equal(readings(unsure), 1);
  });

  test(`${where}: a résumé that is there already, was removed or was not accepted is not read`, async () => {
    const app = await open({'/api/cv': uploaded});
    await reopen(app);
    await checkTool(app);
    await app.press(app.pane().find('button', 'Remove'));
    assert.equal(readings(app), 0);
    for (const cv of [{present: false}, uploaded]) {
      const failed = await open({'/api/cv': cv, 'PUT /api/cv': refuse('The résumé has more than 10 pages.')});
      await chooseFile(failed, pdf());
      await chooseFile(failed, pdf('cv.pdf', 'no pdf'));
      await reopen(failed);
      assert.equal(readings(failed), 0);
    }
  });

  test(`${where}: with a tool that is not ready nothing is read or promised, and the link reads once the tool is ready`, async () => {
    const app = await open({'/api/ai/status': {accounts: {claude: missing}}});
    assert.equal(dropNote(app), promise);
    await chooseFile(app, pdf());
    assert.equal(readings(app), 0);
    assert.match(app.pane().textContent, /Claude Code is set to read it and is not ready\. Set up your AI tool first/);
    assert.deepEqual(offersReading(app), ['link', false, true]);
    app.state['/api/ai/status'] = {accounts: {claude: signedIn}};
    await checkTool(app);
    assert.equal(readings(app), 0);
    assert.deepEqual(offersReading(app), ['link', false, false]);
    await app.press(readLink(app));
    assert.equal(readings(app), 1);
    assert.equal(app.pane().find('textarea', 'Your fact sheet').value, drafted.text);
  });

  test(`${where}: the link reads a résumé that was there before, and again after a reading that failed`, async () => {
    const app = await open({'/api/cv': uploaded}, {status: 'failed', error: 'Claude Code reached its usage limit.'}, drafted);
    assert.deepEqual(offersReading(app), ['link', false, false]);
    await app.press(readLink(app));
    assert.deepEqual([readings(app), errors(app)], [1, ['Claude Code reached its usage limit.']]);
    assert.deepEqual(offersReading(app), ['link', false, false]);
    await app.press(readLink(app));
    assert.deepEqual([readings(app), errors(app)], [2, []]);
    assert.equal(app.pane().find('textarea', 'Your fact sheet').value, drafted.text);
  });

  test(`${where}: the waiting sign is the app's mark with its arrow`, async () => {
    const answer = held({status: 'failed', error: 'Stopped.'});
    const app = await open({'POST /api/fact-sheet/draft': answer.answer});
    await chooseFile(app, pdf());
    const sign = waitingSign(app), row = sign.parentNode;
    assert.deepEqual([sign.tagName, sign.className, sign.getAttribute('aria-hidden')], ['SPAN', 'mark run', 'true']);
    assert.deepEqual(sign.all().map(node => [node.tagName, node.getAttribute('href')]), [['SVG', null], ['USE', '#i-arrow']]);
    assert.equal(row.hidden, false);
    assert.deepEqual([row.children[1].getAttribute('role'), row.children[1].textContent], ['status', 'Reading your résumé with Claude Code…']);
    assert.equal(app.pane().all().some(node => node.classList.contains('set-busy')), false);
    await answer.release();
    assert.equal(row.hidden, true);
  });
}

// The wait for the old file is still out when the new one is read. Nothing it brings may count.
for (const [moment, held_] of [['it was already asking', 'question'], ['the new reading has not started yet', 'start']]) {
  for (const outcome of ['no draft', 'an error']) {
    test(`a new file during a reading, when ${moment}: the old wait ends without a word, also on ${outcome}`, async () => {
      let old, asked = 0, started = 0, begin;
      const late = () => outcome === 'an error' ? Promise.reject(new Error('The app did not answer.')) : {status: 'idle'};
      const app = await openPage({answers: {'/api/cv': uploaded, 'PUT /api/cv': uploaded,
        'POST /api/fact-sheet/draft': () => (started += 1) === 2 && held_ === 'start' ? new Promise(resolve => { begin = resolve; }) : {status: 'running'},
        'GET /api/fact-sheet/draft': () => {
          asked += 1;
          if (asked === 1) return {status: 'idle'};
          if (held_ === 'question' && asked === 2) return new Promise(resolve => { old = () => resolve(late()); });
          if (held_ === 'start' && started === 2 && !begin.done) return late();
          return asked < 500 ? {status: 'running'} : drafted;  // It ends by itself, so a failed check cannot hang the run.
        }}});
      await app.press(readLink(app));
      await chooseFile(app, pdf());
      if (held_ === 'question') old();
      else { begin.done = true; begin({status: 'running'}); }
      await settle();
      assert.equal(readings(app), 2);
      assert.deepEqual(errors(app), []);
      assert.equal(waitingSign(app).parentNode.hidden, false);
      asked = 500;
      await settle();
      assert.equal(app.pane().find('textarea', 'Your fact sheet').value, drafted.text);
      assert.deepEqual(errors(app), []);
    });
  }
}

test('the question after a refused start that is answered after Remove is not used', async () => {
  let asked = 0, tell;
  const app = await openPage({answers: {'/api/cv': uploaded, 'DELETE /api/cv': {present: false},
    'POST /api/fact-sheet/draft': refuse('A draft is already being written.'),
    'GET /api/fact-sheet/draft': () => (asked += 1) === 1 ? {status: 'idle'} : new Promise(resolve => { tell = resolve; })}});
  await app.press(readLink(app));
  await app.press(app.pane().find('button', 'Remove'));
  tell({status: 'running'});
  await settle();
  assert.deepEqual([errors(app), waitingSign(app).parentNode.hidden], [[], true]);
});

test('an upload that fails after Remove says nothing, and the next file can be chosen', async () => {
  let fail;
  const app = await openPage({answers: {'/api/cv': uploaded, 'DELETE /api/cv': {present: false},
    'PUT /api/cv': () => new Promise((_, reject) => { fail = reject; })}});
  await chooseFile(app, pdf());
  await app.press(app.pane().find('button', 'Remove'));
  fail(new Error('The résumé has more than 10 pages.'));
  await settle();
  assert.deepEqual([errors(app), readings(app)], [[], 0]);
  await chooseFile(app, pdf());
  assert.equal(app.calls.filter(key => key === 'PUT /api/cv').length, 2);
});

test('the arrow of the waiting sign moves, stands still with reduced motion, and the sliding bar is gone', () => {
  const css = read('static/app.css');
  assert.match(css, /\.mark\.run svg\{[^}]*animation:mark-run /);
  assert.match(css, /@keyframes mark-run\{/);
  assert.match(css, /@media\(prefers-reduced-motion:reduce\)\{[^@]*\.mark\.run svg\{animation:none\}/);
  assert.ok(css.indexOf('animation:mark-run') < css.indexOf('.mark.run svg{animation:none}'));  // The later rule wins.
  assert.doesNotMatch(css, /set-busy|set-slide/);
});

/* Role and place */

test('the role step saves the whole object, with a technology that was typed and not confirmed', async () => {
  const app = await openPage({answers: {'/api/setup': {finished: false, cv: true, role: false, where: false}}});
  assert.equal(app.$('#setup-next').disabled, true);
  await app.press(app.pane().find('button', /^Backend/));
  assert.match(app.pane().textContent, /What you get as a Backend Developer.*Jobs titled Backend Developer, API Developer\./);
  assert.match(app.pane().textContent, /NewsDocker, Software.*ConnectBackend lead, Recruiters.*PrepCoding patternsBackend craft/);
  await app.press(app.pane().find('button', '+ Django'));
  const add = app.pane().find('input', 'Add a technology');
  add.value = 'django';
  await app.press(add, 'keydown', {key: 'Enter'});
  add.value = ' Redis ';
  app.pane().field('Years of professional experience').value = '5';
  await app.press(app.pane().find('button', 'Mid'));
  await app.next();
  assert.deepEqual(app.log, [['PUT /api/role', {role: 'backend', technologies: ['Django', 'Redis'], years: 5, level: 'mid'}]]);
  assert.deepEqual(app.events, ['settings-saved']);
  assert.equal(app.step(), 'Where');
});

test('every role offers the AI technologies under their own heading, and a pick is saved', async () => {
  const app = await openPage({hash: '#settings/role', answers: {'/api/role': {role: 'backend', technologies: ['Claude'], years: 0, level: ''}}});
  const ai = () => app.pane().find('div', 'AI');
  const offered = () => ai().all().filter(node => node.tagName === 'BUTTON').map(node => node.textContent);
  const open = aiNames.filter(name => name !== 'Claude').map(name => '+ ' + name);
  assert.equal(ai().firstElementChild.textContent, 'AI');
  assert.deepEqual(offered(), open);
  await app.press(app.pane().find('button', /^Frontend/));
  assert.deepEqual(offered(), open);
  await app.press(app.pane().find('button', '+ Claude Code'));
  assert.deepEqual(offered(), open.filter(name => name !== '+ Claude Code'));
  await app.press(app.pane().find('button', 'Save'));
  assert.deepEqual(app.log, [['PUT /api/role', {role: 'frontend', technologies: ['Claude', 'Claude Code'], years: 0, level: ''}]]);
  assert.equal((await openPage({hash: '#settings/role'})).pane().find('div', 'AI').hidden, true);  // No role yet.
});

test('a role list that holds every AI name, in any case, leaves no empty AI group', async () => {
  const technologies = aiNames.map(name => name.toLowerCase());
  const app = await openPage({hash: '#settings/role', answers: {
    '/api/role': {role: 'backend', technologies: [], years: 0, level: ''}, '/api/role/presets': [{...presets[0], technologies}, presets[1]]}});
  assert.equal(app.pane().find('div', 'AI').hidden, true);
  assert.equal(app.pane().find('button', '+ Claude'), undefined);
  await app.press(app.pane().find('button', /^Frontend/));
  assert.equal(app.pane().find('div', 'AI').hidden, false);
});

test('the card of the role follows the picked role and leaves out a line without content', async () => {
  const app = await openPage({hash: '#settings/role', answers: {'/api/role': {role: 'backend', technologies: [], years: 5, level: 'mid'}}});
  const lines = () => app.pane().all().filter(node => node.classList.contains('set-get') && !node.hidden).map(node => node.textContent);
  assert.deepEqual(lines(), ['MatchesJobs titled Backend Developer, API Developer.', 'NewsDocker, Software', 'ConnectBackend lead, Recruiters', 'PrepCoding patternsBackend craft']);
  await app.press(app.pane().find('button', /^Frontend/));
  assert.deepEqual(lines(), ['MatchesJobs titled Frontend Developer, UI Engineer.', 'NewsJavaScript, Web platform', 'ConnectHead of frontend']);
  await app.press(app.pane().find('button', /^Backend/));
  assert.equal(app.calls.filter(call => call.includes('/preview')).length, 2);  // An answer is kept.
  const other = await openPage({hash: '#settings/role', answers: {'/api/role/preview?role=backend': refuse('Stopped.')}});
  assert.equal(other.pane().all().filter(node => node.classList.contains('set-get') && !node.hidden).length, 0);
  await other.press(other.pane().find('button', /^Backend/));
  assert.deepEqual(other.pane().all().filter(node => node.classList.contains('set-get') && !node.hidden).length, 1);
});

test('the place step picks from the lists and leaves the home country out of them', async () => {
  const app = await openPage({answers: {'/api/setup': {finished: false, cv: true, role: true, where: false}}});
  const home = app.pane().field('Home country');
  home.value = 'PT';
  await app.press(home, 'change');
  const pick = async (label, value) => { const list = app.pane().find('select', label); list.value = value; await app.press(list, 'change'); };
  const look = app.pane().find('select', 'Add a place to look in');
  assert.deepEqual(look.children.map(option => option.textContent), ['+ Add', 'EU', 'Spain', 'United Kingdom']);
  await pick('Add a place where you need no visa', 'EU');
  await pick('Add a place to look in', 'GB');
  assert.deepEqual(look.children.map(option => option.textContent), ['+ Add', 'EU', 'Spain']);
  // The names come in small letters. The page shows a capital and sends them back as they came.
  assert.deepEqual(app.pane().find('select', 'Add a language').children.map(option => [option.value, option.textContent]), [['', '+ Add'], ['portuguese', 'Portuguese']]);
  await pick('Add a language', 'portuguese');
  await app.press(app.pane().find('button', 'Remove English'));
  assert.match(app.pane().textContent, /You live in Portugal and can work without a visa in the EU\. The search also looks in the United Kingdom and keeps/);
  assert.match(app.pane().textContent, /Portugal \(home\)/);
  await app.next();
  assert.deepEqual(app.log, [['PUT /api/location', {country: 'PT', cities: [], other_cities: 'remote_only', visa_free: ['EU'], look_in: ['GB'], languages: ['portuguese']}]]);
});

test('the sentence about places says what the search does with them', () => {
  const places = new Map([['PT', {name: 'Portugal'}], ['ES', {name: 'Spain'}], ['GB', {name: 'United Kingdom'}],
    ['EU', {name: 'the EU', countries: ['ES', 'PT']}], ['EUROPE', {name: 'Europe', countries: ['ES', 'GB', 'PT']}]]);
  const text = values => whereSentence({country: 'PT', cities: [], visa_free: [], look_in: [], ...values}, places).flat().join('');
  assert.equal(text({country: ''}), 'Choose your home country. The search starts from there.');
  assert.equal(text({}), 'You live in Portugal. The search stays inside that country.');
  assert.equal(text({country: 'GB'}), 'You live in the United Kingdom. The search stays inside that country.');
  assert.equal(text({cities: ['Lisbon', 'Porto'], visa_free: ['EU'], look_in: ['ES', 'EU']}),
    'You live in Lisbon and Porto, Portugal and can work without a visa in the EU. The search stays inside those places.');
  assert.equal(text({visa_free: ['EU'], look_in: ['EUROPE']}),
    'You live in Portugal and can work without a visa in the EU. The search also looks in the rest of Europe and keeps the jobs there that sponsor a visa.');
  assert.equal(placeText('Central African Republic'), 'the Central African Republic');
  assert.equal(placeText('Cook Islands'), 'the Cook Islands');
  assert.equal(placeText('Congo'), 'Congo');
  assert.deepEqual(['english', 'norwegian bokmål', 'serbo-croatian'].map(languageText), ['English', 'Norwegian Bokmål', 'Serbo-Croatian']);
});

test('a save that fails shows the sentence of the server and keeps what was typed', async () => {
  const app = await openPage({answers: {'/api/setup': {finished: false, cv: true, role: false, where: false},
    'PUT /api/role': () => { throw new Error('technologies must be a list of up to 30 names.'); }}});
  await app.press(app.pane().find('button', /^Frontend/));
  await app.next();
  assert.equal(app.$('#setup-error').textContent, 'technologies must be a list of up to 30 names.');
  assert.equal(app.$('#setup-error').hidden, false);
  assert.equal(app.step(), 'Role');
  assert.equal(app.pane().find('button', /^Frontend/).getAttribute('aria-pressed'), 'true');
  assert.equal(app.$('#setup-next').disabled, false);
});

test('a pane that could not load shows no empty form that could be saved over the stored values', async () => {
  const app = await openPage({hash: '#settings/writing', answers: {'/api/writing-rules': () => { throw new Error('Could not load.'); }}});
  assert.match(app.pane().textContent, /Could not load\./);
  assert.equal(app.pane().find('button', 'Save'), undefined);
  app.state['/api/writing-rules'] = {rules: 'Plain words.', never_use: ['synergy']};
  await app.press(app.pane().find('button', 'Try again'));
  assert.equal(app.pane().find('textarea', 'Your rules').value, 'Plain words.');
});

/* Job sites, finish and skip */

test('a switch sends the whole list at once, and a source that cannot run has no switch to press', async () => {
  const app = await openPage({answers: {'/api/setup': done}});
  assert.equal(app.step(), 'Job sites');
  assert.match(app.pane().textContent, /1 on.*Runs only when you live or look for work in Türkiye\./);
  const [himalayas, kariyer] = ['Read Himalayas', 'Read Kariyer.net'].map(name => app.pane().find('button', name));
  assert.equal(himalayas.getAttribute('role'), 'switch');
  assert.equal(himalayas.getAttribute('aria-checked'), 'true');
  assert.deepEqual([kariyer.disabled, kariyer.getAttribute('aria-checked')], [true, 'false']);
  himalayas.click();
  assert.equal(himalayas.getAttribute('aria-checked'), 'false');
  await settle();
  assert.deepEqual(app.log, [['PUT /api/sources', {off: ['Himalayas', 'Landing.jobs']}]]);
  assert.deepEqual(app.events, ['settings-saved']);
});

test('an answer about the sources that was asked for before a switch was pressed does not undo it', async () => {
  const app = await openPage({answers: {'/api/setup': done}});
  const himalayas = app.pane().find('button', 'Read Himalayas'), old = held(structuredClone(app.state['/api/sources']));
  const state = app.state['/api/sources'];
  app.state['GET /api/sources'] = old.answer;
  await app.go('#settings/search');
  await app.press(himalayas);  // Pressed and saved while the old answer is on its way.
  assert.equal(state.sources[0].on, false);
  await old.release();
  assert.equal(himalayas.getAttribute('aria-checked'), 'false');
});

test('two switches pressed quickly are both kept, and a refused one goes back', async () => {
  const app = await openPage({answers: {'/api/setup': done}});
  app.pane().find('button', 'Read Himalayas').click();
  app.pane().find('button', 'Read Landing.jobs').click();
  await settle();
  assert.deepEqual(app.log.map(([, sent]) => sent.off), [['Himalayas', 'Landing.jobs'], ['Himalayas']]);
  app.state['PUT /api/sources'] = () => { throw new Error('off must be a list of source names.'); };
  await app.press(app.pane().find('button', 'Read Himalayas'));
  assert.equal(app.pane().find('button', 'Read Himalayas').getAttribute('aria-checked'), 'false');
  assert.match(app.pane().textContent, /off must be a list of source names\./);
});

test('Finish saves the end of the set-up, starts the search and opens the matches, in this order', async () => {
  const app = await openPage({answers: {'/api/setup': done}});
  assert.equal(app.$('#setup-next').textContent, 'Finish and run the first search');
  let hashAtSearch;
  app.state['POST /api/jobs/search'] = () => { hashAtSearch = app.hash(); return {started: true}; };
  await app.next();
  assert.deepEqual(app.log, [['PUT /api/setup', {finished: true}], ['POST /api/jobs/search']]);
  assert.equal(hashAtSearch, '');
  assert.equal(app.hash(), '#jobs');
  await app.go('#dashboard');
  assert.equal(app.shown(), 'view-dashboard');
});

test('Finish saves what was typed in a step, but not a fact sheet', async () => {
  const app = await openPage({answers: {'/api/setup': done}});
  await app.openStep('Résumé');
  await app.type(app.pane().find('textarea', 'Your fact sheet'), '- Built Atlas');
  await app.type(app.pane().field('Name'), 'Alex Morgan');
  await app.openStep('Job sites');
  await app.next();
  assert.deepEqual(app.log, [['PUT /api/profile', {...profile, name: 'Alex Morgan'}], ['PUT /api/setup', {finished: true}], ['POST /api/jobs/search']]);
});

test('Finish asks the user to check contact details that came from the résumé, and saves them only after that', async () => {
  const app = await openWithDrafts({'/api/setup': done});
  await app.openStep('Résumé');
  await app.readAs(drafted);
  await app.openStep('Job sites');
  await app.next();
  assert.deepEqual([app.step(), app.$('#setup-error').textContent], ['Résumé', 'Check your contact details, then save.']);
  assert.equal(app.$('#setup-next').disabled, false);
  assert.deepEqual(app.log, [['POST /api/fact-sheet/draft']]);
  await app.next();
  assert.deepEqual(app.log.slice(1).map(([key]) => key), ['PUT /api/fact-sheet', 'PUT /api/profile']);
  await app.openStep('Job sites');
  await app.next();
  assert.deepEqual(app.log.slice(3), [['PUT /api/setup', {finished: true}], ['POST /api/jobs/search']]);
});

test('contact details that the user typed over the suggested ones are saved by Finish', async () => {
  const app = await openWithDrafts({'/api/setup': done});
  await app.openStep('Résumé');
  await app.readAs({...drafted, suggested_profile: {...profile, name: 'Alex Morgn'}});
  await app.type(app.pane().field('Name'), 'Alex Morgan');
  await app.openStep('Job sites');
  await app.next();
  assert.deepEqual(app.log.slice(1).map(([key]) => key), ['PUT /api/profile', 'PUT /api/setup', 'POST /api/jobs/search']);
  assert.equal(app.log[1][1].name, 'Alex Morgan');
});

test('Finish waits for a switch that is still being saved', async () => {
  const saving = held({watchlist: 0, sources: []}), app = await openPage({answers: {'/api/setup': done, 'PUT /api/sources': saving.answer}});
  await app.press(app.pane().find('button', 'Read Himalayas'));
  await app.next();
  assert.deepEqual(app.log.map(([key]) => key), ['PUT /api/sources']);
  await saving.release();
  assert.deepEqual(app.log.map(([key]) => key), ['PUT /api/sources', 'PUT /api/setup', 'POST /api/jobs/search']);
});

test('Finish cannot be pressed twice', async () => {
  const saving = held({...done, finished: true}), app = await openPage({answers: {'/api/setup': done, 'PUT /api/setup': saving.answer}});
  await app.next();
  assert.deepEqual([app.$('#setup-next').disabled, app.$('#setup-skip').disabled], [true, true]);
  app.$('#setup-next').fire('click');  // Also when the second press comes before the button is off.
  app.$('#setup-skip').fire('click');
  await saving.release();
  assert.deepEqual(app.log, [['PUT /api/setup', {finished: true}], ['POST /api/jobs/search']]);
});

test('Finish without a role or a home country names the step and starts no search', async () => {
  const app = await openPage({answers: {'/api/setup': {...done, role: false, where: false}}});
  await app.openStep('Job sites');
  await app.next();
  assert.deepEqual(app.log, []);
  assert.equal(app.$('#setup-error').textContent, 'The search needs steps 3 (Role) and 4 (Where) first.');
  assert.equal(app.shown(), 'view-setup');
  // A role that was picked and left by the tab of another step counts: it is saved first.
  await app.openStep('Role');
  await app.press(app.pane().find('button', /^Backend/));
  await app.openStep('Job sites');
  await app.next();
  assert.deepEqual(app.log.map(([key]) => key), ['PUT /api/role']);
  assert.equal(app.$('#setup-error').textContent, 'The search needs step 4 (Where) first.');
});

test('a search that the server refuses keeps the set-up page open with the reason', async () => {
  const app = await openPage({answers: {'/api/setup': done, 'POST /api/jobs/search': () => { throw new Error('Choose your role in Settings first.'); }}});
  await app.next();
  assert.equal(app.shown(), 'view-setup');
  assert.equal(app.$('#setup-error').textContent, 'Choose your role in Settings first.');
  assert.equal(app.hash(), '');
});

test('Skip opens Home with a line that names what is missing, until all of it is there', async () => {
  const app = await openPage({answers: {'/api/setup': {finished: false, cv: false, role: true, where: false}}});
  await app.skip();
  assert.deepEqual(app.log, [['PUT /api/setup', {finished: true}]]);
  assert.deepEqual(app.events, ['settings-saved']);  // The side bar stops saying that the daily run waits.
  assert.equal(app.shown(), 'view-dashboard');
  const line = app.$('#setup-line'), links = () => line.all().filter(node => node.tagName === 'A').map(node => [node.textContent, node.href]);
  assert.equal(line.hidden, false);
  assert.deepEqual(links(), [['Fact sheet', '#settings/cv'], ['Home country', '#settings/where']]);
  await app.go('#settings/cv');
  await app.type(app.pane().find('textarea', 'Your fact sheet'), '- Built Atlas');
  await app.press(app.pane().find('button', 'Save fact sheet'));
  assert.deepEqual(links(), [['Home country', '#settings/where']]);
  await app.go('#settings/where');
  app.pane().field('Home country').value = 'PT';
  await app.press(app.pane().find('button', 'Save'));
  assert.equal(line.hidden, true);
});

/* Settings */

test('the address opens a tab, an unknown one opens the first, and a tab writes the address', async () => {
  const app = await openPage({hash: '#settings/role', answers: {'/api/setup': {...done, finished: true}}});
  const open = () => app.$('#settings-tabs').children.filter(node => node.getAttribute('aria-selected') === 'true').map(node => node.textContent).join();
  assert.equal(app.shown(), 'view-settings');
  assert.equal(open(), 'Role');
  assert.deepEqual(app.$('#settings-tabs').children.map(node => node.textContent), ['You', 'Role', 'Where', 'Résumé', 'Writing', 'AI', 'Job search']);
  await app.press(app.$('#settings-tabs').children[6]);
  assert.equal(app.hash(), '#settings/search');
  assert.deepEqual([app.$('#settings-search').hidden, app.$('#settings-pane').hidden], [false, true]);
  const other = await openPage({hash: '#settings/nothing'});
  assert.match(other.pane().textContent, /Your name and contact details go at the top/);
});

test('the contact details typed in the set-up are the ones of the You tab', async () => {
  const app = await openPage();
  await app.type(app.pane().field('Name'), 'Alex Morgan');
  await app.go('#settings/you');
  assert.equal(app.pane().field('Name').value, 'Alex Morgan');
  assert.match(app.pane().textContent, /ALEX MORGAN.*Alex-Morgan-resume\.pdf/);
  await app.go('#dashboard');
  assert.equal(app.pane().field('Name').value, 'Alex Morgan');
});

test('the You tab saves the whole profile and completes the address of a link', async () => {
  const app = await openPage({hash: '#settings/you'});
  await app.type(app.pane().field('Name'), ' Alex Morgan ');
  await app.press(app.pane().find('button', 'Add a link'));
  app.pane().find('input', 'Label of the link').value = 'GitHub';
  app.pane().find('input', 'Address of the link').value = 'github.com/alexmorgan-example';
  await app.press(app.pane().find('button', 'Save'));
  assert.deepEqual(app.log, [['PUT /api/profile', {...profile, name: 'Alex Morgan', links: [{label: 'GitHub', url: 'https://github.com/alexmorgan-example'}]}]]);
  assert.match(app.pane().textContent, /Saved/);
  assert.equal(resumeName(' Alex  Morgan, Jr. '), 'Alex-Morgan-Jr-resume.pdf');
  assert.equal(resumeName(''), 'resume.pdf');
});

test('the Writing tab saves the rules together with the words', async () => {
  const app = await openPage({hash: '#settings/writing', answers: {'/api/writing-rules': {rules: 'Plain words.', never_use: ['synergy']}}});
  const add = app.pane().find('input', 'Add a word or phrase');
  add.value = 'rockstar';
  add.focus();
  await app.press(add, 'keydown', {key: 'Enter'});
  assert.equal(app.page.activeElement, add);
  await app.press(app.pane().find('button', 'Save'));
  assert.deepEqual(app.log, [['PUT /api/writing-rules', {rules: 'Plain words.', never_use: ['synergy', 'rockstar']}]]);
});

test('the AI tab saves each choice with the whole object and keeps an order for the fallback', async () => {
  const app = await openPage({hash: '#settings/ai', answers: {'/api/ai/status': {accounts: {claude: signedIn, codex: signedIn}}}});
  const model = app.pane().find('input', 'Model of Claude Code');
  model.value = 'opus';
  await app.press(model, 'change');
  const checking = app.pane().find('select', 'Checking');
  checking.value = 'codex';
  await app.press(checking, 'change');
  await app.press(app.pane().find('button', 'If a tool fails, try the other one'));
  const last = app.log.at(-1)[1];
  assert.equal(app.log.length, 3);
  assert.equal(last.accounts.claude.model, 'opus');
  assert.deepEqual(last.tasks, {generation: 'claude', audit: 'codex', ranking: 'claude'});
  assert.deepEqual(last.fallback, {enabled: true, order: ['claude', 'codex']});
});

test('a choice on the AI tab that could not be saved goes back, with the reason next to it', async () => {
  const app = await openPage({hash: '#settings/ai', answers: {'/api/ai/status': {accounts: {claude: signedIn, codex: signedIn}}, 'PUT /api/ai/providers': refuse('The file could not be written.')}});
  const lines = () => app.pane().all().filter(node => node.classList.contains('error') && !node.hidden);
  const checking = app.pane().find('select', 'Checking'), fallback = app.pane().find('button', 'If a tool fails, try the other one');
  checking.value = 'codex';
  await app.press(checking, 'change');
  assert.equal(checking.value, 'claude');
  for (const control of [checking, fallback]) {
    if (control === fallback) await app.press(fallback);
    const [line, ...others] = lines();
    assert.deepEqual([line.textContent, line.getAttribute('role'), others.length], ['The file could not be written.', 'alert', 0]);
    const siblings = control.parentNode.parentNode.children;
    assert.equal(siblings.indexOf(line), siblings.indexOf(control.parentNode) + 1);
  }
  assert.equal(fallback.getAttribute('aria-checked'), 'false');
});

test('two choices on the AI tab that follow quickly are both saved', async () => {
  const app = await openPage({hash: '#settings/ai', answers: {'/api/ai/status': {accounts: {claude: signedIn, codex: signedIn}}}});
  for (const label of ['Checking', 'Ranking']) {
    const select = app.pane().find('select', label);
    select.value = 'codex';
    select.fire('change');
  }
  await settle();
  assert.deepEqual(app.log.at(-1)[1].tasks, {generation: 'claude', audit: 'codex', ranking: 'codex'});
});

test('the inputs of two tools have different names', async () => {
  const app = await openPage({hash: '#settings/ai'});
  const names = app.pane().all().filter(node => ['INPUT', 'SELECT'].includes(node.tagName)).map(node => node.getAttribute('aria-label'));
  assert.deepEqual(names, ['Model of Claude Code', 'Thinking of Claude Code', 'Model of Codex', 'Thinking of Codex', 'Command of the new tool', 'Writing', 'Checking', 'Ranking']);
});

test('a model that is being typed stays when the status arrives', async () => {
  let answer;
  const app = await openPage({hash: '#settings/ai', answers: {'/api/ai/status': () => new Promise(resolve => { answer = resolve; })}});
  const model = app.pane().find('input', 'Model of Claude Code');
  model.focus();
  model.value = 'op';
  answer({accounts: {claude: signedIn, codex: missing}});
  await settle();
  assert.match(app.pane().textContent, /Signed in/);
  assert.equal(model.value, 'op');
});

test('a command of the user is added as a list of arguments, and removing it gives its tasks back', async () => {
  const app = await openPage({hash: '#settings/ai'});
  await app.press(app.pane().find('button', 'Add another tool by its command'));
  const command = app.pane().find('input', 'Command of the new tool');
  command.value = 'my-tool --name "two words" {schema}';
  await app.press(command, 'change');
  const added = app.log[0][1];
  assert.deepEqual(added.accounts['custom-1'], {label: 'Your own command', kind: 'custom', enabled: true, command: ['my-tool', '--name', 'two words', '{schema}']});
  assert.deepEqual(added.fallback.order, ['claude', 'codex', 'custom-1']);
  const writing = app.pane().find('select', 'Writing');
  writing.value = 'custom-1';
  await app.press(writing, 'change');
  await app.press(app.pane().find('button', 'Remove this tool'));
  const removed = app.log.at(-1)[1];
  assert.deepEqual(Object.keys(removed.accounts), ['claude', 'codex']);
  assert.equal(removed.tasks.generation, 'claude');
  assert.deepEqual(removed.fallback.order, ['claude', 'codex']);
});

test('a command line and its arguments turn into each other', () => {
  for (const parts of [['my-tool', '--json', '{schema}'], ['/opt/my tools/run', 'a"b c', "it's"]]) assert.deepEqual(commandParts(commandLine(parts)), parts);
  assert.deepEqual(commandParts('  '), []);
});

test('the test of a tool sends one live request and says how it went', async () => {
  const app = await openPage({hash: '#settings/ai', answers: {'POST /api/ai/providers/claude/test': {ok: true, detail: 'Live request succeeded.'}}});
  await app.press(app.pane().find('button', 'Test'));
  assert.deepEqual(app.log, [['POST /api/ai/providers/claude/test', {live: true}]]);
  assert.match(app.pane().textContent, /Claude Code works\. It answered in 1 second\./);
});

test('the switch in the list of sources is one node, so a new list keeps it', async () => {
  const app = await openPage({hash: '#settings/search', answers: {'/api/setup': {...done, finished: true}}});
  const node = app.Settings.sourceSwitch('Himalayas');
  assert.equal(app.Settings.sourceSwitch('Himalayas'), node);
  assert.deepEqual([node.disabled, node.getAttribute('aria-checked')], [false, 'true']);
  await app.press(node);
  assert.deepEqual(app.log, [['PUT /api/sources', {off: ['Himalayas', 'Landing.jobs']}]]);
});

test('the error lines of the set-up page and of the panes are announced', async () => {
  assert.match(template, /<\w+(?=[^>]*\sid="setup-error")(?=[^>]*\srole="alert")[^>]*>/);
  const app = await openPage({hash: '#settings/writing', answers: {'PUT /api/writing-rules': refuse('A rule is too long.')}});
  await app.press(app.pane().find('button', 'Save'));
  assert.equal(app.pane().find('p', 'A rule is too long.').getAttribute('role'), 'alert');
});

/* Hints that name Settings */

async function hint(message) {
  const app = await openPage({hash: '#jobs'});
  const node = new Item('p', app.page);
  vm.runInNewContext(`${helpers}\nerrorAt('#hint', message);`, {$: () => node, document: app.page, message});
  return node;
}

test('a message that names Settings gets one link to the tab it means', async () => {
  for (const [message, address] of [
    ['Choose your role in Settings first.', '#settings/role'], ['Set where you live in Settings first.', '#settings/where'],
    ['Your name is missing. Add it to your profile in Settings.', '#settings/you'],
    ['The saved search criteria cannot be read. Reset them in Settings first.', '#settings/search'], ['Change it in Settings.', '#settings']
  ]) {
    const node = await hint(message);
    assert.equal(node.textContent, message);
    assert.deepEqual(node.children.map(link => [link.tagName, link.textContent, link.href]), [['A', 'Settings', address]]);
    assert.equal(node.hidden, false);
  }
});

test('a message without the words stays as it is', async () => {
  const node = await hint('The Settings page is closed.');
  assert.deepEqual(node.childNodes, ['The Settings page is closed.']);
  assert.equal((await hint('')).hidden, true);
});

test('a message that holds markup is shown as text, and never gives the link its address', async () => {
  const message = '<a href="https://example.com">Set where you live in Settings first.</a>';
  const node = await hint(message);
  assert.equal(node.textContent, message);
  assert.deepEqual(node.children.map(link => link.href), ['#settings/where']);
});

/* What Settings changes in the job list. The real script runs on the ids of the page. */

const verdicts = read('static/job-verdict.js'), jobList = read('static/jobs.js');
const safeLink = read('static/workspace.js').match(/^function isSafeLink.*$/m)[0];
const monitor = {enabled: true, auto_prepare: true, daily_time: '07:00', evaluation_limit: 20, today_limit: 10, last_run_day: null};
const sourceRow = (source, values = {}) => ({source, places: 'Remote jobs worldwide', enabled: true, status: 'ok', detail: '3 new', checked_at: null, ...values});

async function openJobs(answers = {}) {
  const calls = [], listeners = {}, nodes = {};
  const state = {'/api/jobs': [], '/api/jobs/today': [], '/api/jobs/new-today': [], '/api/jobs/week': [], '/api/jobs/preparation/queue': [],
    '/api/jobs/status': {settings: monitor, sources: [], searching: false, run_error: '', last_result: null}, ...answers};
  const page = {activeElement: null, createElement: tag => new Item(tag, page), createElementNS: (_, tag) => new Item(tag, page), createTextNode: text => text,
    querySelectorAll: () => [], addEventListener: (type, listener) => { listeners[type] = listener; }};
  const $ = selector => nodes[selector] ||= Object.assign(new Item('div', page), {closest: () => new Item('details', page)});
  const context = vm.createContext({
    $, document: page, console, Option: function () { return new Item('option', page); }, Intl, URL, setTimeout() {}, clearTimeout() {}, setInterval() {},
    api: async (path, {method = 'GET'} = {}) => {
      calls.push(method + ' ' + path);
      const answer = state[method + ' ' + path] ?? state[path];
      return structuredClone(typeof answer === 'function' ? answer() : answer);
    },
    Settings: {sourceSwitch: name => Object.assign(new Item('button', page), {source: name})}, toast() {},
    localStorage: {getItem: () => null, setItem() {}}, window: {addEventListener() {}}, location: {hash: '#jobs'}, localDate: () => '2026-01-05',
    renderJobDescription() {}, getComputedStyle: () => ({getPropertyValue: () => '260px'})
  });
  vm.runInContext(`${helpers}\n${safeLink}\n${verdicts}\n${jobList}`, context);
  await settle();
  assert.equal($('#jobs-error').textContent, '');  // The script shows its own faults there.
  return {$, calls, listeners, state, run: code => vm.runInContext(code, context)};
}

test('a source that is switched off stays in the list with its switch, and one that is gone is retired', async () => {
  const {$} = await openJobs({'/api/jobs/status': {settings: monitor, searching: false, run_error: '', last_result: null, sources: [
    sourceRow('Himalayas'), sourceRow('Remote OK', {enabled: false, status: 'pending', detail: 'Switched off in Settings.'}), sourceRow('Old Jobs', {places: undefined, enabled: false})]}});
  const switches = id => $(id).all().filter(node => node.source).map(node => node.source);
  assert.deepEqual(switches('#jobs-sources'), ['Himalayas', 'Remote OK']);
  assert.match($('#jobs-sources').textContent, /Remote OKoffRemote jobs worldwide · Switched off\./);
  assert.match($('#jobs-retired-sources').textContent, /^Old Jobs/);
  assert.deepEqual(switches('#jobs-retired-sources'), []);
});

test('while the set-up is open no run is promised, and both places link to it', async () => {
  const status = values => ({settings: monitor, sources: [], searching: false, run_error: '', last_result: null, waiting_for_setup: true, ...values});
  const app = await openJobs({'/api/jobs/status': status()}), {$} = app;
  const sentence = 'The daily search starts when you finish the set-up.';
  const places = () => [$('#runline-text'), $('#jobs-list')];
  for (const place of places()) {
    assert.ok(place.textContent.includes(sentence), place.textContent);
    assert.deepEqual(place.all().filter(node => node.tagName === 'A').map(node => [node.textContent, node.href]), [['finish the set-up', '#dashboard']]);
    assert.doesNotMatch(place.textContent, /07:00/);
  }
  // Finish or Skip in another tab: the next look at the status brings the time back.
  app.state['/api/jobs/status'] = status({waiting_for_setup: false});
  await app.run('pollRunStatus()');
  await settle();
  assert.match($('#runline-text').textContent, /^Next run today 07:00$/);
  assert.match($('#jobs-list').textContent, /Today's search runs at 07:00\./);
  // A paused run does not start with the end of the set-up either.
  app.state['/api/jobs/status'] = status({settings: {...monitor, enabled: false}});
  await app.run('loadJobs()');
  assert.equal($('#runline-text').textContent, 'Daily run paused');
  assert.match($('#jobs-list').textContent, /daily search is paused/);
  assert.doesNotMatch(template, /Daily run at \d/);  // The text before the first answer.
});

test('the job list is loaded again after a setting changed', async () => {
  const {calls, listeners} = await openJobs();
  const loads = () => calls.filter(call => call === 'GET /api/jobs').length;
  assert.equal(loads(), 1);
  listeners['settings-saved']();
  await settle();
  assert.equal(loads(), 2);
});

test('a setting of the daily run that could not be saved shows the sentence of the server', async () => {
  const {$, calls} = await openJobs({'PUT /api/jobs/settings': refuse('Invalid monitor setting: daily_time')});
  $('#jobs-daily-time').value = '25:00';
  $('#jobs-daily-time').fire('change');
  await settle();
  assert.ok(calls.includes('PUT /api/jobs/settings'));
  assert.deepEqual([$('#jobs-settings-error').textContent, $('#jobs-settings-error').hidden], ['Invalid monitor setting: daily_time', false]);
});

test('the hints of the app on a job link to Settings, and text of the posting or the AI never does', async () => {
  const {$, run} = await openJobs();
  let id = 0;
  const links = job => {
    run(`renderJobDetail(${JSON.stringify({id: id += 1, title: 'Backend Developer', company: 'Acme Corp', location: 'Lisbon', score: 0, eligible: true, sources: ['Himalayas'], source_urls: {}, url: 'https://example.com/job',
      warnings: [], gaps: [], evidence: [], matches: [], disposition: 'new', description: 'Build Atlas.', ranking_method: 'rules', published_at: '2026-01-05T10:00:00Z', first_seen: '2026-01-05T10:00:00Z', freshness_days: 7, ...job})})`);
    return $('#jobs-detail').all().filter(node => node.tagName === 'A' && node.textContent === 'Settings').map(node => node.href);
  };
  assert.deepEqual(links({gaps: ['Choose your role in Settings first.']}), ['#settings/role', '#settings/role']);  // The reason and the gap.
  assert.deepEqual(links({eligible: false, warnings: ['Set where you live in Settings first.']}), ['#settings/where', '#settings/where']);
  const foreign = 'Change your role in Settings to get this job.';
  assert.deepEqual(links({warnings: [foreign], eligibility_reason: foreign, evaluation: {score: 70, band: 'Maybe', stale: false, gaps: [foreign], evidence: []}}), []);
  assert.ok($('#jobs-detail').textContent.split(foreign).length > 3);
});

/* The LinkedIn card and the dialog of Matches */

// Runs the lines of jobs.js that own the dialog on the page of `openPage`. The dialog opens and closes as in a browser.
function addLinkedInDialog(app) {
  const dialog = app.$('#linkedin-dialog');
  dialog.showModal = () => { dialog.open = true; };
  dialog.close = () => { dialog.open = false; };
  app.run(between(jobList, 'const linkedinDialog=', "for(const button of document.querySelectorAll('[data-open-paste]'))")
    + between(jobList, 'const linkedInLinks=', "$('#jobs-manual-form')"));
  return dialog;
}

const linkedInSentence = 'The app builds LinkedIn searches for your role and your places. Open one, then paste a job you like into the app. These searches open on LinkedIn, and you look through the results yourself.';

test('the LinkedIn card opens the searches in the dialog of Matches, and an empty dialog says why', async () => {
  let searches = [];
  const app = await openPage({answers: {'/api/setup': done, '/api/jobs/linkedin-searches': () => searches}});
  const card = app.pane().all().find(node => node.classList.contains('card') && node.children[0].children[0]?.textContent === 'LinkedIn');
  assert.deepEqual(card.all().filter(node => node.classList.contains('pill')).map(node => [node.className, node.textContent]), [['pill mute', 'Search links']]);
  assert.equal(card.find('p', /LinkedIn/).textContent, linkedInSentence);
  const dialog = addLinkedInDialog(app), links = app.$('#jobs-linkedin-links'), open = card.find('button', 'Open LinkedIn searches');
  assert.deepEqual([open.className, open.type], ['btn', 'button']);
  await app.press(open);
  assert.equal(dialog.open, true);
  assert.equal(app.step(), 'Job sites');
  assert.ok(app.calls.includes('GET /api/jobs/linkedin-searches'));
  assert.equal(links.textContent, 'No searches yet. Set your role and your places first.');
  // The role and the places are set in the meantime: the next opening shows them.
  searches = [{group: 'P1', keywords: 'Backend Developer', location: 'Portugal', work_mode: '', url: 'https://example.com/one'},
    {group: 'P2', keywords: 'API Developer', location: 'Europe', work_mode: 'remote', url: 'https://example.com/two'}];
  await app.press(app.$('#close-linkedin'));
  assert.equal(dialog.open, false);
  await app.press(open);
  assert.deepEqual(links.children.map(node => node.textContent), ['Best fit', 'Backend Developer · PortugalOpen', 'Wider', 'API Developer · Europe · remoteOpen']);
  assert.deepEqual(links.all().filter(node => node.tagName === 'A').map(link => [link.href, link.target, link.rel]),
    [['https://example.com/one', '_blank', 'noopener noreferrer'], ['https://example.com/two', '_blank', 'noopener noreferrer']]);
  assert.deepEqual(links.all().filter(node => node.tagName === 'A').map(link => [link.className, link.textContent, link.getAttribute('aria-label')]),
    [['btn sm', 'Open', 'Open Backend Developer · Portugal on LinkedIn'], ['btn sm', 'Open', 'Open API Developer · Europe · remote on LinkedIn']]);
});

test('the Job search tab of Settings has the LinkedIn card above Sources, and its button opens the dialog', async () => {
  const app = await openPage({hash: '#settings/search', answers: {'/api/setup': {...done, finished: true}, '/api/jobs/linkedin-searches': []}});
  // index.html puts Sources into this stack, and the script puts the card in front of it.
  assert.match(template, /id="settings-search-side"><section class="card"><div class="card-h"><h2>Sources</);
  const [card, sources] = app.$('#settings-search-side').children;
  assert.deepEqual([card.className, sources.tagName], ['card', 'SECTION']);
  assert.equal(card.find('h2', 'LinkedIn').textContent, 'LinkedIn');
  assert.deepEqual(card.all().filter(node => node.classList.contains('pill')).map(node => [node.className, node.textContent]), [['pill mute', 'Search links']]);
  assert.equal(card.find('p', /LinkedIn/).textContent, linkedInSentence);
  const dialog = addLinkedInDialog(app), open = card.find('button', 'Open LinkedIn searches');
  assert.deepEqual([open.className, open.type], ['btn', 'button']);
  await app.press(open);
  assert.equal(dialog.open, true);
  assert.ok(app.calls.includes('GET /api/jobs/linkedin-searches'));
  assert.equal(app.hash(), '#settings/search');
});

test('a LinkedIn error of an earlier opening that arrives late does not replace the newer searches', async () => {
  let fail;
  let answer = () => new Promise((_, reject) => { fail = reject; });
  const app = await openPage({answers: {'/api/setup': done, '/api/jobs/linkedin-searches': () => answer()}});
  addLinkedInDialog(app);
  const open = app.$('#jobs-linkedin-open');
  await app.press(open);
  await app.press(app.$('#close-linkedin'));
  answer = () => [{group: 'P1', keywords: 'Backend Developer', location: 'Portugal', work_mode: '', url: 'https://example.com/one'}];
  await app.press(open);
  fail(new Error('Stopped.'));
  await settle();
  assert.equal(app.$('#jobs-linkedin-links').textContent, 'Best fitBackend Developer · PortugalOpen');
});

test('the LinkedIn window has no fold-out list and says what to do with a search', () => {
  const dialog = template.match(/<dialog id="linkedin-dialog"[\s\S]*?<\/dialog>/)[0];
  assert.doesNotMatch(dialog, /<details|<summary/);
  assert.match(dialog, /LinkedIn searches<\/h2><p class="subtle">Open one on LinkedIn\. Found a job you like\? Use "Paste a job"\.<\/p>/);
  assert.match(dialog, /<div id="jobs-linkedin-links" class="linkedin-list"><\/div>/);
});

test('the LinkedIn window shows nothing that is not from its own opening', async () => {
  const pending = [], found = [{group: 'P1', keywords: 'Backend Developer', location: 'Portugal', work_mode: '', url: 'https://example.com/one'}];
  const app = await openPage({answers: {'/api/setup': done, '/api/jobs/linkedin-searches': () => new Promise((resolve, reject) => pending.push({resolve, reject}))}});
  addLinkedInDialog(app);
  const open = app.$('#jobs-linkedin-open'), close = app.$('#close-linkedin'), links = app.$('#jobs-linkedin-links');
  // An answer and an error that arrive after the window was closed are not written.
  for (const arrive of [request => request.resolve(found), request => request.reject(new Error('Stopped.'))]) {
    await app.press(open);
    await app.press(close);
    arrive(pending.at(-1));
    await settle();
    assert.equal(links.textContent, '');
  }
  // A reopened window is empty until its own answer arrives.
  await app.press(open);
  pending.at(-1).resolve(found);
  await settle();
  assert.equal(links.textContent, 'Best fitBackend Developer · PortugalOpen');
  await app.press(close);
  await app.press(open);
  assert.equal(links.textContent, '');
  pending.at(-1).resolve([]);
  await settle();
  assert.equal(links.textContent, 'No searches yet. Set your role and your places first.');
});

/* The LinkedIn reader: a source that is off until it is asked for */

const readerSentence = "LinkedIn's terms do not allow programs to read its pages. Switched on, the app reads a few public job pages a day without signing in. LinkedIn can refuse it at any time; the app then waits until the next day.";
const notices = node => node.all().filter(item => item.classList.contains('source-notice')).map(item => item.textContent);

test('the LinkedIn reader has its sentence on the set-up page, and only its own switch asks for it', async () => {
  const sources = {watchlist: 0, sources: [{name: 'Himalayas', places: 'Remote jobs worldwide', on: true, available: true},
    {name: 'LinkedIn', places: 'The places of your LinkedIn searches', on: false, available: true, notice: readerSentence}]};
  const app = await openPage({answers: {'/api/setup': done, '/api/sources': sources}});
  const press = name => app.press(app.pane().find('button', 'Read ' + name));
  const checked = () => app.pane().find('button', 'Read LinkedIn').getAttribute('aria-checked');
  assert.deepEqual([notices(app.pane()), checked()], [[readerSentence], 'false']);
  await press('Himalayas');
  await press('LinkedIn');
  assert.deepEqual([notices(app.pane()), checked()], [[readerSentence], 'true']);
  await press('Himalayas');
  await press('LinkedIn');
  assert.deepEqual(app.log.map(([, sent]) => sent), [{off: ['Himalayas']}, {off: ['Himalayas'], opt_in: ['LinkedIn']},
    {off: []}, {off: ['LinkedIn']}]);
  assert.equal(checked(), 'false');
});

test('a switch of the LinkedIn reader that could not be saved goes back, also when another save waits', async () => {
  const sources = {watchlist: 0, sources: [{name: 'Himalayas', places: 'Remote jobs worldwide', on: true, available: true},
    {name: 'LinkedIn', places: 'Your searches', on: false, available: true, notice: readerSentence}]};
  const app = await openPage({answers: {'/api/setup': done, '/api/sources': sources,
    'PUT /api/sources': sent => { if (sent.opt_in) throw new Error('Save failed.'); return sources; }}});
  app.pane().find('button', 'Read LinkedIn').click();
  app.pane().find('button', 'Read Himalayas').click();
  await settle();
  assert.equal(app.pane().find('button', 'Read LinkedIn').getAttribute('aria-checked'), 'false');
});

test('the source list of the Job search tab shows the sentence under the LinkedIn reader, switched on or off', async () => {
  for (const enabled of [false, true]) {
    const {$} = await openJobs({'/api/jobs/status': {settings: monitor, searching: false, run_error: '', last_result: null,
      sources: [sourceRow('Himalayas'), sourceRow('LinkedIn', {enabled, notice: readerSentence})]}});
    assert.deepEqual(notices($('#jobs-sources')), [readerSentence]);
  }
});
