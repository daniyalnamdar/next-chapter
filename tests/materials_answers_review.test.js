const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {test} = require('node:test');

// Reuse this review's offline DOM harness, without registering its tests twice.
const reviewerSource = fs.readFileSync(path.join(__dirname, 'materials_review.test.js'), 'utf8');
const harnessSource = reviewerSource.split("test('review:")[0];
const styleSource = reviewerSource.slice(reviewerSource.indexOf('function simpleStyle('), reviewerSource.indexOf("test('review: Copy text and review buttons"));
const harness = vm.createContext({require, __dirname, URL, structuredClone});
vm.runInContext(harnessSource + styleSource + ';globalThis.reviewHarness={page,packet,pending,tags,simpleStyle};', harness);
const {page, packet, pending, tags, simpleStyle} = harness.reviewHarness;

const asks = (job, extra = {}) => packet(job, {tasks: [pending()], ...extra});
const form = p => p.$('#preparation-answers-form');
const input = p => tags(form(p), 'input')[0];
const select = p => tags(form(p), 'select')[0];
const values = p => [input(p).value, select(p).value];
const type = (p, answer, decision) => { input(p).value = answer; select(p).value = decision; };
const deferred = () => { let resolve, reject; const promise = new Promise((yes, no) => { resolve = yes; reject = no; }); return {promise, resolve, reject}; };

function delaySave(p) {
  const save = deferred(), original = p.context.api;
  let sent;
  p.context.api = async (url, options) => {
    if (url === '/api/jobs/preparation/answers' && options) {
      sent = JSON.parse(options.body);
      return save.promise;
    }
    return original(url, options);
  };
  return {...save, sent: () => sent};
}

test('answers review: task, changed form, missing question and returning question retain values by key', async () => {
  const packets = {1: asks(1)};
  const p = page(packets);
  await p.context.openPreparation(1);
  type(p, 'Two weeks', 'soften');
  packets[1].tasks.unshift({id: 2, kind: 'resume', status: 'running'});
  await p.context.loadPreparation();
  packets[1].tasks[0].status = 'done';
  await p.timers.at(-1)();
  assert.deepEqual(values(p), ['Two weeks', 'soften']);
  packets[1].tasks.at(-1).result.input_questions = {salary: 'Salary?'};
  await p.context.loadPreparation();
  assert.deepEqual(values(p), ['', 'soften']);
  input(p).value = 'Example range';
  packets[1].tasks.at(-1).result.input_questions = {notice: 'Notice period?', salary: 'Salary?'};
  await p.context.loadPreparation();
  assert.deepEqual(Array.from(tags(form(p), 'input'), node => node.value), ['Two weeks', 'Example range']);
  assert.equal(select(p).value, 'soften');
});

test('answers review: two jobs with identical keys retain different drafts across dialog close and reopen', async () => {
  const p = page({1: asks(1), 2: asks(2)});
  await p.context.openPreparation(1); type(p, 'Two weeks', 'keep');
  await p.context.openPreparation(2);
  assert.deepEqual(values(p), ['', '']);
  type(p, 'One month', 'drop');
  await p.$('#preparation-dialog').close();
  await p.context.openPreparation(1);
  assert.deepEqual(values(p), ['Two weeks', 'keep']);
  await p.context.openPreparation(2);
  assert.deepEqual(values(p), ['One month', 'drop']);
});

test('answers review: a rejected save keeps draft input and decision through a rebuild and another job', async () => {
  const packets = {1: asks(1), 2: asks(2)};
  const p = page(packets);
  await p.context.openPreparation(1); type(p, 'Two weeks', 'soften');
  const save = delaySave(p), submitted = form(p).fire('submit');
  packets[1].tasks[0].result.questions = ['Additional description request'];
  await p.context.loadPreparation();
  save.reject(new Error('Save rejected'));
  await submitted;
  assert.deepEqual(values(p), ['Two weeks', 'soften']);
  await p.context.openPreparation(2);
  await p.context.openPreparation(1);
  assert.deepEqual(values(p), ['Two weeks', 'soften']);
});

test('answers review: a completed save clears the submitted draft and respects newer server values', async () => {
  const packets = {1: asks(1)};
  const p = page(packets);
  await p.context.openPreparation(1); type(p, 'Two weeks', 'soften');
  const original = p.context.api;
  p.context.api = async (url, options) => {
    if (url === '/api/jobs/preparation/answers' && options) {
      packets[1].inputs = {notice: 'One month'};
      packets[1].decided_claims = ['claim'];
      return {};
    }
    return original(url, options);
  };
  await form(p).fire('submit');
  assert.equal(tags(form(p), 'input').length, 0);
  assert.equal(tags(form(p), 'select').length, 0);
  packets[1].inputs = {}; packets[1].decided_claims = [];
  await p.context.loadPreparation();
  assert.deepEqual(values(p), ['', '']);
});

test('answers review: text and decisions entered while a save is pending remain unsaved drafts', async () => {
  const p = page({1: asks(1)});
  await p.context.openPreparation(1); type(p, 'Two weeks', 'keep');
  const save = delaySave(p), submitted = form(p).fire('submit');
  assert.equal(save.sent().answers.notice, 'Two weeks');
  type(p, 'One month', 'soften');
  save.resolve({});
  await submitted;
  assert.deepEqual(values(p), ['One month', 'soften'], 'completion cleared edits made after the submitted snapshot');
});

test('answers review: a late successful save leaves a newer cached draft of the same job intact', async () => {
  const p = page({1: asks(1), 2: asks(2)});
  await p.context.openPreparation(1); type(p, 'Two weeks', 'keep');
  const save = delaySave(p), submitted = form(p).fire('submit');
  await p.context.openPreparation(2);
  await p.context.openPreparation(1); type(p, 'One month', 'soften');
  await p.context.openPreparation(2); type(p, 'Six weeks', 'drop');
  save.resolve({}); await submitted;
  assert.deepEqual(values(p), ['Six weeks', 'drop']);
  await p.context.openPreparation(1);
  assert.deepEqual(values(p), ['One month', 'soften'], 'late completion deleted this job’s newer cached draft');
});

test('answers review: a successful save after a rebuild does not resurrect the submitted draft later', async () => {
  const packets = {1: asks(1)};
  const p = page(packets);
  await p.context.openPreparation(1); type(p, 'Two weeks', 'keep');
  const save = delaySave(p), submitted = form(p).fire('submit');
  packets[1].tasks[0].result.questions = ['Additional description request'];
  await p.context.loadPreparation();
  packets[1].inputs = {notice: 'Two weeks'}; packets[1].decided_claims = ['claim'];
  save.resolve({}); await submitted;
  packets[1].inputs = {}; packets[1].decided_claims = [];
  await p.context.loadPreparation();
  assert.deepEqual(values(p), ['', ''], 'the rebuilt form put successfully saved values back into draft memory');
});

test('answers review: a server-confirmed newer answer does not revive a cached older draft when asked again', async () => {
  const packets = {1: asks(1)};
  const p = page(packets);
  await p.context.openPreparation(1); type(p, 'Two weeks', 'keep');
  packets[1].inputs = {notice: 'One month'}; packets[1].decided_claims = ['claim'];
  await p.context.loadPreparation();
  assert.equal(tags(form(p), 'input').length, 0);
  packets[1].inputs = {}; packets[1].decided_claims = [];
  await p.context.loadPreparation();
  assert.deepEqual(values(p), ['', ''], 'superseded values remain cached across the newer server answer');
});

test('answers review: the actions of an opened text share a row with eight pixels between and twenty above', async () => {
  const p = page({1: asks(1)});
  await p.context.openPreparation(1);
  const [copy, reviewed] = tags(p.$('#preparation-letter-text'), 'button');
  assert.equal(copy.parent, reviewed.parent);
  assert.equal(simpleStyle(copy.parent, 'display'), 'flex');
  assert.equal(simpleStyle(copy.parent, 'gap'), '8px');
  assert.equal(simpleStyle(copy.parent, 'margin-top'), 'var(--gap-actions)');
  assert.match(fs.readFileSync(path.join(__dirname, '../src/next_chapter/web/static/app.css'), 'utf8'), /--gap-actions:20px[;}]/);
});

test('answers review: the scoped close button uses exactly thirteen pixels and weight five hundred', async () => {
  const p = page({1: asks(1)});
  await p.context.openPreparation(1);
  assert.equal(simpleStyle(p.$('#preparation-close'), 'font-size'), '13px');
  assert.equal(simpleStyle(p.$('#preparation-close'), 'font-weight'), '500');
});
