"""Task 25 review: source consent and alternate fetch paths, entirely offline."""
import json
import os
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
from next_chapter.jobs import criteria, job_search, job_sources
from next_chapter.web.app import create_app
from test_criteria import vacancy
from test_location import NEEDS_VISA
from test_role import ALEX_ROLE, EMPTY_ROLE, work_as


NAMES = ('Kariyer.net', 'Relocate.me', 'Landing.jobs')
HOSTS = ('www.kariyer.net', 'relocate.me', 'landing.jobs')


class OptInSourcesReviewTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        home = self.root / 'home'
        home.mkdir()
        self.file = self.root / 'criteria.json'
        environment = {'PATH': '/usr/bin:/bin', 'HOME': str(home),
                       'TRACKER_DATABASE': str(self.root / 'tracker.sqlite3'),
                       'TRACKER_CALENDAR': str(self.root / 'calendar.json'),
                       'JOB_CRITERIA_FILE': str(self.file),
                       'JOB_PROVIDERS_FILE': str(self.root / 'providers.json'),
                       'JOB_CAREER_WORKSPACE': str(self.root / 'workspace')}

        def blocked(*args, **kwargs):
            raise AssertionError('review attempted a real network connection')

        for context in (patch.dict(os.environ, environment), patch.object(socket, 'getaddrinfo', blocked),
                        patch.object(socket.socket, 'connect', blocked), patch.object(socket.socket, 'connect_ex', blocked),
                        patch.object(job_search, 'CAREER', self.root / 'workspace')):
            context.start()
            self.addCleanup(context.stop)
        self.app = create_app(environment['TRACKER_DATABASE'], environment['TRACKER_CALENDAR'])
        self.app.state.preparations.career = self.root / 'workspace'
        self.client = TestClient(self.app, base_url='http://localhost', follow_redirects=False)
        accounts = self.client.get('/api/ai/status').json()['accounts']
        self.assertTrue(accounts)
        self.assertTrue(all(account['found'] is False for account in accounts.values()), accounts)
        self.radar = self.app.state.job_radar
        work_as(self)
        self.put('/api/location', NEEDS_VISA)
        self.addCleanup(criteria.use_role, EMPTY_ROLE, None)

    def put(self, path, body, status=200):
        response = self.client.put(path, json=body)
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def switches(self):
        return {row['name']: row['on'] for row in self.client.get('/api/sources').json()['sources']}

    def checked(self, force=True):
        with patch.object(self.radar, 'check_source', return_value=([], [], 'offline')) as check:
            self.radar.run(force=force, evaluate_ai=False)
        return {call.args[0] for call in check.call_args_list}

    def test_fresh_daily_search_and_run_now_exclude_all_three(self):
        self.assertTrue(all(self.switches()[name] is False for name in NAMES))
        self.assertFalse(set(NAMES) & self.checked(force=False))
        self.assertFalse(set(NAMES) & self.checked(force=True))

    def test_run_now_route_uses_the_same_switches(self):
        self.put('/api/sources', {'off': [], 'opt_in': ['Relocate.me']})
        finished, result = threading.Event(), []
        run = self.radar.run

        def offline_run(**kwargs):
            try:
                result.append(run(force=kwargs['force'], evaluate_ai=False))
            finally:
                finished.set()

        with patch.object(self.radar, 'run', side_effect=offline_run), \
                patch.object(self.radar, 'check_source', return_value=([], [], 'offline')):
            response = self.client.post('/api/jobs/search', json={})
            self.assertEqual(response.status_code, 202)
            self.assertTrue(finished.wait(5), 'the in-process search did not finish')
        self.assertEqual(set(result[0]['checked_sources']) & set(NAMES), {'Relocate.me'})

    def test_existing_sources_off_and_old_linkedin_consent_need_no_migration(self):
        saved = criteria.saved()
        for name in NAMES:
            with self.subTest(name=name):
                self.file.write_text(json.dumps(saved | {'sources_off': [name, 'Gone Jobs'], 'sources_on': ['LinkedIn']}))
                self.assertTrue(all(self.switches()[other] is False for other in NAMES))
                self.assertFalse(set(NAMES) & self.checked())

    def test_legacy_sources_on_cannot_supply_new_consent(self):
        # Before Task 25 the criteria editor accepted these names without treating them as consent.
        saved = criteria.saved()
        for name in NAMES:
            with self.subTest(name=name):
                self.file.write_text(json.dumps(saved | {'sources_off': [name], 'sources_on': ['LinkedIn', name]}))
                self.assertNotIn(name, self.checked(), 'an old stored name enabled a newly opt-in source')

    def test_explicit_switches_reset_conflicts_and_unrelated_saves(self):
        for name in NAMES:
            self.put('/api/sources', {'off': [], 'opt_in': [name, name]})
        self.assertTrue(all(self.switches()[name] for name in NAMES))
        for name in NAMES:
            with self.subTest(name=name):
                self.put('/api/sources', {'off': [name], 'opt_in': [name]})
                self.put('/api/sources', {'off': [], 'opt_in': []})
                self.put('/api/jobs/criteria', {'experience_years': 9})
                self.put('/api/role', ALEX_ROLE)
                self.put('/api/location', NEEDS_VISA)
                self.assertEqual(self.client.post('/api/jobs/criteria/reset', json={}).status_code, 200)
                self.assertFalse(self.switches()[name])
                self.assertTrue(all(self.switches()[other] for other in NAMES if other != name))
                self.put('/api/sources', {'off': [], 'opt_in': [name]})

    def test_bad_payloads_are_refused_without_saving(self):
        self.put('/api/sources', {'off': [], 'opt_in': list(NAMES)})
        before = self.file.read_bytes()
        for value in (None, True, 'Landing.jobs', [None], [1], [{}], ['Unknown source']):
            for field in ('off', 'opt_in'):
                with self.subTest(field=field, value=value):
                    self.put('/api/sources', {'off': [], 'opt_in': []} | {field: value}, 400)
                    self.assertEqual(self.file.read_bytes(), before)

    def test_paste_import_setup_and_job_views_never_fetch_these_hosts(self):
        with patch.object(job_sources, 'download', side_effect=AssertionError('unexpected download')) as download, \
                patch.object(self.radar, 'evaluate_manual', return_value=None):
            for number, (name, host) in enumerate(zip(NAMES, HOSTS)):
                url = f'https://{host}/jobs/review-{number}'
                pasted = self.client.post('/api/jobs/manual', json={'url': url, 'title': 'Backend Developer',
                    'company': 'Example', 'location': 'Berlin, Germany', 'description': 'Build Python services.'})
                self.assertEqual(pasted.status_code, 201, pasted.text)
                imported = self.client.post('/api/jobs/import', json={'source': name, 'jobs': [vacancy(url=url + '-import')]})
                self.assertEqual(imported.status_code, 200, imported.text)
            for route in ('/api/jobs', '/api/jobs/today', '/api/jobs/status', '/api/sources', '/api/setup'):
                self.assertEqual(self.client.get(route).status_code, 200)
            download.assert_not_called()
        self.assertTrue(all(self.switches()[name] is False for name in NAMES))

    def test_an_enabled_landing_listing_cannot_fetch_other_sources_while_off(self):
        others = [source for source in job_search.SOURCES if source != 'Landing.jobs']
        self.put('/api/sources', {'off': others, 'opt_in': ['Landing.jobs']})
        for name, host in zip(NAMES[:2], HOSTS[:2]):
            with self.subTest(name=name):
                target = f'https://{host}/jobs/backend-1'
                payload = {'offers': [{'id': '1', 'title': 'Backend Developer', 'company_name': 'Example',
                                      'url': target, 'published_at': '2026-01-01'}]}
                body = '<script id="initial-search-results">' + json.dumps(payload) + '</script>'
                asked = []

                def download(url, *args, **kwargs):
                    asked.append(url)
                    return body if url == 'https://landing.jobs/jobs' else ''

                job_sources.robots_for_day.cache_clear()
                try:
                    with patch.object(job_sources, 'download', side_effect=download):
                        self.radar.run(force=True, evaluate_ai=False)
                finally:
                    job_sources.robots_for_day.cache_clear()
                self.assertFalse(self.switches()[name])
                self.assertEqual([url for url in asked if urlsplit(url).hostname == host], [], asked)

    def test_notice_page_limits_match_the_collectors(self):
        self.put('/api/sources', {'off': [], 'opt_in': list(NAMES)})
        kariyer = 0

        def listing(url):
            nonlocal kariyer
            if 'kariyer.net' in url:
                kariyer += 1
                return ''.join(f'<div data-test="ad-card" positionName="Backend Developer">'
                    f'<a data-test="ad-card-item" href="/is-ilani/job-{kariyer}-{i}"></a></div>' for i in range(4))
            if 'relocate.me' in url:
                return ''.join(f'<a href="/germany/berlin/example/backend-developer-{i}">Job</a>' for i in range(10))
            payload = {'offers': [dict(id=i, title='Backend Developer', company_name='Example',
                url=f'https://landing.jobs/jobs/{i}', published_at='2026-01-01') for i in range(12)]}
            return '<script id="initial-search-results">' + json.dumps(payload) + '</script>'

        def detail(body, url):
            return [vacancy(url=url)]

        for name, limit in zip(NAMES, (8, 4, 8)):
            with self.subTest(name=name), patch.object(job_sources, 'fetch', side_effect=listing) as fetch, \
                    patch.object(criteria, 'queries_for', return_value=[f'query-{i}' for i in range(6)]), \
                    patch.object(job_sources, 'schema_jobs', side_effect=detail), \
                    patch.object(job_sources, 'kariyer_detail', side_effect=detail):
                job_sources.collect(name, {})
                search_count = 4 if name == 'Kariyer.net' else 1
                self.assertEqual(fetch.call_count, search_count + limit)
