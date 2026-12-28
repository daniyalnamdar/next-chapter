const test = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {createRequire} = require('node:module');

// Use the established offline DOM fixture without registering its tests.
const fixturePath = join(__dirname, 'settings.test.js');
const fixture = readFileSync(fixturePath, 'utf8').split('/* The set-up page */')[0];
const {openPage, done} = new Function('require', '__dirname', fixture + '\nreturn {openPage, done};')
  (createRequire(fixturePath), __dirname);
const notice = "LinkedIn's terms do not allow programs to read its pages.";
const sourceAnswer = on => ({watchlist: 0, sources: [
  {name: 'Himalayas', places: 'Remote jobs worldwide', on: true, available: true},
  {name: 'LinkedIn', places: 'Your searches', on, available: true, notice}
]});

test('review: another tab switching LinkedIn off cannot be undone by an unrelated switch', async () => {
  let state = sourceAnswer(true);
  const app = await openPage({answers: {'/api/setup': done, '/api/sources': () => state,
    'PUT /api/sources': sent => {
      state.sources.forEach(source => { source.on = source.notice
        ? Boolean(sent.opt_in?.includes(source.name) && !sent.off.includes(source.name))
        : !sent.off.includes(source.name); });
      return state;
    }}});
  assert.equal(app.pane().find('button', 'Read LinkedIn').getAttribute('aria-checked'), 'true');
  state = sourceAnswer(false); // Another tab saved Off after this page loaded On.
  await app.press(app.pane().find('button', 'Read Himalayas'));
  assert.equal(state.sources.find(source => source.name === 'LinkedIn').on, false,
    JSON.stringify(app.log));
});

test('review: the notice is still shown after an unrelated source switch fails', async () => {
  const app = await openPage({answers: {'/api/setup': done, '/api/sources': sourceAnswer(false),
    'PUT /api/sources': () => { throw new Error('Save failed.'); }}});
  await app.press(app.pane().find('button', 'Read Himalayas'));
  assert.ok(app.pane().all().some(node => node.classList.contains('source-notice') && node.textContent === notice));
  assert.equal(app.pane().find('button', 'Read LinkedIn').getAttribute('aria-checked'), 'false');
});
