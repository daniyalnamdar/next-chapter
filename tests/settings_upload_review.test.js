const test = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {createRequire} = require('node:module');

// Reuse the existing page stand-in without registering its tests. Every API is a stand-in.
const fixturePath = join(__dirname, 'settings.test.js');
const fixture = readFileSync(fixturePath, 'utf8').split('/* The set-up page */')[0]
  .replace("const source = read('static/settings.js');", 'const source = reviewSource;')
  .replace('if (time === 2000) setImmediate(action);', 'if (time === 2000) reviewPolls.push(action);');
const liveSource = readFileSync(join(__dirname, '../src/next_chapter/web/static/settings.js'), 'utf8');

async function open(answers = {}, {hash = ''} = {}) {
  const polls = [];
  const helpers = new Function('require', '__dirname', 'reviewSource', 'reviewPolls', fixture
    + '\nreturn {openPage, settle, chooseFile, pdf, uploaded, drafted, profile, held, refuse};')
    (createRequire(fixturePath), __dirname, liveSource, polls);
  const app = await helpers.openPage({hash, answers});
  return Object.assign(app, helpers, {
    readings: () => app.calls.filter(call => call === 'POST /api/fact-sheet/draft').length,
    uploads: () => app.calls.filter(call => call === 'PUT /api/cv').length,
    box: () => app.pane().find('textarea', 'Your fact sheet'),
    busy: () => app.pane().all().find(node => node.classList.contains('run')).parentNode,
    errors: () => app.pane().all().filter(node => node.classList.contains('error') && !node.hidden).map(node => node.textContent),
    async poll() {
      assert.ok(polls.length, 'a draft poll is scheduled');
      polls.shift()();
      await helpers.settle();
    }
  });
}

const uploaded = {present: true, pages: 2, size: 1000, updated: '2026-01-05T10:00:00Z'};
const done = {status: 'done', text: '- Built Beacon', questions: ['When did Beacon start?'],
  suggested_profile: {name: '', email: '', phone: '', city: '', country: '', links: []}};
const idle = {status: 'idle'};

for (const stage of ['file bytes', 'upload request']) {
  test(`review: repeated drops and a chosen file during ${stage} send one upload and one reading`, async () => {
    let release;
    const pending = new Promise(resolve => { release = resolve; });
    const app = await open({'PUT /api/cv': stage === 'upload request' ? () => pending : uploaded,
      'POST /api/fact-sheet/draft': {status: 'running'}});
    const first = app.pdf();
    if (stage === 'file bytes') first.arrayBuffer = () => pending;
    const picker = app.pane().all().find(node => node.type === 'file');
    picker.files = [first];
    picker.fire('change');
    await app.settle();
    const drop = app.pane().find('b', 'Drop your résumé here');
    drop.fire('drop', {dataTransfer: {files: [app.pdf()]}});
    drop.fire('drop', {dataTransfer: {files: [app.pdf()]}});
    await app.chooseFile(app, app.pdf('other.pdf'));
    release(stage === 'file bytes' ? await app.pdf().arrayBuffer() : uploaded);
    await app.settle();
    assert.equal(app.uploads(), 1);
    assert.equal(app.readings(), 1);
  });
}

test('review: moving the pane between set-up and Settings during an upload does not start twice', async () => {
  let release;
  const app = await open({'PUT /api/cv': () => new Promise(resolve => { release = resolve; }),
    'POST /api/fact-sheet/draft': {status: 'running'}});
  await app.chooseFile(app, app.pdf());
  await app.go('#settings/cv');
  await app.go('#dashboard');
  release(uploaded);
  await app.settle();
  await app.go('#settings/cv');
  await app.go('#dashboard');
  assert.equal(app.uploads(), 1);
  assert.equal(app.readings(), 1);
});

test('review: an automatic start failure keeps the uploaded résumé and permits a retry', async () => {
  const app = await open({'PUT /api/cv': uploaded,
    'POST /api/fact-sheet/draft': () => { throw new Error('Reading could not start.'); }});
  await app.chooseFile(app, app.pdf());
  assert.equal(app.pane().find('button', 'Remove').parentNode.hidden, false);
  assert.deepEqual(app.errors(), ['Reading could not start.']);
  assert.equal(app.pane().find('button', 'Read the résumé').parentNode.hidden, false);
  assert.equal(app.readings(), 1);
  app.state['POST /api/fact-sheet/draft'] = {status: 'running'};
  app.state['GET /api/fact-sheet/draft'] = done;
  await app.press(app.pane().find('button', 'Read the résumé'));
  await app.poll();
  assert.equal(app.box().value, done.text);
  assert.equal(app.pane().find('button', 'Read the résumé again').hidden, false);
});

test('review: the waiting arrow enters from lower left, rests, and exits upper right', () => {
  const css = readFileSync(join(__dirname, '../src/next_chapter/web/static/app.css'), 'utf8');
  const frames = css.slice(css.indexOf('@keyframes mark-run'), css.indexOf('.nav{'));
  const entering = frames.match(/0%\{[^}]*translate\((-?[\d.]+)px,(-?[\d.]+)px\)/);
  const resting = frames.match(/(\d+)%,(\d+)%\{([^}]*)\}/);
  const leaving = frames.match(/100%\{[^}]*translate\((-?[\d.]+)px,(-?[\d.]+)px\)/);
  assert.ok(entering && Number(entering[1]) < 0 && Number(entering[2]) > 0);
  assert.ok(resting && Number(resting[1]) < Number(resting[2]));
  assert.match(resting[3], /transform:none/);
  assert.match(resting[3], /opacity:1/);
  assert.ok(leaving && Number(leaving[1]) > 0 && Number(leaving[2]) < 0);
});

test('review: upload while the initial tool check is pending reads once, and a later result never reads again', async () => {
  let release;
  const app = await open({'/api/ai/status': () => new Promise(resolve => { release = resolve; }),
    'PUT /api/cv': uploaded, 'POST /api/fact-sheet/draft': {status: 'running'}});
  await app.chooseFile(app, app.pdf());
  assert.equal(app.readings(), 1);
  release({accounts: {claude: {found: false, signed_in: false, detail: 'Not on the server PATH.'}}});
  await app.settle();
  assert.equal(app.readings(), 1);
});

test('review: a replacement follows a draft another tab started without another successful start', async () => {
  let result = idle;
  const app = await open({'PUT /api/cv': uploaded,
    'POST /api/fact-sheet/draft': () => { result = {status: 'running'}; throw new Error('A draft is already being written.'); },
    'GET /api/fact-sheet/draft': () => result});
  await app.chooseFile(app, app.pdf());
  assert.equal(app.readings(), 1);
  assert.deepEqual(app.errors(), []);
  result = done;
  await app.poll();
  assert.equal(app.box().value, done.text);
});

test('review: a late poll with old text after replacement cannot place it for the new résumé', async () => {
  let result = idle, release, asks = 0;
  const app = await open({'/api/cv': uploaded, 'PUT /api/cv': uploaded,
    'POST /api/fact-sheet/draft': {status: 'running'},
    'GET /api/fact-sheet/draft': () => ++asks === 2 ? new Promise(resolve => { release = resolve; }) : result});
  await app.press(app.pane().find('button', 'Read the résumé'));
  await app.poll();
  await app.chooseFile(app, app.pdf());
  release({...done, text: '- From the old résumé'});
  await app.settle();
  assert.equal(app.box().value, '');
  assert.deepEqual(app.errors(), []);
  result = done;
  await app.poll();
  assert.equal(app.box().value, done.text);
});

for (const outcome of ['success', 'error']) {
  test(`review: a late start ${outcome} after Remove must not revive the reading or its error`, async () => {
    let release;
    const app = await open({'PUT /api/cv': uploaded, 'DELETE /api/cv': {present: false},
      'POST /api/fact-sheet/draft': () => new Promise((resolve, reject) => {
        release = () => outcome === 'success' ? resolve({status: 'running'}) : reject(new Error('The old start failed.'));
      })});
    await app.chooseFile(app, app.pdf());
    await app.press(app.pane().find('button', 'Remove'));
    release();
    await app.settle();
    assert.equal(app.busy().hidden, true);
    assert.deepEqual(app.errors(), []);
    assert.equal(app.box().value, '');
  });
}

test('review: a late failed start for the old résumé must not discard the completed new draft', async () => {
  let rejectOld, result = idle, starts = 0;
  const app = await open({'PUT /api/cv': uploaded,
    'POST /api/fact-sheet/draft': () => ++starts === 1 ? new Promise((_, reject) => { rejectOld = reject; }) : {status: 'running'},
    'GET /api/fact-sheet/draft': () => result});
  await app.chooseFile(app, app.pdf());
  await app.chooseFile(app, app.pdf('new.pdf'));
  result = done;
  await app.poll();
  assert.equal(app.box().value, done.text);
  rejectOld(new Error('The old start failed.'));
  await app.settle();
  assert.deepEqual([app.errors(), app.pane().find('button', 'Read the résumé again').parentNode.hidden], [[], false]);
});

test('review: Remove after the server accepted a replacement cancels its pending automatic start', async () => {
  let release, present = true;
  const app = await open({'/api/cv': uploaded,
    'PUT /api/cv': () => new Promise(resolve => { release = resolve; }),
    'DELETE /api/cv': () => { present = false; return {present: false}; },
    'POST /api/fact-sheet/draft': () => {
      if (!present) throw new Error('Upload your CV before you ask for a draft.');
      return {status: 'running'};
    }});
  await app.chooseFile(app, app.pdf());
  await app.press(app.pane().find('button', 'Remove'));
  release(uploaded); // The response describes the replacement accepted before Remove.
  await app.settle();
  assert.equal(app.readings(), 0);
  assert.equal(app.pane().find('button', 'Remove').parentNode.hidden, true);
});

test('review: a late completed start for the old résumé cannot offer its text for the replacement', async () => {
  let releaseOld, starts = 0;
  const app = await open({'PUT /api/cv': uploaded,
    'POST /api/fact-sheet/draft': () => ++starts === 1 ? new Promise(resolve => { releaseOld = resolve; }) : {status: 'running'}});
  await app.chooseFile(app, app.pdf());
  await app.chooseFile(app, app.pdf('new.pdf'));
  releaseOld({...done, text: '- From the old résumé'});
  await app.settle();
  const offer = app.pane().find('button', 'Replace the text in the box with the AI draft');
  if (!offer.hidden && !offer.parentNode.hidden) await app.press(offer);
  assert.equal(app.box().value, '');
  assert.equal(app.busy().hidden, false);
});

test('review: automatic reading offers its draft without replacing unsaved text and fills contact details', async () => {
  let result = idle;
  const app = await open({'PUT /api/cv': uploaded, 'POST /api/fact-sheet/draft': {status: 'running'},
    'GET /api/fact-sheet/draft': () => result});
  await app.type(app.box(), '- My own line');
  await app.chooseFile(app, app.pdf());
  result = {...done, suggested_profile: {...done.suggested_profile, email: 'alex.morgan@example.com'}};
  await app.poll();
  assert.equal(app.box().value, '- My own line');
  assert.equal(app.pane().field('E-mail').value, 'alex.morgan@example.com');
  const offer = app.pane().find('button', 'Replace the text in the box with the AI draft');
  assert.equal(offer.hidden, false);
  await app.press(offer);
  assert.equal(app.box().value, done.text);
});
