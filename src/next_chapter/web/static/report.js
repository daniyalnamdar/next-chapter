const reportGoals = [
  {key: 'applications', label: 'applications', unit: 'application', action: 'Apply to one job you can take today.', button: 'Open Matches', href: '#jobs'},
  {key: 'invites', label: 'invites', unit: 'invite', action: 'Send three invites today.', button: 'Open Connect', href: '#connect'},
  {key: 'practice_days', label: 'practice', unit: 'practice day', action: "Do today's Prep session.", button: 'Open Prep', href: '#prep'},
];

function reportDate(day, options) {
  return new Date(day + 'T12:00:00').toLocaleDateString('en-GB', options);
}

function shortReportDate(day) {
  return reportDate(day, {day: 'numeric', month: 'short'});
}

function weeklyVerdict(done, goals, start, today) {
  if (today < start) return {eyebrow: 'Week of ' + shortReportDate(start), sentence: 'That week has not started yet.'};
  const unfinished = reportGoals.filter(({key}) => done[key] < goals[key]);
  if (today > shiftReportDate(new Date(start + 'T12:00:00'), 6)) {
    const reached = reportGoals.length - unfinished.length;
    return {
      eyebrow: 'Week of ' + shortReportDate(start),
      sentence: reached ? `You reached ${reached} of 3 goals that week.` : 'You reached none of the 3 goals that week.',
    };
  }

  const weekday = new Date(today + 'T12:00:00').getDay();
  const finished = Math.min((weekday + 6) % 7, 5);
  const eyebrow = 'This week so far · ' + reportDate(today, {weekday: 'long'});
  if (!unfinished.length) {
    return {eyebrow, sentence: 'All three goals reached this week.', next: 'Nothing left for this week.'};
  }

  const behind = unfinished.filter(({key}) => done[key] * 5 < goals[key] * finished);
  const names = behind.map(({label}) => label);
  const joined = names.length > 1 ? names.slice(0, -1).join(', ') + ' and ' + names.at(-1) : names[0];
  const sentence = behind.length ? `Behind on ${joined}.` : 'On pace this week.';
  const {key, unit, action, button, href} = behind[0] || unfinished[0];
  const remaining = goals[key] - done[key];
  const next = behind.length ? action : remaining === 1
    ? `1 more ${unit} reaches the goal.`
    : `${remaining} more ${unit}s reach the goal.`;
  return {eyebrow, sentence, next, button, href};
}

function reportNoun(count, noun) {
  return count === 1 ? noun : noun + 's';
}

function reportWeekWords(current) {
  return current ? {week: 'this week', before: 'last week'} : {week: 'that week', before: 'the week before'};
}

function practiceTileLine({reviews, new_lessons}) {
  return `${reviews} ${reportNoun(reviews, 'review')} · ${new_lessons} ${reportNoun(new_lessons, 'new lesson')}`;
}

// The numbers stay separate parts so the page can set them in bold.
function practiceFacts({reviews, new_lessons, learned_total, mastered_total}, week) {
  return [
    [reviews, ` ${reportNoun(reviews, 'review')} and `, new_lessons, ` ${reportNoun(new_lessons, 'new lesson')} ${week}`],
    [learned_total, ` ${reportNoun(learned_total, 'lesson')} learned so far · `, mastered_total, ' mastered'],
  ];
}

function reportOutcomes(statuses) {
  return [
    {key: 'replied', label: 'Replied', count: (statuses.Screening || 0) + (statuses.Interview || 0) + (statuses.Offer || 0)},
    {key: 'waiting', label: 'Waiting', count: statuses.Applied || 0},
    {key: 'silent', label: 'No response', count: statuses['No response'] || 0},
    {key: 'rejected', label: 'Rejected', count: statuses.Rejected || 0},
  ];
}

function reportSegments(outcomes) {
  return outcomes.filter(({count}) => count > 0);
}

function sparklineHeights(values) {
  const max = Math.max(...values);
  return values.map(value => value ? `${value / max * 100}%` : '2px');
}

function shortenRejection(reason) {
  const characters = Array.from(reason);
  return characters.length > 160 ? characters.slice(0, 160).join('') + '…' : reason;
}

function shiftReportDate(date, days) {
  date.setDate(date.getDate() + days);
  return `${String(date.getFullYear()).padStart(4, '0')}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
}

function reportPercent(done, total) {
  const percent = total ? done / total * 100 : 0;
  // Match the weekly endpoint's round-to-even behavior on exact halves.
  return percent % 2 === 0.5 ? Math.floor(percent) : Math.round(percent);
}

function reportMeter(done, total) {
  const track = element('div', 'progress-track');
  const fill = element('div');
  fill.style.width = Math.min(100, reportPercent(done, total)) + '%';
  track.append(fill);
  track.setAttribute('aria-hidden', 'true');
  return track;
}

function reportSparkline(label, trend, valueFor, unit = '') {
  const values = trend.map(valueFor);
  const spark = element('span', 'report-spark');
  spark.setAttribute('role', 'img');
  spark.setAttribute('aria-label', `${label}, last 8 weeks: ${values.join(', ')}`);
  sparklineHeights(values).forEach((height, index) => {
    const bar = element('i', index === values.length - 1 ? 'selected' : '');
    bar.style.height = height;
    bar.title = `${shortReportDate(trend[index].start)}: ${values[index]}${unit}`;
    spark.append(bar);
  });
  return spark;
}

function reportFigure(className, value, suffix) {
  const figure = element('div', className);
  figure.append(element('b', '', value));
  if (suffix) figure.append(element('span', '', suffix));
  return figure;
}

function renderReportHero(report, current, last, today, words) {
  const {goals, trend, start} = report;
  const summary = element('div');
  const footer = element('div', 'report-hero-foot');
  footer.append(element('small', 'subtle', `${last.applications} ${words.before}`), reportSparkline('Applications', trend, week => week.applications));
  summary.append(
    element('span', 'eyebrow', 'Applications ' + words.week),
    reportFigure('report-hero-figure', current.applications, `of ${goals.applications}`),
    reportMeter(current.applications, goals.applications),
    footer,
  );

  const verdict = weeklyVerdict(current, goals, start, today);
  const guidance = element('div');
  guidance.append(element('span', 'eyebrow', verdict.eyebrow), element('p', 'report-verdict', verdict.sentence));
  if (verdict.next) {
    const next = element('div', 'report-next');
    const text = element('p');
    if (verdict.button) {
      text.append(element('b', '', 'Next:'), ' ', verdict.next);
      const link = element('a', 'btn primary', verdict.button);
      link.href = verdict.href;
      next.append(text, link);
    } else {
      text.textContent = verdict.next;
      next.append(text);
    }
    guidance.append(next);
  }
  $('#report-hero').replaceChildren(summary, guidance);
}

function renderReportTiles(report, current, last, words) {
  const {goals, trend, practice} = report;
  const percent = week => reportPercent(week.tasks_done, week.tasks_scheduled);
  const tiles = [
    {label: 'Invites sent', value: current.invites, goal: goals.invites, line: `${last.invites} ${words.before}`, series: week => week.invites},
    {label: 'Practice days', value: current.practice_days, goal: goals.practice_days,
      line: practiceTileLine(practice), series: week => week.practice_days},
    {label: 'Plan follow-through', value: percent(current) + '%', meter: [current.tasks_done, current.tasks_scheduled],
      line: current.tasks_scheduled ? `${current.tasks_done} of ${current.tasks_scheduled} tasks · ${percent(last)}% ${words.before}` : 'No tasks planned',
      series: percent, unit: '%'},
    {label: 'Interviews', value: current.interviews, suffix: words.week, line: `${report.interviews_total} so far`, series: week => week.interviews},
  ];
  $('#report-tiles').replaceChildren(...tiles.map(({label, value, goal, suffix, meter, line, series, unit}) => {
    const tile = element('section', 'card report-tile');
    const top = element('div', 'report-tile-top');
    top.append(reportFigure('report-value', value, goal === undefined ? suffix : `of ${goal}`), reportSparkline(label, trend, series, unit));
    tile.append(element('h2', 'eyebrow', label), top);
    if (goal !== undefined) tile.append(reportMeter(value, goal));
    if (meter) tile.append(reportMeter(...meter));
    tile.append(element('small', '', line));
    return tile;
  }));
}

function renderReportPlan(report, today, words) {
  const metrics = report.metrics;
  const gym = metrics.gym_scheduled ? ` · Gym ${metrics.gym_done} of ${metrics.gym_scheduled}` : '';
  $('#weekly-completion').textContent = `${metrics.tasks_done} of ${metrics.tasks_scheduled} tasks done · ${report.completion_rate}%` + gym;
  $('#weekly-bars').replaceChildren(...report.days.map(({date, done, scheduled}) => {
    const row = element('div', 'report-day');
    if (date === today) {
      row.classList.add('today');
      row.setAttribute('aria-current', 'date');
    }
    row.append(element('span', '', reportDate(date, {weekday: 'short', day: 'numeric'})),
      reportMeter(done, scheduled), element('span', '', `${done} / ${scheduled}`));
    return row;
  }));

  const {practice} = report;
  $('#report-practice-days').replaceChildren(...report.days.map(({date}) => {
    const reviewed = practice.days.includes(date);
    const day = element('div');
    const dot = element('i', reviewed ? 'done' : '');
    if (date === today) {
      dot.classList.add('today');
      day.setAttribute('aria-current', 'date');
    }
    day.append(dot, reportDate(date, {weekday: 'short'}), element('span', 'sr-only', reviewed ? ': reviewed' : ': no review'));
    return day;
  }));
  $('#report-practice-facts').replaceChildren(...practiceFacts(practice, words.week).map(parts => {
    const fact = element('span');
    fact.append(...parts.map(part => typeof part === 'number' ? element('b', '', part) : part));
    return fact;
  }));
}

function outcomeBar(outcomes, width = 100) {
  const bar = element('div', 'report-stack');
  bar.setAttribute('role', 'img');
  bar.setAttribute('aria-label', outcomes.map(({label, count}) => `${label} ${count}`).join(', '));
  bar.style.width = width + '%';
  for (const {key, label, count} of reportSegments(outcomes)) {
    const segment = element('i', `report-fill-${key}`);
    segment.style.flexGrow = count;
    segment.title = `${label}: ${count}`;
    bar.append(segment);
  }
  return bar;
}

const reportGroupNames = {
  eligibility: {remote: 'Remote', sponsorship: 'Sponsorship', check_first: 'Check first', blocked: 'Blocked', Turkey: 'Türkiye'},
  region: {Turkey: 'Türkiye'},
};
const reportRejectionStages = {cv_screen: 'CV screen', after_interview: 'After interview', unknown: 'Stage not recorded'};

let reportWeek, reportRequest = 0, reportReviewRequest = 0;
let reportScope = 'all', reportGroup = 'eligibility', reportReview = null, reportInterviewTotal;

function renderReportGroups() {
  const rows = Object.entries(reportReview.segments[reportGroup]).sort(([, a], [, b]) => b.applications - a.applications);
  const largest = rows[0]?.[1].applications;
  $('#job-review-groups').replaceChildren(...rows.map(([name, summary]) => {
    const row = element('tr');
    const names = reportGroupNames[reportGroup] || {};
    const group = element('th', '', Object.hasOwn(names, name) ? names[name] : name);
    group.scope = 'row';
    if (name === 'Unknown') group.append(element('small', '', 'no posting data'));
    if (summary.small) group.append(element('small', '', 'too few to judge'));
    const outcomes = element('td', 'report-outcomes');
    outcomes.append(outcomeBar(reportOutcomes(summary.statuses), summary.applications / largest * 100));
    row.append(group, element('td', 'report-num', summary.applications), outcomes, element('td', 'report-num', summary.responses));
    return row;
  }));
}

function renderReportReview(review, scope) {
  const {totals, rejections} = review;
  const answer = $('#job-review-totals');
  if (totals.applications) {
    answer.textContent = `${totals.responses} of ${totals.applications} applications got a reply`;
    if (scope === 'all') {
      const interviews = reportInterviewTotal
        ? `${reportInterviewTotal} interview${reportInterviewTotal === 1 ? '' : 's'}`
        : 'no interview yet';
      answer.append(' ', element('span', '', '· ' + interviews));
    }
  } else {
    answer.textContent = 'No applications in this period.';
  }

  const outcomes = reportOutcomes(totals.statuses);
  const overview = $('#job-review-outcomes');
  overview.replaceChildren();
  if (totals.applications) overview.append(outcomeBar(outcomes));
  const legend = element('div', 'report-legend');
  for (const {key, label, count} of outcomes) {
    const item = element('span');
    item.append(element('i', `report-fill-${key}`), label, element('b', '', count));
    legend.append(item);
  }
  overview.append(legend);

  $('#job-review-where').hidden = !totals.applications;
  renderReportGroups();
  const closed = $('#job-review-rejections');
  const rejected = totals.statuses.Rejected || 0;
  closed.hidden = !rejected;
  closed.querySelector('h3').textContent = `Rejections · ${rejected}`;
  closed.querySelector('ul').replaceChildren(
    ...Object.entries(rejections.stages).map(([stage, count]) => element('li', '', `${reportRejectionStages[stage] || stage} · ${count}`)),
    ...Object.entries(rejections.reasons).map(([reason, count]) => element('li', '', `${shortenRejection(reason)} · ${count}`)),
  );

  $('#job-review-proposals').replaceChildren(...review.proposals.map(proposal => {
    const card = element('section', 'card report-proposal');
    const copy = element('div');
    const {responses, applications} = proposal.evidence;
    copy.append(element('span', 'eyebrow', 'Suggested change to your search'), element('h3', '', proposal.title),
      element('p', '', proposal.detail + ` Why: ${proposal.label}: ${responses} of ${applications} got a reply.`));
    const approve = element('button', 'btn', 'Approve change');
    approve.type = 'button';
    approve.addEventListener('click', async () => {
      approve.disabled = true;
      try {
        await applicationPost('/api/reports/job-search/approve', {scope, id: proposal.id, revision: review.revision});
        toast('Search change applied.');
        await loadJobSearchReview();
      } catch (error) {
        errorAt('#job-review-error', error.message);
      } finally {
        approve.disabled = false;
      }
    });
    card.append(copy, approve);
    return card;
  }));
}

async function loadJobSearchReview() {
  if ($('#report-content').hidden) return;
  const scope = reportScope;
  const sequence = ++reportReviewRequest;
  errorAt('#job-review-error', '');
  try {
    const review = await api('/api/reports/job-search?scope=' + scope);
    if (sequence !== reportReviewRequest) return;
    reportReview = review;
    renderReportReview(review, scope);
    $('#job-review-results').hidden = false;
  } catch (error) {
    if (sequence === reportReviewRequest) errorAt('#job-review-error', error.message);
  }
}

async function loadReport(dashboardOnly = false) {
  const today = localDate();
  const requestedWeek = dashboardOnly ? today : (reportWeek || today);
  const sequence = dashboardOnly ? null : ++reportRequest;
  try {
    const report = await api('/api/reports/weekly?week=' + requestedWeek);
    if (report.start === weekStart(localDate())) renderDashboard();
    if (dashboardOnly || sequence !== reportRequest) return;

    const today = localDate();
    const currentWeek = weekStart(today);
    reportWeek = report.start;
    $('#week-label').textContent = `${shortReportDate(report.start)} – ${formatDate(report.end)}`;
    $('#next-week').disabled = report.start >= currentWeek;
    const weeks = $('#report-weeks');
    const dates = [...new Set([currentWeek, report.start, ...report.weeks])].sort().reverse();
    weeks.replaceChildren(...dates.map(day => new Option(formatDate(day), day)));
    weeks.value = report.start;
    errorAt('#report-error', '');

    $('#report-restart').hidden = Boolean(report.trend);
    $('#report-content').hidden = !report.trend;
    if (!report.trend) {
      ++reportReviewRequest;
      return;
    }

    reportInterviewTotal = report.interviews_total;
    const [last, current] = report.trend.slice(-2);
    const words = reportWeekWords(report.start === currentWeek);
    renderReportHero(report, current, last, today, words);
    renderReportTiles(report, current, last, words);
    renderReportPlan(report, today, words);
    await loadJobSearchReview();
  } catch (error) {
    if (!dashboardOnly && sequence === reportRequest) errorAt('#report-error', error.message);
  }
}

function setReportSegment(group, active) {
  for (const button of group.querySelectorAll('button')) {
    button.classList.toggle('on', button === active);
    button.setAttribute('aria-pressed', String(button === active));
  }
}

if (typeof module !== 'undefined' && module.exports) {
  module.exports = {weeklyVerdict, reportOutcomes, reportSegments, sparklineHeights, shortenRejection, reportPercent,
    reportWeekWords, practiceTileLine, practiceFacts};
}

if (typeof document !== 'undefined') {
  function shiftReportWeek(amount) {
    reportWeek = shiftReportDate(new Date((reportWeek || weekStart(localDate())) + 'T12:00:00'), amount * 7);
    loadReport();
  }

  $('#previous-week').addEventListener('click', () => shiftReportWeek(-1));
  $('#next-week').addEventListener('click', () => shiftReportWeek(1));
  $('#current-week').addEventListener('click', () => { reportWeek = localDate(); loadReport(); });
  $('#report-refresh').addEventListener('click', () => loadReport());
  $('#report-weeks').addEventListener('change', event => { reportWeek = event.target.value; loadReport(); });
  $('#job-review-scope').addEventListener('click', event => {
    const active = event.target.closest('button');
    if (!active || active.dataset.scope === reportScope) return;
    reportScope = active.dataset.scope;
    setReportSegment(event.currentTarget, active);
    $('#job-review-results').hidden = true;
    $('#job-review-proposals').replaceChildren();
    loadJobSearchReview();
  });
  $('#job-review-group').addEventListener('click', event => {
    const active = event.target.closest('button');
    if (!active) return;
    reportGroup = active.dataset.group;
    setReportSegment(event.currentTarget, active);
    if (reportReview) renderReportGroups();
  });
}
