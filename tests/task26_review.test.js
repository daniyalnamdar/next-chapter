const test = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {createContext, runInContext} = require('node:vm');
const {execFileSync} = require('node:child_process');

const read = name => readFileSync(join(__dirname, '../src/next_chapter/web/static', name), 'utf8');
const app = read('app.js');
const formatter = app.slice(app.indexOf('const formatTimestamp'), app.indexOf('});', app.indexOf('const formatTimestamp')) + 3);
const workspace = read('workspace.js');

for (const field of ['last_synced', 'updated_at']) {
  test(`calendar refresh displays its saved ${field} without reporting an error`, async () => {
    const nodes = new Map(), errors = new Map();
    const $ = selector => {
      if (!nodes.has(selector)) nodes.set(selector, {textContent: '', setAttribute() {}});
      return nodes.get(selector);
    };
    const context = createContext({$, console, URL, Event,
      api: async () => ({connected: field === 'last_synced', [field]: '2026-01-05T12:00:00+00:00'}),
      loadSelectedTasks: async () => {}, document: {dispatchEvent() {}},
      errorAt: (selector, message) => errors.set(selector, message)});
    // Include all timestamp helpers that this script actually defines. A removed helper must not be mocked in.
    runInContext(workspace.slice(workspace.indexOf('function isSafeLink'), workspace.indexOf('function metric')), context);
    runInContext(formatter + '; let calendarPending=false, calendarStatus={};' +
      workspace.slice(workspace.indexOf('function renderConnection'), workspace.indexOf("$('#calendar-refresh').addEventListener")), context);
    await runInContext('refreshCalendar()', context);
    assert.equal(errors.get('#task-error'), '');
    assert.match($('#calendar-updated').textContent, field === 'last_synced' ? /^Synced .+/ : /^Local snapshot .+/);
    assert.equal($('#calendar-refresh').disabled, false);
  });
}

test('saved timestamps with offsets cross dates and daylight saving in the browser zone', () => {
  const shown = (TZ, value) => execFileSync(process.execPath, ['-e',
    `${formatter};process.stdout.write(formatTimestamp(${JSON.stringify(value)}))`],
  {env: {...process.env, TZ}}).toString();
  assert.match(shown('America/New_York', '2026-01-05T01:30:00+03:00'), /4 Jan 2026.*17:30/);
  assert.match(shown('America/New_York', '2026-07-05T01:30:00+03:00'), /4 Jul 2026.*18:30/);
  assert.match(shown('Asia/Tokyo', '2026-01-05T23:30:00-05:00'), /6 Jan 2026.*13:30/);
});

for (const initial of ['light', 'dark']) {
  for (const fail of [false, true]) {
    test(`theme toggle from ${initial} keeps the label and pressed state consistent when saving ${fail ? 'fails' : 'succeeds'}`, async () => {
      const nodes = new Map(), handlers = new Map(), writes = [];
      const $ = selector => {
        if (!nodes.has(selector)) nodes.set(selector, {textContent: '', attributes: {},
          setAttribute(name, value) { this.attributes[name] = value; },
          addEventListener(name, callback) { handlers.set(name, callback); }});
        return nodes.get(selector);
      };
      const document = {documentElement: {dataset: {theme: initial}}};
      const context = createContext({$, document, api: async (path, options) => {
        writes.push({path, value: JSON.parse(options.body)});
        if (fail) throw new Error('write failed');
      }});
      const source = read('workflow.js');
      runInContext(source.slice(source.indexOf("$('#theme-toggle').addEventListener")), context);
      await handlers.get('click')();
      const next = initial === 'dark' ? 'light' : 'dark', expected = fail ? initial : next;
      assert.deepEqual(writes, [{path: '/api/preferences/theme', value: {theme: next}}]);
      assert.equal(document.documentElement.dataset.theme, expected);
      assert.equal($('#theme-label').textContent, expected === 'dark' ? 'Light mode' : 'Dark mode');
      assert.equal($('#theme-toggle').attributes['aria-pressed'], String(expected === 'dark'));
      assert.equal($('#theme-toggle').disabled, false);
      assert.equal(Boolean($('#theme-status').textContent), fail);
    });
  }
}
