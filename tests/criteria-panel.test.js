const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const source = fs.readFileSync(path.join(__dirname, '../src/next_chapter/web/static/settings-panels.js'), 'utf8');
const settle = () => new Promise(resolve => setImmediate(resolve));

const roleRules = names => ({
  stacks: {main: {label: names.join(', '), terms: {}, primary_terms: names, max_score: 100}}, exclude_title_pattern: '\\b(intern|stajyer)\\b',
  location: {country: 'PT', cities: ['Lisbon'], other_cities: 'remote_only', visa_free: ['EU'], look_in: ['EUROPE'], languages: ['english']},
});

async function openCard(answer) {
  const nodes = {}, sent = [], page = {addEventListener(name, listener) { this[name] = listener; }};
  const $ = selector => nodes[selector] ||= {
    value: '', textContent: '', children: [], listeners: {},
    replaceChildren(...children) { this.children = children; },
    addEventListener(name, listener) { this.listeners[name] = listener; },
  };
  const api = async (url, options) => {
    if (options?.method === 'PUT') sent.push(JSON.parse(options.body));
    return {changed: 0, rescored: 0, ...answer};
  };
  new Function('$', 'api', 'element', 'linkSettings', 'confirm', 'document', source)($, api, () => ({}),
    (node, text) => Object.assign(node, {textContent: text}), () => true, page);
  await settle();
  const press = async (selector, name = 'click') => { $(selector).listeners[name](); await settle(); };
  const settingsSaved = async () => { page['settings-saved'](); await settle(); };
  return {$, sent, press, settingsSaved, summary: $('#criteria-summary').children.map(item => item.textContent)};
}

test('the summary names the main technologies or asks for a role', async () => {
  const first = async criteria => (await openCard({criteria, revision: 'a'})).summary[0];
  assert.equal(await first(roleRules(['Kubernetes', 'Terraform', 'AWS'])), 'Main technologies: Kubernetes, Terraform, AWS.');
  assert.equal(await first({...roleRules([]), stacks: {}}), 'Choose your role in Settings first.');
  assert.equal(await first(roleRules([])), 'No technologies listed, so jobs are matched by their title alone.');
});

test('an untouched save sends the rules back as they came', async () => {
  const rules = roleRules(['PHP']);
  const {sent, press} = await openCard({criteria: rules, revision: 'a'});
  await press('#criteria-save');
  assert.deepEqual(sent, [rules]);
});

test('hiding internships again takes the rule out, so that it follows the role', async () => {
  const {exclude_title_pattern, ...others} = roleRules(['PHP']);
  const {$, sent, press} = await openCard({criteria: {...others, exclude_title_pattern: ''}, revision: 'a'});
  const tick = async checked => { $('#criteria-interns').checked = checked; await press('#criteria-interns', 'change'); };
  assert.equal($('#criteria-interns').checked, false);
  await tick(true);
  await press('#criteria-save');
  assert.deepEqual(sent, [others]);
  await tick(false);
  assert.equal(JSON.parse($('#criteria-json').value).exclude_title_pattern, '');
  // A pattern typed into the box above stays.
  $('#criteria-json').value = JSON.stringify({...others, exclude_title_pattern: 'praktikum'});
  await tick(true);
  assert.equal(JSON.parse($('#criteria-json').value).exclude_title_pattern, 'praktikum');
});

test('rules that changed after the page loaded them are not overwritten', async () => {
  const answer = {criteria: roleRules(['PHP']), revision: 'a'};
  const {$, sent, press} = await openCard(answer);
  answer.revision = 'b';
  await press('#criteria-save');
  assert.deepEqual(sent, []);
  assert.match($('#criteria-message').textContent, /Press Reload/);
  await press('#criteria-reload');
  await press('#criteria-save');
  assert.equal(sent.length, 1);
});

test('a source that was switched off after the page loaded the rules is not switched on again', async () => {
  const answer = {criteria: {...roleRules(['PHP']), sources_off: []}, revision: 'a'};
  const {$, sent, press} = await openCard(answer);
  answer.criteria = {...answer.criteria, sources_off: ['Himalayas']};
  await press('#criteria-save');
  assert.deepEqual(sent, []);
  assert.match($('#criteria-message').textContent, /Press Reload/);
});

test('a saved setting loads the rules again, unless they were edited here', async () => {
  const answer = {criteria: roleRules(['PHP']), revision: 'a'};
  const {$, settingsSaved} = await openCard(answer);
  answer.criteria = roleRules(['Swift']);
  await settingsSaved();
  assert.match($('#criteria-json').value, /Swift/);
  $('#criteria-json').value = '{"edited": true}';
  await settingsSaved();
  assert.equal($('#criteria-json').value, '{"edited": true}');
});

test('the LinkedIn reader that was switched after the page loaded the rules is left as it is', async () => {
  for (const [loaded, now] of [[[], ['LinkedIn']], [['LinkedIn'], []]]) {
    const answer = {criteria: {...roleRules(['PHP']), sources_on: loaded}, revision: 'a'};
    const {$, sent, press} = await openCard(answer);
    answer.criteria = {...answer.criteria, sources_on: now};
    await press('#criteria-save');
    assert.deepEqual(sent, []);
    assert.match($('#criteria-message').textContent, /Press Reload/);
  }
});
