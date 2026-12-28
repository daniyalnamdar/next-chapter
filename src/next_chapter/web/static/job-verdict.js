/* Apply / Maybe / Skip verdict for a discovered job. Pure functions, no DOM.
   The verdict only reads what the tracker already stores (score, eligibility,
   warnings, gaps, evidence). It describes fit, not hiring probability. */
const VERDICT_RULES = {applyMin: 75, maybeMin: 60};
// Warnings that can end an application even when the skills match.
const BLOCKER_PATTERN = /work authori[sz]ation|sponsorship restriction|local-language requirement|required language|residence restriction|visa sponsorship is not stated|no visa sponsorship/i;
const MISSING_DESCRIPTION = /description unavailable/i;
const NO_ROLE = 'Choose your role in Settings first.';
function gapLabel(gap) {
  return String(gap || '').replace(/: not in your technologies$/, ' is not in your technologies');
}

function jobVerdict(job, rules = VERDICT_RULES) {
  const list = value => (Array.isArray(value) ? value : []);
  const warnings = list(job.warnings), gaps = list(job.gaps);
  const capped = job.eligibility_tag === 'check_first' || job.level_tag === 'stretch';
  const fittedScore = Number(job.score) || 0;
  const score = capped ? Math.min(74, fittedScore) : fittedScore;
  const matches = list(job.evidence);
  const blockers = warnings.filter(w => BLOCKER_PATTERN.test(w));
  const missingDescription = warnings.some(w => MISSING_DESCRIPTION.test(w));
  const notes = [];
  for (const text of warnings) {
    const level = BLOCKER_PATTERN.test(text) ? 'blocker' : 'check';
    if (!job.eligible && text === warnings[0]) notes.push({level: 'blocker', text});
    else notes.push({level, text});
  }
  for (const gap of gaps) notes.push({level: 'gap', text: gapLabel(gap)});
  const base = {score, matches, notes};
  if (!job.eligible) {
    return {...base, key: 'skip', label: 'Skip', summary: warnings[0] || 'This role does not meet your eligibility rules.'};
  }
  if (score >= rules.applyMin && !capped && !blockers.length && !missingDescription) {
    return {...base, key: 'apply', label: 'Apply',
      summary: matches.length ? `Strong match: ${matches.slice(0, 3).join(', ')}.` : 'Strong match for your profile.'};
  }
  if (score >= rules.maybeMin) {
    let summary;
    if (job.eligibility_tag === 'check_first' && job.eligibility_reason) summary = job.eligibility_reason;
    else if (job.level_tag === 'stretch' && job.level_reason) summary = job.level_reason;
    else if (blockers.length) summary = `Good skills fit, but check first: ${blockers[0]}`;
    else if (missingDescription) summary = 'The full description is missing, so this score is a guess. Open the posting first.';
    else if (gaps.length) summary = `Partial match. ${gapLabel(gaps[0]).replace(/\.$/, '')}.`;
    else summary = 'Partial match. Worth a look if you have time.';
    return {...base, key: 'maybe', label: 'Maybe', summary};
  }
  return {...base, key: 'skip', label: 'Skip', summary: gaps.includes(NO_ROLE) ? NO_ROLE
    : `Low fit (${score}/100): the stack does not line up well with your verified experience.`};
}

function verdictCounts(rows, rules = VERDICT_RULES) {
  const counts = {all: rows.length, apply: 0, maybe: 0, skip: 0};
  for (const job of rows) counts[jobVerdict(job, rules).key] += 1;
  return counts;
}

if (typeof module !== 'undefined') module.exports = {jobVerdict, verdictCounts, gapLabel, VERDICT_RULES};
