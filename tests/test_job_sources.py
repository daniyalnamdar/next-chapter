import json
import tempfile
import unittest
from unittest.mock import patch

from next_chapter.jobs import criteria
from next_chapter.jobs.job_search import JobRadar, SOURCES, evaluate, normalize
from test_location import NEEDS_VISA, live_as
from test_role import work_as
from next_chapter.jobs.job_sources import schema_jobs, kariyer_detail, kariyer_candidates, recent, details, landing, freehire, wad_detail, arbeitnow, require_public


class SourceTests(unittest.TestCase):
    def setUp(self):
        live_as(self, NEEDS_VISA)
        work_as(self)

    def test_schema_location_description_and_publication(self):
        node={'@type':'JobPosting','title':'PHP Engineer','hiringOrganization':{'name':'Acme'},
            'jobLocation':[{'address':{'addressLocality':'Berlin','addressCountry':'DE'}}],
            'description':'<p>Symfony PHP</p>','datePosted':'2026-09-30','jobLocationType':'TELECOMMUTE'}
        body='<script type="application/ld+json">'+json.dumps({'@graph':[node]})+'</script>'
        row=schema_jobs(body,'https://example.com/jobs/1')[0]
        self.assertEqual(row['countries'],['DE']);self.assertEqual(row['date'],'2026-09-30')
        self.assertEqual(row['work_mode'],'remote');self.assertIn('Symfony',row['description'])

    def test_invalid_structured_data_not_vacancy(self):
        self.assertEqual(schema_jobs('<script type="application/ld+json">{bad}</script>','https://example.com'),[])
        self.assertEqual(schema_jobs('<script type="application/ld+json">{"@type":"BreadcrumbList"}</script>','https://example.com'),[])

    def test_kariyer_public_date_not_modified_date(self):
        body='<div lastpublishdate="10.09.2026"></div><div data-test="job-title">PHP Engineer</div><a data-test="company-name">Acme</a><script>qualifications:"Symfony PHP"</script>'
        row=kariyer_detail(body,'https://www.kariyer.net/is-ilani/test-1')[0]
        self.assertEqual(row['date'],'2026-09-10');self.assertEqual(row['title'],'PHP Engineer')
        self.assertEqual(row['company'],'Acme');self.assertEqual(row['description'],'Symfony PHP')

    def test_unknown_date_retained_old_and_future_filtered(self):
        self.assertEqual(recent([{'date':'2020-01-01'},{'date':''},{'date':'2099-01-01'}],7),[{'date':''}])

    def test_description_cache_avoids_detail_requests(self):
        with patch('next_chapter.jobs.job_sources.fetch') as fetch:
            rows,errors=details(['https://example.com'],schema_jobs,{'https://example.com':{'description':'PHP'}})
        fetch.assert_not_called();self.assertEqual(rows[0]['description'],'PHP');self.assertEqual(errors,[])

    def test_detail_failure_reported_not_zero_matches(self):
        with patch('next_chapter.jobs.job_sources.fetch',side_effect=RuntimeError('HTTP 403')):
            rows,errors=details(['https://example.com'],schema_jobs,{})
        self.assertEqual(rows,[]);self.assertIn('403',errors[0])

    def test_landing_fields(self):
        offer={'id':1,'title':'Symfony Developer','company_name':'Acme','url':'https://landing.jobs/at/acme/php',
            'published_at':'2026-09-30','country_code':'PT','location':'Lisbon','full_remote':True,'skills':[{'name':'PHP'}]}
        body='<script id="initial-search-results" type="application/json">'+json.dumps({'offers':[offer]})+'</script>'
        with patch('next_chapter.jobs.job_sources.fetch',return_value=body):rows,errors,_=landing({offer['url']:{'description':'Symfony PHP'}})
        self.assertEqual(rows[0]['work_mode'],'remote');self.assertEqual(rows[0]['countries'],['PT'])

    def test_source_failure_isolated_and_all_enabled(self):
        with tempfile.TemporaryDirectory() as folder:
            radar=JobRadar(folder+'/test.sqlite3')
            def check(source,cache,days):
                if source=='freehire':raise RuntimeError('Blocked')
                return [],[],'bounded'
            with patch.object(radar,'check_source',side_effect=check):result=radar.run()
            self.assertEqual(set(result['checked_sources']),set(SOURCES)-{'Kariyer.net','Relocate.me','Landing.jobs','LinkedIn'})  # Off until switched on.
            with radar.connect() as conn:
                health={r['source']:r['status'] for r in conn.execute('SELECT * FROM job_source_health')}
            self.assertEqual(health['freehire'],'blocked');self.assertEqual(health['Arbeitnow'],'ok')
            self.assertFalse(radar.daily_due(startup=True))

    def test_robots_disallow_overrides_general_allow(self):
        robots='User-agent: *\nAllow: /\nDisallow: /data.js\nDisallow: /jobs-guest/\n'
        with patch('next_chapter.jobs.job_sources.download',return_value=robots):
            require_public('https://robots-fixture.example/jobs')
            for path in ('/data.js', '/jobs-guest/jobs/api/jobPosting/123'):
                with self.assertRaisesRegex(ValueError, 'robots.txt'):
                    require_public('https://robots-fixture.example' + path)

    def test_freehire_public_fallback_and_remote_country_conflict(self):
        row={'title':'PHP Engineer','company':'Acme','public_slug':'php-acme-123','url':'',
             'posted_at':'2026-12-04T10:00:00Z','location':'Europe','countries':['de','pl'],'work_mode':'remote',
             'description':'PHP and Symfony. Fully remote worldwide.'}
        rules=criteria.load() | {'search_queries':{'p1':{'freehire':[['PHP','eu']]}}}
        with patch('next_chapter.jobs.job_sources.fetch',return_value=json.dumps({'data':[row]})), patch('next_chapter.jobs.job_sources.criteria_config.current',return_value=rules):
            rows,errors,_=freehire(7)
        self.assertFalse(errors)
        self.assertEqual(rows[0]['url'],'https://freehire.me/jobs/php-acme-123')
        self.assertEqual(evaluate(normalize(rows[0], 'freehire'))['eligibility_tag'],'check_first')

    def test_arbeitnow_sponsorship_and_published_date(self):
        row={'slug':'php-1','company_name':'Acme','title':'PHP Engineer','description':'Symfony and PHP.',
             'created_at':1796479200,'url':'https://www.arbeitnow.com/jobs/php-1','location':'Dresden'}
        with patch('next_chapter.jobs.job_sources.fetch',return_value=json.dumps({'data':[row]})) as fetch:
            rows,_,_=arbeitnow()
        self.assertIn('visa_sponsorship=true',fetch.call_args.args[0])
        self.assertTrue(rows[0]['date'])
        self.assertEqual(evaluate(normalize(rows[0], 'Arbeitnow'))['eligibility_tag'],'sponsorship')

    def test_kariyer_prioritizes_recent_listing_cards(self):
        old='<div data-test="ad-card" time="8 gün" positionName="PHP Geliştirici"><a data-test="ad-card-item" href="/is-ilani/old"></a></div>'
        fresh='<div data-test="ad-card" time="2 gün" positionName="Backend Geliştirici"><a data-test="ad-card-item" href="/is-ilani/fresh"></a></div>'
        self.assertEqual(kariyer_candidates(old+fresh,'https://www.kariyer.net'),['https://www.kariyer.net/is-ilani/fresh'])

    def test_wad_public_markdown_date_and_description(self):
        body='# PHP Developer\n- **Published:** November 30, 2026\n\n## About the Role\n\nSymfony and PHP.'
        row=wad_detail(body,'https://www.wearedevelopers.com/jobs/php')[0]
        self.assertEqual(row['date'],'2026-11-30')
        self.assertEqual(row['description'],'Symfony and PHP.')


if __name__=='__main__':unittest.main()
