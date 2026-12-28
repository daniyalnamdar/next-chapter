"""The routes behind the set-up page and Settings: the job sources, the set-up state, what a role brings and the choices for the location."""
import json
import os
import subprocess
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from next_chapter.jobs import criteria
from next_chapter.web.app import create_app
from next_chapter.jobs.job_search import OPT_IN, SOURCES, JobRadar, active_sources
from test_criteria import vacancy
from test_location import ALEX, NEEDS_VISA
from next_chapter.jobs.role import presets
from test_role import ALEX_ROLE, EMPTY_ROLE, work_as

# Europe holds Turkey and the EU does not, so the one site for one country is out of reach here.
IN_THE_EU = ALEX | {'look_in': ['EU']}
NOTHING_SET = {'finished': False, 'cv': False, 'role': False, 'where': False}


class FirstRunTestCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.file = self.root / 'search-criteria.json'
        environment = patch.dict(os.environ, {'JOB_CRITERIA_FILE': str(self.file)})
        environment.start()
        self.addCleanup(environment.stop)
        self.app = create_app(self.root / 'tracker.sqlite3')
        self.addCleanup(criteria.use_role, EMPTY_ROLE, None)
        self.client = TestClient(self.app, base_url='http://localhost', follow_redirects=False)
        self.radar = self.app.state.job_radar
        # The folder does not exist yet, as for a new user.
        self.workspace = self.app.state.preparations.career = self.root / 'workspace'

    def put(self, route, body, status=200):
        response = self.client.put(route, json=body)
        self.assertEqual(response.status_code, status, response.json())
        return response.json()

    def refused(self, route, body, word):
        error = self.put(route, body, 400)['error']
        self.assertIn(word, error)
        self.assertTrue(error.endswith('.'))


class SourceTests(FirstRunTestCase):
    def setUp(self):
        super().setUp()
        work_as(self)
        self.put('/api/location', IN_THE_EU)

    def source(self, name):
        return next(source for source in self.client.get('/api/sources').json()['sources'] if source['name'] == name)

    def status(self, name):
        return next(row for row in self.client.get('/api/jobs/status').json()['sources'] if row['source'] == name)

    def test_every_source_is_on_at_first_but_the_opt_in_ones(self):
        answer = self.client.get('/api/sources').json()
        self.assertEqual([source['name'] for source in answer['sources']], list(SOURCES))
        self.assertEqual([source['places'] for source in answer['sources']], list(SOURCES.values()))
        self.assertEqual([source['name'] for source in answer['sources'] if not source['on']], ['Kariyer.net', 'Relocate.me', 'Landing.jobs', 'LinkedIn'])
        self.assertEqual(answer['watchlist'], 0)
        self.put('/api/jobs/criteria', {'company_watchlist': [['Acme Corp', 'lever', 'acme']]})
        self.assertEqual(self.client.get('/api/sources').json()['watchlist'], 1)

    def test_a_source_that_is_off_does_not_run(self):
        answer = self.put('/api/sources', {'off': ['Remote OK', 'Arbeitnow']})
        self.assertEqual(answer, self.client.get('/api/sources').json())
        self.assertEqual([source['name'] for source in answer['sources'] if not source['on']],
                         ['Kariyer.net', 'Arbeitnow', 'Relocate.me', 'Landing.jobs', 'Remote OK', 'LinkedIn'])
        with patch.object(JobRadar, 'check_source', return_value=([], [], '')) as check:
            self.radar.run(force=True, evaluate_ai=False)
        asked = {call.args[0] for call in check.call_args_list}
        self.assertEqual(asked, set(SOURCES) - {'Remote OK', 'Arbeitnow', *OPT_IN})
        self.put('/api/sources', {'off': []})
        self.assertIn('Remote OK', active_sources())

    def test_every_source_can_be_off(self):
        self.put('/api/sources', {'off': list(SOURCES)})
        with patch.object(JobRadar, 'check_source', side_effect=AssertionError('checked a source')):
            self.assertEqual(self.radar.run(force=True, evaluate_ai=False)['checked_sources'], [])

    def test_the_status_says_who_switched_a_source_off(self):
        self.radar.health('Remote OK', 'ok', '3 new')
        self.put('/api/sources', {'off': ['Remote OK'], 'opt_in': ['Kariyer.net']})
        row = self.status('Remote OK')
        self.assertEqual((row['enabled'], row['status'], row['detail']), (False, 'pending', 'Switched off in Settings.'))
        self.assertEqual(self.status('Kariyer.net')['detail'], 'Runs only when you live or look for work there.')
        self.put('/api/sources', {'off': []})
        row = self.status('Remote OK')
        self.assertEqual((row['enabled'], row['status'], row['detail']), (True, 'ok', '3 new'))

    def test_a_site_for_one_country_is_there_only_for_users_who_look_there(self):
        self.assertFalse(self.source('Kariyer.net')['available'])
        # No list of names can bring it back, and it was not switched off either.
        self.put('/api/sources', {'off': [], 'opt_in': ['Kariyer.net']})
        self.assertFalse(self.source('Kariyer.net')['available'])
        self.assertTrue(self.source('Kariyer.net')['on'])
        self.assertNotIn('Kariyer.net', active_sources())
        self.put('/api/location', IN_THE_EU | {'look_in': ['TR']})
        self.assertTrue(self.source('Kariyer.net')['available'])
        self.assertIn('Kariyer.net', active_sources())
        self.put('/api/sources', {'off': ['Kariyer.net']})
        self.assertNotIn('Kariyer.net', active_sources())

    def test_a_wrong_list_is_refused_and_nothing_changes(self):
        self.put('/api/sources', {'off': ['Remote OK']})
        before = self.file.read_bytes()
        for body, word in (({'off': ['Nowhere Jobs']}, 'Nowhere Jobs'), ({'off': 'Remote OK'}, 'off'), ({'off': [['Remote OK']]}, 'off'),
                           ({'off': None}, 'off'), ({}, 'off'), ({'off': [], 'on': []}, 'on'), ([], 'Sources')):
            with self.subTest(body=body):
                self.refused('/api/sources', body, word)
                self.assertEqual(self.file.read_bytes(), before)
        error = self.put('/api/sources', {'off': ['Nowhere ' * 5000]}, 400)['error']
        self.assertTrue(error.startswith("off names 'Nowhere Nowhere") and error.endswith('which is not a job source.'))
        self.assertLess(len(error), 150)

    def test_a_source_that_was_never_read_says_so(self):
        self.assertEqual(self.status('Himalayas')['detail'], 'Not read yet.')

    def test_two_saves_at_the_same_moment_are_both_kept(self):
        store = criteria.store
        for method, route, body, kept in (
                ('put', '/api/location', IN_THE_EU | {'cities': ['Porto']}, lambda: criteria.current()['location']['cities'] == ['Porto']),
                ('put', '/api/jobs/criteria', {'experience_years': 7}, lambda: criteria.current()['experience_years'] == 7),
                ('post', '/api/jobs/criteria/reset', {}, lambda: criteria.current()['location']['cities'] == ['Porto'])):
            with self.subTest(route=route):
                self.put('/api/sources', {'off': []})
                other = threading.Thread(target=lambda: TestClient(self.app, base_url='http://localhost', follow_redirects=False).put('/api/sources', json={'off': ['Remote OK']}))

                def store_late(data):
                    # The first save has read the file. The other one gets the time to finish before this one writes.
                    if not other.ident:
                        other.start()
                        other.join(.3)
                    return store(data)

                with patch('next_chapter.jobs.criteria.store', store_late):
                    self.assertEqual(getattr(self.client, method)(route, json=body).status_code, 200)
                    other.join(30)
                self.assertFalse(self.source('Remote OK')['on'])
                self.assertTrue(kept())

    def test_the_rules_and_the_location_leave_the_list_alone(self):
        self.put('/api/sources', {'off': ['Remote OK']})
        self.put('/api/jobs/criteria', {'experience_years': 7})
        self.put('/api/location', IN_THE_EU | {'cities': ['Porto']})
        self.assertFalse(self.source('Remote OK')['on'])
        self.assertEqual(criteria.current()['experience_years'], 7)
        reset = self.client.post('/api/jobs/criteria/reset', json={}).json()
        self.assertEqual((reset['criteria']['sources_off'], reset['criteria']['location']['cities']), (['Remote OK'], ['Porto']))
        self.assertEqual(reset['criteria']['experience_years'], ALEX_ROLE['years'])
        self.assertFalse(self.client.get('/api/jobs/criteria').json()['custom'])
        # The box with every rule sends the list too, so it can also empty it.
        self.put('/api/jobs/criteria', reset['criteria'] | {'sources_off': []})
        self.assertTrue(self.source('Remote OK')['on'])

    def test_a_reset_without_a_home_country_keeps_the_list(self):
        self.file.unlink()
        self.put('/api/sources', {'off': ['Remote OK']})
        self.client.post('/api/jobs/criteria/reset', json={})
        self.assertFalse(self.source('Remote OK')['on'])

    def test_a_switch_leaves_the_rankings_of_the_ai_valid(self):
        self.radar.ingest([vacancy()], 'test')
        before = self.radar.evaluation_revision()[1]
        self.put('/api/sources', {'off': ['Remote OK']})
        self.assertEqual(self.radar.evaluation_revision()[1], before)
        self.assertEqual(self.client.post('/api/jobs/rescore', json={}).json()['changed'], 0)

    def test_a_stored_name_this_version_does_not_know_breaks_nothing(self):
        self.file.write_text(json.dumps({'experience_years': 9, 'sources_off': ['Gone Jobs', 'Relocate.me', 'Remote OK']}), encoding='utf-8')
        self.assertEqual(criteria.current()['experience_years'], 9)
        self.assertFalse(self.source('Remote OK')['on'])
        self.assertEqual(set(SOURCES) - set(active_sources()), {'Remote OK', *OPT_IN})
        for wrong in ('Remote OK', [5], [''], ['x' * 81], ['x'] * 41):
            with self.subTest(wrong=wrong):
                self.refused('/api/jobs/criteria', {'sources_off': wrong}, 'sources_off')


class NoFeedSourceTests(FirstRunTestCase):
    """The sources with no feed for programs: nothing of theirs is asked until their own switch is pressed."""
    HOSTS = {'Kariyer.net': 'www.kariyer.net', 'Relocate.me': 'relocate.me', 'Landing.jobs': 'landing.jobs'}

    def setUp(self):
        super().setUp()
        work_as(self)
        self.put('/api/location', NEEDS_VISA)  # Kariyer.net is there only for Turkey.

    def asked(self):
        with patch('next_chapter.jobs.job_sources.fetch', return_value='') as fetch:
            self.radar.run(force=True, evaluate_ai=False)
        return {call.args[0].split('/')[2] for call in fetch.call_args_list}

    def rows(self, name):
        for route, key in (('/api/sources', 'name'), ('/api/jobs/status', 'source')):
            yield next(row for row in self.client.get(route).json()['sources'] if row[key] == name)

    def test_off_until_switched_on_and_off_again(self):
        others = [source for source in SOURCES if source not in OPT_IN]
        for name, host in self.HOSTS.items():
            with self.subTest(name=name):
                # Off in a new folder, and a list of what is off that does not name it changes nothing.
                self.put('/api/sources', {'off': others})
                sources, status = self.rows(name)
                self.assertEqual((sources['on'], status['enabled']), (False, False))
                self.assertEqual((sources['notice'], status['notice']), (OPT_IN[name], OPT_IN[name]))
                self.assertTrue(sources['notice'].startswith(name) and 'Switched on' in sources['notice'])
                self.assertEqual(self.asked(), set())
                self.put('/api/sources', {'off': others, 'opt_in': [name]})
                self.assertEqual(self.asked(), {host})
                reset = self.client.post('/api/jobs/criteria/reset', json={}).json()
                self.assertEqual(reset['criteria']['sources_on'], [name])
                self.assertIn(name, active_sources())
                self.put('/api/sources', {'off': [*others, name]})
                self.assertEqual(criteria.current()['sources_on'], [])
                self.assertEqual(self.asked(), set())

    def test_only_its_own_switch_brings_back_a_name_that_was_off_and_on(self):
        for name in self.HOSTS:
            with self.subTest(name=name):
                self.file.write_text(json.dumps(criteria.saved() | {'sources_off': [name], 'sources_on': [name]}))
                self.assertFalse(next(self.rows(name))['on'])
                self.put('/api/sources', {'off': ['Remote OK']})  # A save drops the name from sources_off.
                self.assertFalse(next(self.rows(name))['on'])
                self.put('/api/sources', {'off': [], 'opt_in': [name]})
                self.assertTrue(next(self.rows(name))['on'])


class SetupTests(FirstRunTestCase):
    def state(self):
        return self.client.get('/api/setup').json()

    def test_a_new_user_has_nothing(self):
        self.assertEqual(self.state(), NOTHING_SET)

    def steps(self):
        return (('cv', '/api/fact-sheet', {'text': '# Fact sheet\n- Built Atlas.\n'}, None),
                ('role', '/api/role', ALEX_ROLE, EMPTY_ROLE),
                ('where', '/api/location', ALEX, criteria.DEFAULTS['location']))

    def save_every_step(self):
        for _, route, body, _ in self.steps():
            self.put(route, body)

    def due(self):
        return self.radar.daily_due(datetime(2026, 1, 5, 23, 30, tzinfo=timezone.utc), startup=True)

    def test_each_part_counts_alone_and_none_of_them_finishes_the_set_up(self):
        for part, route, body, empty in self.steps():
            with self.subTest(part=part):
                self.put(route, body)
                self.assertEqual(self.state(), NOTHING_SET | {part: True})
                if empty:
                    self.put(route, empty)
                else:
                    (self.workspace / 'profile.md').unlink()
                self.assertEqual(self.state(), NOTHING_SET)
        self.save_every_step()
        # A reload on the last step shows the set-up page again: only Finish and Skip end it.
        for _ in range(2):
            self.assertEqual(self.state(), {'finished': False, 'cv': True, 'role': True, 'where': True})

    def test_an_installation_that_was_in_use_before_never_sees_the_page(self):
        self.assertTrue(self.due())
        self.save_every_step()
        self.assertTrue(self.due())
        self.assertEqual(self.state(), dict.fromkeys(NOTHING_SET, True))
        # The first answer counts from then on, also when a part goes away.
        (self.workspace / 'profile.md').unlink()
        self.put('/api/role', EMPTY_ROLE)
        self.assertEqual(self.state(), {'finished': True, 'cv': False, 'role': False, 'where': True})
        self.assertTrue(self.due())

    def test_the_daily_run_waits_for_finish_or_skip(self):
        self.assertFalse(self.state()['finished'])
        self.save_every_step()
        self.state()
        self.assertFalse(self.due())
        checked = threading.Event()

        def look(_seconds):
            checked.set()
            self.radar.stop.set()

        with patch.object(self.radar.wake, 'wait', side_effect=look), patch.object(self.radar, 'run') as run:
            self.radar.start()
            self.radar.thread.join(5)
            self.assertTrue(checked.is_set())
            run.assert_not_called()
            self.put('/api/setup', {'finished': True})
            self.assertTrue(self.due())
            self.radar.start()
            self.radar.thread.join(5)
            run.assert_called_once()
        self.put('/api/setup', {'finished': False})
        self.assertFalse(self.due())

    def test_the_status_says_that_the_daily_run_waits_for_the_set_up(self):
        def waiting():
            return self.client.get('/api/jobs/status').json()['waiting_for_setup']

        self.assertIs(waiting(), False)  # Nobody opened the page yet, so nothing is held back.
        self.state()
        self.assertIs(waiting(), True)
        self.put('/api/setup', {'finished': True})
        self.assertIs(waiting(), False)

    def test_an_empty_fact_sheet_is_none(self):
        self.workspace.mkdir()
        for content, there in ((b'', False), (b' \n', False), (b'\xff\xfe# F', True)):
            with self.subTest(content=content):
                (self.workspace / 'profile.md').write_bytes(content)
                self.assertEqual(self.state()['cv'], there)

    def test_finished_and_back(self):
        self.assertEqual(self.put('/api/setup', {'finished': True}), NOTHING_SET | {'finished': True})
        self.assertEqual(self.state(), NOTHING_SET | {'finished': True})
        self.assertEqual(self.put('/api/setup', {'finished': False}), NOTHING_SET)
        self.assertEqual(self.state(), NOTHING_SET)

    def test_a_wrong_body_is_refused(self):
        for body, word in (({'finished': 1}, 'finished'), ({'finished': 'true'}, 'finished'), ({}, 'finished'),
                           ({'finished': True, 'cv': True}, 'cv'), ([], 'Set-up')):
            with self.subTest(body=body):
                self.refused('/api/setup', body, word)
        self.assertEqual(self.state(), NOTHING_SET)

    def test_the_answer_never_waits_for_an_ai_tool(self):
        with patch('next_chapter.ai.providers.subprocess.run', side_effect=AssertionError('asked a tool')), patch(
            'next_chapter.materials.fact_sheet.subprocess.run', side_effect=AssertionError('read a PDF')):
            self.assertEqual(self.state(), NOTHING_SET)
            self.put('/api/setup', {'finished': True})


    def test_a_check_that_got_no_answer_says_it_in_words_that_the_page_knows(self):
        """src/next_chapter/web/static/settings.js tells "could not be checked" from "not ready" by these two sentences."""
        page = (Path(__file__).parents[1] / 'src' / 'next_chapter' / 'web' / 'static' / 'settings.js').read_text(encoding='utf-8')
        self.assertIn(r'/(did not respond|could not be checked)\.$/', page)
        with patch('next_chapter.ai.providers.shutil.which', return_value='/usr/local/bin/tool'), patch(
                'next_chapter.ai.providers.subprocess.run', side_effect=subprocess.TimeoutExpired('tool', 20)):
            accounts = self.client.get('/api/ai/status').json()['accounts']
        self.assertEqual(set(accounts), {'claude', 'codex'})
        for account in accounts.values():
            self.assertRegex(account['detail'], r'did not respond\.$')
        with patch('next_chapter.ai.providers.account_status', side_effect=RuntimeError('broken')), self.assertLogs('next_chapter.web.app', 'ERROR'):
            accounts = self.client.get('/api/ai/status').json()['accounts']
        for account in accounts.values():
            self.assertRegex(account['detail'], r'could not be checked\.$')


class RolePreviewTests(FirstRunTestCase):
    def preview(self, role):
        response = self.client.get('/api/role/preview', params={'role': role})
        self.assertEqual(response.status_code, 200, response.json())
        return response.json()

    def test_two_roles_get_different_lists(self):
        backend, frontend = self.preview('backend'), self.preview('frontend')
        self.assertEqual(frontend['news'], ['JavaScript', 'TypeScript', 'Web platform', 'Software', 'AI'])
        self.assertEqual(backend['news'], ['Docker', 'AWS', 'Software', 'AI'])
        self.assertEqual(frontend['connect'], ['Engineering manager', 'Head of frontend', 'Frontend lead', 'CTO',
                                               'Frontend Developer', 'Frontend Engineer', 'Recruiters'])
        self.assertIn('Backend lead', backend['connect'])
        self.assertEqual((backend['prep'], frontend['prep']), (['Coding patterns', 'System design', 'Backend craft'],
                                                               ['Frontend coding', 'Frontend system design', 'Frontend craft']))

    def test_every_role_has_short_lists_without_repeats(self):
        for role in presets():
            with self.subTest(role=role):
                answer = self.preview(role)
                self.assertEqual(set(answer), {'news', 'connect', 'prep'})
                for names in answer.values():
                    self.assertTrue(0 < len(names) <= 10 and len(set(names)) == len(names))
                    self.assertTrue(all(name.strip() == name and not set(name) & set('{}()"') for name in names))

    def test_every_role_brings_ai_news(self):
        for role in presets():
            with self.subTest(role=role):
                self.assertIn('AI', self.preview(role)['news'])

    def test_an_unknown_role_is_refused(self):
        for query in ('', '?role=', '?role=gardener', '?role=' + 'x' * 5000):
            with self.subTest(query=query[:20]):
                response = self.client.get('/api/role/preview' + query)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()['error'], 'role must be one of the roles on the page.')

    def test_it_only_reads(self):
        def everything():
            with self.radar.connect() as conn:
                return list(conn.iterdump()), sorted(self.root.rglob('*'))

        before = everything()
        with patch('next_chapter.daily.daily.download', side_effect=AssertionError('fetched')), patch(
                'subprocess.run', side_effect=AssertionError('asked a tool')), patch.object(
                self.app.state.prep_writer, 'submit', side_effect=AssertionError('queued')):
            self.preview('backend')
        self.assertEqual(everything(), before)

    def test_a_part_with_a_broken_file_is_empty(self):
        self.app.state.connect_content = None
        self.app.state.news_cache.sources_path = self.root / 'none.json'
        with patch('next_chapter.prep.CURRICULUM_PATH', self.root / 'none'), self.assertLogs('next_chapter.daily.daily', 'WARNING'):
            self.assertEqual(self.preview('backend'), {'news': [], 'connect': [], 'prep': []})


class LocationOptionTests(FirstRunTestCase):
    def test_every_choice_is_accepted(self):
        options = self.client.get('/api/location/options').json()
        countries = [entry['code'] for entry in options['countries']]
        groups = [entry['code'] for entry in options['groups']]
        self.assertEqual((len(countries), groups), (250, ['EU', 'EUROPE']))
        members = {entry['code']: entry['countries'] for entry in options['groups']}
        self.assertTrue({'CH', 'PT'} <= set(members['EU']) and 'GB' not in members['EU'] and 'GB' in members['EUROPE'])
        for code in countries:
            self.assertEqual(criteria.validate_location(ALEX | {'country': code})['country'], code)
        for places in [countries[start:start + 40] for start in range(0, len(countries), 40)] + [groups]:
            body = ALEX | {'visa_free': places, 'look_in': places}
            self.assertEqual(self.put('/api/location', body), body)
        languages = options['languages']
        for names in (languages[start:start + 8] for start in range(0, len(languages), 8)):
            self.assertEqual(self.put('/api/location', ALEX | {'languages': names})['languages'], names)

    def test_the_choices_are_named_and_sorted(self):
        options = self.client.get('/api/location/options').json()
        names = {entry['code']: entry['name'] for entry in options['countries'] + options['groups']}
        self.assertEqual([names[code] for code in ('PT', 'GB', 'EU', 'EUROPE')], ['Portugal', 'United Kingdom', 'the EU', 'Europe'])
        self.assertEqual([entry['name'] for entry in options['countries']][:3], ['Afghanistan', 'Albania', 'Algeria'])
        self.assertEqual(options['languages'], sorted(options['languages']))
        self.assertEqual({'english', 'portuguese', 'turkish', 'persian'} - set(options['languages']), set())
        # Each language once and in English, although a posting may also name it in its own words.
        self.assertEqual({'deutsch', 'mandarin', 'b'} & set(options['languages']), set())


class WriteTests(FirstRunTestCase):
    def test_every_new_route_keeps_the_rules_for_writes(self):
        for route, body in (('/api/setup', {'finished': True}), ('/api/sources', {'off': ['Remote OK']})):
            before = self.client.get(route).json()
            with self.subTest(route=route):
                foreign = self.client.put(route, json=body, headers={'Origin': 'https://example.com'})
                self.assertEqual(foreign.status_code, 403)
                self.assertEqual(self.client.put(route, content=json.dumps(body)).status_code, 400)
                self.assertEqual(self.client.head(route).status_code, 405)
                self.assertEqual(self.client.get(route).json(), before)
                self.assertEqual(self.client.put(route, json=body, headers={'Origin': 'http://localhost'}).status_code, 200)
                self.assertNotEqual(self.client.get(route).json(), before)
        self.assertEqual(self.client.put('/api/location/options', json={}).status_code, 405)


if __name__ == '__main__':
    unittest.main()
