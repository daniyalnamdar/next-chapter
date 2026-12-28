const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {test} = require('node:test');
const {createContext, runInContext} = require('node:vm');

const source = readFileSync(join(__dirname, '../src/next_chapter/web/static', 'preparations.js'), 'utf8');
const app = readFileSync(join(__dirname, '../src/next_chapter/web/static', 'app.js'), 'utf8');
const linkSettings = app.slice(app.indexOf('const settingsTabs'), app.indexOf('function errorAt'));

function element(tag, className = '', text = '') {
  return {
    tag, className, children: [], dataset: {}, classList: {toggle() {}},
    textContent: text,
    append(...children) { this.children.push(...children); },
    replaceChildren(...children) { this.children = children; },
    addEventListener() {},
  };
}

function texts(node) {
  return typeof node === 'string' ? [node] : [node.textContent, ...node.children.flatMap(texts)];
}

/** The page's own code, with a stand-in for each element it looks up. */
function page() {
  const nodes = new Map();
  const $ = selector => nodes.get(selector) || nodes.set(selector, element('div')).get(selector);
  const context = createContext({$, element, isSafeLink: () => false, window: element('window'), clearTimeout() {}});
  runInContext(linkSettings + source, context);
  return {$, context};
}

/** The page draws one failed task; its box comes back. */
function failedBox(error) {
  const {$, context} = page();
  context.renderPreparation({
    job: {}, revisions: [],
    generator: {model: 'example-model', reasoning_effort: 'medium', model_source: 'app default'},
    tasks: [{id: 1, kind: 'resume', status: 'failed', error}],
  });
  return $('#preparation-tasks');
}

const failedTask = error => texts(failedBox(error));

/** The page draws a finished packet; its warnings come back. */
function packetWarnings(result, letter) {
  const {$, context} = page();
  context.renderPacketDetails({
    job_id: 1, job: {}, decided_claims: [], revisions: [{id: 2, body: letter}],
    tasks: [{id: 1, kind: 'packet', status: 'done', result: {...result, cover_letter_revision_id: 2}}],
  }, false);
  return $('#preparation-packet').children.filter(node => node.className === 'job-warning').map(node => node.textContent);
}

const isNote = text => text.startsWith('This is a previous failed attempt.');

test('a failed AI call gets the note about the AI settings, without a model name', () => {
  for (const words of ['Previous materials are preserved.', 'Retry; previous materials are preserved.']) {
    const notes = failedTask(`Generation: Draft generation: My tool timed out. ${words}`).filter(isNote);
    assert.equal(notes.length, 1);
    assert.match(notes[0], /current AI settings/);
    assert.doesNotMatch(notes[0], /example-model|sonnet/i);
  }
});

test('any other failure shows its own text without that note', () => {
  const shown = failedTask('PDF layout/extraction check failed');
  assert.ok(shown.includes('PDF layout/extraction check failed'));
  assert.deepEqual(shown.filter(isNote), []);
});

test('the error of a failed attempt links to the Settings tab it names, and any other error stays plain text', () => {
  const nodes = node => typeof node === 'string' ? [] : [node, ...node.children.flatMap(nodes)];
  const shown = error => nodes(failedBox(error)).find(node => node.className === 'error');
  const [before, link, after] = shown('Your name is missing. Add it to your profile in Settings.').children;
  assert.deepEqual([before, link.tag, link.textContent, link.href, after], ['Your name is missing. Add it to your profile in ', 'a', 'Settings', '#settings/you', '.']);
  const plain = shown('PDF layout/extraction check failed');
  assert.equal(plain.textContent, 'PDF layout/extraction check failed');
  assert.deepEqual(plain.children, []);
});

test('a draft in another language than English asks for a review and names the language', () => {
  assert.deepEqual(packetWarnings({letter_language: 'portuguese'}, {}), ['Portuguese posting · Review the Portuguese draft before using it.']);
  assert.deepEqual(packetWarnings({}, {language_review: 'turkish'}), ['Turkish posting · Review the Turkish draft before using it.']);
  assert.deepEqual(packetWarnings({letter_language: ''}, {language_review: ''}), []);
});
