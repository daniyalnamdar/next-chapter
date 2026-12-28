const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');

const activities = [];
const context = vm.createContext({
  $: () => ({addEventListener() {}}),
  document: {querySelectorAll: () => [], addEventListener() {}},
  element: (tag, className, text) => ({tag, className, text}),
  activities,
  URL,
});
const workspace = fs.readFileSync(path.join(__dirname, '../src/next_chapter/web/static/workspace.js'), 'utf8');
const source = fs.readFileSync(path.join(__dirname, '../src/next_chapter/web/static/news.js'), 'utf8');
const safeLink = workspace.match(/^function isSafeLink\(.*$/m)[0];
const News = vm.runInContext(safeLink + '\n' + source + '\nNews;', context);

test('relative time spans minutes, hours, yesterday and days', () => {
  const now = Date.parse('2026-12-24T10:00:00Z');
  for (const [published, expected] of [
    ['2026-12-24T09:55:00Z', '5 minutes ago'],
    ['2026-12-24T07:00:00Z', '3 hours ago'],
    ['2026-12-23T08:00:00Z', 'yesterday'],
    ['2026-12-22T08:00:00Z', '2 days ago'],
  ]) {
    assert.equal(News.relativeTime(published, now), expected);
  }
});

function node(tag, className = '', text = '') {
  return {
    tag, className, textContent:String(text), children:[], classList:{toggle() {}}, setAttribute() {},
    append(...nodes) { this.children.push(...nodes); },
    replaceChildren(...nodes) { this.children = nodes; },
    querySelector: () => node(),
    addEventListener(type, listener) { this[type] = listener; },
  };
}

async function openStack(items, fetched_at) {
  const nodes = new Map();
  const $ = selector => nodes.get(selector) || nodes.set(selector, node()).get(selector);
  const tabs = ['top', 'stack', 'watch'].map(name => ({...node(), dataset:{newsSection:name}}));
  const page = vm.createContext({
    $, element:node, errorAt() {}, activities:[], URL,
    document:{querySelectorAll: () => tabs, addEventListener() {}},
    api: async () => ({sections:{stack:{items}}, fetched_at}),
  });
  const loaded = vm.runInContext(safeLink + '\n' + source + '\nNews;', page);
  await loaded.load();
  tabs[1].click();
  return {$, News:loaded, colours: () => $('#news-list').children.map(card => card.children[0].className)};
}

test('times and dates are in the time zone of the computer', async context => {
  const zone = process.env.TZ;
  context.after(() => { if (zone === undefined) delete process.env.TZ; else process.env.TZ = zone; });
  for (const [name, updated, day] of [
    ['America/New_York', '24 Dec, 17:30', '14 Dec'],
    ['Asia/Tokyo', '25 Dec, 07:30', '15 Dec'],
  ]) {
    process.env.TZ = name;
    const page = await openStack([], '2026-12-24T22:30:00Z');
    assert.equal(page.$('#news-updated').textContent, `Updated ${updated} · refreshes once a day`);
    assert.equal(page.News.relativeTime('2026-12-14T22:30:00Z', Date.parse('2026-12-24T22:30:00Z')), day);
  }
});

test('topic colours go by position, start again after the last one and stay when a chip filters', async () => {
  const topics = ['Go', 'Docker', 'Go', 'Swift', 'Kotlin', 'dbt', 'Java'];
  const page = await openStack(topics.map(topic => ({topic, title:topic, url:'https://example.com'})));
  assert.deepEqual(page.colours(),
    ['ok', 'info', 'ok', 'warn', 'violet', 'news-neutral', 'ok'].map(colour => `pill plain ${colour}`));
  const chip = page.$('#news-chips').children.find(button => button.textContent === 'Docker 1');
  chip.click();
  assert.deepEqual(page.colours(), ['pill plain info']);
});

test('the sentence under the posts speaks of the role and names no source', async () => {
  const note = (await openStack([])).$('#news-note').textContent;
  assert.match(note, /your role and technologies/);
  const {feeds} = JSON.parse(fs.readFileSync(path.join(__dirname, '../content/news-sources.json'), 'utf8'));
  assert.deepEqual(feeds.map(feed => feed.name).filter(name => note.includes(name)), []);
});

test('stack chips count and filter mixed topics', () => {
  const items = [{topic:'PHP'}, {topic:'Symfony'}, {topic:'PHP'}];
  const options = News.choices('stack', items);
  assert.deepEqual(Array.from(options, ({label, count}) => [label, count]), [['All',3], ['PHP',2], ['Symfony',1]]);
  assert.deepEqual(items.filter(options[1].matches), [items[0], items[2]]);
});

test('watch chips count a Short from a channel without quick enabled', () => {
  const items = [
    {group:'Software', short:true, quick:false},
    {group:'PHP and Symfony', short:false, quick:true},
    {group:'PHP and Symfony', short:false, quick:false},
  ];
  const options = News.choices('watch', items);
  assert.deepEqual(Array.from(options, ({label, count}) => [label, count]),
    [['All',3], ['Quick watches',2], ['Software',1], ['PHP and Symfony',2]]);
  assert.deepEqual(items.filter(options[1].matches), items.slice(0, 2));
  assert.deepEqual(items.filter(options[3].matches), items.slice(1));
});

test('an activity with the matching link produces a disabled Saved button', () => {
  const url = 'https://example.com/story';
  const button = {classList:{toggle(name, on) { button[name] = on; }}};
  News.updateSaveButton(button, url);
  assert.equal(button.textContent, 'Save to Prep');
  assert.equal(button.disabled, false);
  activities.push({resource_url: url});
  News.updateSaveButton(button, url);
  assert.equal(button.textContent, 'Saved');
  assert.equal(button.done, true);
  assert.equal(button.disabled, true);
});

test('an unsafe link has no href and a safe link opens with noreferrer', () => {
  const unsafe = News.externalLink('javascript:alert(1)', 'Example');
  assert.equal(unsafe.tag, 'span');
  assert.equal(unsafe.href, undefined);
  const safe = News.externalLink('https://example.com', 'Example');
  assert.equal(safe.tag, 'a');
  assert.equal(safe.href, 'https://example.com');
  assert.equal(safe.target, '_blank');
  assert.equal(safe.rel, 'noopener noreferrer');
});
