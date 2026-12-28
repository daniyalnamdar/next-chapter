const test = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const vm = require('node:vm');
const {fillGreetings, inviteNote, weekLine, nextStep, stageChips, topCompanyTargets, companyGroups, showMoreLabel, shownLine, invitePayload} = require('../src/next_chapter/web/static/connect.js');

test('draft greetings use the first typed word or the nameless greeting', () => {
  assert.equal(fillGreetings('{hi} Glad to connect.', '  Alex  Morgan '), 'Hi Alex, Glad to connect.');
  assert.equal(fillGreetings('{thanks} Glad to connect.', 'Alex Morgan'), 'Thanks for connecting, Alex. Glad to connect.');
  assert.equal(fillGreetings('{hi} Glad to connect.', '  '), 'Hi, Glad to connect.');
  assert.equal(fillGreetings('{thanks}', ''), 'Thanks for connecting.');
  assert.equal(fillGreetings('{hi}', 'A$& Last'), 'Hi A$&,');
});

test('only the greeting in front is filled, so braces in a company or role stay text', () => {
  assert.equal(fillGreetings('{hi} I saw the {thanks} role at {hi}.', '{thanks}'), 'Hi {thanks}, I saw the {thanks} role at {hi}.');
});

test('a filled note over 300 characters gives way to the one without the about sentence', () => {
  const draft = {note: '{hi} ' + 'x'.repeat(291), short_note: '{hi} Glad to connect.'};
  assert.equal(inviteNote(draft, 'Al').length, 298);
  assert.equal(inviteNote(draft, 'Alex').length, 300);
  assert.equal(inviteNote(draft, 'Alexa'), 'Hi Alexa, Glad to connect.');
});

test('week guidance covers pace, daily goal, and weekly goal', () => {
  const week = {sent: 6, today: 1, goal: 15, daily: 3};
  assert.equal(weekLine(week), '1 sent today · 2 more to stay on pace');
  assert.equal(weekLine({...week, today: 3}), '3 sent today. Done for today.');
  assert.equal(weekLine({...week, sent: 15}), 'Goal reached this week.');
});

test('next steps prefer due actions and describe what to wait for at each stage', () => {
  const today = '2026-12-24';
  const check = '2026-12-31';
  const cases = [
    [{stage: 'invited', due: 'accepted', next_check: check}, 'Did they accept?', true],
    [{stage: 'connected', due: 'message'}, 'Send your message', true],
    [{stage: 'messaged', due: 'follow_up', next_check: check}, 'Send a follow-up', true],
    [{stage: 'invited', next_check: check}, 'Wait until 31 Dec', false],
    [{stage: 'messaged', next_check: check}, 'Wait for a reply until 31 Dec', false],
    [{stage: 'messaged', next_check: ''}, 'Follow-up sent. Wait for a reply.', false],
    [{stage: 'replied', stage_date: '2026-12-22'}, 'Replied 2 days ago', false],
    [{stage: 'closed'}, 'Closed', false],
    [{stage: 'connected'}, '', false],
    [{stage: 'invited'}, '', false]
  ];
  for (const [person, text, due] of cases) {
    assert.deepEqual(nextStep(person, today), {text, due});
  }
});

test('stage chips count populated stages in order and hide the filter for a lone stage', () => {
  const people = ['closed', 'messaged', 'invited', 'closed', 'connected', 'messaged'].map(stage => ({stage}));
  assert.deepEqual(stageChips(people), [
    ['all', 'All 6'], ['invited', 'Invited 1'], ['connected', 'Connected 1'],
    ['messaged', 'Messaged 2'], ['closed', 'Closed 2']
  ]);
  assert.deepEqual(stageChips([{stage: 'replied'}, {stage: 'replied'}]), []);
  assert.deepEqual(stageChips([]), []);
});

test('top company rows keep the curated list and count contacts regardless of case and outer space', () => {
  const searches = [{audience: 'engineer'}, {audience: 'manager'}];
  const companies = [
    {name: 'Acme Corp', why: 'Builds build tools', searches},
    {name: 'Sample Works', why: 'Runs a sample shop', searches: []}
  ];
  const people = [{company: ' acme CORP '}, {company: 'ACME CORP'}, {company: 'Other'}];
  assert.deepEqual(topCompanyTargets({companies, people}), [
    {company: 'Acme Corp', line: 'Builds build tools', searches, contacted: 2},
    {company: 'Sample Works', line: 'Runs a sample shop', searches: [], contacted: 0}
  ]);
});

test('the companies tab is there only while a company is left to show', () => {
  const groups = [{id: 'applied'}, {id: 'fit'}, {id: 'stack'}];
  const page = {groups, people: [], companies: [{name: 'Acme Corp', why: 'Builds build tools', searches: []}]};
  assert.deepEqual(companyGroups({...page, companies: []}), groups);
  const shown = companyGroups(page);
  assert.deepEqual(shown.slice(0, 3), groups);
  assert.equal(shown[3].label, 'Companies to know');
  assert.equal(shown[3].total, 1);
  assert.equal(shown[3].targets[0].company, 'Acme Corp');
});

test('company pagination shows up to five remaining rows at a time', () => {
  assert.equal(showMoreLabel(1), 'Show 1 more');
  assert.equal(showMoreLabel(9), 'Show 5 more');
  assert.equal(showMoreLabel(0), '');
});

test('the footer says how many companies the tab holds beyond the listed ones', () => {
  assert.equal(shownLine(12, 34), '12 of 34 shown. More come up as you invite people or press Not now.');
  assert.equal(shownLine(12, 12), '');
  assert.equal(shownLine(0, 0), '');
});

test('invite payloads send only the fields for the selected kind of company', () => {
  const target = {company: 'Sample Works', reason: 'applied', application_id: 4, job_id: null, drafts: {}};
  const state = {name: 'Alex Morgan', audience: 'manager'};
  assert.deepEqual(invitePayload(target, state, false), {
    name: 'Alex Morgan', company: 'Sample Works', audience: 'manager', reason: 'applied', application_id: 4, job_id: null
  });
  assert.deepEqual(invitePayload({company: 'Acme Corp'}, state, true), {
    name: 'Alex Morgan', company: 'Acme Corp', audience: 'manager', reason: 'stack'
  });
});

const source = readFileSync(join(__dirname, '../src/next_chapter/web/static/connect.js'), 'utf8');
const template = readFileSync(join(__dirname, '../src/next_chapter/web/templates/index.html'), 'utf8');

class Item {
  constructor(tag, classes = '', text = '') {
    Object.assign(this, {tagName: tag.toUpperCase(), className: classes, textContent: text, value: '', defaultValue: '',
      hidden: false, isConnected: true, children: [], listeners: {}, classList: {toggle() {}}});
  }
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children = items; }
  addEventListener(type, listener) { this.listeners[type] = listener; }
  click() { this.listeners.click({currentTarget: this}); }
  setAttribute() {}
  removeAttribute() {}
  focus() {}
  all() { return this.children.flatMap(child => child instanceof Item ? [child, ...child.all()] : []); }
  querySelector(selector) {
    return this.all().find(item => selector[0] === '.' ? item.className.split(' ').includes(selector.slice(1))
      : item.tagName === selector.toUpperCase()) || null;
  }
  get words() { return [this.textContent, ...this.children.map(child => child instanceof Item ? child.words : child)].filter(Boolean).join(' '); }
}

const audiences = [{id: 'recruiter', label: 'First label', role: 'First'}, {id: 'manager', label: 'Second label', role: 'Second'},
  {id: 'engineer', label: 'Third label', role: 'Third'}];

// Runs connect.js against the ids of the real template and stand-ins for what app.js gives it.
async function openPage(changes = {}) {
  const page = {
    week: {sent: 1, goal: 15, today: 0, daily: 3}, due: [], people: [], audiences, searches: [], companies: [], pitch: 'Stored line.',
    groups: [{id: 'applied', label: 'You applied', total: 0, targets: []}], ...changes
  };
  const ids = Object.fromEntries([...template.matchAll(/<(\w+)[^>]*\sid="([\w-]+)"/g)].map(([, tag, id]) => [id, new Item(tag)]));
  const $ = selector => ids[selector.slice(1)] || null;
  const calls = [];
  const api = async (path, options) => {
    if (!options) return structuredClone(page);
    calls.push([options.method, path, options.body]);
    if (page.refusal) throw new Error(page.refusal);
    page.pitch = JSON.parse(options.body).pitch.trim();
    return {};
  };
  const Connect = vm.runInContext(source + '\nConnect;', vm.createContext({
    $, api, element: (tag, classes, text) => new Item(tag, classes, text), isSafeLink: () => true, toast() {},
    errorAt: (selector, message) => { $(selector).textContent = message; $(selector).hidden = !message; },
    localDate: () => '2040-01-08', loadActivities: async () => {}, loadReport() {}, window: {scrollY: 0, scrollTo() {}},
    document: {activeElement: new Item('body'), createTextNode: text => text, getElementById: id => ids[id] || null}
  }));
  const settle = () => new Promise(resolve => setImmediate(resolve));
  const refresh = async () => { Connect.navigate('connect'); await settle(); };
  await refresh();
  assert.equal($('#connect-error').textContent, '');
  return {page, $, calls, refresh, savePitch: async () => { $('#connect-pitch-form').onsubmit({preventDefault() {}}); await settle(); }};
}

function company(note) {
  const draft = {note, short_note: '{hi} Glad to connect.'};
  return [{id: 'applied', label: 'You applied', total: 1, targets: [{
    company: 'Acme Corp', line: 'Engineer', reason: 'applied', contacted: 0,
    searches: audiences.map(({id, label}) => ({audience: id, label, linkedin: 'https://example.com/' + id})),
    drafts: {recruiter: draft, manager: draft, engineer: draft}
  }]}];
}

test('the page takes the audience labels and roles from the server', async () => {
  const person = {id: 1, name: 'Alex Morgan', company: 'Acme Corp', audience: 'engineer', stage: 'replied', stage_date: '2040-01-07'};
  const {$} = await openPage({groups: company('{hi}'), people: [person]});
  assert.equal($('#connect-targets').querySelector('.connect-find').words, 'First label ↗ Second label ↗ Third label ↗');
  assert.match($('#connect-people-rows').words, / Third · Acme Corp/);
});

test('days are counted from the date on the computer', async () => {
  const waiting = {id: 1, name: 'Alex Morgan', company: 'Acme Corp', audience: 'recruiter', stage: 'invited', date: '2040-01-01', due: 'accepted'};
  const answered = {...waiting, id: 2, stage: 'replied', stage_date: '2040-01-07', due: null};
  const {$} = await openPage({due: [waiting], people: [answered]});
  assert.match($('#connect-due-rows').words, /Invited 7 days ago\./);
  assert.match($('#connect-people-rows').words, /Replied yesterday/);
});

test('the row of standing searches is hidden while it is empty', async () => {
  const {page, $, refresh} = await openPage();
  assert.equal($('#connect-standing').hidden, true);
  page.searches = [{label: 'People who do your kind of work', linkedin: 'https://example.com/'}];
  await refresh();
  assert.equal($('#connect-standing').hidden, false);
  assert.match($('#connect-standing').words, /People who do your kind of work ↗/);
});

test('the invite form swaps the note when the typed name makes it too long', async () => {
  const long = '{hi} ' + 'x'.repeat(291);
  const {$} = await openPage({groups: company(long)});
  const row = $('#connect-targets').children[0];
  row.querySelector('.connect-find').querySelector('a').click();
  const name = row.querySelector('input');
  const note = row.querySelector('.connect-note').querySelector('p');
  for (const [typed, expected] of [['Alex', long.replace('{hi}', 'Hi Alex,')], ['Alexa', 'Hi Alexa, Glad to connect.']]) {
    name.value = typed;
    name.listeners.input();
    assert.equal(note.textContent, expected);
  }
});

test('the pitch form shows the stored line, saves a new one and shows what the server kept', async () => {
  const {$, calls, savePitch} = await openPage();
  const input = $('#connect-pitch');
  assert.equal(input.value, 'Stored line.');
  input.value = '  A new line. ';
  await savePitch();
  assert.deepEqual(calls, [['PUT', '/api/connect/pitch', '{"pitch":"  A new line. "}']]);
  assert.equal(input.value, 'A new line.');
  assert.match(template, /<label [^>]*for="connect-pitch"/);
  assert.match(template, /<input id="connect-pitch"[^>]* maxlength="200"/);
});

test('a refresh brings a changed pitch but keeps a line that is still being written', async () => {
  const {page, $, refresh} = await openPage();
  const input = $('#connect-pitch');
  page.pitch = 'Changed elsewhere.';
  await refresh();
  assert.equal(input.value, 'Changed elsewhere.');
  input.value = 'Half a li';
  await refresh();
  assert.equal(input.value, 'Half a li');
});

test('a refused pitch keeps the text and shows the reason', async () => {
  const {page, $, savePitch} = await openPage();
  page.refusal = 'pitch must be at most 200 characters.';
  $('#connect-pitch').value = 'Too long';
  await savePitch();
  assert.equal($('#connect-pitch-error').textContent, page.refusal);
  assert.equal($('#connect-pitch-error').hidden, false);
  assert.equal($('#connect-pitch').value, 'Too long');
  page.refusal = '';
  await savePitch();
  assert.equal($('#connect-pitch-error').hidden, true);
});
