const assert = require('node:assert/strict');
const {test} = require('node:test');
const {descriptionBlocks} = require('../src/next_chapter/web/static/job-description.js');

test('posting headings and underline rules preserve the Kindgeek sentence', () => {
  const sentence = 'Document architecture drivers and non-functional requirements for onboarding and client data maintenance.';
  const blocks = descriptionBlocks(
    ['RESPONSIBILITIES', '----------------', '- ' + sentence, '', 'REQUIREMENTS', '------------', '- PHP experience.'].join('\n'),
  );
  const text = blocks.flatMap(block => block.items || [block.text]);
  assert.equal(blocks.filter(block => block.kind === 'heading' && block.text === 'RESPONSIBILITIES').length, 1);
  assert.ok(blocks.some(block => block.kind === 'heading' && block.text === 'REQUIREMENTS'));
  assert.ok(text.includes(sentence));
  assert.ok(text.every(line => !/^[-=_*]{3,}$/.test(line)));
});

test('flattened headings need a line boundary or sentence punctuation and capitalization', () => {
  const blocks = descriptionBlocks('Intro. Requirements: PHP. requirements vary by team.\nHow we work\n====\nTogether.');
  assert.deepEqual(blocks.filter(block => block.kind === 'heading').map(block => block.text),
    ['Requirements', 'How we work']);
  assert.ok(blocks.some(block => block.text === 'PHP. requirements vary by team.'));
});
