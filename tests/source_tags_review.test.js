// Review of the source tags: orders of events and odd names that source_tags.test.js leaves out.
const test = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');

// The fake page of source_tags.test.js, without running its tests a second time.
const harness = readFileSync(join(__dirname, 'source_tags.test.js'), 'utf8').split('const pillOf')[0];
const {openJobs, job} = new Function('require', '__dirname', harness + ';return {openJobs, job}')(require, __dirname);

test('review: a source added by a run is offered and the choice stays', async () => {
  const first = job(['freehire']), page = await openJobs({'/api/jobs': [first]});
  page.tab('new');
  page.choose('#jobs-source', 'freehire');
  page.state['/api/jobs'] = [first, job(['Arbeitnow'])];
  await page.reload();
  assert.deepEqual(page.select.names, ['All sources', 'Arbeitnow', 'freehire']);
  assert.equal(page.select.shown, 'freehire');
});

test('review: the search box takes no option away, and skipping the last job of a source drops the choice', async () => {
  const only = job(['freehire']), other = job(['Arbeitnow']), page = await openJobs({'/api/jobs': [only, other]});
  page.tab('new');
  page.choose('#jobs-source', 'freehire');
  page.choose('#jobs-keyword', 'nothing like this');
  assert.deepEqual(page.select.names, ['All sources', 'Arbeitnow', 'freehire']);
  page.choose('#jobs-keyword', '');
  page.state['/api/jobs'] = [{...only, disposition: 'ignored'}, other];
  await page.reload();
  assert.equal(page.select.shown, 'All sources');
  assert.deepEqual(page.select.names, ['All sources', 'Arbeitnow']);
});

test('review: a source named like a built-in property is plain text, never a link', async () => {
  for (const name of ['constructor', 'toString', '__proto__']) {
    const page = await openJobs({'/api/jobs': [job([name], {source_urls: {}})]});
    page.tab('new');
    const pill = page.pane().at(-1);
    assert.deepEqual([pill.tagName, pill.textContent], ['SPAN', name]);
  }
});
