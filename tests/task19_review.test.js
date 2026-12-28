const test = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const Module = require('node:module');
const vm = require('node:vm');

// Reuse only the existing offline DOM/API stand-in, without registering its tests.
const filename = join(__dirname, 'settings.test.js');
const source = readFileSync(filename, 'utf8');
const harness = new Module(filename, module);
harness.filename = filename;
harness.paths = module.paths;
harness._compile(source.slice(0, source.indexOf("\ntest('")) + '\nmodule.exports = {openPage, held, aiNames, presets};', filename);
const {openPage, held, aiNames, presets} = harness.exports;
const saved = technologies => ({role: 'backend', technologies, years: 0, level: ''});
const buttons = (app, words) => app.pane().all().filter(node => node.tagName === 'BUTTON' && node.textContent === words);

test('an AI chip can be removed, reoffered and saved in both role screens', async () => {
  for (const hash of ['#settings/role', '#setup/role']) {
    const app = await openPage({hash, answers: {'/api/role': saved(['Claude'])}});
    if (hash.startsWith('#setup')) await app.openStep('Role');
    assert.equal(buttons(app, '+ Claude').length, 0);
    await app.press(app.pane().find('button', 'Remove Claude'));
    assert.equal(buttons(app, '+ Claude').length, 1);
    await app.press(app.pane().find('button', '+ Codex'));
    await app.press(app.pane().find('button', 'Save'));
    assert.deepEqual(app.log[0], ['PUT /api/role', saved(['Codex'])]);
  }
});

test('a manually picked AI name ignores case in the offer and preserves its spelling', async () => {
  const app = await openPage({hash: '#settings/role', answers: {'/api/role': saved(['claude'])}});
  assert.equal(buttons(app, '+ Claude').length, 0);
  await app.press(app.pane().find('button', '+ MCP'));
  await app.press(app.pane().find('button', 'Save'));
  assert.deepEqual(app.log[0], ['PUT /api/role', saved(['claude', 'MCP'])]);
});

test('a name shared by the common and AI lists is offered only once', async () => {
  const app = await openPage({hash: '#settings/role', answers: {
    '/api/role': saved([]), '/api/role/presets': [
      {...presets[0], technologies: [...presets[0].technologies, 'Claude']}, presets[1]]}});
  assert.equal(buttons(app, '+ Claude').length, 1);
});

test('an unavailable AI list reports the failure and retries without saving anything', async () => {
  let fails = true;
  const app = await openPage({hash: '#settings/role', answers: {
    '/api/role': saved(['Python']),
    '/api/role/ai-technologies': () => { if (fails) throw new Error('AI list unavailable'); return aiNames; }}});
  assert.match(app.pane().textContent, /AI list unavailable/);
  assert.equal(buttons(app, 'Save').length, 0);
  assert.deepEqual(app.log, []);
  fails = false;
  await app.press(app.pane().find('button', 'Try again'));
  assert.equal(buttons(app, '+ Claude').length, 1);
});

test('a slow AI list keeps a truthful loading state and draws when it arrives', async () => {
  const wait = held(aiNames);
  const app = await openPage({hash: '#settings/role', answers: {
    '/api/role': saved(['Python']), '/api/role/ai-technologies': wait.answer}});
  assert.equal(app.pane().textContent, 'Loading…');
  assert.equal(buttons(app, 'Save').length, 0);
  await wait.release();
  assert.equal(buttons(app, '+ Claude').length, 1);
});

test('AI offers at the 30-entry limit use the existing save error and keep the draft', async () => {
  const technologies = Array.from({length: 30}, (_, n) => 'Tool ' + n);
  const app = await openPage({hash: '#settings/role', answers: {
    '/api/role': saved(technologies),
    'PUT /api/role': value => { assert.equal(value.technologies.length, 31); throw new Error('technologies must have at most 30 entries.'); }}});
  assert.equal(buttons(app, '+ Claude').length, 1);
  await app.press(app.pane().find('button', '+ Claude'));
  await app.press(app.pane().find('button', 'Save'));
  assert.match(app.pane().textContent, /technologies must have at most 30 entries/);
  assert.ok(app.pane().find('button', 'Remove Claude'));
});

test('AI is an ordinary News filter with its count and first-appearance order', () => {
  const context = vm.createContext({$: () => ({addEventListener() {}}),
    document: {querySelectorAll: () => [], addEventListener() {}}});
  const news = vm.runInContext(readFileSync(join(__dirname, '../src/next_chapter/web/static/news.js'), 'utf8') + '\nNews;', context);
  const posts = [{topic: 'Software'}, {topic: 'AI'}, {topic: 'Go'}, {topic: 'AI'}];
  const choices = news.choices('stack', posts);
  assert.deepEqual(Array.from(choices, ({label, count}) => [label, count]), [['All', 4], ['Software', 1], ['AI', 2], ['Go', 1]]);
  assert.deepEqual(posts.filter(choices[2].matches), [posts[1], posts[3]]);
});
