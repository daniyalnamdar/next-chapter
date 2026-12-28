const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {test} = require('node:test');
const {createContext, runInContext} = require('node:vm');

const source = readFileSync(join(__dirname, '../src/next_chapter/web/static', 'prep.js'), 'utf8');
const today = '2026-12-23';
const php = 'class Solution { /* notes */' + '\n  return $x . "a // b"; // tail\n  # note\n}';
const sql = "SELECT name FROM users WHERE name = 'O''Brien'; -- tail\n/* note */";
const coding = {
  id: 'lc-two-sum', kind: 'coding', track: 'coding', group: 'arrays', group_name: 'Arrays and hashing',
  track_name: 'Coding patterns', title: 'Two Sum', difficulty: 'Easy', state: 'new', due: null, rung: null,
};
const concept = {
  id: 'sd-caching', kind: 'design', track: 'design', group: 'foundations', group_name: 'Foundations',
  track_name: 'System design', title: 'Caching', difficulty: null, state: 'new', due: null, rung: null,
};
const following = {...coding, id: 'lc-duplicates', title: 'Contains Duplicate', lesson: 'queued'};
const sqlItem = {...coding, id: 'lc-sql', group: 'sql-practice', group_name: 'SQL live coding', title: 'Combine Two Tables', track: 'craft'};
const codingBody = {
  summary: 'Find a matching pair.\nReturn its positions.', pattern: 'Hash map lookup',
  hints: ['Look for a complement.', 'Store earlier values.', 'Store each index.'],
  brute_force: 'Check every pair.', steps: ['Create a map.', 'Check the complement.', 'Insert the value.'],
  solution: php, walkthrough: 'Find the pair.', complexity: {time: 'O(n)', space: 'O(n)', why: 'One pass.'},
  mistakes: ['Reusing an index'], variations: ['What if the list is sorted?'], say_it: 'I look up the complement.',
  key_points: ['Look up the complement.', 'Store the index.', 'Check before storing.'],
  remember: 'Ask who you need.', recall: ['What do you need?', 'When do you store it?'],
};
const conceptBody = {
  one_liner: 'Keep a copy of an expensive answer.', why: 'Take load off the database.',
  flow: [{step: 'Request', detail: 'Get a course.'}, {step: 'Look up', detail: 'Check Redis.'}],
  sections: [{heading: 'Cache-aside', body: 'Fill the cache on a miss.'}],
  example: {title: 'Course catalog', body: 'Cache a page.', code: ''},
  tradeoffs: [{option: 'Short TTL', good: 'Expiry', cost: 'More reads'}], mistakes: ['Ignoring invalidation'],
  questions: [{q: 'What would you cache?', a: 'Course catalogs.'}],
  terms: [{term: 'TTL', meaning: 'Time to live'}], key_points: ['Choose what to cache.'],
  remember: 'Keep the copy close.', recall: ['What is cache-aside?'],
};
const learned = {state: 'learning', learned_on: '2026-12-20', due: today, rung: 1, reviews: 2, lapses: 0};
const outcomes = {
  again: {due: '2026-12-24', mastered: false},
  hard: {due: '2026-12-26', mastered: false},
  good: {due: '2026-12-30', mastered: false},
};
function detail(item, body, lesson = {}, progress = null) {
  return {...item, progress, outcomes, note: '',
    links: {leetcode: item.kind === 'coding' ? 'https://leetcode.com/problems/two-sum/' : null,
      watch: [{label: 'Example Channel', url: 'https://www.youtube.com/'}]},
    lesson: {status: 'ready', body, generated_at: '2026-12-23T12:00:00Z', error: null,
      language: body && item.kind === 'coding' ? 'PHP' : null, ...lesson},
  };
}
const notebookCards = [
  {...coding, state: 'mastered', learned_on: '2026-12-18', headline: codingBody.pattern, code: php, language: 'PHP',
    key_points: codingBody.key_points, remember: codingBody.remember, note: 'Remember the missing number'},
  {...concept, state: 'learning', due: today, learned_on: '2026-12-22', headline: conceptBody.one_liner,
    key_points: conceptBody.key_points, remember: conceptBody.remember, code: '', language: null, note: ''},
];
const oldLog = {id: 7, kind: 'system_design', name: 'API patterns', date: '2026-12-09',
  notes: 'Outline idempotency', confidence: 3, resource_url: 'https://example.com/resource'};

function fixtureOverview(overrides = {}) {
  return {
    today, streak: 4, practiced_days: ['2026-12-21', today], due: [], next: [following, concept],
    tracks: [
      {id: 'coding', name: 'Coding patterns', blurb: 'Coding practice.', learned: 1, mastered: 0, total: 3,
        groups: [
          {id: coding.group, name: coding.group_name, learned: 1, total: 2, items: [{...coding, ...learned}, following]},
          {id: 'window', name: 'Sliding window', learned: 0, total: 1,
            items: [{...coding, id: 'lc-window', title: 'Longest Window'}]},
        ]},
      {id: 'design', name: 'System design', blurb: 'Design practice.', learned: 0, mastered: 0, total: 1,
        groups: [{id: concept.group, name: concept.group_name, learned: 0, total: 1, items: [concept]}]},
      {id: 'craft', name: 'Backend craft', blurb: 'Backend practice.', learned: 0, mastered: 0, total: 1,
        groups: [{id: sqlItem.group, name: sqlItem.group_name, learned: 0, total: 1, items: [sqlItem]}]},
    ],
    ...overrides,
  };
}

function setup({overview = fixtureOverview(), items = {}, cards = notebookCards} = {}) {
  const nodes = new Map();
  const requests = [];
  const activities = [];
  const timers = new Map();
  let timerId = 0;
  let focused;
  let prints = 0;
  let failure;

  function element(tag, className = '', text = '') {
    const classes = new Set(className.split(/\s+/).filter(Boolean));
    const attributes = new Map();
    const listeners = new Map();
    return {
      tag, dataset: {}, style: {}, parts: [], parent: null, hidden: false, open: false, disabled: false,
      get className() { return [...classes].join(' '); },
      get children() { return this.parts.filter(part => part.tag !== '#text'); },
      get firstChild() { return this.parts[0]; },
      get lastChild() { return this.parts.at(-1); },
      get textContent() { return text + this.parts.map(child => child.textContent).join(''); },
      set textContent(value) { this.parts = []; text = String(value); },
      classList: {
        add: name => classes.add(name),
        contains: name => classes.has(name),
        toggle: (name, selected) => selected ? classes.add(name) : classes.delete(name),
      },
      setAttribute: (name, value) => attributes.set(name, String(value)),
      getAttribute: name => attributes.get(name),
      addEventListener: (name, handler) => listeners.set(name, handler),
      trigger(name) {
        return listeners.get(name)?.({currentTarget: this, preventDefault() {}});
      },
      focus() { focused = this; },
      append(...children) {
        for (const child of children.flatMap(child => child?.tag === '#fragment' ? child.parts : [child])) {
          const part = typeof child === 'string' ? element('#text', '', child) : child;
          part.parent = this;
          this.parts.push(part);
        }
      },
      replaceChildren(...children) { this.textContent = ''; this.append(...children); },
      replaceWith(...children) {
        const index = this.parent.parts.indexOf(this);
        children.forEach(child => { child.parent = this.parent; });
        this.parent.parts.splice(index, 1, ...children);
      },
      after(child) { child.parent = this.parent; this.parent.parts.splice(this.parent.parts.indexOf(this) + 1, 0, child); },
      remove() { this.replaceWith(); },
    };
  }
  const $ = selector => {
    if (!nodes.has(selector)) nodes.set(selector, element('div'));
    return nodes.get(selector);
  };
  const tabs = ['prep', 'prep/learn', 'prep/notebook'].map(route => {
    const tab = element('button');
    tab.dataset.prepTab = route;
    return tab;
  });
  const routes = {
    [coding.id]: detail(coding, codingBody), [concept.id]: detail(concept, conceptBody),
    [sqlItem.id]: detail(sqlItem, {...codingBody, solution: sql}, {language: 'MySQL'}), ...items,
  };

  const history = {
    state: null,
    pushState(state) { this.state = state; },
    replaceState(state) { this.state = state; },
    back() {},
  };
  const context = createContext({
    $, element, history, location: {hash: '', replace() {}},
    isSafeLink: value => /^https:\/\//.test(value), formatDate: value => value,
    openActivity: (...args) => activities.push(args), window: {print: () => { prints++; }},
    setTimeout(action, delay) { timers.set(++timerId, {action, delay}); return timerId; },
    clearTimeout(id) { timers.delete(id); },
    document: {
      createDocumentFragment: () => element('#fragment'),
      createTextNode: text => element('#text', '', text),
      querySelectorAll: () => tabs,
    },
    async fetch(url, options = {}) {
      const data = options.body ? JSON.parse(options.body) : undefined;
      requests.push({url, method: options.method || 'GET', data});
      if (failure) return new Response(failure.text, {status: failure.status, headers: {'Content-Type': failure.type}});
      let value;
      if (url.endsWith('/overview')) value = overview;
      else if (url.endsWith('/notebook')) value = {cards};
      else if (url.endsWith('/rating')) value = {
        progress: data.rating === 'known' ? {...learned, state: 'mastered', due: null}
          : {...learned, due: outcomes[data.rating].due},
        next: following,
      };
      else if (url.endsWith('/note')) value = data;
      else if (url.endsWith('/lesson')) value = {status: 'queued'};
      else {
        const route = routes[url.split('/').at(-1)];
        value = typeof route === 'function' ? route() : route;
      }
      return {ok: true, json: async () => value};
    },
  });
  runInContext(source, context);
  const prep = runInContext('Prep', context);
  const mount = $('#prep-content');
  const descendants = function* (root) {
    for (const child of root.children) {
      yield child;
      yield* descendants(child);
    }
  };
  const find = predicate => [...descendants(mount)].filter(predicate);
  const findClass = name => find(node => node.classList.contains(name));
  const control = (name, tag = 'button') => find(node => node.tag === tag && node.textContent === name)[0];
  async function tick(delay) {
    const timersToRun = [...timers].filter(([, timer]) => timer.delay === delay);
    for (const [id, timer] of timersToRun) {
      timers.delete(id);
      await timer.action();
    }
  }

  return {prep, mount, find, findClass, control, tick, requests, timers, activities, $, tabs,
    fail(status, type, text) { failure = {status, type, text}; },
    get prints() { return prints; }, get focused() { return focused; }};
}

test('Today shows due and new rows and the reviewed and current week dots', async () => {
  const due = [{...coding, ...learned}, {...concept, ...learned}];
  const ui = setup({overview: fixtureOverview({due})});
  await ui.prep.navigate('prep');
  assert.match(ui.mount.textContent, /TODAY'S SESSION · ABOUT 21 MINUTES/);
  assert.match(ui.mount.textContent, /2 reviews, then one new lesson/);
  assert.match(ui.mount.textContent, /First up: Two Sum/);
  assert.equal(ui.$('#prep-streak').textContent, '4-day streak');
  assert.equal(ui.tabs[0].getAttribute('aria-pressed'), 'true');
  assert.equal(ui.findClass('prep-row').length, 4);
  assert.match(ui.findClass('prep-row')[2].textContent, /Arrays and hashing · Easy · lesson is being written/);
  const dots = ui.findClass('prep-weekdots')[0].children;
  assert.equal(dots.length, 7);
  assert.equal(dots[1].className, '');
  assert.equal(dots[0].className, 'done');
  assert.equal(dots[2].className, 'done now');
  assert.match(ui.findClass('prep-week')[0].textContent, /2 of 5 days this week/);
  await ui.findClass('prep-row')[1].trigger('click');
  assert.match(ui.mount.textContent, /Review 1 of 1Caching/);
});

test('Today gives users a new lesson when reviews are empty and ends when the list is finished', async () => {
  const next = setup({overview: fixtureOverview({streak: 0, practiced_days: []})});
  await next.prep.navigate('prep');
  assert.match(next.mount.textContent, /ABOUT 15 MINUTES/);
  assert.match(next.mount.textContent, /Nothing to review today. Learn one new thing./);
  assert.match(next.mount.textContent, /Reviews start the day after you learn something/);
  assert.equal(next.control('Start: Contains Duplicate', 'a').href, '#prep/item/lc-duplicates');
  assert.equal(next.$('#prep-streak').hidden, true);

  const finished = setup({overview: fixtureOverview({next: []})});
  await finished.prep.navigate('prep');
  assert.match(finished.mount.textContent, /You have finished the list./);
  assert.match(finished.mount.textContent, /ABOUT 0 MINUTES/);
  assert.equal(finished.control('Start session'), undefined);
});

test('coding hints unlock in order, the gate reveals the solution and rating shows the saved next step', async () => {
  const ui = setup();
  await ui.prep.navigate('prep/item/lc-two-sum');
  assert.equal(ui.focused.textContent, 'Two Sum');
  assert.match(ui.mount.textContent, /Find a matching pair.\nReturn its positions./);
  assert.doesNotMatch(ui.mount.textContent, /Look for a complement|class Solution/);
  const hints = ui.findClass('prep-hint');
  assert.deepEqual(hints.map(hint => hint.disabled), [false, true, true]);
  hints[1].trigger('click');
  assert.doesNotMatch(ui.mount.textContent, /Store earlier values/);
  hints[0].trigger('click');
  assert.match(ui.mount.textContent, /Look for a complement/);
  assert.equal(hints[1].disabled, false);
  assert.equal(hints[2].disabled, true);
  hints[1].trigger('click');
  assert.match(ui.mount.textContent, /Store earlier values/);
  assert.equal(hints[2].disabled, false);
  ui.control('Show the solution').trigger('click');
  assert.equal(ui.findClass('prep-code')[0].textContent, php);
  assert.match(ui.mount.textContent, /Follow-up questions/);
  const gotIt = ui.find(node => node.dataset.rating === 'good')[0];
  assert.equal(gotIt.textContent, 'Got itreview in 7 days');
  await gotIt.trigger('click');
  assert.deepEqual(ui.requests.at(-1), {url: '/api/prep/items/lc-two-sum/rating', method: 'POST', data: {rating: 'good'}});
  assert.match(ui.mount.textContent, /Saved. Next review: in 7 days./);
  assert.equal(ui.control('Next: Contains Duplicate', 'a').href, '#prep/item/lc-duplicates');
  assert.equal(ui.control('Back to Today', 'a').href, '#prep');
});

test('the skip link posts known and hides the rating controls after saving', async () => {
  const ui = setup();
  await ui.prep.navigate('prep/item/lc-two-sum');
  await ui.control('I already know this: skip it').trigger('click');
  assert.deepEqual(ui.requests.at(-1).data, {rating: 'known'});
  assert.match(ui.mount.textContent, /Saved. Mastered./);
  assert.equal(ui.find(node => node.dataset.rating).length, 0);
});

test('concept questions start closed and Picture it renders each step', async () => {
  const ui = setup();
  await ui.prep.navigate('prep/item/sd-caching');
  const questions = ui.findClass('prep-qa');
  assert.equal(questions.length, 1);
  assert.equal(questions[0].open, false);
  assert.equal(questions[0].firstChild.textContent, conceptBody.questions[0].q);
  assert.equal(questions[0].lastChild.textContent, conceptBody.questions[0].a);
  assert.deepEqual(ui.findClass('prep-flow-step').map(step => step.children[1].textContent),
    conceptBody.flow.map(step => step.step));
  assert.match(ui.mount.textContent, /Choices you may have to defend/);
});

test('a queued lesson polls after three seconds, stops when ready or when leaving, and preserves title focus', async () => {
  const sequence = [
    detail(coding, null, {status: 'queued'}),
    detail(coding, null, {status: 'running'}),
    detail(coding, codingBody),
  ];
  const ui = setup({items: {[coding.id]: () => sequence.shift() || detail(coding, null, {status: 'queued'})}});
  await ui.prep.navigate('prep/item/lc-two-sum');
  assert.match(ui.mount.textContent, /Your AI tool is writing this lesson/);
  assert.equal(ui.focused.textContent, 'Two Sum');
  assert.equal([...ui.timers.values()][0].delay, 3000);
  await ui.tick(3000);
  assert.match(ui.mount.textContent, /Your AI tool is writing this lesson/);
  await ui.tick(3000);
  assert.match(ui.mount.textContent, /Stuck\? Open one hint/);
  assert.equal(ui.timers.size, 0);
  await ui.prep.navigate('prep');
  await ui.prep.navigate('prep/item/lc-two-sum');
  assert.equal(ui.timers.size, 1);
  await ui.prep.navigate(null);
  assert.equal(ui.timers.size, 0);
  assert.equal(ui.requests.filter(request => request.url.endsWith('/lc-two-sum')).length, 4);
});

test('failed first writes show Retry and failed rewrites show the earlier lesson', async () => {
  const sequence = [
    detail(coding, null, {status: 'failed', error: 'Sign-in expired.'}),
    detail(coding, codingBody, {error: 'The new write timed out.'}),
    detail(coding, null, {status: 'queued'}),
  ];
  const ui = setup({items: {[coding.id]: () => sequence.shift()}});
  await ui.prep.navigate('prep/item/lc-two-sum');
  assert.match(ui.mount.textContent, /Sign-in expired./);
  await ui.control('Retry').trigger('click');
  assert.equal(ui.requests.at(-2).url, '/api/prep/items/lc-two-sum/lesson');
  assert.equal(ui.requests.at(-2).method, 'POST');
  assert.match(ui.mount.textContent, /A new version could not be written: The new write timed out. This is the earlier version./);
  assert.match(ui.mount.textContent, /Find a matching pair/);
  ui.control('Write this lesson again').trigger('click');
  assert.match(ui.mount.textContent, /Write again\?/);
  ui.control('No').trigger('click');
  assert.equal(ui.requests.filter(request => request.method === 'POST').length, 1);
  await ui.control('Try again').trigger('click');
  assert.match(ui.mount.textContent, /Your AI tool is writing this lesson/);
});

test('my note saves after typing stops and saves the next change on blur', async () => {
  const ui = setup();
  await ui.prep.navigate('prep/item/lc-two-sum');
  const note = ui.find(node => node.tag === 'textarea')[0];
  note.value = 'First thought';
  note.trigger('input');
  note.value = 'Second thought';
  note.trigger('input');
  assert.equal(ui.timers.size, 1);
  await ui.tick(1000);
  await new Promise(setImmediate);
  assert.equal(ui.requests.at(-1).data.note, 'Second thought');
  assert.equal(ui.requests.at(-1).method, 'PUT');
  assert.match(ui.mount.textContent, /My noteSaved/);
  note.value = 'Final thought';
  note.trigger('input');
  note.trigger('blur');
  await new Promise(setImmediate);
  assert.equal(ui.timers.size, 0);
  assert.equal(ui.requests.at(-1).data.note, 'Final thought');
});

test('review recalls from memory, reveals cards, posts both ratings and ends with next lessons', async () => {
  const due = [{...coding, ...learned}, {...concept, ...learned}];
  const ui = setup({
    overview: fixtureOverview({due}),
    items: {[coding.id]: detail(coding, codingBody, {}, learned), [concept.id]: detail(concept, conceptBody, {}, learned)},
  });
  await ui.prep.navigate('prep/review');
  assert.match(ui.mount.textContent, /Review 1 of 2Two Sum · learned 3 days ago/);
  assert.match(ui.mount.textContent, /What do you need\?/);
  assert.equal(ui.findClass('prep-progressline')[0].firstChild.style.width, '50%');
  assert.equal(ui.findClass('prep-ratebar').length, 0);
  ui.control('Show the card').trigger('click');
  assert.match(ui.mount.textContent, /Hash map lookup/);
  assert.equal(ui.control('Open the full lesson', 'a').href, '#prep/item/lc-two-sum');
  await ui.find(node => node.dataset.rating === 'good')[0].trigger('click');
  assert.match(ui.mount.textContent, /Review 2 of 2Caching/);
  ui.control('Show the card').trigger('click');
  await ui.find(node => node.dataset.rating === 'hard')[0].trigger('click');
  assert.match(ui.mount.textContent, /Session done · 2 reviewed/);
  assert.match(ui.mount.textContent, /Learn something new/);
  assert.deepEqual(ui.requests.filter(request => request.method === 'POST').map(request => [request.url, request.data.rating]), [
    ['/api/prep/items/lc-two-sum/rating', 'good'], ['/api/prep/items/sd-caching/rating', 'hard'],
  ]);
});

test('Learn keeps one section per track and searches topic titles across all tracks', async () => {
  const overview = fixtureOverview();
  const [codingTrack, designTrack, craftTrack] = overview.tracks;
  overview.tracks = [designTrack, codingTrack, craftTrack];
  codingTrack.groups.reverse();
  designTrack.groups.unshift({id: 'databases', name: 'Databases', learned: 0, total: 1,
    items: [{...concept, id: 'sd-indexes', group: 'databases', title: 'Indexes'}]});
  designTrack.total++;
  craftTrack.groups[0].items.push({...sqlItem, id: 'bc-cache', title: 'Caching headers'});
  craftTrack.groups[0].total++;
  craftTrack.total++;
  const ui = setup({overview});
  await ui.prep.navigate('prep/learn');
  assert.equal(ui.tabs[1].getAttribute('aria-pressed'), 'true');
  assert.equal(ui.$('#prep-subtitle').textContent, 'Pick a track, then a section. Open any topic, in any order.');
  const trackGroup = ui.findClass('prep-track-tabs')[0];
  assert.equal(trackGroup.getAttribute('role'), 'group');
  assert.equal(trackGroup.getAttribute('aria-label'), 'Track');
  const trackTabs = ui.findClass('prep-track-tab');
  const sections = () => ui.findClass('prep-section-button');
  const rows = () => ui.findClass('prep-learn-row');
  const picker = () => ui.findClass('prep-section-select')[0];
  const pressed = controls => controls.map(control => control.getAttribute('aria-pressed'));
  assert.deepEqual(pressed(trackTabs), ['false', 'true', 'false']);
  assert.deepEqual(pressed(sections()), ['false', 'true']);
  assert.equal(trackTabs[1].children[1].textContent, '1 of 3 learned');
  assert.equal(sections()[1].children[1].textContent, '1 of 2');
  assert.equal(sections()[1].children[2].children.length, 2);
  assert.equal(ui.findClass('prep-topics-head')[0].textContent, 'Arrays and hashing1 of 22 topics, in the order to learn them');
  assert.deepEqual(rows().map(row => row.href), ['#prep/item/lc-two-sum', '#prep/item/lc-duplicates']);
  assert.deepEqual(ui.findClass('prep-item-status').map(status => status.textContent), ['due today', 'Next up →']);
  assert.deepEqual(rows().map(row => row.classList.contains('next')), [false, true]);
  assert.equal(picker().getAttribute('aria-label'), 'Section');
  assert.equal(picker().value, 'arrays');
  assert.deepEqual(picker().children.map(option => option.textContent), ['Sliding window · 0 of 1', 'Arrays and hashing · 1 of 2']);

  picker().value = 'window';
  picker().trigger('change');
  assert.deepEqual(pressed(sections()), ['true', 'false']);
  assert.match(ui.findClass('prep-topics-head')[0].textContent, /Sliding window0 of 11 topic$/);
  assert.match(rows()[0].textContent, /Longest Window/);
  sections()[1].trigger('click');
  assert.equal(picker().value, 'arrays');
  sections()[0].trigger('click');

  trackTabs[0].trigger('click');
  assert.deepEqual(pressed(trackTabs), ['true', 'false', 'false']);
  assert.deepEqual(sections().map(section => section.children[0].textContent), ['Databases', 'Foundations']);
  assert.equal(picker().value, 'foundations');
  trackTabs[1].trigger('click');
  assert.equal(picker().value, 'window');
  await ui.prep.navigate('prep/item/lc-two-sum');
  await ui.prep.navigate('prep/learn');
  assert.deepEqual(pressed(ui.findClass('prep-track-tab')), ['false', 'true', 'false']);
  assert.equal(picker().value, 'window');

  const search = ui.find(node => node.type === 'search')[0];
  const query = value => {
    search.value = value;
    search.trigger('input');
  };
  query('  CACH  ');
  assert.equal(ui.find(node => node.type === 'search')[0], search);
  assert.equal(ui.findClass('prep-learn-panes')[0].hidden, true);
  assert.equal(ui.findClass('prep-topics-head').at(-1).textContent, '2 topics with “CACH”in 3 tracks');
  assert.deepEqual(ui.findClass('prep-item-title').slice(-2).map(topic => topic.textContent),
    ['CachingSystem design · Foundations', 'Caching headersBackend craft · SQL live coding']);
  assert.deepEqual(ui.findClass('prep-item-number').slice(-2).map(number => number.textContent), ['1', '2']);
  query('window');
  assert.equal(ui.findClass('prep-topics-head').at(-1).textContent, '1 topic with “window”in 3 tracks');
  assert.equal(ui.findClass('prep-item-title').at(-1).textContent, 'Longest WindowCoding patterns · Sliding window');
  for (const unmatched of ['foundations', 'coding practice', 'nonsense']) {
    query(unmatched);
    assert.match(ui.mount.textContent, /No topics match your search\./);
  }
  query('');
  assert.equal(ui.findClass('prep-learn-panes')[0].hidden, false);
  query('cach');
  ui.findClass('prep-track-tab')[2].trigger('click');
  assert.equal(search.value, '');
  assert.equal(ui.findClass('prep-learn-panes')[0].hidden, false);
  assert.equal(picker().value, 'sql-practice');
  assert.doesNotMatch(ui.mount.textContent, /with “cach”/);
  assert.match(ui.findClass('prep-learn-legend')[0].textContent, /MasteredLearningDue for reviewNot started/);
  assert.equal(ui.find(node => node.target === '_blank').length, 0);
  assert.equal(search.placeholder, 'Find a topic: caching, two sum…');

  overview.tracks = [codingTrack, designTrack];
  codingTrack.groups.shift();
  overview.next = [];
  await ui.prep.navigate('prep');
  await ui.prep.navigate('prep/learn');
  assert.deepEqual(pressed(ui.findClass('prep-track-tab')), ['true', 'false']);
  assert.equal(picker().value, 'arrays');
});

test('notebook filters and searches lesson cards and old logs, can edit logs and prints visible cards', async () => {
  const ui = setup();
  ui.prep.setActivities([oldLog, {kind: 'interview', name: 'Excluded round'}]);
  await ui.prep.navigate('prep/notebook');
  assert.equal(ui.$('#prep-notebook-count').textContent, '3');
  assert.equal(ui.findClass('prep-nb-card').length, 3);
  assert.match(ui.mount.textContent, /My noteAPI patterns/);
  assert.match(ui.mount.textContent, /Outline idempotency/);
  assert.doesNotMatch(ui.mount.textContent, /Excluded round/);
  ui.control('Edit', 'a').trigger('click');
  assert.deepEqual(ui.activities[0], ['system_design', oldLog]);
  ui.control('Add a note').trigger('click');
  assert.deepEqual(ui.activities[1], ['system_design']);
  ui.control('Coding patterns1').trigger('click');
  assert.equal(ui.findClass('prep-nb-card').length, 1);
  const search = ui.find(node => node.type === 'search')[0];
  search.value = 'IDEMPOTENCY';
  search.trigger('input');
  assert.equal(ui.findClass('prep-nb-card').length, 0);
  ui.control('My notes1').trigger('click');
  assert.equal(ui.findClass('prep-nb-card').length, 1);
  assert.match(ui.mount.textContent, /API patterns/);
  ui.control('Print').trigger('click');
  assert.equal(ui.prints, 1);
  search.value = 'complement';
  search.trigger('input');
  ui.control('All1').trigger('click');
  assert.equal(ui.findClass('prep-nb-card').length, 1);
  assert.match(ui.mount.textContent, /Two Sum/);
});

test('PHP and SQL highlighting preserves exact text and classifies comments, strings, variables and keywords', async () => {
  const ui = setup();
  await ui.prep.navigate('prep/item/lc-two-sum');
  ui.control('Show the solution').trigger('click');
  let code = ui.findClass('prep-code')[0].firstChild;
  assert.equal(code.textContent, php);
  assert.deepEqual(code.children.map(token => [token.className, token.textContent]), [
    ['k', 'class'], ['c', '/* notes */'], ['k', 'return'], ['v', '$x'], ['s', '"a // b"'],
    ['c', '// tail'], ['c', '# note'],
  ]);
  await ui.prep.navigate('prep/item/lc-sql');
  ui.control('Show the solution').trigger('click');
  code = ui.findClass('prep-code')[0].firstChild;
  assert.equal(code.textContent, sql);
  assert.deepEqual(code.children.map(token => [token.className, token.textContent]), [
    ['k', 'SELECT'], ['k', 'FROM'], ['k', 'WHERE'], ['s', "'O''Brien'"], ['c', '-- tail'], ['c', '/* note */'],
  ]);
  assert.match(ui.mount.textContent, /Solution · MySQL/);
});

test('Today and Learn show one, three and four tracks by the names the server sends', async () => {
  const names = ['Coding patterns', 'System design', 'Mobile craft', 'Older systems'];
  for (const count of [1, 3, 4]) {
    const tracks = names.slice(0, count).map((name, index) => {
      const item = {...concept, id: 'item-' + index, title: 'Topic ' + index, track: 'track-' + index, group: 'group-' + index};
      return {id: item.track, name, blurb: name + '.', learned: 0, mastered: 0, total: 1,
        groups: [{id: item.group, name: 'Group ' + index, learned: 0, total: 1, items: [item]}]};
    });
    const ui = setup({overview: fixtureOverview({tracks, next: tracks.map(track => track.groups[0].items[0])}), cards: []});
    await ui.prep.navigate('prep');
    const shown = () => ui.findClass('prep-track-name').map(name => name.textContent);
    assert.deepEqual(shown(), names.slice(0, count));
    assert.equal(ui.findClass('prep-tracks')[0].children.length, count);
    assert.equal(/Mobile craft · Group 2/.test(ui.mount.textContent), count > 2);
    assert.equal(/pick one, or do them all/.test(ui.mount.textContent), count > 1);
    assert.doesNotMatch(ui.mount.textContent, /all three|Backend craft/);
    await ui.prep.navigate('prep/learn');
    assert.deepEqual(shown(), names.slice(0, count));
    const search = ui.find(node => node.type === 'search')[0];
    search.value = 'topic';
    search.trigger('input');
    assert.match(ui.mount.textContent, count === 1 ? /1 topic with “topic”in 1 track/ : new RegExp(`${count} topics with “topic”in ${count} tracks`));
    await ui.prep.navigate('prep/notebook');
    assert.deepEqual(ui.findClass('seg')[0].children.map(filter => filter.textContent),
      ['All0', ...names.slice(0, count).map(name => name + '0'), 'My notes0']);
  }
});

test('a coding lesson shows the language it was written in, and an older lesson shows none', async () => {
  const python = "def two_sum(nums, target):\n    seen = {}  # value: index\n    for i, n in enumerate(nums):\n"
    + "        if target - n in seen:\n            return [seen[target - n], i]\n    left = node.val or 1e9";
  const ui = setup({items: {
    [coding.id]: detail(coding, {...codingBody, solution: python}, {language: 'Python'}, learned),
    [following.id]: detail(following, codingBody, {language: null}, learned),
    [sqlItem.id]: detail(sqlItem, {...codingBody, solution: 'select 1 -- one'}, {language: null}, learned),
  }, cards: [{...notebookCards[0], code: python, language: 'Python'}]});
  await ui.prep.navigate('prep/item/lc-two-sum');
  assert.match(ui.mount.textContent, /Solution · Python/);
  assert.deepEqual(ui.findClass('pill').map(pill => pill.textContent), ['Easy', 'Hash map lookup', 'Python']);
  const code = ui.findClass('prep-code')[0].firstChild;
  assert.equal(code.textContent, python);
  const marked = [['k', 'def'], ['c', '# value: index'], ['k', 'for'], ['k', 'in'], ['k', 'if'], ['k', 'in'],
    ['k', 'return'], ['k', 'or'], ['n', '1e9']];
  assert.deepEqual(code.children.map(token => [token.className, token.textContent]), marked);
  await ui.prep.navigate('prep/notebook');
  assert.equal(ui.findClass('prep-code')[0].firstChild.children.length, marked.length);

  await ui.prep.navigate('prep/item/lc-duplicates');
  assert.match(ui.mount.textContent, /SolutionCopy/);
  assert.deepEqual(ui.findClass('pill').map(pill => pill.textContent), ['Easy', 'Hash map lookup']);
  const older = ui.findClass('prep-code')[0].firstChild;
  assert.equal(older.textContent, php);
  assert.deepEqual(older.children.map(token => [token.className, token.textContent]),
    [['c', '/* notes */'], ['s', '"a // b"'], ['c', '// tail'], ['c', '# note']]);
  await ui.prep.navigate('prep/item/lc-sql');
  assert.deepEqual(ui.findClass('prep-code')[0].firstChild.children.map(token => [token.className, token.textContent]),
    [['k', 'select'], ['n', '1'], ['c', '-- one']]);
});

test('code is marked in every language of the shipped content and in Bash, and stays plain in an unknown one', async () => {
  const {languages} = JSON.parse(readFileSync(join(__dirname, '..', 'content', 'prep', 'shared.json'), 'utf8'));
  const tokens = async (solution, language) => {
    const ui = setup({items: {[coding.id]: detail(coding, {...codingBody, solution}, {language}, learned)}});
    await ui.prep.navigate('prep/item/lc-two-sum');
    const code = ui.findClass('prep-code')[0].firstChild;
    assert.equal(code.textContent, solution);
    return code.children.map(token => [token.className, token.textContent]);
  };
  for (const language of languages.coding) {
    const note = ['Python', 'R', 'Ruby'].includes(language) ? '# if 1' : '// if 1';
    assert.deepEqual(await tokens(`if left == "a \\" b" return 42 ${note}\nnode.val`, language),
      [['k', 'if'], ['s', '"a \\" b"'], ['k', 'return'], ['n', '42'], ['c', note]], language);
  }
  for (const language of languages.sql) {
    assert.deepEqual(await tokens("select LEFT(name, 2) -- x\nFROM t", language),
      [['k', 'select'], ['k', 'LEFT'], ['n', '2'], ['c', '-- x'], ['k', 'FROM']], language);
  }
  assert.deepEqual(await tokens('if [ "$#" -gt 1 ]; then echo ${#list[@]} $1; fi # done', 'Bash'),
    [['k', 'if'], ['s', '"$#"'], ['n', '1'], ['k', 'then'], ['k', 'echo'], ['v', '${#list[@]}'], ['v', '$1'], ['k', 'fi'], ['c', '# done']]);
  assert.deepEqual(await tokens('if (is.na(x)) y <- NA', 'R'), [['k', 'if'], ['k', 'NA']]);
  assert.deepEqual(await tokens('@property (nonatomic) id x;\n@implementation A // YES', 'Objective-C'),
    [['k', 'property'], ['k', 'implementation'], ['c', '// YES']]);
  assert.deepEqual(await tokens('SELECT x FROM `a.b` QUALIFY y = 1', 'BigQuery'),
    [['k', 'SELECT'], ['k', 'FROM'], ['s', '`a.b`'], ['k', 'QUALIFY'], ['n', '1']]);
  for (const language of ['HCL', 'constructor']) assert.deepEqual(await tokens('if "a" # 1', language), []);
});

test('CSS has its properties, at-rules, custom properties, values and comments marked', async () => {
  const css = '/* Cards */\n@media (min-width: 40rem) {\n  .col-2 a:hover, h1 {\n    --gap: 1.5rem;\n    align-self: auto;\n' +
    '    margin: -1px var(--gap) 50%;\n    color: #1a2B3c;\n    content: "a: b;"\n  }\n}';
  const ui = setup({items: {[coding.id]: detail(coding, {...codingBody, solution: css}, {language: 'CSS'}, learned)}});
  await ui.prep.navigate('prep/item/lc-two-sum');
  assert.match(ui.mount.textContent, /Solution · CSS/);
  const code = ui.findClass('prep-code')[0].firstChild;
  assert.equal(code.textContent, css);
  assert.deepEqual(code.children.map(token => [token.className, token.textContent]), [
    ['c', '/* Cards */'], ['k', '@media'], ['n', '40rem'], ['v', '--gap'], ['n', '1.5rem'], ['k', 'align-self'],
    ['k', 'margin'], ['n', '1px'], ['v', '--gap'], ['n', '50%'], ['k', 'color'], ['n', '#1a2B3c'], ['k', 'content'], ['s', '"a: b;"'],
  ]);
});

test('example code has its strings, comments and numbers marked, and its keywords only when it starts like SQL', async () => {
  const tokens = async code => {
    const body = {...conceptBody, example: {...conceptBody.example, code}};
    const ui = setup({items: {[concept.id]: detail(concept, body)}});
    await ui.prep.navigate('prep/item/sd-caching');
    const shown = ui.findClass('prep-code')[0].firstChild;
    assert.equal(shown.textContent, code);
    return shown.children.map(token => [token.className, token.textContent]);
  };
  assert.deepEqual(await tokens('GET https://example.com/a?page=2 // first\nreturn "a" + $x if 42 # last\n/* end */'),
    [['c', '// first'], ['s', '"a"'], ['n', '42'], ['c', '# last'], ['c', '/* end */']]);
  for (const code of ['select 1 -- one', 'SELECT 1 -- one']) {
    assert.deepEqual(await tokens(code), [['k', code.slice(0, 6)], ['n', '1'], ['c', '-- one']]);
  }
});

test('the review card marks its code in the language of the lesson', async () => {
  const due = [{...coding, ...learned}];
  const ui = setup({overview: fixtureOverview({due}),
    items: {[coding.id]: detail(coding, {...codingBody, solution: 'def f(): # one'}, {language: 'Python'}, learned)}});
  await ui.prep.navigate('prep/review');
  ui.control('Show the card').trigger('click');
  assert.deepEqual(ui.findClass('prep-code')[0].firstChild.children.map(token => [token.className, token.textContent]),
    [['k', 'def'], ['c', '# one']]);
});

test('only an item with a LeetCode link names its judge', async () => {
  const own = {...coding, id: 'sc-merge-logs', title: 'Merge sorted logs'};
  const ui = setup({items: {[own.id]: {...detail(own, codingBody), links: {leetcode: null, watch: []}}}});
  await ui.prep.navigate('prep/item/lc-two-sum');
  assert.match(ui.mount.textContent, /Written by AI on 2026-12-23\. LeetCode's judge is the final check\./);
  await ui.prep.navigate('prep/item/sc-merge-logs');
  assert.match(ui.mount.textContent, /Written by AI on 2026-12-23\./);
  assert.doesNotMatch(ui.mount.textContent, /LeetCode/);
});

test('the tracks share the width evenly, whatever their number', async () => {
  const css = readFileSync(join(__dirname, '../src/next_chapter/web/static', 'app.css'), 'utf8');
  const layouts = [...css.matchAll(/([^{}\n]*\.prep-(?:tracks|track-tabs)(?![\w-])[^{}\n]*)\{([^{}]*)\}/g)]
    .filter(([, , rule]) => /grid-(?:auto|template)/.test(rule)).map(([, selector, rule]) => [selector.trim(), rule]);
  assert.deepEqual(layouts, [
    ['.prep-tracks', 'display:grid;grid-auto-flow:column;grid-auto-columns:minmax(0,1fr);gap:12px'],
    ['.prep-tracks:has(>:nth-child(4))', 'grid-auto-flow:row;grid-template-columns:repeat(2,minmax(0,1fr))'],
    ['.prep-tracks:not(.prep-track-tabs)', 'grid-auto-flow:row;grid-template-columns:minmax(0,1fr)'],
  ]);
  const ui = setup();
  for (const route of ['prep', 'prep/learn']) {
    await ui.prep.navigate(route);
    const tracks = ui.findClass('prep-tracks')[0];
    assert.equal(tracks.children.length, 3);
    assert.deepEqual(Object.keys(tracks.style), []);
  }
});

test('an item outside the current tracks shows its group and no track', async () => {
  const hidden = {...concept, id: 'bc-types', track: null, track_name: null, group: 'php', group_name: 'Types'};
  const ui = setup({items: {[hidden.id]: detail(hidden, conceptBody, {}, learned)},
    cards: [{...notebookCards[1], ...hidden}]});
  await ui.prep.navigate('prep/item/bc-types');
  assert.equal(ui.findClass('prep-crumbs')[0].textContent, '← BackTypes');
  await ui.prep.navigate('prep/notebook');
  assert.equal(ui.findClass('prep-nb-card')[0].firstChild.textContent, 'Types');
});

test('a failed request shows the server text only when it is plain text', async () => {
  const fallback = 'Prep could not load. Try again. If it keeps failing, restart the tracker.';
  const ui = setup();
  ui.fail(404, 'text/plain; charset=utf-8', 'Prep item not found.');
  await ui.prep.navigate('prep');
  assert.equal(ui.$('#prep-error').textContent, 'Prep item not found.');
  assert.equal(ui.$('#prep-error').hidden, false);
  for (const [status, type, text] of [
    [404, 'text/html; charset=utf-8', '<!doctype html><title>404 Not Found</title><h1>Not Found</h1>'],
    [500, 'application/json', '{"error":"Internal Server Error"}'],
    [503, 'text/plain; charset=utf-8', ''],
  ]) {
    ui.fail(status, type, text);
    await ui.control('Retry').trigger('click');
    assert.equal(ui.$('#prep-error').textContent, fallback);
  }
});

test('Prep does not assign or read raw HTML', () => {
  assert.doesNotMatch(source, /innerHTML/);
});

