const assert = require('node:assert/strict');
const {readFileSync, readdirSync} = require('node:fs');
const {join} = require('node:path');
const {test} = require('node:test');

test('tracker dates and times use an explicit locale', () => {
  const staticDir = join(__dirname, '../src/next_chapter/web/static');
  const implicitLocale = /\b(?:toLocaleString\s*\(\s*\)|toLocale(?:Date|Time)String\s*\(\s*undefined\b)/;
  for (const name of readdirSync(staticDir).filter(file => file.endsWith('.js'))) {
    assert.doesNotMatch(readFileSync(join(staticDir, name), 'utf8'), implicitLocale, name);
  }
});
