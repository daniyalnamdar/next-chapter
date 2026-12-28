const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {test} = require('node:test');
const {createContext, runInContext} = require('node:vm');

const readStatic = name => readFileSync(join(__dirname, '../src/next_chapter/web/static', name), 'utf8');
const today = '2026-12-23';
const tasksForToday = [
  {key: 'timed', day: today, title: 'Review the full application requirements',
    start: '2026-12-23T09:15:00', end: '2026-12-23T10:00:00', done: false},
  {key: 'all-day', day: today, title: 'Submit portfolio', all_day: true, done: false},
  {key: 'done', day: today, title: 'Gym session', all_day: true, done: true},
];

function element(tag, className = '', text = '') {
  const classes = new Set(className.split(' '));
  const attributes = new Map();
  const listeners = new Map();
  return {
    tag, textContent: String(text), children: [], dataset: {},
    classList: {
      contains: name => classes.has(name),
      toggle: (name, active) => active ? classes.add(name) : classes.delete(name),
    },
    addEventListener: (name, listener) => listeners.set(name, listener),
    trigger: name => listeners.get(name)(),
    getAttribute: name => attributes.get(name),
    setAttribute: (name, value) => attributes.set(name, value),
    removeAttribute: name => attributes.delete(name),
    get firstChild() { return this.children[0]; },
    append(...children) {
      for (const child of children) {
        child.parentElement = this;
        this.children.push(child);
      }
    },
    replaceChildren(...children) { this.children = []; this.append(...children); },
  };
}

async function setup() {
  const nodes = new Map();
  const $ = selector => {
    if (!nodes.has(selector)) nodes.set(selector, element('mock'));
    return nodes.get(selector);
  };
  $('.today-panel h2').append(element('span'));
  const headings = () => $('#agenda-days').children.map(day => day.firstChild);
  const events = () => headings().flatMap(heading => heading.parentElement.children[1].children)
    .filter(row => row.tag === 'article');
  const requests = [];
  const errors = new Map();
  const context = createContext({
    $, element, tasks: [], localDate: () => today, formatDate: day => day,
    renderTasks() {}, loadReport() {}, errorAt: (selector, message) => errors.set(selector, message),
    document: {
      addEventListener() {},
      querySelectorAll(selector) {
        if (selector === '[data-agenda-date]') return headings();
        if (selector === '[data-task-key]') return events().map(row => row.firstChild);
        return [];
      },
    },
    window: {addEventListener() {}},
    async api(path, options) {
      requests.push({path, options});
      if (path === '/api/tasks/timed') {
        return {...tasksForToday[0], ...JSON.parse(options.body)};
      }
      if (path === '/api/tasks/all-day') throw new Error('Save failed');
      return {tasks: path.endsWith('2026-12-21') || path.endsWith(today) ? tasksForToday : [],
        items: [], done: false};
    },
  });
  const workspace = readStatic('workspace.js').split('\n');
  for (const name of ['timeText', 'weekStart']) {
    runInContext(workspace.find(line => line.startsWith('function '+name+'(')), context);
  }
  runInContext(readStatic('board.js'), context);
  runInContext(readStatic('agenda.js'), context);
  await runInContext('Promise.all([loadAgenda(), loadDashboardDay()])', context);
  return {$, context, events, headings, requests, errors};
}

test('week shows full titles, times and checkboxes in API order', async () => {
  const {events, headings} = await setup();
  const rows = events();
  assert.equal(rows.length, tasksForToday.length);
  const times = ['09:15 – 10:00', 'All day', 'All day'];
  rows.forEach((row, index) => {
    const task = tasksForToday[index];
    const [checkbox, detail] = row.children;
    assert.equal(checkbox.type, 'checkbox');
    assert.equal(checkbox.dataset.taskKey, task.key);
    assert.equal(checkbox.checked, task.done);
    assert.equal(checkbox.getAttribute('aria-label'), `Mark ${task.title} complete on ${today}`);
    assert.equal(detail.firstChild.textContent, task.title);
    assert.equal(detail.firstChild.htmlFor, checkbox.id);
    assert.equal(detail.children[1].textContent, times[index]);
  });
  assert.equal(rows[2].classList.contains('complete'), true);
  assert.equal(rows[2].classList.contains('gym-event'), true);
  assert.equal(rows[0].parentElement.parentElement.children[2].textContent, '3 tasks · 1 done');
  assert.equal(headings()[0].parentElement.children[1].firstChild.textContent, 'No saved events');
});

test('week checkboxes save through the shared completion handler and recover after failure', async () => {
  const {events, requests, errors} = await setup();
  const timed = events()[0].firstChild;
  timed.checked = true;
  await timed.trigger('change');
  assert.equal(requests.at(-1).path, '/api/tasks/timed');
  assert.equal(requests.at(-1).options.method, 'PATCH');
  assert.deepEqual(JSON.parse(requests.at(-1).options.body), {done: true});
  assert.equal(events()[0].firstChild.checked, true);

  const allDay = events()[1].firstChild;
  allDay.checked = true;
  await allDay.trigger('change');
  assert.equal(errors.get('#agenda-error'), 'Save failed');
  assert.equal(events()[1].firstChild.checked, false);
});

test('week, month and Today select the same date while week navigation keeps it', async () => {
  const {$, context, headings, requests} = await setup();
  const monthDay = date => $('#month-days').children.find(node => node.getAttribute('aria-label') === date);
  const pressed = node => node.getAttribute('aria-pressed');
  const chosenDay = () => headings().find(heading => pressed(heading) === 'true');
  assert.equal(chosenDay().dataset.agendaDate, today);
  assert.equal(chosenDay().parentElement.classList.contains('is-today'), true);
  assert.equal(chosenDay().parentElement.classList.contains('is-selected'), true);

  runInContext(`const originalSelect = selectDashboardDate;
    let clickedDay;
    selectDashboardDate = day => { clickedDay = day; return originalSelect(day); };`, context);
  const monday = headings()[0];
  assert.equal(monday.tag, 'button');
  assert.equal(monday.type, 'button');
  await monday.trigger('click');
  assert.equal(runInContext('clickedDay', context), '2026-12-21');
  assert.equal(chosenDay(), monday);
  assert.equal(monday.parentElement.classList.contains('is-selected'), true);
  assert.equal(pressed(monthDay('2026-12-21')), 'true');
  assert.equal($('#note-date').textContent, '2026-12-21');
  assert.equal($('.today-panel h2').firstChild.textContent, '2026-12-21 ');
  assert.ok(requests.some(({path}) => path === '/api/daily-notes/2026-12-21/items'));
  assert.equal(headings()[2].parentElement.classList.contains('is-today'), true);
  assert.equal(headings()[2].parentElement.classList.contains('is-selected'), false);

  await $('#agenda-next').trigger('click');
  assert.equal(chosenDay(), undefined);
  assert.equal(pressed(monthDay('2026-12-21')), 'true');
  await $('#agenda-prev').trigger('click');
  assert.equal(chosenDay().dataset.agendaDate, '2026-12-21');

  await monthDay('2026-12-31').trigger('click');
  assert.equal(chosenDay().dataset.agendaDate, '2026-12-31');
  await headings()[6].trigger('click');
  assert.equal(chosenDay().dataset.agendaDate, '2027-01-03');
  assert.equal(pressed(monthDay('2027-01-03')), 'true');
  await $('#select-today').trigger('click');
  assert.equal(chosenDay().dataset.agendaDate, today);
  assert.equal(pressed(monthDay(today)), 'true');
});

test('week uses no timeline markup or styles and writes titles as text', () => {
  for (const file of ['agenda.js', 'app.css']) {
    assert.doesNotMatch(readStatic(file), /agenda-timeline|agenda-hour|agenda-all-day|gym-chips?|hour-start|hour-end/);
  }
  for (const file of ['agenda.js', 'board.js']) {
    assert.doesNotMatch(readStatic(file), /innerHTML/);
  }
});
