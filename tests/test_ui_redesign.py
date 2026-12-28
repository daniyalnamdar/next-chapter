from html.parser import HTMLParser
from pathlib import Path
import re
import subprocess
import unittest

from next_chapter.ai.codex_runner import CLAUDE_FAILURES, _category


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / 'src' / 'next_chapter' / 'web'


def color(value, surface):
    if value.startswith('#'):
        code = value[1:]
        if len(code) == 3:
            code = ''.join(char * 2 for char in code)
        return tuple(int(code[i:i + 2], 16) for i in (0, 2, 4))
    match = re.fullmatch(r'rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?\)', value)
    if not match:
        raise AssertionError(f'Unsupported CSS color: {value}')
    foreground = tuple(int(match.group(i)) for i in (1, 2, 3))
    alpha = float(match.group(4) or 1)
    return tuple(round(fg * alpha + bg * (1 - alpha)) for fg, bg in zip(foreground, surface))


def contrast(first, second):
    def luminance(rgb):
        channels = [channel / 255 for channel in rgb]
        linear = [channel / 12.92 if channel <= .04045 else ((channel + .055) / 1.055) ** 2.4 for channel in channels]
        return .2126 * linear[0] + .7152 * linear[1] + .0722 * linear[2]

    light, dark = sorted((luminance(first), luminance(second)), reverse=True)
    return (light + .05) / (dark + .05)


def theme_tokens(css, dark):
    section = css[css.index(':root[data-theme="dark"]'):] if dark else css[:css.index(':root[data-theme="dark"]')]
    return dict(re.findall(r'--([\w-]+):\s*([^;]+)', section))


class ViewIds(HTMLParser):
    VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'track', 'wbr'}

    def __init__(self):
        super().__init__()
        self.stack = []
        self.dashboard_ids = set()
        self.has_settings = False

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        identifier = attributes.get('id')
        if tag == 'section' and identifier == 'view-dashboard':
            self.stack.append((tag, identifier))
            self.dashboard_ids.add(identifier)
            return
        if tag == 'section' and identifier == 'view-settings':
            self.has_settings = True
        if any(item_id == 'view-dashboard' for _, item_id in self.stack) and identifier:
            self.dashboard_ids.add(identifier)
        if tag not in self.VOID:
            self.stack.append((tag, identifier))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, -1, -1):
            item = self.stack.pop()
            if item[0] == tag:
                break


class UiRedesignTests(unittest.TestCase):
    def test_exact_claude_sign_in_failure_is_classified_as_auth(self):
        message = (
            'Failed to authenticate: this login reached its time limit and cannot be renewed. '
            'Run `claude auth login` to sign in again, or use `claude setup-token` and set '
            'CLAUDE_CODE_OAUTH_TOKEN for unattended jobs'
        )
        self.assertEqual(_category(message.lower()), 'auth')
        self.assertEqual(
            CLAUDE_FAILURES['auth'],
            'Claude sign-in expired or missing for the account running the tracker. '
            'Run `claude auth login` in Terminal, then press Retry',
        )

    def test_index_has_one_stylesheet_and_settings_view(self):
        html = (WEB / 'templates' / 'index.html').read_text()
        stylesheets = re.findall(r'<link\b[^>]*\brel=["\']stylesheet["\'][^>]*>', html, re.I)
        self.assertEqual(len(stylesheets), 1)
        self.assertIn('/static/app.css', stylesheets[0])
        for name in ('style.css', 'workflow.css', 'board.css', 'polish.css', 'glass.css', 'jobs.css', 'preparations.css', 'jobs-redesign.css'):
            self.assertFalse((WEB / 'static' / name).exists(), name)
        parser = ViewIds()
        parser.feed(html)
        self.assertTrue(parser.has_settings)

    def test_home_keeps_reading_calendar_week_and_notes_in_dashboard(self):
        html = (WEB / 'templates' / 'index.html').read_text()
        parser = ViewIds()
        parser.feed(html)
        for identifier in ('daily-quote', 'task-count', 'agenda-range', 'month-days', 'note-add-form'):
            with self.subTest(identifier=identifier):
                self.assertIn(identifier, parser.dashboard_ids)

    def test_prep_uses_segmented_navigation_and_a_single_screen_mount(self):
        html = (WEB / 'templates' / 'index.html').read_text()
        self.assertEqual(html.count('src="/static/prep.js"'), 1)
        prep = html.split('id="view-prep"', 1)[1].split('</section>', 1)[0]
        for identifier in ('prep-header', 'prep-tabs', 'prep-streak', 'prep-notebook-count', 'prep-content', 'log-gym'):
            self.assertIn(f'id="{identifier}"', prep)
        self.assertEqual(re.findall(r'data-prep-tab="([^"]+)" aria-pressed="([^"]+)"', prep),
                         [('prep', 'true'), ('prep/learn', 'false'), ('prep/notebook', 'false')])
        for obsolete in ('prep-empty', 'prep-grid', 'leetcode-list', 'design-list'):
            self.assertNotIn(f'id="{obsolete}"', html)

    def test_settings_sections_are_open_and_applications_list_is_named(self):
        html = (WEB / 'templates' / 'index.html').read_text()
        self.assertRegex(html, r'<section class="card" id="criteria-panel">')
        self.assertRegex(html, r'<section class="card" id="jobs-import-panel">')
        self.assertRegex(html, r'role="tab" id="criteria-tab-json"[^>]*>Every rule \(JSON\)</button>')
        self.assertRegex(html, r'id="criteria-pane-json"[^>]*role="tabpanel"[^>]*>(?:(?!</div>).)*<textarea id="criteria-json"')
        self.assertIn('<h2>All applications <span id="result-count"', html)

    def test_dialog_close_and_cancel_buttons_have_click_handlers(self):
        html = (WEB / 'templates' / 'index.html').read_text()
        scripts = '\n'.join(path.read_text() for path in (WEB / 'static').glob('*.js'))
        controls = []
        for dialog in re.findall(r'<dialog\b[^>]*>.*?</dialog>', html, re.S):
            for button in re.findall(r'<button\b[^>]*>', dialog):
                identifier = re.search(r'\bid="([^"]+)"', button)
                if 'close-button' in button or (identifier and identifier[1].startswith('cancel-')):
                    self.assertIsNotNone(identifier, button)
                    controls.append(identifier[1])
        self.assertEqual(len(controls), 10)
        for identifier in controls:
            with self.subTest(identifier=identifier):
                self.assertRegex(scripts, rf"""\$\(['"]#{re.escape(identifier)}['"]\)\s*\.addEventListener\(['"]click['"]""")

    def test_home_notes_styles_match_the_rendered_rows(self):
        css = (WEB / 'static' / 'app.css').read_text()
        for name in ('note-item', 'note-item-text', 'note-delete'):
            with self.subTest(selector=name):
                self.assertRegex(css, rf'(?m)^\.{name}\s*\{{[^}}]+\}}')

    def test_disclosures_share_one_chevron_and_posting_has_no_inner_scroll(self):
        css = (WEB / 'static' / 'app.css').read_text()
        self.assertEqual(len(re.findall(r'^details>summary::before\s*\{', css, re.M)), 0)  # No fold-out draws an arrow.
        self.assertRegex(css, r'details>summary\{[^}]*list-style:none')
        self.assertNotRegex(css, r'details\[open\]>summary::before\{[^}]*rotate\(45deg\)')
        self.assertNotRegex(css, r'\.(?:review-disclosure|followup-draft)[^{\n]*::before')
        for style in re.findall(r'^[^\n{}]*\.job-description[^\n{}]*\{([^}]*)\}', css, re.M):
            self.assertNotRegex(style, r'max-height|overflow(?:-[xy])?\s*:\s*(?:auto|scroll)')
        self.assertRegex(css, r'\.job-posting-preview\.is-clipped\{[^}]*overflow:clip')

    def test_run_progress_and_due_counts(self):
        code = """
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {createContext, runInContext} = require('node:vm');
const noop = () => {};
const attrs = new WeakMap();
function element(tag, className, label = '') {
  const node = {tag, className, value: '', hidden: false, children: [], dataset: {}, style: {},
    classList: {toggle: noop}, scrollIntoView: noop,
    addEventListener(name, listener) { this[name] = listener; },
    setAttribute(name, value) { attrs.get(this)[name] = value; },
    getAttribute(name) { return attrs.get(this)[name]; },
    set textContent(value) { this.children = [value]; },
    get textContent() { return this.children.map(x => x?.textContent ?? x).join(''); },
    append(...children) { this.children.push(...children); },
    replaceChildren(...children) { this.children = children; }};
  attrs.set(node, {});
  if (label) node.textContent = label;
  return node;
}
const nodes = new Map();
const $ = selector => {
  if (!nodes.has(selector)) nodes.set(selector, element('mock'));
  return nodes.get(selector);
};
$('#jobs-filter').value = 'inbox';
$('#jobs-age').value = '0';
$('#jobs-min-score').value = '60';
$('#view-dashboard').hidden = true;
const cadence = [];
const context = createContext({
  $, element, assert, errorAt: noop, api: () => new Promise(noop),
  document: {querySelectorAll: () => [], addEventListener: noop, createTextNode: text => text,
    createElementNS: (_, tag) => element(tag)},
  window: {addEventListener: noop}, location: {hash: '#dashboard'},
  setInterval: (_, delay) => cadence.push(delay), clearTimeout: noop,
  verdictCounts: () => ({all: 0, apply: 0, maybe: 0}), jobVerdict: job => ({score: job.score}),
  getComputedStyle: () => ({getPropertyValue: () => '260px'}),
  renderJobDescription: (node, text) => { node.scrollHeight = text.length; }
});
for (const script of ['jobs.js', 'application-workflow.js'])
  runInContext(readFileSync('src/next_chapter/web/static/' + script, 'utf8'), context);
assert.ok(cadence.includes(5000));
(async () => {
  await runInContext(`
    (async () => {
      const readJobs = loadJobs;
      const failure = {source: 'AI evaluation', status: 'error', checked_at: '2026-12-06T08:14:00Z'};
      const settings = {last_run_day: '2026-12-06', enabled: true, daily_time: '07:00'};
      const source = {source: 'Example', status: 'ok', enabled: true, checked_at: failure.checked_at};
      const idle = {settings, sources: [source, failure], searching: false};
      jobMonitor = idle;
      jobsLoading = false;
      assert.equal(jobTab, 'new-today');
      selectJobTab('today');
      updateRunStatus();
      renderJobs();
      assert.equal($('#jobs-evaluation-alert').hidden, false);
      assert.equal($('#jobs-evaluation-empty').hidden, false);
      assert.match($('#jobs-monitor-status').textContent, /1 source OK · /);
      assert.doesNotMatch($('#jobs-monitor-status').textContent, /0 partial/);

      api = async path => {
        assert.equal(path, '/api/jobs/status');
        return {...idle, searching: true};
      };
      await pollRunStatus();
      assert.equal($('#jobs-monitor-status').textContent, 'Finding and ranking jobs…');
      assert.equal($('#runline-text').textContent, 'Running…');
      assert.equal($('#jobs-evaluation-alert').hidden, true);
      assert.equal($('#jobs-evaluation-empty').hidden, true);
      assert.match($('#jobs-list').textContent, /Searching sources and ranking jobs/);
      assert.equal($('#jobs-search').disabled, true);

      let refreshed = 0;
      loadJobs = async () => { refreshed++; };
      api = async () => idle;
      await pollRunStatus();
      assert.equal(refreshed, 1);

      $('#view-dashboard').hidden = false;
      api = async () => [
        {application_id: 1, kind: 'followup', sequence: 1, company: 'First', role: 'Developer'},
        {application_id: 1, kind: 'no_response', company: 'First'},
        {application_id: 2, kind: 'no_response', company: 'Second'},
        {application_id: 3, kind: 'interview', status: 'ready', company: 'Third'}
      ];
      await loadApplicationDue();
      assert.equal($('#home-due-count').textContent, '3');
      assert.equal($('#home-due-summary').textContent, '1 follow-up · 1 reply check · 1 interview pack');
      const [first] = $('#application-due-list').children;
      assert.equal(first.children.at(-1).tag, 'div');
      assert.equal(first.children.at(-1).className, 'followup-draft');
      assert.equal(first.children[1].children.at(-2).textContent, 'No reply yet');
      assert.equal(first.children[1].children.at(-1).textContent, 'Mark no response');

      const locationList = 'France, Poland, Spain, Germany, Hungary';
      const job = {id: 1, title: 'Developer', company: 'Example', location: locationList, score: 90,
        preparation: {resume: true, cover_letter: true, packet_status: 'needs_info', needs: 1}};
      const partial = {...job, id: 2, preparation: {resume: true, cover_letter: false, packet_status: null}};
      assert.equal(jobLocation(job).textContent, 'France, Poland, Spain +2 more');
      assert.equal(jobLocation(job).title, locationList);
      assert.equal(employmentLabel('full_time'), 'Full-time');
      assert.equal(employmentLabel('PartTime'), 'Part-time');
      assert.equal(employmentLabel('fixed_term'), 'Fixed Term');
      assert.equal(prepLabel(job)[0], 'Answers needed');
      assert.equal(prepLabel(partial)[0], 'Résumé saved');
      todayRows = [job, partial];
      renderPreparationCounts();
      assert.equal($('#jobs-prepared-count').textContent, 'Prepared 1/2');
      assert.equal($('#home-queue-summary').textContent, '0 ready · 1 needs your answers');
      preparationQueue = [{job_id: 1, status: 'running'}];
      assert.equal(prepLabel(job)[0], 'Preparing');
      assert.equal(prepItem(job).cover_letter, true);

      renderJobDetail = () => {};
      jobTab = 'week';
      const today = localDay(Date.now()), yesterday = localDay(Date.now() - 86400000);
      const unranked = {...partial, found_day: yesterday, sources: ['Other'], rule_score: 55};
      weekRows = [{...job, found_day: today, sources: ['Example'], evaluation: {score: 73, stale: false}},
                  {...unranked, evaluation: {score: 70, stale: false}}];
      todayRows = [job];
      renderJobs();
      const list = $('#jobs-list');
      assert.equal(list.children.filter(node => node.tag === 'h3').map(node => node.textContent).join('|'),
        'Today · 1|Yesterday · 1');
      assert.doesNotMatch(list.textContent, /In Today/);
      assert.doesNotMatch(list.textContent, /Not ranked yet/);
      assert.equal($('#jobs-prepare-today').hidden, true);
      $('#jobs-source').value = 'Other';
      renderJobs();
      assert.equal(list.children.filter(node => node.tag === 'h3').map(node => node.textContent).join('|'),
        'Yesterday · 1');

      $('#jobs-source').value = '';
      jobMonitor = {searching: false, settings: {enabled: true, daily_time: '09:15', last_run_day: yesterday, today_limit: 8},
        freshness_days: {eligible: 24, check_first: 5}};
      selectJobTab('today');
      assert.equal($('#jobs-top-note').textContent, 'The best 8 open matches from postings in the last 24 days (5 for check-first jobs). Jobs you can take from home come first.');
      $('#home-new-today').click();
      assert.equal(jobTab, 'new-today');
      assert.match(list.textContent, /Today's search runs at 09:15/);
      list.children[0].children[1].click();
      assert.equal(jobTab, 'week');
      const rankedToday = weekRows[0];
      weekRows = [];
      renderJobs();
      assert.equal(list.textContent, "No ranked jobs from the last 7 days yet. Today's finds are in New today.");
      jobMonitor.settings.last_run_day = today;
      selectJobTab('new-today');
      assert.match(list.textContent, /No new jobs today/);
      jobMonitor.searching = true;
      renderJobs();
      assert.match(list.textContent, /Searching sources and ranking jobs/);
      jobMonitor.searching = false;
      newTodayRows = [rankedToday, unranked];
      renderPreparationCounts();
      renderJobs();
      assert.equal($('#home-new-today').textContent, '2 new today');
      assert.equal($('#jobs-prepare-today').hidden, true);
      assert.match(list.children[1].textContent, /Not ranked yet/);
      assert.equal(displayedVerdict(unranked).score, 55);

      const card = element('article');
      const posting = {...job, sources: ['Example'], published_at: '2026-12-06T11:10:00Z',
        ranking_method: 'rules: provisional triage', evaluation: {score: 73, stale: false}};
      appendJobPosting(card, {...posting, description: 'x'.repeat(300)}, false);
      const toggle = card.children[0].children[2];
      assert.equal(toggle.hidden, false);
      assert.equal(toggle.getAttribute('aria-expanded'), 'false');
      assert.match(card.children[0].children.at(-1).textContent, /ranked by Claude$/);
      assert.doesNotMatch(card.children[0].children.at(-1).textContent, /provisional triage/);
      toggle.click();
      assert.equal(toggle.getAttribute('aria-expanded'), 'true');
      assert.match(toggle.textContent, /Show less/);
      appendJobPosting(card, {...posting, evaluation: {stale: true}, description: 'Short posting'}, false);
      assert.equal(card.children[1].children[2].hidden, true);
      assert.match(card.children[1].children.at(-1).textContent, /rule-based score only$/);

      assert.equal(routePill({eligible: true, eligibility_tag: ''}).textContent, 'No visa needed');
      assert.equal(routePill({eligible: false, eligibility_tag: ''}).textContent, 'Route unknown');
      assert.equal(routePill({eligible: true, eligibility_tag: 'check_first'}).textContent, 'Check first');

      // What the server says about a run it would refuse shows where the page shows a failed run.
      const shown = {};
      errorAt = (selector, text) => { shown[selector] = text; };
      loadPreparationQueue = () => {};
      formatDate = value => value;
      Option = function (label) { return element('option', '', label); };
      Settings = {sourceSwitch: name => element('button', '', 'switch of ' + name)};
      for (const run_error of ['Set where you live in Settings first.', '']) {
        api = async path => path === '/api/jobs/status'
          ? {...jobMonitor, run_error, sources: [{...source, places: 'Portugal', detail: '3 new'}, failure]} : [];
        jobsLoading = false;
        await readJobs();
        assert.equal(shown['#jobs-error'], run_error);
      }
      assert.match($('#jobs-sources').textContent, /Portugal · 3 new/);
      // Each source has its switch next to its health. The AI evaluation is no source.
      assert.ok($('#jobs-sources').textContent.includes('switch of ' + source.source));
      assert.doesNotMatch($('#jobs-evaluation-health').textContent, /switch of/);
    })()
  `, context);
})().catch(error => { console.error(error); process.exitCode = 1; });
"""
        result = subprocess.run(['node', '-e', code], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_text_and_button_colors_meet_wcag_aa_in_both_themes(self):
        css = (WEB / 'static' / 'app.css').read_text()
        for dark in (False, True):
            tokens = theme_tokens(css, dark)
            surface = color(tokens['surface'], (255, 255, 255))
            checks = [
                ('text2', 'surface'), ('accent-link', 'surface'),
                ('accent-contrast', 'accent'), ('accent-action-ink', 'accent-action'),
                ('danger-ink', 'danger'),
            ]
            for name, background in checks:
                background_color = color(tokens[background], surface)
                self.assertGreaterEqual(contrast(color(tokens[name], surface), background_color), 4.5, (dark, name, background))
            for name, background in (
                ('ok-text', 'ok-soft'), ('warn-text', 'warn-soft'), ('info', 'info-soft'),
                ('danger-text', 'danger-soft'), ('violet', 'violet-soft'),
            ):
                background_color = color(tokens[background], surface)
                self.assertGreaterEqual(contrast(color(tokens[name], surface), background_color), 4.5, (dark, name, background))

    def test_filler_copy_is_absent_from_html_and_static_javascript(self):
        phrases = (
            'ONE STEP FORWARD, EVERY DAY', 'A little progress, today.', 'A clear plan. A curious mind.',
            'YOUR NEXT CHAPTER STARTS HERE', 'Keep your opportunities in sight.', 'A little organization goes a long way.',
            'Small steps. Real progress.', 'Every opportunity, in one place', 'New beginnings on the horizon',
            'STAY CURIOUS', 'A little perspective.', 'A LITTLE BETTER, EVERY DAY', 'Practice with purpose.',
            "SEE HOW FAR YOU'VE COME", 'Your week, in perspective.', 'A space of your own', 'MAKE YOUR NEXT MOVE',
            'KEEP YOUR PROGRESS CLOSE', 'YOUR PLAN, CONNECTED', 'GOOD WORK STARTS WITH PEOPLE',
            'Your next chapter starts with one application.', 'The essentials now. The details whenever you\'re ready.',
            'Show up. Learn something. Repeat.', 'Your calendar, one small step at a time.',
        )
        files = [WEB / 'templates' / 'index.html', *sorted((WEB / 'static').glob('*.js'))]
        for path in files:
            content = path.read_text()
            for phrase in phrases:
                with self.subTest(path=path.name, phrase=phrase):
                    self.assertNotIn(phrase.casefold(), content.casefold())


if __name__ == '__main__':
    unittest.main()
