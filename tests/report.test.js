const test = require('node:test');
const assert = require('node:assert/strict');
const {weeklyVerdict, reportOutcomes, reportSegments, sparklineHeights, shortenRejection, reportPercent,
  reportWeekWords, practiceTileLine, practiceFacts} = require('../src/next_chapter/web/static/report.js');

const goals = {applications: 10, invites: 15, practice_days: 5};
const monday = '2026-12-21';
const thursday = '2026-12-24';
const verdict = (applications, invites, practice_days, today = thursday, start = monday) =>
  weeklyVerdict({applications, invites, practice_days}, goals, start, today);

test('Monday with no progress is on pace', () => {
  assert.deepEqual(verdict(0, 0, 0, monday), {
    eyebrow: 'This week so far · Monday', sentence: 'On pace this week.',
    next: '10 more applications reach the goal.', button: 'Open Matches', href: '#jobs',
  });
});

test('Thursday names every behind goal in order and starts with applications', () => {
  assert.deepEqual(verdict(0, 0, 0), {
    eyebrow: 'This week so far · Thursday', sentence: 'Behind on applications, invites and practice.',
    next: 'Apply to one job you can take today.', button: 'Open Matches', href: '#jobs',
  });
  assert.equal(verdict(5, 8, 3).sentence, 'Behind on applications and invites.');
  assert.equal(verdict(6, 9, 3).sentence, 'On pace this week.');
});

test('Thursday on pace gives the next unfinished goal with singular wording when needed', () => {
  assert.deepEqual(verdict(7, 10, 3), {
    eyebrow: 'This week so far · Thursday', sentence: 'On pace this week.',
    next: '3 more applications reach the goal.', button: 'Open Matches', href: '#jobs',
  });
  assert.equal(verdict(9, 10, 3).next, '1 more application reaches the goal.');
  assert.equal(verdict(10, 15, 4).next, '1 more practice day reaches the goal.');
});

test('Thursday behind on invites only prioritizes invites over other unfinished goals', () => {
  assert.deepEqual(verdict(7, 8, 3), {
    eyebrow: 'This week so far · Thursday', sentence: 'Behind on invites.',
    next: 'Send three invites today.', button: 'Open Connect', href: '#connect',
  });
});

test('completed goals need no action and past weeks only report the tally', () => {
  assert.deepEqual(verdict(10, 15, 5), {
    eyebrow: 'This week so far · Thursday', sentence: 'All three goals reached this week.', next: 'Nothing left for this week.',
  });
  assert.deepEqual(verdict(0, 0, 0, thursday, '2026-12-14'), {
    eyebrow: 'Week of 14 Dec', sentence: 'You reached none of the 3 goals that week.',
  });
  assert.deepEqual(verdict(10, 15, 0, thursday, '2026-12-14'), {
    eyebrow: 'Week of 14 Dec', sentence: 'You reached 2 of 3 goals that week.',
  });
});

test('a week that starts after today has not started and gives no next step', () => {
  const notStarted = {eyebrow: 'Week of 4 Jan', sentence: 'That week has not started yet.'};
  assert.deepEqual(verdict(0, 0, 0, thursday, '2027-01-04'), notStarted);
  assert.deepEqual(verdict(10, 15, 5, '2027-01-03', '2027-01-04'), notStarted);
  assert.equal(verdict(0, 0, 0, '2027-01-04', '2027-01-04').eyebrow, 'This week so far · Monday');
});

test('practice wording is singular for exactly 1', () => {
  const practice = count => ({reviews: count, new_lessons: count, learned_total: count, mastered_total: count});
  const facts = count => practiceFacts(practice(count), 'this week').map(parts => parts.join(''));
  assert.equal(practiceTileLine(practice(0)), '0 reviews · 0 new lessons');
  assert.equal(practiceTileLine(practice(1)), '1 review · 1 new lesson');
  assert.equal(practiceTileLine(practice(2)), '2 reviews · 2 new lessons');
  assert.deepEqual(facts(0), ['0 reviews and 0 new lessons this week', '0 lessons learned so far · 0 mastered']);
  assert.deepEqual(facts(1), ['1 review and 1 new lesson this week', '1 lesson learned so far · 1 mastered']);
  assert.deepEqual(facts(2), ['2 reviews and 2 new lessons this week', '2 lessons learned so far · 2 mastered']);
});

test('another week says "that week" and "the week before"', () => {
  assert.deepEqual(reportWeekWords(true), {week: 'this week', before: 'last week'});
  assert.deepEqual(reportWeekWords(false), {week: 'that week', before: 'the week before'});
  assert.equal(practiceFacts({reviews: 3, new_lessons: 1, learned_total: 9, mastered_total: 2}, reportWeekWords(false).week)[0].join(''),
    '3 reviews and 1 new lesson that week');
});

test('segments use legend order, combine positive replies and omit empty fills', () => {
  const outcomes = reportOutcomes({Rejected: 4, Applied: 3, Screening: 1, Interview: 2, Offer: 3});
  assert.deepEqual(outcomes.map(({key, count}) => [key, count]), [
    ['replied', 6], ['waiting', 3], ['silent', 0], ['rejected', 4],
  ]);
  assert.deepEqual(reportSegments(outcomes).map(({key}) => key), ['replied', 'waiting', 'rejected']);
  assert.deepEqual(reportSegments(reportOutcomes({Applied: 1, Screening: 1, 'No response': 1, Rejected: 1}))
    .map(({key}) => key), ['replied', 'waiting', 'silent', 'rejected']);
});

test('sparklines scale to the largest value and use two-pixel zero stubs', () => {
  assert.deepEqual(sparklineHeights([0, 3, 0, 6, 0, 0, 0, 0]), ['2px', '50%', '2px', '100%', '2px', '2px', '2px', '2px']);
  assert.deepEqual(sparklineHeights(Array(8).fill(0)), Array(8).fill('2px'));
});

test('rejection reasons keep up to 160 characters and append an ellipsis when cut', () => {
  assert.equal(shortenRejection('a'.repeat(400)), 'a'.repeat(160) + '…');
  assert.equal(shortenRejection('a'.repeat(160)), 'a'.repeat(160));
  assert.equal(shortenRejection('🙂'.repeat(161)), '🙂'.repeat(160) + '…');
});

test('plan percentages use the same rounding as the weekly endpoint', () => {
  assert.equal(reportPercent(5, 8), 62);
  assert.equal(reportPercent(3, 8), 38);
  assert.equal(reportPercent(24, 44), 55);
  assert.equal(reportPercent(0, 0), 0);
});
