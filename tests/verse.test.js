// The Persian verse on Home: the card and its switch in Settings. Every answer of the server is a stand-in.
const test = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {createRequire} = require('node:module');
const vm = require('node:vm');

const web = join(__dirname, '../src/next_chapter/web');
const read = path => readFileSync(join(web, path), 'utf8');
const html = read('templates/index.html'), css = read('static/app.css'), workspace = read('static/workspace.js');
// The daily reading of Home, with the link check that follows it.
const section = workspace.slice(workspace.indexOf('let readingPending'), workspace.indexOf('\n', workspace.indexOf('function isSafeLink')));
const settle = () => new Promise(resolve => setImmediate(resolve));

const poem = {text: 'خط یک\nخط دو', author: 'حافظ', work: 'غزل ۱', source: 'https://ganjoor.net/hafez/ghazal/sh1', mode: 'online', stale: false, fetched_date: '2026-09-23'};
const reading = extra => ({date: '2026-09-23', errors: [],
  quote: {text: 'Quote', author: 'Author', provider: 'ZenQuotes', mode: 'online', stale: false, fetched_date: '2026-09-23'}, ...extra});

function home() {
  const nodes = {}, asked = [];
  const $ = id => nodes[id] ||= {
    // What index.html hides is hidden at the start.
    hidden: new RegExp(`id="${id.slice(1)}"[^>]* hidden>`).test(html), textContent: '',
    addEventListener() {}, removeAttribute(name) { delete this[name]; }
  };
  // Each request waits until the test answers it.
  const api = path => new Promise(answer => asked.push({path, answer}));
  const context = vm.createContext({$, api, URL, formatDate: day => day, errorAt: (id, words) => { $(id).textContent = words; }});
  vm.runInContext(section, context);
  const run = code => vm.runInContext(code, context);
  return {$, asked, run, card: () => $('#verse-card'), async show(value) {
    run('loadDaily()');
    asked.at(-1).answer(reading(value));
    await settle();
  }};
}

test('the card stays away while the verse is switched off', async () => {
  const page = home();
  assert.equal(page.card().hidden, true);
  await page.show({});
  assert.equal(page.card().hidden, true);
  assert.equal(page.$('#daily-quote').textContent, 'Quote');
});

test('the card shows the couplet, the credit, the source link and how fresh it is', async () => {
  const page = home();
  await page.show({poem});
  assert.equal(page.card().hidden, false);
  assert.equal(page.$('#daily-poem').textContent, poem.text);
  assert.equal(page.$('#poem-credit').textContent, 'حافظ · غزل ۱');
  assert.deepEqual([page.$('#poem-author').hidden, page.$('#poem-author').href], [false, poem.source]);
  assert.equal(page.$('#poem-freshness').textContent, 'Fetched online · 2026-09-23');
  await page.show({poem: {...poem, stale: true}});
  assert.equal(page.$('#poem-freshness').textContent, 'Saved reading · 2026-09-23');
  await page.show({poem: {...poem, mode: 'local fallback', fetched_date: null}});
  assert.equal(page.$('#poem-freshness').textContent, 'Offline starter · online source unavailable');
});

test('a link that is not safe is not shown, and the one before it is taken away', async () => {
  for (const source of ['javascript:alert(1)', 'data:text/html,x', 'ganjoor.net/hafez', '', undefined]) {
    const page = home();
    await page.show({poem});
    await page.show({poem: {...poem, source}});
    assert.deepEqual([page.$('#poem-author').hidden, page.$('#poem-author').href], [true, undefined], String(source));
  }
});

test('without any couplet the card says so', async () => {
  const page = home();
  await page.show({poem: null});
  assert.equal(page.card().hidden, false);
  assert.equal(page.$('#daily-poem').textContent, 'شعر امروز در دسترس نیست.');
  assert.deepEqual([page.$('#poem-credit').textContent, page.$('#poem-author').hidden], ['', true]);
});

test('switching off takes the card away at once, and switching on reads Home again', async () => {
  const page = home();
  await page.show({poem});
  page.run('chooseVerse(false)');
  assert.equal(page.card().hidden, true);
  assert.equal(page.asked.length, 2);
  page.asked[1].answer(reading({}));
  await settle();
  page.run('chooseVerse(true)');
  page.asked[2].answer(reading({poem}));
  await settle();
  assert.equal(page.card().hidden, false);
});

test('an answer that was on its way when the switch was pressed is not shown', async () => {
  for (const [on, early, late] of [[false, {poem}, {}], [true, {}, {poem}]]) {
    const page = home();
    page.run('loadDaily()');
    page.run(`chooseVerse(${on})`);
    assert.equal(page.asked.length, 1);
    page.asked[0].answer(reading(early));
    await settle();
    assert.equal(page.card().hidden, true, `${on}: the old answer`);
    assert.equal(page.asked.length, 2, `${on}: Home is read again`);
    page.asked[1].answer(reading(late));
    await settle();
    assert.equal(page.card().hidden, !on, `${on}: the new answer`);
    assert.equal(page.asked.length, 2);
  }
});

test('the card stands beside the quote, right to left, hidden at first, with a link that opens apart', () => {
  const card = html.match(/<article[^>]*id="verse-card".*?<\/article>/)[0];
  assert.match(card, /^<article class="card reading-card poem-card" id="verse-card" hidden>/);
  assert.match(card, /Verse for today/);
  assert.match(card, /<blockquote id="daily-poem" lang="fa" dir="rtl">/);
  assert.match(card, /<a id="poem-author"[^>]* target="_blank" rel="noopener noreferrer" hidden>Ganjoor<\/a>/);
  assert.match(html, /<div class="reading-band">\s*<article class="card reading-card quote-card">.*<\/article>\s*<article [^>]*id="verse-card"/);
  assert.match(css, /\.reading-band\{display:grid;grid-auto-flow:column;grid-auto-columns:minmax\(0,1fr\);/);
  assert.match(css, /@media\(max-width:760px\)\{[\s\S]*?\.reading-band\{grid-auto-flow:row\}/);
});

/* The switch in Settings */

// The page stand-in of the Settings tests, without its tests.
const fixturePath = join(__dirname, 'settings.test.js');
const fixture = readFileSync(fixturePath, 'utf8').split('/* The set-up page */')[0];
const {openPage, settle: settled} = new Function('require', '__dirname', fixture + '\nreturn {openPage, settle};')(createRequire(fixturePath), __dirname);

async function settings(answers) {
  const app = await openPage({hash: '#settings/you', answers});
  app.run('var chosen = []; function chooseVerse(on) { chosen.push(on); }');
  const node = () => app.pane().find('button', 'A Persian verse on Home');
  return Object.assign(app, {node, checked: () => node().getAttribute('aria-checked'), chosen: () => [...app.run('chosen')],
    errors: () => app.pane().all().filter(item => item.classList.contains('error') && !item.hidden).map(item => item.textContent)});
}

test('the You tab has the switch, off at first, and saves a press at once', async () => {
  const app = await settings();
  assert.equal(app.node().getAttribute('role'), 'switch');
  assert.equal(app.checked(), 'false');
  await app.press(app.node());
  assert.equal(app.checked(), 'true');
  await app.press(app.node());
  assert.equal(app.checked(), 'false');
  assert.deepEqual(app.log, [['PUT /api/preferences/verse', {on: true}], ['PUT /api/preferences/verse', {on: false}]]);
  assert.deepEqual(app.chosen(), [true, false]);
});

test('the switch shows what was saved before', async () => {
  const app = await settings({'/api/preferences/verse': {on: true}});
  assert.equal(app.checked(), 'true');
});

test('a choice that could not be saved leaves the switch and Home as they were', async () => {
  const app = await settings({'PUT /api/preferences/verse': () => { throw new Error('Not saved.'); }});
  await app.press(app.node());
  assert.equal(app.checked(), 'false');
  assert.deepEqual(app.chosen(), []);
  assert.deepEqual(app.errors(), ['Not saved.']);
});

test('a second press while the first is saved sends nothing', async () => {
  let release;
  const app = await settings({'PUT /api/preferences/verse': () => new Promise(resolve => { release = resolve; })});
  app.node().click();
  app.node().click();
  await app.press(app.node());
  release({on: true});
  await settled();
  assert.equal(app.log.length, 1);
  assert.equal(app.checked(), 'true');
});

test('only a quote from ZenQuotes carries its credit and says when it was fetched', async () => {
  const page = home();
  const shown = () => [page.$('#quote-source').hidden, page.$('#quote-dot').hidden, page.$('#quote-freshness').textContent];
  await page.show({});
  assert.deepEqual(shown(), [false, false, 'Fetched online · 2026-09-23']);
  // content/quotes.json, both as the stand-in for a failed request and as a stored reading without a provider.
  for (const mode of ['local fallback', 'online']) {
    await page.show({quote: {text: 'Local', author: 'Next Chapter', mode, stale: false, fetched_date: '2026-09-23'}});
    assert.deepEqual([page.$('#quote-author').textContent, ...shown()], ['Next Chapter', true, true, ''], mode);
  }
});
