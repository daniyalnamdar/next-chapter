// Every job in Matches says where it comes from, and the Source filter offers what the open tab holds.
const test = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const vm = require('node:vm');

const read = path => readFileSync(join(__dirname, '../src/next_chapter/web', path), 'utf8');
const app = read('static/app.js');
const script = [app.slice(app.indexOf('function element('), app.indexOf('let toastTimer')),
  read('static/workspace.js').match(/^function isSafeLink.*$/m)[0], read('static/job-verdict.js'), read('static/jobs.js')].join('\n');
const settle = async () => { for (let turn = 0; turn < 8; turn++) await new Promise(resolve => setImmediate(resolve)); };

class Node {
  constructor(tag) { Object.assign(this, {tagName: tag.toUpperCase(), childNodes: [], attributes: {}, listeners: {}, dataset: {}, style: {}, className: '', value: ''}); }
  get classList() { return {toggle() {}, add() {}, contains: name => this.className.split(' ').includes(name)}; }
  get children() { return this.childNodes.filter(node => node instanceof Node); }
  get childElementCount() { return this.children.length; }
  get textContent() { return this.childNodes.map(node => node instanceof Node ? node.textContent : node).join(''); }
  set textContent(text) { this.childNodes = [String(text)]; }
  set innerHTML(_) { throw new Error('innerHTML is not allowed.'); }
  append(...nodes) { this.childNodes.push(...nodes); }
  replaceChildren(...nodes) { this.childNodes = nodes; }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  getAttribute(name) { return this.attributes[name] ?? null; }
  addEventListener(type, listener) { (this.listeners[type] ||= []).push(listener); }
  fire(type) { for (const listener of this.listeners[type] || []) listener({target: this, currentTarget: this}); }
  querySelector() { return null; }
  querySelectorAll() { return []; }
  all() { return this.children.flatMap(child => [child, ...child.all()]); }
  byClass(name) { return this.all().filter(node => node.classList.contains(name)); }
}

// As in a browser: a new set of options selects the first, and a value that no option has selects none.
class Select extends Node {
  get value() { return this.selected?.value ?? ''; }
  set value(value) { this.selected = this.children?.find(option => option.value === value) ?? null; }
  replaceChildren(...nodes) { super.replaceChildren(...nodes); this.selected = nodes[0] ?? null; }
  get names() { return this.children.map(option => option.textContent); }
  get shown() { return this.selected?.textContent ?? ''; }
}

let lastId = 0;
function job(sources, extra = {}) {
  const id = ++lastId, links = Object.fromEntries(sources.map(name => [name, `https://example.com/${id}/${encodeURIComponent(name)}`]));
  return {id, title: 'Job ' + id, company: 'Example Co', location: 'Lisbon', description: '', sources, source_urls: links,
    url: links[sources[0]], published_at: new Date().toISOString(), first_seen: new Date().toISOString(), found_day: '2026-01-05',
    disposition: 'new', eligible: true, eligibility_tag: 'remote', score: 80, freshness_days: 30, warnings: [], ...extra};
}

async function openJobs(answers = {}) {
  const state = {'/api/jobs': [], '/api/jobs/today': [], '/api/jobs/new-today': [], '/api/jobs/week': [], '/api/jobs/preparation/queue': [],
    '/api/jobs/status': {settings: {enabled: true, auto_prepare: false, daily_time: '07:00', evaluation_limit: 20, today_limit: 10, last_run_day: null},
      sources: [], searching: false, run_error: '', last_result: null}, ...answers};
  const nodes = {'#jobs-source': new Select('select')};
  const $ = selector => nodes[selector] ||= new Node('div');
  const any = new Node('option');
  any.textContent = 'All sources';
  $('#jobs-source').replaceChildren(any);
  Object.assign($('#jobs-filter'), {value: 'inbox'});
  Object.assign($('#jobs-age'), {value: '0'});
  Object.assign($('#jobs-min-score'), {value: '60'});
  const context = vm.createContext({
    $, console, Intl, URL, setTimeout() {}, clearTimeout() {}, setInterval() {},
    document: {createElement: tag => new Node(tag), createElementNS: (_, tag) => new Node(tag), createTextNode: text => text,
      querySelectorAll: () => [], addEventListener() {}},
    api: async path => {
      if (state[path] instanceof Error) throw state[path];
      return structuredClone(state[path]);
    },
    toast() {}, localStorage: {getItem: () => null, setItem() {}}, window: {addEventListener() {}}, location: {hash: '#dashboard'},
    localDate: () => '2026-01-05', formatDate: day => day, renderJobDescription() {}, getComputedStyle: () => ({getPropertyValue: () => '260px'})
  });
  vm.runInContext(script, context);
  await settle();
  assert.equal($('#jobs-error').textContent, '');
  const run = code => vm.runInContext(code, context);
  const select = $('#jobs-source');
  return {$, state, run, select,
    tab: name => run(`selectJobTab('${name}')`),
    choose: (id, value) => { $(id).value = value; $(id).fire(id === '#jobs-keyword' ? 'input' : 'change'); },
    reload: async () => { await run('loadJobs()'); assert.equal($('#jobs-error').textContent, ''); },
    titles: () => $('#jobs-list').byClass('row-t').map(node => node.textContent).sort(),
    // The pills of the first row and of the pane, for the one job of the All new tab.
    row: () => $('#jobs-list').byClass('row-tags')[0].children,
    pane: () => $('#jobs-detail').byClass('d-tags')[0].children};
}

async function oneJob(one) {
  const page = await openJobs({'/api/jobs': [one]});
  page.tab('new');
  return page;
}

const pillOf = page => page.row().at(-1);
const assertPill = (pill, text, title, spoken) => {
  assert.equal(pill.className, 'pill mute pill-source');
  assert.equal(pill.textContent, text);
  assert.equal(pill.title, title);
  assert.equal(pill.getAttribute('role'), 'img');
  assert.equal(pill.getAttribute('aria-label'), spoken);
};

test('a row ends with one quiet pill that names the source', async () => {
  const page = await oneJob(job(['freehire']));
  page.run("previousJobVisit='2000-01-01';renderJobs()");
  assert.deepEqual(page.row().map(pill => pill.textContent), ['Remote', 'Not prepared', 'New', 'freehire']);
  assertPill(pillOf(page), 'freehire', 'freehire', 'Source: freehire');
  assert.equal(pillOf(page).tagName, 'SPAN');  // A row is a button, so it holds no link.
});

test('a pasted job reads Manual and an imported job reads the name its file gave', async () => {
  for (const name of ['Manual', 'manual import', 'Kariyer.net']) {
    assertPill(pillOf(await oneJob(job([name]))), name, name, 'Source: ' + name);
  }
});

test('several sources show the one whose link the job opens, then how many more, with every name in the title', async () => {
  for (const [opened, rest] of [['freehire', 'LinkedIn, Arbeitnow'], ['LinkedIn', 'Arbeitnow, freehire'], ['Arbeitnow', 'LinkedIn, freehire']]) {
    const one = job(['Arbeitnow', 'LinkedIn', 'freehire']);
    one.url = one.source_urls[opened];
    const names = `${opened}, ${rest}`;
    assertPill(pillOf(await oneJob(one)), opened + ' +2', names, 'Sources: ' + names);
  }
});

test('where two sources share the link, or none has it, the order the server picks a link in decides', async () => {
  const shared = job(['Arbeitnow', 'LinkedIn']);
  shared.source_urls.LinkedIn = shared.source_urls.Arbeitnow;
  assert.equal(pillOf(await oneJob(shared)).title, 'LinkedIn, Arbeitnow');
  const neither = job(['Arbeitnow', 'LinkedIn', 'freehire'], {url: 'https://example.com/earlier'});
  assert.equal(pillOf(await oneJob(neither)).title, 'LinkedIn, Arbeitnow, freehire');
});

test('a long or hostile source name is text only, and is cut inside the pill', async () => {
  const long = 'A very long source name '.repeat(4).trim(), hostile = '<img src=x onerror=alert(1)>';
  for (const name of [long, hostile]) {
    const page = await oneJob(job([name, 'zz']));
    const pill = pillOf(page), [shown, more] = pill.children;
    assert.deepEqual(shown.childNodes, [name]);
    assert.equal(more.textContent, ' +1');  // Its own part, so the cut never takes the count.
    assert.equal(pill.title, name + ', zz');
    assert.deepEqual(page.pane().at(-2).children[0].childNodes, [name]);
  }
  const css = read('static/app.css');
  assert.match(css, /^\.pill-source\{min-width:0;max-width:100%\}$/m);
  assert.match(css, /^\.pill-source::before\{flex:none\}$/m);
  assert.match(css, /^\.pill-source>:first-child\{overflow:hidden;text-overflow:ellipsis\}$/m);
});

test('the pane names every source, as a link only where its address is safe', async () => {
  const one = job(['Arbeitnow', 'Himalayas', 'LinkedIn', 'Manual', 'freehire']);
  one.source_urls = {LinkedIn: 'https://example.com/linkedin', freehire: 'http://example.com/freehire',
    Arbeitnow: 'javascript:alert(1)', Himalayas: 'data:text/html,x'};
  one.url = one.source_urls.freehire;
  const pills = (await oneJob(one)).pane().filter(node => node.classList.contains('pill-source'));
  assert.deepEqual(pills.map(pill => [pill.textContent, pill.tagName, pill.href, pill.target, pill.rel]), [
    ['freehire', 'A', 'http://example.com/freehire', '_blank', 'noopener noreferrer'],
    ['Himalayas', 'SPAN', undefined, undefined, undefined],
    ['Manual', 'SPAN', undefined, undefined, undefined],
    ['LinkedIn', 'A', 'https://example.com/linkedin', '_blank', 'noopener noreferrer'],
    ['Arbeitnow', 'SPAN', undefined, undefined, undefined]
  ]);
  assert.ok(pills.every(pill => pill.className === 'pill mute pill-source' && pill.title === pill.textContent));
});

test('a row with no source name shows no pill', async () => {
  const page = await openJobs();
  for (const sources of [undefined, [], ['']]) {
    const row = page.run(`jobCard(${JSON.stringify(job([], {sources}))},{score:80},false)`);
    assert.equal(row.byClass('pill-source').length, 0);
  }
});

// One job of each kind, spread over the tabs.
function tabs() {
  const linkedIn = job(['LinkedIn'], {title: 'Only LinkedIn'}),
    both = job(['freehire', 'LinkedIn'], {title: 'Both'}),
    low = job(['Landing.jobs'], {title: 'Low fit', score: 55}),
    saved = job(['Arbeitnow'], {title: 'Saved one', disposition: 'saved'}),
    applied = job(['Manual'], {title: 'Applied one', disposition: 'applied', application_id: 1}),
    skipped = job(['Himalayas'], {title: 'Skipped one', disposition: 'ignored'});
  return {'/api/jobs': [linkedIn, both, low, saved, applied, skipped], '/api/jobs/new-today': [linkedIn],
    '/api/jobs/today': [both], '/api/jobs/week': [both, saved]};
}

test('the filter lists All sources first, then the sources of the open tab in a steady order', async () => {
  const page = await openJobs(tabs());
  for (const [name, ...sources] of [['new-today', 'LinkedIn'], ['today', 'LinkedIn', 'freehire'], ['week', 'Arbeitnow', 'LinkedIn', 'freehire'],
    ['new', 'LinkedIn', 'freehire'], ['saved', 'Arbeitnow'], ['applied', 'Manual']]) {
    page.tab(name);
    assert.deepEqual(page.select.names, ['All sources', ...sources], name);
    assert.equal(page.select.shown, 'All sources', name);
  }
  page.tab('new');
  page.choose('#jobs-filter', 'ignored');
  assert.deepEqual(page.select.names, ['All sources', 'Himalayas']);
});

test('a job of two sources is under both, and the choice works with the other filters and across tabs', async () => {
  const page = await openJobs(tabs());
  page.tab('new');
  page.choose('#jobs-source', 'freehire');
  assert.deepEqual(page.titles(), ['Both']);
  page.choose('#jobs-source', 'LinkedIn');
  assert.deepEqual(page.titles(), ['Both', 'Only LinkedIn']);
  // A search that matches nothing leaves the choice alone.
  page.choose('#jobs-keyword', 'nothing like this');
  assert.deepEqual(page.titles(), []);
  assert.equal(page.select.shown, 'LinkedIn');
  page.choose('#jobs-keyword', 'only');
  assert.deepEqual(page.titles(), ['Only LinkedIn']);
  page.choose('#jobs-keyword', '');
  for (const [name, titles] of [['new-today', ['Only LinkedIn']], ['today', ['Both']], ['week', ['Both']], ['new', ['Both', 'Only LinkedIn']]]) {
    page.tab(name);
    assert.equal(page.select.shown, 'LinkedIn', name);
    assert.deepEqual(page.titles(), titles, name);
  }
});

test('a choice with no job in the tab, or under the other filters, goes back to All sources', async () => {
  const page = await openJobs(tabs()), badge = page.$('#jobs-filter-badge');
  page.tab('new');
  page.choose('#jobs-source', 'LinkedIn');
  page.tab('saved');
  assert.equal(page.select.shown, 'All sources');
  assert.deepEqual(page.titles(), ['Saved one']);
  assert.equal(badge.hidden, true);
  page.tab('new');
  page.choose('#jobs-min-score', '50');
  page.choose('#jobs-source', 'Landing.jobs');
  assert.deepEqual(page.titles(), ['Low fit']);
  page.choose('#jobs-min-score', '60');
  assert.equal(page.select.shown, 'All sources');
  assert.deepEqual(page.titles(), ['Both', 'Only LinkedIn']);
  assert.equal(badge.hidden, true);
});

test('the badge on Filters counts the source filter on every tab', async () => {
  const page = await openJobs(tabs()), badge = page.$('#jobs-filter-badge');
  assert.equal(badge.hidden, true);
  page.choose('#jobs-source', 'LinkedIn');
  assert.equal(badge.hidden, false);
  page.tab('new');
  assert.equal(badge.hidden, false);
  page.choose('#jobs-source', '');
  assert.equal(badge.hidden, true);
});

test('the choice stays through a refresh, also when a list fails to load, and drops when its jobs are gone', async () => {
  const answers = tabs(), page = await openJobs(answers);
  page.tab('week');
  page.choose('#jobs-source', 'freehire');
  const options = [...page.select.children];
  await page.reload();
  assert.equal(page.select.shown, 'freehire');
  assert.ok(options.every((option, index) => page.select.children[index] === option), 'an open list was rebuilt');
  page.state['/api/jobs/week'] = new Error('offline');
  await page.reload();
  assert.equal(page.select.shown, 'freehire');
  page.state['/api/jobs/week'] = [answers['/api/jobs'][3]];
  await page.reload();
  assert.equal(page.select.shown, 'All sources');
  assert.deepEqual(page.select.names, ['All sources', 'Arbeitnow']);
  assert.deepEqual(page.titles(), ['Saved one']);
  assert.equal(page.$('#jobs-filter-badge').hidden, true);
});

// A job stored by an older version has only `source`.
const oldJob = () => job(['Manual'], {sources: undefined, source_urls: undefined, source: 'Manual'});

test('a job with one source and no list of sources has its pill and stands under it in the filter', async () => {
  const page = await openJobs({'/api/jobs': [oldJob(), job(['freehire'])]});
  page.run('renderJobDetail=()=>{}');  // The pane has its own test.
  page.tab('new');
  assert.deepEqual(page.select.names, ['All sources', 'Manual', 'freehire']);
  page.choose('#jobs-source', 'Manual');
  assert.equal(page.titles().length, 1);
  assertPill(pillOf(page), 'Manual', 'Manual', 'Source: Manual');
});

test('the pane of a job with no list of sources opens and says where it came from', async () => {
  const page = await oneJob(oldJob());
  assert.equal(page.pane().at(-1).textContent, 'Manual');
  assert.match(page.$('#jobs-detail').byClass('job-posting-meta')[0].textContent, / · via Manual · /);
});
