const test = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const vm = require('node:vm');

const read = name => readFileSync(join(__dirname, '../src/next_chapter/web/static', name), 'utf8');
const between = (source, start, end) => source.slice(source.indexOf(start), source.indexOf(end));
const jobs = read('jobs.js');
const helpers = between(read('app.js'), 'function element(', 'let toastTimer');
const binding = between(jobs, 'const linkedinDialog=', "for(const button of document.querySelectorAll('[data-open-paste]'))")
  + between(jobs, 'const linkedInLinks=', "$('#jobs-manual-form')");
const settle = async () => { for (let turn = 0; turn < 8; turn++) await new Promise(resolve => setImmediate(resolve)); };

class Node extends EventTarget {
  constructor(tag) { super(); this.tagName = tag.toUpperCase(); this.children = []; }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
  get childElementCount() { return this.children.length; }
  get textContent() { return this.children.map(child => typeof child === 'string' ? child : child.textContent).join(''); }
  set textContent(value) { this.replaceChildren(String(value)); }
  setAttribute(name, value) { (this.attributes ||= {})[name] = value; }
  click() { this.dispatchEvent(new Event('click')); }
}

function dialogPage(answer) {
  const dialog = new Node('dialog'), links = new Node('div');
  dialog.open = false;
  dialog.showModal = () => { dialog.open = true; };
  dialog.close = () => {
    if (!dialog.open) return;
    dialog.open = false;
    setImmediate(() => dialog.dispatchEvent(new Event('close')));
  };
  const nodes = {'#linkedin-dialog': dialog, '#jobs-paste-dialog': new Node('dialog'),
    '#jobs-linkedin-links': links, '#jobs-linkedin-open': new Node('button'), '#close-linkedin': new Node('button')};
  const calls = [];
  vm.runInNewContext(helpers + binding, {
    $: selector => nodes[selector], document: {createElement: tag => new Node(tag)},
    api: async path => { assert.equal(path, '/api/jobs/linkedin-searches'); calls.push(path); return answer(); }
  });
  return {dialog, links, calls,
    async open() { nodes['#jobs-linkedin-open'].click(); await settle(); },
    async close() { nodes['#close-linkedin'].click(); await settle(); },
    async escape() {
      // The native Escape default action closes unless a cancel listener prevents it.
      if (dialog.dispatchEvent(new Event('cancel', {cancelable: true}))) dialog.close();
      await settle();
    }};
}

const search = (group = 'P1', keywords = 'Backend Developer', location = 'Portugal') =>
  ({group, keywords, location, work_mode: '', url: 'https://example.com/search'});


for (const error of [false, true]) {
  test(`an earlier LinkedIn ${error ? 'error' : 'answer'} cannot render after reopening, also before the new answer`, async () => {
    const pending = [];
    const app = dialogPage(() => new Promise((resolve, reject) => pending.push({resolve, reject})));
    await app.open();
    await app.close();
    // The window opens and asks again at once; its answer is still on the way.
    const reopening = app.open();
    assert.equal(app.dialog.open, true);
    assert.equal(pending.length, 2);
    if (error) pending[0].reject(new Error('Earlier opening failed.'));
    else pending[0].resolve([search('P1', 'Earlier', 'Portugal')]);
    for (let turn = 0; turn < 10; turn++) await Promise.resolve();
    const shownBeforeAnswer = app.links.textContent;
    await reopening;
    assert.equal(pending.length, 2);
    pending[1].resolve([search('P2', 'Latest', 'Spain')]);
    await settle();
    assert.equal(app.links.textContent, 'WiderLatest · SpainOpen');
    await app.close();
    assert.equal(shownBeforeAnswer, '', 'The reopened dialog displayed content from the earlier opening.');
  });
}
