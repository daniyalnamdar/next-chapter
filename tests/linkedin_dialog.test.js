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
  getAttribute(name) { return this.attributes?.[name] ?? null; }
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

test('the shared LinkedIn dialog reloads after the close button and Escape with queued events', async () => {
  let searches = [search()];
  const app = dialogPage(() => searches);
  await app.open();
  assert.equal(app.dialog.open, true);
  assert.equal(app.calls.length, 1);
  assert.equal(app.links.textContent, 'Best fitBackend Developer · PortugalOpen');
  await app.close();
  assert.equal(app.dialog.open, false);
  searches = [search('P2', 'API Developer', 'Spain')];
  await app.open();
  assert.equal(app.calls.length, 2);
  assert.equal(app.links.textContent, 'WiderAPI Developer · SpainOpen');
  await app.escape();
  assert.equal(app.dialog.open, false);
  searches = [];
  await app.open();
  assert.equal(app.calls.length, 3);
  assert.equal(app.links.textContent, 'No searches yet. Set your role and your places first.');
  await app.close();
});

test('a LinkedIn load failure is shown as text and the next opening retries', async () => {
  let failed = true;
  const app = dialogPage(() => { if (failed) throw new Error('<em>Searches unavailable</em>'); return [search()]; });
  await app.open();
  assert.equal(app.links.textContent, '<em>Searches unavailable</em>');
  assert.deepEqual(app.links.children, ['<em>Searches unavailable</em>']);
  await app.escape();
  failed = false;
  await app.open();
  assert.equal(app.calls.length, 2);
  assert.equal(app.links.textContent, 'Best fitBackend Developer · PortugalOpen');
  await app.close();
});

test('the shared dialog includes P3 and keeps link labels as text with safe new-tab attributes', async () => {
  const app = dialogPage(() => [{...search('P3', '<b>Developer</b>'), work_mode: 'remote'}]);
  await app.open();
  const [heading, list] = app.links.children, [words, link] = list.children[0].children;
  assert.equal(heading.textContent, 'Second technology');
  assert.equal(words.textContent, '<b>Developer</b> · Portugal · remote');
  assert.deepEqual([words.children[0], words.children[1].children], ['<b>Developer</b> ', ['· Portugal · remote']]);
  assert.equal(link.textContent, 'Open');
  assert.deepEqual(link.children, ['Open']);
  assert.equal(link.getAttribute('aria-label'), 'Open <b>Developer</b> · Portugal · remote on LinkedIn');
  assert.equal(link.href, 'https://example.com/search');
  assert.equal(link.target, '_blank');
  assert.equal(link.rel, 'noopener noreferrer');
  await app.close();
});

test('a late response from a previous LinkedIn opening cannot replace the newer searches', async () => {
  const pending = [];
  const app = dialogPage(() => new Promise(resolve => pending.push(resolve)));
  await app.open();
  await app.close();
  await app.open();
  assert.equal(pending.length, 2);
  pending[1]([search('P2', 'API Developer', 'Spain')]);
  await settle();
  assert.equal(app.links.textContent, 'WiderAPI Developer · SpainOpen');
  pending[0]([search('P1', 'Backend Developer', 'Portugal')]);
  await settle();
  try {
    assert.equal(app.links.textContent, 'WiderAPI Developer · SpainOpen');
  } finally {
    await app.close();
  }
});
