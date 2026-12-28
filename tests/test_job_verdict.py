import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / 'src' / 'next_chapter' / 'web'


def run_node(code):
    result = subprocess.run(['node', '-e', code], cwd=ROOT, capture_output=True, text=True)
    return result


class JobVerdictTests(unittest.TestCase):
    def test_verdict_rules(self):
        code = """
const assert = require('node:assert/strict');
const {jobVerdict, verdictCounts, gapLabel} = require('./src/next_chapter/web/static/job-verdict.js');
const base = {eligible: true, score: 90, evidence: ['Symfony', 'PHP', 'pandas'], warnings: [], gaps: []};

let v = jobVerdict(base);
assert.equal(v.key, 'apply');
assert.deepEqual(v.matches, ['Symfony', 'PHP', 'pandas']);
assert.match(v.summary, /Strong match: Symfony, PHP, pandas\\./);

// A strong skills match with a language or authorization blocker is only a maybe.
v = jobVerdict({...base, warnings: ['Local-language requirement stated; verify proficiency.']});
assert.equal(v.key, 'maybe');
assert.match(v.summary, /check first: Local-language/);
assert.equal(v.notes[0].level, 'blocker');
v = jobVerdict({...base, warnings: ['Work authorization or sponsorship restriction stated.']});
assert.equal(v.key, 'maybe');

// Soft checks keep an apply verdict but stay visible.
v = jobVerdict({...base, warnings: ['Verify remote work is permitted from Ankara/Turkey.']});
assert.equal(v.key, 'apply');
assert.equal(v.notes[0].level, 'check');

// Missing description makes the score a guess.
v = jobVerdict({...base, warnings: ['Full description unavailable; ranking is incomplete.']});
assert.equal(v.key, 'maybe');
assert.match(v.summary, /description is missing/);

// Mid score is a maybe, with the first gap named.
v = jobVerdict({...base, score: 66, gaps: ['dbt: not in your technologies']});
assert.equal(v.key, 'maybe');
assert.equal(v.summary, 'Partial match. dbt is not in your technologies.');
v = jobVerdict({...base, score: 66, gaps: ['None of your main technologies found: Symfony, PHP.']});
assert.equal(v.summary, 'Partial match. None of your main technologies found: Symfony, PHP.');

// Boundaries: 75 applies, 74 and 60 are maybe, 59 skips.
assert.equal(jobVerdict({...base, score: 75}).key, 'apply');
assert.equal(jobVerdict({...base, score: 74}).key, 'maybe');
assert.equal(jobVerdict({...base, score: 60}).key, 'maybe');
assert.equal(jobVerdict({...base, score: 59}).key, 'skip');
for (const tag of [{eligibility_tag:'check_first',eligibility_reason:'Verify sponsorship.'},
                   {level_tag:'stretch',level_reason:'Requires 7 years.'}]) {
  const capped = jobVerdict({...base,...tag});
  assert.equal(capped.key, 'maybe');
  assert.equal(capped.score, 74);
  assert.equal(capped.summary, tag.eligibility_reason || tag.level_reason);
}
v = jobVerdict({...base,warnings:['Preferred language: German.']});
assert.equal(v.key, 'apply');
assert.equal(v.notes[0].level, 'check');

// Ineligible jobs always skip and say why.
v = jobVerdict({...base, eligible: false, warnings: ['US role: visa sponsorship is not stated in the posting.']});
assert.equal(v.key, 'skip');
assert.match(v.summary, /visa sponsorship is not stated/);
assert.equal(v.notes[0].level, 'blocker');

// Missing fields never throw.
assert.equal(jobVerdict({eligible: true, score: 80}).key, 'apply');
assert.equal(jobVerdict({eligible: true}).key, 'skip');

assert.deepEqual(verdictCounts([base, {...base, score: 65}, {...base, eligible: false, warnings: ['x']}]), {all: 3, apply: 1, maybe: 1, skip: 1});
assert.equal(gapLabel('Kubernetes: not in your technologies'), 'Kubernetes is not in your technologies');
assert.equal(gapLabel('Choose your role in Settings first.'), 'Choose your role in Settings first.');
v = jobVerdict({eligible: true, score: 0, gaps: ['Choose your role in Settings first.']});
assert.deepEqual([v.key, v.summary], ['skip', 'Choose your role in Settings first.']);
assert.match(jobVerdict({eligible: true, score: 0, gaps: ['dbt: not in your technologies']}).summary, /^Low fit/);
"""
        result = run_node(code)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_response_rate_counts_current_screening_interview_and_offer(self):
        code = """
const assert = require('node:assert/strict');
const script = require('node:fs').readFileSync('src/next_chapter/web/static/app.js', 'utf8');
const offset = script.indexOf('function applicationResponseRate(');
const rate = new Function(script.slice(offset, script.indexOf('function render()', offset)) + 'return applicationResponseRate;')();
assert.equal(rate([]), '—');
assert.equal(rate(['Applied','Rejected','No response'].map(status=>({status}))), '0%');
assert.equal(rate(['Applied','Rejected','No response','Screening','Interview','Offer'].map(status=>({status}))), '50%');
"""
        result = run_node(code)
        self.assertEqual(result.returncode, 0, result.stderr)


class JobsPageTests(unittest.TestCase):
    html = (WEB / 'templates' / 'index.html').read_text()

    def test_ids_are_unique_and_required_ones_exist(self):
        ids = re.findall(r'\sid="([^"]+)"', self.html)
        self.assertEqual([i for i in set(ids) if ids.count(i) > 1], [])
        for needed in ['jobs-search', 'jobs-summary', 'jobs-list', 'jobs-detail', 'jobs-keyword', 'jobs-age', 'jobs-min-score',
                       'jobs-source', 'jobs-filter', 'jobs-monitor-status', 'preparation-kit', 'preparation-resume', 'preparation-letter',
                       'preparation-answer', 'criteria-panel', 'jobs-import-button']:
            self.assertIn(needed, ids)

    def test_every_dollar_selector_in_jobs_scripts_exists_in_the_page(self):
        ids = set(re.findall(r'\sid="([^"]+)"', self.html))
        created = set()
        for name in ('jobs.js', 'preparations.js', 'settings-panels.js'):
            source = (WEB / 'static' / name).read_text()
            created |= set(re.findall(r"\.id\s*=\s*'([^']+)'", source))
            for selector in re.findall(r"\$\('#([A-Za-z][\w-]*)'\)", source):
                self.assertIn(selector, ids | created, f'{name} uses #{selector}, which the page does not define')

    def test_no_inline_style_attributes_because_of_the_content_security_policy(self):
        self.assertNotRegex(self.html, r'\sstyle=')

    def test_stylesheets_and_scripts_exist(self):
        for path in re.findall(r'(?:href|src)="/static/([^"]+)"', self.html):
            self.assertTrue((WEB / 'static' / path).exists(), path)
        self.assertLess(self.html.index('job-verdict.js'), self.html.index('/static/jobs.js'))
        self.assertIn('/static/app.css', self.html)

    def test_javascript_files_parse(self):
        for name in ('jobs.js', 'job-verdict.js', 'preparations.js', 'settings-panels.js'):
            result = subprocess.run(['node', '--check', f'src/next_chapter/web/static/{name}'], cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, name + result.stderr)


if __name__ == '__main__':
    unittest.main()
