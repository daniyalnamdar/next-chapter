const test = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');

const read = name => readFileSync(join(__dirname, '../src/next_chapter/web/static', name), 'utf8');
const css = read('app.css').replace(/\/\*[\s\S]*?\*\//g, '');

// Keep media conditions and source order. These checks use known selectors from
// the real builders; they do not claim to implement a browser layout engine.
function rules(source, conditions = []) {
  const result = [];
  let cursor = 0;
  while (cursor < source.length) {
    const opening = source.indexOf('{', cursor);
    if (opening < 0) break;
    const selector = source.slice(cursor, opening).trim();
    let depth = 1, closing = opening + 1;
    while (depth && closing < source.length) {
      if (source[closing] === '{') depth++;
      if (source[closing] === '}') depth--;
      closing++;
    }
    const body = source.slice(opening + 1, closing - 1);
    if (selector.startsWith('@media')) result.push(...rules(body, [...conditions, selector]));
    else if (!selector.startsWith('@')) {
      result.push({selector, conditions, declarations: body.split(';').filter(line => line.includes(':'))
        .map(line => line.split(/:(.*)/s).slice(0, 2).map(part => part.trim()))});
    }
    cursor = closing;
  }
  return result;
}

const parsed = rules(css);
const variables = Object.fromEntries(parsed.find(rule => rule.selector === ':root').declarations);
function value(selector, property, width = 1000) {
  const selectors = Array.isArray(selector) ? selector : [selector];
  let found;
  for (const rule of parsed) {
    if (!rule.selector.split(/,(?![^()]*\))/).map(part => part.trim()).some(part => selectors.includes(part))) continue;
    if (!rule.conditions.every(condition => {
      if (/\bprint\b|hover|prefers-reduced-motion/.test(condition)) return false;
      return [...condition.matchAll(/max-width:\s*(\d+)px/g)].every(([, maximum]) => width <= Number(maximum));
    })) continue;
    for (const [name, declaration] of rule.declarations) if (name === property) found = declaration;
  }
  return found;
}

function pixels(declaration = '0') {
  const expanded = declaration.replace(/var\((--[\w-]+)\)/g, (_, name) => variables[name]);
  assert.match(expanded, /^-?(?:\d+(?:\.\d+)?)(?:px)?$/, `Unexpected distance: ${expanded}`);
  return Number.parseFloat(expanded);
}

test('review: the invite form has a field gap after the search row at desktop and phone widths', () => {
  assert.match(read('connect.js'), /row\.append\(form\)/);
  assert.match(read('connect.js'), /element\('form', 'connect-invite-form'\)/);
  for (const width of [1000, 760, 560, 320]) {
    const distance = pixels(value('.connect-target', 'row-gap', width))
      + pixels(value('.connect-invite-form', 'margin-top', width));
    assert.equal(distance, pixels(variables['--gap-field']), `${width}px: search row to invite form`);
  }
});

test('review: the invite note fallback has one label gap including its parent grid gap', () => {
  assert.match(read('connect.js'), /words\.hidden = true;\s*fallback\.hidden = false/);
  const gridGap = value('.connect-note', 'gap').split(/\s+(?![^()]*\))/)[0];
  const distance = pixels(gridGap) + pixels(value('#view-connect .connect-note textarea', 'margin-top'));
  assert.equal(distance, pixels(variables['--gap-label']), 'invite note text to its fallback textarea');
});

test('review: the phone invite form leaves an action gap above Save and Cancel', () => {
  assert.match(read('connect.js'), /line\.append\(name, segment\([\s\S]*?\}\), actions\)/);
  const selectors = ['.connect-log-line>.actions', '.connect-log-line > .actions', '.connect-log-line .actions'];
  const distance = pixels(value('.connect-log-line', 'row-gap', 320) || value('.connect-log-line', 'gap', 320))
    + pixels(value(selectors, 'margin-top', 320));
  assert.equal(distance, pixels(variables['--gap-actions']), 'role choices to the wrapped Save/Cancel row');
});

test('review: phone Prep rating buttons keep the shared eight-pixel button gap', () => {
  for (const width of [1000, 760, 560, 320]) {
    assert.equal(pixels(value('.prep-rate', 'column-gap', width) || value('.prep-rate', 'gap', width)),
      8, `${width}px: between rating buttons`);
  }
});

for (const selector of ['.card.news-post', '.news-video-body']) {
  test(`review: ${selector} leaves an action gap above its closing save row`, () => {
    assert.match(read('news.js'), /footer\.append\(element\('span', '', detail\), saveButton\(item\)\)/);
    // The builders put the footer straight after the title. With no free space
    // in the card, margin-top:auto consumes zero and only the flex gap remains.
    const footer = selector === '.card.news-post' ? '.news-post footer' : '.news-video footer';
    const margin = value(footer, 'margin-top');
    const distance = pixels(value(selector, 'row-gap') || value(selector, 'gap'))
      + pixels(value(footer, 'padding-top')) + pixels(margin === 'auto' ? '0' : margin);
    assert.equal(distance, pixels(variables['--gap-actions']), `${selector}: title to Save to Prep row`);
  });
}

