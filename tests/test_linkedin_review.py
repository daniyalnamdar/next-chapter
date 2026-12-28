"""Task 20 review: offline edge cases."""
import json
import os
import socket
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

import test_linkedin_reader as fixture
from next_chapter.jobs import criteria, job_search, job_sources, linkedin_reader
from next_chapter.jobs import location as location_config
from next_chapter.materials import preparations


def setUpModule():
    folder = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(folder.cleanup)
    root = Path(folder.name)

    def blocked(*args, **kwargs):
        raise AssertionError('review attempted a real network connection')

    environment = {'PATH': '/usr/bin:/bin', 'HOME': str(root),
                   'TRACKER_DATABASE': str(root / 'tracker.sqlite3'), 'TRACKER_CALENDAR': str(root / 'calendar.json'),
                   'JOB_CRITERIA_FILE': str(root / 'criteria.json'), 'JOB_PROVIDERS_FILE': str(root / 'providers.json'),
                   'JOB_CAREER_WORKSPACE': str(root / 'workspace')}
    for context in (patch.dict(os.environ, environment), patch.object(socket, 'getaddrinfo', blocked),
                    patch.object(socket.socket, 'connect', blocked), patch.object(socket.socket, 'connect_ex', blocked),
                    patch.object(job_search, 'CAREER', root / 'workspace'), patch.object(preparations, 'CAREER', root / 'workspace')):
        context.start()
        unittest.addModuleCleanup(context.stop)


class ReviewTests(fixture.ReaderTestCase):
    def setUp(self):
        super().setUp()
        accounts = self.client.get('/api/ai/status').json()['accounts']
        self.assertTrue(accounts)
        self.assertTrue(all(account['found'] is False for account in accounts.values()), accounts)

    def write_state(self, state):
        with self.radar.connect() as conn:
            linkedin_reader.save(conn, state)

    def test_hostile_ids_never_become_addresses(self):
        self.switch()
        wrong = ['1/../../x', '1?x=', '%2e%2e', '1#x', '1%0d%0aX:x']
        long_id = '1' * 30
        site = fixture.Site([''.join(fixture.card(value) for value in wrong + [long_id])])
        self.run_reader(site)
        self.assertEqual(site.page_ids, [long_id])
        self.assertEqual(self.jobs()[long_id]['url'], fixture.PAGE + long_id)

    def test_redirect_host_scheme_path_and_loop_guards(self):
        for target in ('https://www.linkedin.com.evil.example/jobs/view/1',
                       'https://xx.linkedin.com' '@evil.example/jobs/view/1', 'http://www.linkedin.com/jobs/view/1',
                       'https://WWW.LINKEDIN.COM/jobs/view/1', 'https://www.linkedin.com./jobs/view/1',
                       'https://abc.linkedin.com/jobs/view/1', 'https://www.linkedin.com/jobs/view/../authwall',
                       'https://127.0.0.1/jobs/view/1', 'https://www.linkedin.com:443/jobs/view/1'):
            with self.subTest(target=target):
                self.assertFalse(linkedin_reader.is_job_page(target))
        self.switch()
        site = fixture.Site([fixture.card(1)], {'1': fixture.answered(302, fixture.PAGE + '1')})
        self.run_reader(site)
        self.assertEqual(site.page_ids, ['1', '1'])

    def test_cookies_from_redirects_are_not_carried_to_the_next_request(self):
        sent = fixture.RealRequestTests.transport(self,
            (302, {'Location': '/jobs/view/2', 'Set-Cookie': 'id=1; Domain=.linkedin.com; Path=/'}, b''),
            (200, {}, b'ok'))
        with self.assertRaises(HTTPError):
            linkedin_reader.request(fixture.PAGE + '1')
        self.assertEqual(linkedin_reader.request(fixture.PAGE + '2'), 'ok')
        self.assertTrue(all(not request.has_header('Cookie') for request in sent))

    def test_wrong_sources_on_in_a_stored_file_fails_closed(self):
        for value in ('LinkedIn', ['linkedIn'], ['LinkedIn '], {}, [None], True):
            with self.subTest(value=value):
                self.file.write_text(json.dumps({'sources_on': value}))
                self.assertNotIn('LinkedIn', job_search.active_sources())

    def test_switching_off_during_a_run_prevents_the_next_request(self):
        self.switch()
        site = fixture.Site()

        def request(url):
            body = site(url)
            if len(site.asked) == 1:
                self.switch(False)
            return body

        self.run_reader(request)
        self.assertFalse(self.source()['on'])
        self.assertEqual(len(site.asked), 1, 'Off is already saved before the next request')

    def test_other_source_cannot_fetch_a_linkedin_url_while_reader_is_off(self):
        self.assertFalse(self.source()['on'])
        payload = {'offers': [{'id': '1', 'title': 'Backend Developer', 'company_name': 'Example',
                              'url': fixture.PAGE + '1', 'published_at': '2026-12-01'}]}
        body = '<script id="initial-search-results">' + json.dumps(payload) + '</script>'
        asked = []

        def download(url, *args, **kwargs):
            asked.append(url)
            return '' if url.endswith('/robots.txt') else body

        with patch.object(job_sources, 'download', side_effect=download):
            job_sources.robots_for_day.cache_clear()
            try:
                job_sources.landing({})
            finally:
                job_sources.robots_for_day.cache_clear()
        self.assertFalse([url for url in asked if 'linkedin.com' in url], asked)

    def test_closed_description_and_invalid_or_future_dates_use_shared_cleaning(self):
        self.switch()
        tomorrow = (location_config.local_time() + timedelta(days=2)).date().isoformat()
        site = fixture.Site([fixture.card(1, date='not-a-date') + fixture.card(2, date=tomorrow)],
                            {'1': fixture.job_page('<script>bad()</script><style>bad{}</style><p>Keep &amp; read</p>')})
        self.run_reader(site)
        self.assertEqual(list(self.jobs()), ['1'])
        self.assertEqual(self.jobs()['1']['description'], 'Keep & read')

    def test_exact_classes_duplicate_titles_and_entities(self):
        body = fixture.card(1).replace('base-search-card__title', 'base-search-card__title-link')
        self.assertNotIn('title', linkedin_reader.cards(body)[0])
        body = fixture.card(2, title='Backend &amp; API Developer').replace('</h3>',
            '</h3><h3 class="base-search-card__title">Other title</h3>', 1)
        self.assertEqual(linkedin_reader.cards(body)[0]['title'], 'Backend & API Developer')

    def test_multi_megabyte_descriptions_are_cut_at_the_shared_limit(self):
        self.switch()
        self.run_reader(fixture.Site([fixture.card(1)], {'1': fixture.job_page('<p>' + 'word ' * 500000 + '</p>')}))
        self.assertEqual(len(self.jobs()['1']['description']), 60000)

    def test_restart_keeps_limit_but_a_clock_rollback_does_not_reopen_old_day(self):
        self.switch()
        site = fixture.Site()
        self.run_reader(site)
        self.run_reader(site)
        restarted = job_search.JobRadar(self.radar.path)
        with patch.object(linkedin_reader, 'request', site):
            restarted.run(force=True, evaluate_ai=False)
        self.assertEqual(len(site.asked), 12)
        now = location_config.local_time()
        with patch.object(location_config, 'local_time', return_value=now + timedelta(days=1)):
            self.run_reader(fixture.Site())
        back = fixture.Site()
        self.run_reader(back)
        self.assertEqual(back.asked, [], 'the old day already used its two runs')

    def test_negative_day_count_cannot_allow_more_than_two_runs(self):
        self.switch()
        self.write_state({'day': location_config.local_time().date().isoformat(), 'runs': -1, 'refused': ''})
        sites = [fixture.Site() for _ in range(3)]
        for site in sites:
            self.run_reader(site)
        self.assertFalse(sites[2].asked, [len(site.asked) for site in sites])

    def test_requests_after_midnight_still_respect_the_current_day_budget(self):
        self.switch()
        now = location_config.local_time()
        clock = [now.replace(hour=23, minute=59, second=59)]
        next_day = clock[0] + timedelta(seconds=2)
        total = []
        with patch.object(location_config, 'local_time', side_effect=lambda instant=None: instant or clock[0]):
            for run in range(3):
                site = fixture.Site([''.join(fixture.card(run * 100 + number) for number in range(15))])

                def request(url):
                    clock[0] = next_day  # Midnight passed during the pause before the first request.
                    total.append(url)
                    return site(url)

                self.run_reader(request)
        self.assertLessEqual(len(total), 42, f'{len(total)} requests on one local day')

    def test_a_refusal_after_midnight_blocks_the_day_on_which_it_happened(self):
        self.switch()
        before = location_config.local_time().replace(hour=23, minute=59, second=59)
        clock = [before]

        def request(url):
            clock[0] = before + timedelta(seconds=2)
            raise fixture.answered(429)

        with patch.object(location_config, 'local_time', side_effect=lambda instant=None: instant or clock[0]):
            self.run_reader(request)
            later = fixture.Site()
            self.run_reader(later)
        self.assertEqual(later.asked, [], 'the refusal happened on the current day')

    def test_script_or_style_only_descriptions_are_blank_for_the_wall_count(self):
        self.switch()
        site = fixture.Site([''.join(fixture.card(number) for number in range(1, 5))],
                            {str(number): fixture.job_page('<script>signIn()</script><style>.wall{}</style>')
                             for number in range(1, 5)})
        self.run_reader(site)
        self.assertTrue(self.day_state()['refused'], self.line())
        self.assertEqual(site.page_ids, ['1', '2', '3'])

    def test_a_refusal_does_not_overwrite_a_run_reserved_by_another_process(self):
        self.switch()
        requested = []
        reserved = False

        def request(url):
            nonlocal reserved
            requested.append(url)
            if not reserved:
                reserved = True
                linkedin_reader.start_run(self.radar.connect)  # Another process reserved run two.
                raise fixture.answered(429)
            return fixture.EMPTY

        self.run_reader(request)
        self.assertEqual(self.day_state()['runs'], 2)

    def test_a_run_stops_when_the_local_day_changes(self):
        self.switch()
        now = location_config.local_time().replace(hour=23, minute=59, second=59)
        clock, site = [now], fixture.Site()

        def request(url):
            clock[0] = now + timedelta(seconds=2)
            return site(url)

        with patch.object(location_config, 'local_time', side_effect=lambda instant=None: instant or clock[0]):
            self.run_reader(request)
        self.assertEqual(len(site.asked), 1)

    def test_a_stored_day_after_today_asks_nothing(self):
        self.switch()
        tomorrow = (location_config.local_time() + timedelta(days=1)).date().isoformat()
        self.write_state({'day': tomorrow, 'runs': 0, 'refused': ''})
        site = fixture.Site()
        self.run_reader(site)
        self.assertEqual(site.asked, [])

    def test_switching_off_keeps_what_was_read_and_marks_no_refusal(self):
        self.switch()
        site = fixture.Site([''.join(fixture.card(number) for number in (1, 2))])

        def request(url):
            body = site(url)
            if len(site.asked) == 2:
                self.switch(False)
            return body

        self.run_reader(request)
        self.assertEqual(len(site.asked), 2)
        self.assertEqual(list(self.jobs()), ['1'])
        self.assertEqual(self.day_state()['refused'], '')

    def test_one_radar_lock_rejects_a_second_run_and_other_sources_survive_errors(self):
        self.switch()
        self.radar.lock.acquire()
        try:
            with patch.object(linkedin_reader, 'request') as request:
                self.assertEqual(self.radar.run(force=True, evaluate_ai=False), {'busy': True})
                request.assert_not_called()
        finally:
            self.radar.lock.release()
        self.client.put('/api/sources', json={'off': [source for source in fixture.OTHERS if source != 'Himalayas'],
                                             'opt_in': ['LinkedIn']})
        actual = self.radar.check_source

        def check(source, cache, days):
            if source == 'Himalayas':
                return [dict(title='Backend Developer', company='Other example', location='Berlin',
                             url='https://example.com/job', description='PHP')], [], 'fixture'
            return actual(source, cache, days)

        with patch.object(self.radar, 'check_source', side_effect=check), \
                patch.object(linkedin_reader, 'request', side_effect=RuntimeError('fixture error')):
            result = self.radar.run(force=True, evaluate_ai=False)
        self.assertEqual(result['sources']['Himalayas']['added'], 1)
        self.assertTrue(result['sources']['LinkedIn']['errors'])


if __name__ == '__main__':
    unittest.main()
