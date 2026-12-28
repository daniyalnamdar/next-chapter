const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {test} = require('node:test');

// Offline review checks: no app instance, browser, network or command-line AI.
const web = path.join(__dirname, '../src/next_chapter/web');
const read = name => fs.readFileSync(path.join(web, name), 'utf8');
const script = read('static/preparations.js');
const css = read('static/app.css');
const html = read('templates/index.html');
const app = read('static/app.js');
const helpers = app.slice(app.indexOf('function element('), app.indexOf('let toastTimer'));
const safeLink = read('static/workspace.js').match(/^function isSafeLink.*$/m)[0];
const markup = html.slice(html.indexOf('<dialog id="preparation-dialog"'), html.indexOf('<div id="toast"'));

class Element {
  constructor(tag, document) {
    Object.assign(this, {tag, document, children: [], attributes: {}, dataset: {}, listeners: {},
      className: '', value: '', hidden: false, disabled: false, parent: null});
  }
  append(...children) {
    for (const child of children) {
      if (child instanceof Element) {
        if (child.parent) child.parent.children.splice(child.parent.children.indexOf(child), 1);
        child.parent = this;
      }
      this.children.push(child);
    }
  }
  replaceChildren(...children) {
    for (const child of this.children) if (child instanceof Element) child.parent = null;
    this.children = [];
    this.append(...children);
  }
  set textContent(value) { this.replaceChildren(String(value)); }
  get textContent() { return this.children.map(child => child instanceof Element ? child.textContent : child).join(''); }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  get classList() {
    return {toggle: (name, on) => {
      const classes = new Set(this.className.split(/\s+/).filter(Boolean));
      if (on) classes.add(name); else classes.delete(name);
      this.className = [...classes].join(' ');
    }};
  }
  addEventListener(name, listener) { (this.listeners[name] ||= []).push(listener); }
  async fire(name) { for (const listener of this.listeners[name] || []) await listener({preventDefault() {}}); }
  focus() { this.document.activeElement = this; }
  async click() { this.focus(); await this.fire('click'); }
  closest(selector) { return '#' + this.id === selector ? this : this.parent?.closest(selector) || null; }
}
const walk = root => [root, ...root.children.filter(child => child instanceof Element).flatMap(walk)];
const tags = (root, tag) => walk(root).filter(child => child.tag === tag);

function page(packets, source = script) {
  const document = {activeElement: null, createElement: tag => new Element(tag, document)};
  const root = document.createElement('root'), stack = [root];
  for (const token of markup.match(/<[^>]+>|[^<]+/g)) {
    if (token.startsWith('</')) { stack.pop(); continue; }
    if (!token.startsWith('<')) { if (token.trim()) stack.at(-1).append(token); continue; }
    const node = document.createElement(token.match(/^<(\w+)/)[1]);
    const attributes = token.slice(token.indexOf(node.tag) + node.tag.length, -1);
    for (const [, name, value = ''] of attributes.matchAll(/([\w-]+)(?:="([^"]*)")?/g)) {
      node.attributes[name] = value;
      if (name === 'class') node.className = value;
      else if (name === 'hidden') node.hidden = true;
      else node[name] = value;
    }
    stack.at(-1).append(node);
    if (!['input', 'br', 'img', 'use'].includes(node.tag) && !token.endsWith('/>')) stack.push(node);
  }
  const $ = selector => walk(root).find(node => '#' + node.id === selector) || assert.fail(selector);
  const dialog = $('#preparation-dialog');
  dialog.showModal = () => { dialog.open = true; };
  dialog.close = () => { dialog.open = false; return dialog.fire('close'); };
  const timers = [], writes = [], copied = [];
  const context = vm.createContext({$, document, URL, window: document.createElement('window'), location: {hash: '#jobs'},
    clearTimeout() {}, setTimeout(callback) { timers.push(callback); return timers.length; },
    async api(url, options) {
      if (options) { writes.push([url, JSON.parse(options.body)]); return {}; }
      const value = packets[url.split('/')[3]];
      return typeof value === 'function' ? value() : structuredClone(value);
    },
    toast() {}, loadApplications() {}, loadJobs() {}, formatTimestamp: text => text,
    navigator: {clipboard: {async writeText(text) { copied.push(text); }}},
    Option: function (text, value) { const node = document.createElement('option'); node.textContent = text; node.value = value; return node; }});
  vm.runInContext(helpers + safeLink + source, context);
  return {$, root, document, context, timers, writes, copied};
}
const letter = (id, text = 'Letter ' + id) => ({id, kind: 'cover_letter', body: {letter: text}, created_at: '2026-01-01'});
const packet = (job_id, extra = {}) => ({job_id, job: {company: 'Example Co', title: 'Developer', description: 'Saved description', url: 'https://example.com/job'},
  revisions: [letter(job_id * 10)], tasks: [], inputs: {}, decided_claims: [], people_searches: {}, context: '', company_domain: '', ...extra});
const pending = () => ({id: 1, kind: 'packet', status: 'needs_info', result: {input_questions: {notice: 'Notice period?'},
  claim_questions: [{key: 'claim', claim: 'Built a queue'}]}});

test('review: Read the text keeps the focus and opens the text in its card', async () => {
  const p = page({1: packet(1)});
  await p.context.openPreparation(1);
  const read = tags(p.$('#preparation-letter-latest'), 'button')[0];
  await read.click();
  assert.equal(p.$('#preparation-letter-text').hidden, false);
  assert.equal(p.document.activeElement, read);
});

test('review: refreshed revisions update what Read the text opens', async () => {
  const packets = {1: packet(1)};
  const p = page(packets);
  await p.context.openPreparation(1);
  packets[1].revisions = [letter(11, 'Newest text'), letter(10, 'Revised text')];
  await p.context.loadPreparation();
  await tags(p.$('#preparation-letter-latest'), 'button')[0].click();
  assert.equal(p.$('#preparation-letter-text').hidden, false);
  assert.match(p.$('#preparation-letter-text').textContent, /Newest text/);
  assert.doesNotMatch(p.$('#preparation-letter-text').textContent, /Revised text/);
});

test('review: Copy text and the review action still work in the opened text', async () => {
  const p = page({1: packet(1)});
  await p.context.openPreparation(1);
  await tags(p.$('#preparation-letter-latest'), 'button')[0].click();
  const buttons = tags(p.$('#preparation-letter-text'), 'button');
  await buttons.find(button => button.textContent === 'Copy text').click();
  await buttons.find(button => button.textContent.startsWith('I reviewed')).click();
  assert.deepEqual(p.copied, ['Letter 10']);
  assert.deepEqual(p.writes, [['/api/materials/10/review', {}]]);
});

test('review: unchanged idle refresh preserves the Needs your answer input and decision', async () => {
  const p = page({1: packet(1, {tasks: [pending()]})});
  await p.context.openPreparation(1);
  const form = p.$('#preparation-answers-form');
  tags(form, 'input')[0].value = 'Two weeks';
  tags(form, 'select')[0].value = 'soften';
  await p.context.loadPreparation();
  assert.equal(p.$('#preparation-answers-form'), form);
  assert.equal(tags(form, 'input')[0].value, 'Two weeks');
  assert.equal(tags(form, 'select')[0].value, 'soften');
  await form.fire('submit');
  assert.deepEqual(p.writes, [['/api/jobs/preparation/answers', {answers: {notice: 'Two weeks'},
    decisions: {claim: {claim: 'Built a queue', decision: 'soften'}}}]]);
});

test('review: a description-only question shows Open application without Save answers', async () => {
  const p = page({1: packet(1, {tasks: [{id: 1, kind: 'packet', status: 'needs_info',
    result: {questions: ['Paste the full job description.']}}]})});
  await p.context.openPreparation(1);
  assert.ok(p.$('#preparation-answers-form').textContent.includes('Needs your answer'));
  assert.equal(p.$('#preparation-application').hidden, false);
  assert.equal(p.$('#preparation-save-answers').hidden, true, 'nothing to save, yet Save answers is shown');
});

test('review: a task cycle preserves unsaved Needs your answer input and decision', async () => {
  const packets = {1: packet(1, {tasks: [pending()]})};
  const p = page(packets);
  await p.context.openPreparation(1);
  tags(p.$('#preparation-answers-form'), 'input')[0].value = 'Two weeks';
  tags(p.$('#preparation-answers-form'), 'select')[0].value = 'soften';
  packets[1].tasks.unshift({id: 2, kind: 'resume', status: 'running'});
  await p.context.loadPreparation();
  packets[1].tasks[0].status = 'done';
  await p.timers.at(-1)();
  assert.equal(tags(p.$('#preparation-answers-form'), 'input')[0].value, 'Two weeks', 'unsaved answer erased');
  assert.equal(tags(p.$('#preparation-answers-form'), 'select')[0].value, 'soften');
});

for (const inline of [false, true]) {
  test(`review: late job response cannot replace the new job (${inline ? 'inline' : 'dialog'})`, async () => {
    let resolve;
    const packets = {1: () => new Promise(done => { resolve = done; }), 2: packet(2)};
    const p = page(packets);
    const host = inline ? p.document.createElement('article') : null;
    if (host) { host.id = 'jobs-detail'; p.root.append(host); }
    const first = p.context.openPreparation(1, host);
    await p.context.openPreparation(2, host);
    resolve(packet(1));
    await first;
    assert.match(p.$('#preparation-letter-text').textContent, /Letter 20/);
    assert.doesNotMatch(p.$('#preparation-letter-text').textContent, /Letter 10/);
  });
}

test('review: dialog to inline to dialog moves one workspace and keeps functioning tabs', async () => {
  const p = page({1: packet(1), 2: packet(2)});
  await p.context.openPreparation(1);
  const host = p.document.createElement('article'); host.id = 'jobs-detail'; p.root.append(host);
  await p.context.openPreparation(2, host);
  await p.$('#preparation-tab-company').click();
  assert.equal(p.$('#preparation-pane-company').hidden, false);
  p.context.closeInlinePreparation();
  await p.context.openPreparation(1);
  await p.$('#preparation-tab-posting').click();
  assert.equal(p.$('#preparation-pane-posting').hidden, false);
  const ids = walk(p.root).map(node => node.id).filter(Boolean);
  assert.equal(new Set(ids).size, ids.length);
  assert.equal(p.$('#preparation-workspace').parent, p.$('#preparation-dialog'));
});

test('review: a failed job load clears every lower pane from the previous job', async () => {
  const p = page({1: packet(1), 2: () => Promise.reject(new Error('Unavailable'))});
  await p.context.openPreparation(1);
  await p.context.openPreparation(2);
  for (const name of ['resume-text', 'letter-text', 'answer-latest', 'pane-answers', 'pane-company', 'pane-outreach'])
    assert.equal(p.$('#preparation-' + name).textContent, '');
  assert.equal(p.$('#preparation-question').value, '');
  assert.equal(p.$('#preparation-description').value, '');
});

test('review: pending description guidance names the Job details tab throughout the server', () => {
  const server = fs.readFileSync(path.join(__dirname, '../src/next_chapter/materials/preparations.py'), 'utf8');
  assert.equal(server.includes('Paste the full job description under Job-specific context.'), false,
    'server still names the removed Job-specific context part');
  assert.equal(server.includes('Job posting tab'), false, 'server still names the old tab');
  assert.ok(server.includes('in the Job details tab'));
});

// Read the cascade of simple selectors used by the action rows and close button.
// Structural/pseudo selectors and media queries are deliberately outside this helper.
function simpleStyle(node, property) {
  const matches = (node, part) => node && /^([\w-]+)?([.#][\w-]+)*$/.test(part) &&
    (!part.match(/^[\w-]+/) || node.tag === part.match(/^[\w-]+/)[0]) &&
    [...part.matchAll(/([.#])([\w-]+)/g)].every(([, kind, name]) => kind === '#' ? node.id === name : node.className.split(/\s+/).includes(name));
  const expand = selector => {
    const group = selector.match(/:is\(([^()]+)\)/);
    return group ? group[1].split(',').flatMap(part => expand(selector.replace(group[0], part))) : selector.split(',');
  };
  let chosen = '', rank = -1;
  for (const [, selectors, body] of css.replace(/\/\*[\s\S]*?\*\//g, '').matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    for (const selector of expand(selectors.trim())) {
      const chain = selector.trim().split(/\s+/);
      if (!matches(node, chain.at(-1))) continue;
      let ancestor = node.parent, valid = true;
      for (const part of chain.slice(0, -1).reverse()) {
        while (ancestor && !matches(ancestor, part)) ancestor = ancestor.parent;
        if (!ancestor) { valid = false; break; }
        ancestor = ancestor.parent;
      }
      if (!valid) continue;
      const specificity = (selector.match(/#/g) || []).length * 100 + (selector.match(/\./g) || []).length * 10 +
        chain.filter(part => /^[a-z]/.test(part)).length;
      for (const declaration of body.split(';')) {
        const colon = declaration.indexOf(':');
        if (declaration.slice(0, colon).trim() === property && specificity >= rank) {
          rank = specificity; chosen = declaration.slice(colon + 1).trim();
        }
      }
    }
  }
  return chosen;
}

test('review: Copy text and review buttons in a card have eight pixels between them', async () => {
  const p = page({1: packet(1)});
  await p.context.openPreparation(1);
  const [copy, review] = tags(p.$('#preparation-letter-text'), 'button');
  const row = copy.parent;
  const layout = simpleStyle(row, 'display');
  const gap = simpleStyle(row, 'column-gap') || simpleStyle(row, 'gap');
  const separated = row !== review.parent || (['flex', 'inline-flex', 'grid', 'inline-grid'].includes(layout) && gap === '8px') ||
    simpleStyle(review, 'margin-left') === '8px' || simpleStyle(review, 'margin-inline-start') === '8px';
  assert.ok(separated, 'both inline-flex buttons are adjacent in a block section without a horizontal gap');
});

test('review: every non-submit action explicitly has type button', async () => {
  const p = page({1: packet(1, {tasks: [{id: 1, kind: 'resume', status: 'failed', error: 'Stopped'}]})});
  await p.context.openPreparation(1);
  const missing = tags(p.root, 'button').filter(button => button.id !== 'preparation-save-answers' && button.type !== 'button');
  assert.deepEqual(missing.map(button => button.id || button.textContent), [], 'actions missing type=button');
});

test('review: close button inherits only an allowed size and weight', async () => {
  const p = page({1: packet(1)});
  await p.context.openPreparation(1);
  const button = p.$('#preparation-close');
  const size = simpleStyle(button, 'font-size'), weight = simpleStyle(button, 'font-weight');
  assert.ok(['12px', '13px', '14px', '16px', '20px'].includes(size), 'close button size is ' + size);
  assert.ok(['400', '500', '650'].includes(weight), 'close button weight is ' + weight);
});

