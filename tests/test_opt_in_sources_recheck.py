"""Task 25 fix review: save order, host disguises and redirects, offline."""
import itertools
import json
import unittest
from unittest.mock import patch
from urllib.request import Request

import test_opt_in_sources_review as fixture
from next_chapter.jobs import criteria, job_sources


class FixReviewTests(unittest.TestCase):
    setUp = fixture.OptInSourcesReviewTests.setUp
    put = fixture.OptInSourcesReviewTests.put
    switches = fixture.OptInSourcesReviewTests.switches

    def test_unrelated_switch_save_orders_never_revive_stored_conflicts(self):
        names = [*fixture.NAMES, 'LinkedIn']
        saved = criteria.saved()
        actions = [{'off': []}, {'off': ['Remote OK']}, {'off': [], 'opt_in': []}]
        for order in itertools.permutations(actions):
            self.file.write_text(json.dumps(saved | {'sources_off': names, 'sources_on': names}))
            for body in order:
                self.put('/api/sources', body)
                self.assertTrue(all(not self.switches()[name] for name in names))
            for name in names:
                self.put('/api/sources', {'off': [], 'opt_in': [name]})
                self.assertTrue(self.switches()[name])
                self.assertTrue(all(not self.switches()[other] for other in names if other != name))
                self.put('/api/sources', {'off': [name]})

    def test_landing_disguised_hosts_and_external_offers_kept(self):
        urls = ['https://LANDING.JOBS/jobs/1', 'https://landing.jobs./jobs/2',
                'https://jobs.landing.jobs/jobs/3', 'https://landing.jobs.example.com/jobs/4',
                'https://landing.jobs' + '@' + 'relocate.me/jobs/5', 'https://relocate.me/jobs/6']
        offers = [dict(id=i, title='Backend Developer', company_name='Example', url=url,
                       published_at='2026-01-01') for i, url in enumerate(urls)]
        listing = '<script id="initial-search-results">' + json.dumps({'offers': offers}) + '</script>'
        asked = []

        def fetch(url):
            asked.append(url)
            return listing if url == 'https://landing.jobs/jobs' else ''

        with patch.object(job_sources, 'fetch', side_effect=fetch):
            rows, errors, _ = job_sources.landing({})
        self.assertEqual(asked, ['https://landing.jobs/jobs', *urls[:3]])
        self.assertEqual([row['url'] for row in rows], urls)
        self.assertTrue(all(not row['description'] for row in rows))
        self.assertEqual(errors, [])

    def test_landing_redirect_to_another_host_stops_before_following(self):
        handler = job_sources.PublicRedirect()
        for target in ('https://relocate.me/jobs/1', 'https://landing.jobs.example.com/jobs/1',
                       'https://www.kariyer.net/is-ilani/1'):
            with self.subTest(target=target), patch.object(job_sources, 'require_public') as public:
                with self.assertRaisesRegex(ValueError, 'Cross-site redirect'):
                    handler.redirect_request(Request('https://landing.jobs/jobs/1'), None, 302, 'Found', {}, target)
                public.assert_not_called()
