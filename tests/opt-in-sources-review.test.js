const test = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {createRequire} = require('node:module');

// Reuse the existing offline DOM fixtures without registering their tests.
const fixturePath = join(__dirname, 'settings.test.js');
const fixture = readFileSync(fixturePath, 'utf8');
const setupFixture = fixture.split('/* The set-up page */')[0];
const jobsFixture = fixture.slice(fixture.indexOf("const verdicts = read('static/job-verdict.js')"))
  .split("test('a source that is switched off stays in the list")[0];
const {openPage, openJobs, done, monitor, sourceRow} = new Function('require', '__dirname',
  setupFixture + jobsFixture + '\nreturn {openPage, openJobs, done, monitor, sourceRow};')
  (createRequire(fixturePath), __dirname);
const names = ['Kariyer.net', 'Relocate.me', 'Landing.jobs'];
const notices = node => node.all().filter(item => item.classList.contains('source-notice')).map(item => item.textContent);
const sourceAnswer = on => ({watchlist: 0, sources: [
  {name: 'Himalayas', places: 'Remote jobs worldwide', on: true, available: true},
  ...names.map(name => ({name, places: 'Your places', on, available: true, notice: `${name}: consent notice.`}))
]});

for (const name of names) {
  test(`review: ${name} shows its notice in both lists and only its own switch names it`, async () => {
    const answer = sourceAnswer(false);
    const app = await openPage({answers: {'/api/setup': done, '/api/sources': answer,
      'PUT /api/sources': sent => {
        for (const source of answer.sources) source.on = source.notice
          ? !sent.off.includes(source.name) && (sent.opt_in?.includes(source.name) || source.on)
          : !sent.off.includes(source.name);
        return answer;
      }}});
    assert.deepEqual(notices(app.pane()), names.map(name => `${name}: consent notice.`));
    await app.press(app.pane().find('button', `Read ${name}`));
    assert.deepEqual(app.log.at(-1)[1], {off: [], opt_in: [name]});
    assert.equal(answer.sources.find(source => source.name === name).on, true);
    assert.ok(answer.sources.filter(source => names.includes(source.name) && source.name !== name).every(source => !source.on));
    await app.press(app.pane().find('button', `Read ${name}`));
    assert.deepEqual(app.log.at(-1)[1], {off: [name]});
    for (const enabled of [false, true]) {
      const {$} = await openJobs({'/api/jobs/status': {settings: monitor, searching: false, run_error: '', last_result: null,
        sources: [sourceRow(name, {enabled, notice: `${name}: consent notice.`})]}});
      assert.deepEqual(notices($('#jobs-sources')), [`${name}: consent notice.`]);
    }
  });

  test(`review: a stale Settings tab cannot turn ${name} back on with another switch`, async () => {
    let answer = sourceAnswer(true);
    const app = await openPage({answers: {'/api/setup': done, '/api/sources': () => answer,
      'PUT /api/sources': sent => {
        for (const source of answer.sources) source.on = source.notice
          ? !sent.off.includes(source.name) && (sent.opt_in?.includes(source.name) || source.on)
          : !sent.off.includes(source.name);
        return answer;
      }}});
    answer = sourceAnswer(true);
    answer.sources.find(source => source.name === name).on = false;
    await app.press(app.pane().find('button', 'Read Himalayas'));
    assert.equal(answer.sources.find(source => source.name === name).on, false);
    assert.deepEqual(app.log.at(-1)[1], {off: ['Himalayas']});
  });
}
