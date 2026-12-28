// One spacing rule, one set of text sizes and three weights, on every screen.
const test = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync, readdirSync} = require('node:fs');
const {join} = require('node:path');

const web = join(__dirname, '../src/next_chapter/web');
const scripts = Object.fromEntries(readdirSync(join(web, 'static')).filter(name => name.endsWith('.js'))
  .map(name => [name, readFileSync(join(web, 'static', name), 'utf8')]));
const html = readFileSync(join(web, 'templates/index.html'), 'utf8');
const css = readFileSync(join(web, 'static/app.css'), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');

// A comma inside :is(a,b) does not end a selector.
const parts = selector => selector.split(/,(?![^()]*\))/).map(part => part.trim());
const readRules = text => [...text.matchAll(/([^{}]+)\{([^{}]*)\}/g)].map(([, selector, body]) => ({
  selector: selector.trim(),
  declarations: body.split(';').filter(line => line.includes(':'))
    .map(line => [line.slice(0, line.indexOf(':')).trim().toLowerCase(), line.slice(line.indexOf(':') + 1).trim()])
}));
const allRules = readRules(css);
// The rules that hold at every width: what stands in an @ block is left out.
const rules = readRules(css.replace(/@[^{;]+\{(?:[^{}]*\{[^{}]*\})*[^{}]*\}/g, ''));
const declared = (selector, property) => rules.filter(rule => parts(rule.selector).includes(selector))
  .flatMap(rule => rule.declarations.filter(([name]) => name === property).map(([, value]) => value)).at(-1);
const mediaRules = [...css.matchAll(/(@[^{;]+)\{((?:[^{}]*\{[^{}]*\})*[^{}]*)\}/g)]
  .flatMap(([, condition, body]) => readRules(body).map(rule => ({...rule, condition: condition.trim()})));
// A shorthand or a longhand of a property sets it too.
const kin = {
  margin: ['margin-top', 'margin-bottom', 'margin-block'],
  'margin-top': ['margin', 'margin-block'],
  'margin-bottom': ['margin', 'margin-block'],
  'margin-left': ['margin', 'margin-inline'],
  'margin-block': ['margin', 'margin-top', 'margin-bottom'],
  'padding-top': ['padding', 'padding-block'],
  'padding-block': ['padding', 'padding-top', 'padding-bottom'],
  padding: ['padding-top', 'padding-bottom', 'padding-block'],
  gap: ['row-gap', 'column-gap', 'grid-gap'],
  'row-gap': ['gap', 'grid-gap']
};
// What an @media rule may set instead, each with its reason.
const exceptions = [
  // The row gap of .connect-target gives the other 8px there.
  '@media (max-width: 760px) .connect-invite-form margin-top:8px',
  // The name and the role choices take rows of their own there; the Save row gets its own margin.
  '@media (max-width: 760px) .connect-log-line row-gap:8px'
];
const check = table => {
  for (const [selector, property, value] of table) {
    assert.equal(declared(selector, property), value, `${selector} ${property}`);
    for (const rule of mediaRules.filter(rule => parts(rule.selector).includes(selector))) {
      for (const [name, other] of rule.declarations) {
        if ((name !== property && !kin[property]?.includes(name)) || (name === property && other === value)) continue;
        const found = `${rule.condition} ${selector} ${name}:${other}`;
        assert.ok(exceptions.includes(found), found);
      }
    }
  }
};

/* Text sizes and weights */

const sizes = ['11px', '12px', '13px', '14px', '16px', '20px'];
const weights = ['400', '500', '650', 'normal', 'inherit'];
// The big figures, the quote on Home and the brand in the side bar.
const display = {
  '.brand': ['15px'],
  '.kpi>strong,.stat>strong': ['26px'],
  '.quote-card blockquote': ['17.5px'],
  '.quote-card blockquote::before': ['36px', '30px'],
  '.report-hero-figure b': ['56px'],
  '.report-value b': ['26px'],
  '.prep-lesson-title h1': ['26px'],
  '.connect-week-value b': ['24px']
};

function problem(property, value, selector) {
  const fits = size => size === 'inherit' || sizes.includes(size) || Boolean(display[selector]?.includes(size));
  if (property === 'font-weight') return !weights.includes(value);
  if (property === 'font-size') return !fits(value);
  if (value === 'inherit') return false;
  const [, weight, size] = value.match(/^(?:(\S+) )?([\d.]+[a-z%]+)(?:\/\S+)? /) || [];
  return !size || !fits(size) || Boolean(weight && !weights.includes(weight));
}

test('app.css holds only the allowed text sizes and weights', () => {
  const found = allRules.flatMap(({selector, declarations}) => declarations
    .filter(([property]) => ['font', 'font-size', 'font-weight'].includes(property))
    .filter(([property, value]) => problem(property, value.replace(/\s*!important$/, ''), selector))
    .map(declaration => selector + ' ' + declaration.join(':')));
  assert.deepEqual(found, []);
});

test('the scripts set only the allowed text sizes and weights', () => {
  const names = {fontsize: 'font-size', fontweight: 'font-weight'};
  for (const [file, source] of Object.entries(scripts)) {
    const set = /\b(font-size|font-weight|fontSize|fontWeight|font)\b['"]?\s*(?:[:=]|,(?=\s*['"`\d]))\s*['"`]?([^'"`;,)}\n]+)/gi;
    for (const [found, name, value] of source.matchAll(set)) {
      const property = names[name.toLowerCase()] || name.toLowerCase();
      assert.ok(!problem(property, value.trim(), ''), `${file}: ${found}`);
    }
  }
});

/* Spacing */

test('the shared rules use the spacing variables', () => {
  check([
    ['.jobs-filterbar label', 'gap', 'var(--gap-label)'],
    ['.settings-grid label', 'gap', 'var(--gap-label)'],
    ['.form-grid label', 'gap', 'var(--gap-label)'],
    ['.form-grid', 'gap', 'var(--gap-field)'],
    ['.form-grid', 'margin-top', 'var(--gap-field)'],
    ['.settings-row', 'margin-top', 'calc(var(--gap-actions) - var(--gap-field))'],
    ['.settings-row', 'gap', '8px'],
    ['.set-stack', 'gap', 'var(--gap-field)'],
    ['.set-tight', 'gap', 'var(--gap-field)'],
    ['.set-tight', 'margin-top', 'var(--gap-field)'],
    ['.set-foot', 'margin-top', 'var(--gap-actions)'],
    ['.card-h', 'margin-bottom', 'var(--gap-field)'],
    ['.list-heading', 'margin-bottom', 'var(--gap-field)'],
    ['.dialog-heading', 'margin-bottom', 'var(--gap-field)'],
    ['.dialog-footer', 'margin-top', 'var(--gap-actions)'],
    ['.dialog-footer', 'padding-top', 'var(--gap-field)'],
    ['.dialog-footer', 'gap', '8px'],
    ['.error', 'margin', 'var(--gap-field) 0']
  ]);
});

test('no label touches its box', () => {
  check([
    ['.checkbox-label', 'gap', 'var(--gap-label)!important'],
    ['.journal-done', 'gap', 'var(--gap-label)'],
    ['.week-select', 'gap', 'var(--gap-label)'],
    ['.set-field', 'gap', 'var(--gap-label)'],
    ['.connect-form-choice', 'gap', 'var(--gap-label)'],
    ['#connect-pitch-form', 'row-gap', 'var(--gap-label)'],
    ['.job-confirm label', 'gap', 'var(--gap-label)'],
    ['.inline-entry label', 'gap', 'var(--gap-label)'],
    ['#interview-pack-dialog>label', 'gap', 'var(--gap-label)'],
    ['#jobs-import-json', 'margin-top', 'calc(var(--gap-label) - var(--gap-field))'],
    ['.prep-code-head:has(label)', 'margin-bottom', 'var(--gap-label)'],
    ['.followup-draft textarea', 'margin-top', 'var(--gap-label)'],
    ['#view-connect .connect-due-row textarea', 'margin-top', 'var(--gap-label)'],
    ['.connect-note', 'gap', 'var(--gap-label) 12px'],
    ['#view-connect .connect-note textarea', 'margin-top', '0']
  ]);
});

test('a row of buttons that ends a form, a card or a dialog stands apart from what is above it', () => {
  // Where the card or form is a grid, its 16px gap is a part of the 20px.
  const rest = 'calc(var(--gap-actions) - var(--gap-field))';
  check([
    ['.set-stack>.set-foot', 'margin-top', rest],
    ['.set-stack>p+.btn', 'margin-top', rest],
    ['.set-drop .btn', 'margin-top', rest],
    ['#jobs-manual-form>button', 'margin-top', rest],
    ['#jobs-manual-form>button', 'grid-column', '1/-1'],
    ['#jobs-import-button', 'margin-top', rest],
    ['.empty-state', 'gap', 'var(--gap-field)'],
    ['.empty-state .actions', 'margin-top', rest],
    ['.empty-state>.btn', 'margin-top', rest],
    ['.set-nav', 'margin-top', 'var(--gap-actions)'],
    ['#connect-person-dialog .dialog-footer', 'margin-top', 'var(--gap-actions)'],
    ['#connect-pitch-save', 'margin-top', 'calc(var(--gap-actions) - var(--gap-label))'],
    ['#refresh-application-due', 'margin-top', 'var(--gap-actions)'],
    ['#generate-interview-pack', 'margin-top', 'var(--gap-actions)'],
    ['.job-confirm>button', 'margin-top', 'var(--gap-actions)'],
    ['.d-actions', 'padding-top', 'var(--gap-actions)'],
    ['.btn.prep-margin', 'margin-top', 'var(--gap-actions)'],
    ['.prep-center.prep-margin', 'margin-top', 'var(--gap-actions)'],
    ['.prep-margin>.actions', 'margin-top', 'var(--gap-actions)'],
    ['.prep-hero .actions', 'margin-top', 'var(--gap-actions)'],
    ['.prep-gate', 'gap', 'var(--gap-actions) 12px'],
    ['.report-next', 'gap', 'var(--gap-actions) 12px'],
    ['.report-proposal', 'gap', 'var(--gap-actions) 14px']
  ]);
});

test('two buttons never touch: in one row they have 8px between them', () => {
  const rows = ['.actions', '.settings-row', '.settings-shortcuts', '.set-nav', '.connect-find', '.due-actions', '.d-actions',
    '.note-add-form', '.preparation-actions'];
  check(rows.map(row => [row, 'gap', '8px']));
  check([
    ['.followup-draft button', 'margin', 'var(--gap-actions) 8px 0 0'],
    ['.pack-shown>button', 'margin', 'var(--gap-actions) 8px 0 0'],
    ['.inline-entry button', 'margin', 'var(--gap-actions) 8px 0 0'],
    ['.month-head button+button', 'margin-left', '8px'],
    ['#prep-content>.btn+.btn', 'margin-left', '8px']
  ]);
  // The 8px between the rating buttons on a phone come out of their side padding, so the bar gets no second row.
  const phone = mediaRules.filter(rule => rule.selector === '.prep-rate button').at(-1);
  assert.deepEqual(phone.declarations, [['padding', '4px 2px']]);
});

test('blocks inside a card or dialog are 16px apart, and sections divided by a line 24px', () => {
  const field = 'var(--gap-field)', section = 'var(--gap-section)';
  check([
    ['.connection-help', 'margin', `${field} 0`],
    ['.quote-card blockquote', 'margin', `${field} 0`],
    ['.calendar-connection', 'margin', `0 0 ${field}`],
    ['#calendar-warning', 'margin-bottom', field],
    ['.agenda-footnote', 'margin-top', field],
    ['.note-add-form', 'margin-bottom', field],
    ['.journal-done', 'margin-top', field],
    ['.note-footer', 'margin-top', field],
    ['.jobs-filterbar', 'gap', field],
    ['.d-head', 'margin-bottom', field],
    ['.d-tags', 'margin-bottom', field],
    ['.reason', 'margin-bottom', field],
    ['.d-sec', 'margin-bottom', field],
    ['.d-sec>:not(h3)+p', 'margin-top', field],
    ['.job-posting', 'margin-top', field],
    ['.posting-toggle', 'margin-top', field],
    ['.job-posting-meta', 'margin-top', field],
    ['.linkedin-list h3', 'margin-top', field],
    ['.filterbar', 'margin', `${field} 0`],
    ['.application-section', 'gap', field],
    ['#interview-packs', 'margin-top', field],
    ['.report-answer', 'margin-bottom', field],
    ['.report-next', 'margin-top', section],
    ['.report-next', 'padding-top', section],
    ['.report-where', 'margin-top', section],
    ['.report-where', 'padding-top', section],
    ['.report-rejections', 'margin-top', section],
    ['.report-rejections', 'padding-top', section],
    ['.card.news-post', 'gap', field],
    ['.news-video-body', 'gap', field],
    ['#view-connect .card-h', 'padding', `14px 16px ${field}`],
    ['.connect-invite-form', 'margin-top', field],
    ['.connect-note', 'margin-top', section],
    ['.connect-note', 'padding-top', section],
    ['.connect-person-form', 'gap', field],
    ['#view-connect #connect-person-dialog .card-h', 'margin-bottom', field],
    ['#connect-pitch-form', 'padding-block', section],
    ['#view-prep .card-h', 'margin-bottom', field],
    ['.prep-margin', 'margin-top', field],
    ['.prep-hero h2', 'margin', `var(--gap-label) 0 ${field}`],
    ['.prep-block h2', 'margin-bottom', field],
    ['.prep-block p+p', 'margin-top', field],
    ['.prep-code-head', 'margin-bottom', field],
    ['.prep-remember .prep-hook', 'margin-top', section],
    ['.prep-remember .prep-hook', 'padding-top', section],
    ['.prep-remember .prep-code', 'margin-top', field],
    ['.prep-sections h3', 'margin', `${field} 0 var(--gap-label)`],
    ['.prep-topics-head', 'margin-bottom', field],
    ['.prep-nb-card', 'gap', field],
    ['.settings-grid .card', 'gap', field],
    ['.settings-grid .card-h', 'margin-bottom', '0'],
    ['#settings-search .settings-grid', 'gap', field],
    ['#jobs-retired-group', 'margin-top', `calc(${section} - ${field})`],
    ['#jobs-retired-group', 'padding-top', section],
    ['.set-two', 'gap', field],
    ['.set-row', 'gap', field],
    ['.set-drop', 'gap', field],
    ['.set-title', 'margin-bottom', field],
    ['.set-gap', 'margin-top', field],
    ['.set-banner', 'margin-bottom', field],
    ['.seg.set-tabs', 'margin-bottom', field],
    ['#settings-search>.set-lede', 'margin-bottom', field],
    ['.card>.set-eyebrow', 'margin-bottom', field],
    ['.card>.subtle+.set-line', 'margin-top', field],
    ['.set-foot:has(>.mark)', 'margin-top', field]
  ]);
});

test('lines under a title and messages inside a card follow the same variables', () => {
  const label = 'var(--gap-label)', field = 'var(--gap-field)';
  check([
    ['.activity-meta', 'margin-top', label],
    ['.activity-note', 'margin-top', label],
    ['.connect-person-form label', 'gap', label],
    ['.report-verdict', 'margin', `${label} 0 0`],
    ['.report-proposal h3', 'margin', `${label} 0`],
    ['.preparation-intro', 'margin', `${field} 0`],
    ['.prep-remember h2+.prep-card-headline', 'margin-bottom', field],
    ['.prep-sections .prep-code', 'margin-top', field],
    ['.set-two.set-wide', 'gap', `${field} 28px`],
    ['#criteria-summary', 'margin-block', '0'],
    ['.set-stack>.error', 'margin', '0'],
    ['.settings-grid .card .error', 'margin', '0']
  ]);
});

test('the Save row of an invite stands apart also where a wide screen wraps it', () => {
  // Only a second row has a row gap, so nothing moves while the buttons stand beside the fields.
  check([['.connect-log-line', 'gap', 'var(--gap-actions) 8px']]);
});

test('a closing button under text has the space of a button row, also where it looks like a link', () => {
  const rest = 'calc(var(--gap-actions) - var(--gap-field))';
  check([
    ['.prep-nb-card>.actions', 'margin-top', rest],
    ['.set-tight>p+button.link', 'margin-top', rest],
    // With the first link hidden, the second one is the closing button.
    ['.set-tight>p+button.link[hidden]+button.link', 'margin-top', rest],
    ['.set-tool .set-command', 'gap', 'var(--gap-label)'],
    ['.set-command>button.link', 'margin-top', 'calc(var(--gap-actions) - var(--gap-label))']
  ]);
  // The builders put these buttons where the rules look for them.
  assert.match(scripts['prep.js'], /links\.length \? node\('div', 'actions', \.\.\.links\) : null,/);
  assert.match(scripts['settings.js'], /make\('div', 'set-stack set-tight', asksNote, asks, contactNote, offer, again\)/);
  assert.match(scripts['settings.js'], /controls\.append\(row\.command, commandNote\(\), button\('Remove this tool', 'link'/);
});

test('"Learn something new" is as far from its first row as the rule for a card title asks', () => {
  // The row's own padding is a part of the 16px.
  const [padding] = declared('.prep-row', 'padding').split(' ');
  check([['.prep-review h3', 'margin-bottom', `calc(var(--gap-field) - ${padding})`]]);
});

test('the asterisk of a required field stays beside its word, and other labels stay as they are', () => {
  const rule = '#application-form label:has(>span)';
  check([
    [rule, 'display', 'grid'],
    [rule, 'grid-template-columns', 'auto 1fr'],
    ['#application-form label>span~input', 'grid-column', '1/-1']
  ]);
  // Every label with an asterisk of its own part is in that form.
  const form = html.match(/<form id="application-form">[\s\S]*?<\/form>/)[0];
  const starred = text => [...text.matchAll(/<label[^>]*>[^<]*<span>\*<\/span>/g)].length;
  assert.equal(starred(form), 3);
  assert.equal(starred(html), 3);
});

/* Headings */

// Enough of CSS to say which rules reach an element: tags, classes, ids, :is(), " " and ">".
function compound(text) {
  const match = text.match(/^([a-z][a-z0-9]*)?((?:[.#][\w-]+|:is\([^()]*\))*)$/i);
  if (!match || !text) return () => false;  // A pseudo-class or a sibling: no heading gets its size that way.
  const [, tag, rest] = match;
  const tests = [...rest.matchAll(/([.#])([\w-]+)|:is\(([^()]*)\)/g)].map(([, mark, name, list]) => {
    if (list) { const any = list.split(',').map(compound); return node => any.some(one => one(node)); }
    return node => mark === '#' ? node.id === name : node.classes.includes(name);
  });
  return node => (!tag || node.tag === tag) && tests.every(one => one(node));
}

function reaches(selector, chain) {
  const steps = selector.replace(/\s*>\s*/g, '>').split(/(>|\s+)/);
  const step = (at, index) => {
    if (!compound(steps[at])(chain[index])) return false;
    if (!at) return true;
    if (steps[at - 1] === '>') return index > 0 && step(at - 2, index - 1);
    return chain.slice(0, index).some((_, above) => step(at - 2, above));
  };
  return step(steps.length - 1, chain.length - 1);
}

const element = text => ({tag: text.match(/^[a-z0-9]*/i)[0], id: text.match(/#([\w-]+)/)?.[1],
  classes: [...text.matchAll(/\.([\w-]+)/g)].map(match => match[1])});
const sized = chain => rules.some(rule => rule.declarations.some(([name]) => name === 'font-size' || name === 'font') &&
  parts(rule.selector).some(selector => reaches(selector, chain)));

test('headings, bold text and table heads have one weight, set early and by element only', () => {
  const selector = 'h1,h2,h3,h4,b,strong,th';
  const base = rules.findIndex(rule => rule.selector === selector);
  assert.deepEqual(rules[base]?.declarations, [['font-weight', '650']]);
  // Every rule about one of them stands below it.
  assert.ok(base < rules.findIndex(rule => rule.selector === 'h1'));
});

test('no heading of the page is left to the size of the browser', () => {
  const open = [], left = [];
  let found = 0;
  for (const [, closing, tag, attributes] of html.matchAll(/<(\/?)([a-z][a-z0-9]*)((?:"[^"]*"|[^">])*)>/gi)) {
    if (closing) { open.length = open.findLastIndex(node => node.tag === tag); continue; }
    const node = {tag, id: attributes.match(/\sid="([^"]*)"/)?.[1], classes: attributes.match(/\sclass="([^"]*)"/)?.[1].split(' ') || []};
    if (/^h[1-6]$/.test(tag)) {
      found++;
      if (!sized([...open, node])) left.push([...open, node].map(one => one.tag + (one.id ? '#' + one.id : '')).join(' '));
    }
    if (!/\/\s*$/.test(attributes) && !/^(meta|link|input|br|hr|img)$/i.test(tag)) open.push(node);
  }
  assert.ok(found > 30);
  assert.deepEqual(left, []);
});

// Where each heading of the scripts stands on the page: [a part of its line, the elements around it and itself].
const headings = (() => {
  const detail = 'article#jobs-detail.detail', prep = 'section#view-prep div#prep-content';
  const pack = 'dialog#interview-pack-dialog div#interview-packs section.activity-card.pack-shown div.pack-pane';
  const workspace = 'section#preparation-workspace.preparation-workspace div';
  const pane = 'div#settings-pane div.set-stack div.set-two div.card';
  const news = 'section#view-news div#news-list';
  const panel = 'div.application-details section.application-section';
  return {
    'application-workflow.js': [
      ["'Follow-up '+item.sequence", 'div#application-due-list.due article.due-r div.followup-draft h3'],
      ["element('h4','',heading)", pack + ' h4'],
      ['story.title', pack + ' div h4'],
      ['Answering gaps', pack + ' h4']
    ],
    'connect.js': [
      ['target.company', 'section#view-connect section.card.connect-pane article.connect-target div.connect-target-text h3'],
      ["person?.name || 'Add a person'", 'section#view-connect dialog#connect-person-dialog form div.dialog-heading.card-h h2']
    ],
    'job-description.js': [["block.kind==='heading'", detail + ' div.job-description h4']],
    'jobs.js': [
      ['No top matches.', 'div#jobs-list.jobs-list div.empty-state h3'],
      ['Nothing to show here.', 'div#jobs-list.jobs-list div.empty-state h3'],
      ['jobs-ranked-day', 'div#jobs-list.jobs-list h3.jobs-ranked-day'],
      ['The posting', detail + ' section.d-sec.job-posting h3'],
      ['job.title', detail + ' div.d-head div h2'],
      ['Company visa evidence', detail + ' section.d-sec h3'],
      ['Why it fits', detail + ' section.d-sec h3'],
      ["'Gaps'", detail + ' section.d-sec h3'],
      ["'Check'", detail + ' section.d-sec h3'],
      ["'Materials'", detail + ' section.d-sec h3'],
      ["element('h3','',name)", 'dialog#linkedin-dialog div.linkedin-list h3']
    ],
    'news.js': [["element('h3')", news + ' article.news-story div h3', news + ' article.card.news-post h3',
      news + ' article.card.news-video div.news-video-body h3']],
    'prep.js': [
      ["node('h2', '', title), ...children", prep + ' section.card.prep-block h2'],
      ["const title = (...children)", prep + ' section.card.prep-hero div h2', prep + ' section.card div.card-h h2',
        prep + ' section.card.prep-block div.prep-code-head h2'],
      ['prep-track-name', prep + ' div.prep-tracks section.card.prep-track h3.prep-track-name'],
      ['entry.heading', prep + ' section.card.prep-block div.prep-sections h3'],
      ['example.title', prep + ' section.card.prep-block div.prep-sections h3'],
      ['item.title);', prep + ' div.prep-lesson header.prep-lesson-title h1'],
      ['Learn something new', prep + ' div.prep-review section.card h3'],
      ['prep-card-link', prep + ' div.prep-nb-grid article.card.prep-nb-card h3'],
      ['item.name), meta.length', prep + ' div.prep-nb-grid article.card.prep-nb-card h3']
    ],
    'preparations.js': [
      ['Latest answer', workspace + ' h4'],
      ['Earlier questions', workspace + ' h4'],
      ['Fact-check notes (not on the PDF)', workspace + ' h4'],
      ['Visa or relocation support', workspace + ' h4'],
      ["outreach.append(element('h4'", workspace + ' h4'],
      ["answers.append(element('h4','',label)", workspace + ' h4'],
      ['item.question', workspace + ' h4'],
      ['Needs your answer', workspace + ' h3']
    ],
    'report.js': [
      ["element('h2', 'eyebrow', label)", 'section#view-report section.card.report-tile h2.eyebrow'],
      ['proposal.title', 'section#view-report section.card.report-proposal div h3']
    ],
    'settings.js': [
      ["element('h2', '', title)", 'div.set-stack div.card div.card-h h2', 'div#settings-search-side div.card div.card-h h2'],
      ['const title = element', pane + ' h2'],
      ["'Your résumé'", pane + ' h2.set-title'],
      ["'Your contact details'", pane + ' h2.set-title'],
      ["'Your rules'", pane + ' h2.set-title'],
      ["'Never use'", pane + ' h2.set-title'],
      ['Who does what', pane + ' h2']
    ],
    'workflow.js': [
      ['Interview rounds', panel + ' div.activity-card-heading h3'],
      ['row.name', panel + ' article.activity-card div.activity-card-heading h4']
    ],
    'workspace.js': [['No tasks for this date', 'section.card.today-panel div#today-tasks div.empty-message h3']]
  };
})();

test('no heading of a script is left to the size of the browser', () => {
  for (const [file, source] of Object.entries(scripts)) {
    // Every heading literal but the one that only looks an element up.
    const lines = source.split('\n').filter(line => /(?<!querySelector\()(['"])h[1-6]\1/.test(line));
    const listed = headings[file] || [];
    // A new heading must be listed here with its place, and then needs a size.
    for (const line of lines) {
      assert.ok(listed.some(([part]) => line.includes(part)), `${file}: a heading that is not listed: ${line.trim().slice(0, 120)}`);
    }
    for (const [part, ...places] of listed) {
      assert.ok(lines.some(line => line.includes(part)), `${file}: the listed heading is gone: ${part}`);
      for (const place of places) assert.ok(sized(place.split(' ').map(element)), `${file}: no size for ${place}`);
    }
  }
});
