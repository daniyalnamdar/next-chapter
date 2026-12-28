// A saved time is shown in the computer's own time zone.
const test = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync, readdirSync} = require('node:fs');
const {join} = require('node:path');
const {execFileSync} = require('node:child_process');

const folder = join(__dirname, '../src/next_chapter/web/static');
const app = readFileSync(join(folder, 'app.js'), 'utf8');
const source = app.slice(app.indexOf('const formatTimestamp'), app.indexOf('});', app.indexOf('const formatTimestamp')) + 3);

test('a timestamp follows the time zone of the computer', () => {
  const shown = TZ => execFileSync(process.execPath, ['-e', `${source};process.stdout.write(formatTimestamp('2026-01-05T12:00:00Z'))`], {env: {...process.env, TZ}}).toString();
  assert.match(shown('UTC'), /5 Jan 2026.*12:00/);
  assert.match(shown('Asia/Tokyo'), /5 Jan 2026.*21:00/);
});

test('no script names a time zone of its own', () => {
  for (const name of readdirSync(folder).filter(name => name.endsWith('.js')))
    assert.doesNotMatch(readFileSync(join(folder, name), 'utf8'), /['"](Africa|America|Asia|Australia|Europe|Pacific)\//, name);
});

test('a lesson is dated by the day it was written where the computer is', () => {
  const prep = readFileSync(join(folder, 'prep.js'), 'utf8');
  const from = prep.indexOf('const written = item.lesson.generated_at');
  const lines = prep.slice(from, prep.indexOf('const text', from));
  const written = TZ => execFileSync(process.execPath, ['-e',
    `const item={lesson:{generated_at:'2026-01-06T01:00:00+00:00'}};${lines}process.stdout.write(date)`], {env: {...process.env, TZ}}).toString();
  assert.equal(written('America/New_York'), '2026-01-05');
  assert.equal(written('Asia/Tokyo'), '2026-01-06');
});
