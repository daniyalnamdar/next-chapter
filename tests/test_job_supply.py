from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient
from next_chapter.web.app import create_app
from next_chapter.jobs import criteria
from next_chapter.jobs.job_search import JobRadar, SOURCES, evaluate, normalize
from next_chapter.jobs.job_supply import parse_ats, parse_remote, remote_scope, watchlist
from test_location import NEEDS_VISA, live_as
from test_role import work_as


DESCRIPTION = (
    'PHP and Symfony backend development. Build REST APIs with PostgreSQL, Docker, AWS, RabbitMQ and PHPUnit. '
    'Develop data models and maintain reliable application deployments. Collaborate with product partners '
    'to build durable software. Support testing and operations and maintain clear technical documentation. '
)


class JobSupplyTests(unittest.TestCase):
    def setUp(self):
        live_as(self, NEEDS_VISA)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = create_app(database=Path(folder.name)/'tracker.sqlite3')
        work_as(self)
        self.radar = self.app.state.job_radar
        self.client = TestClient(self.app, base_url='http://localhost', follow_redirects=False)
        self.instant = datetime.now(timezone.utc)

    def vacancy(self, name='PHP Engineer', location='Berlin, Germany', days=1, **fields):
        return dict(title=name,company='Example',url='https://example.com/'+name.replace(' ','-'),
                    location=location,description=DESCRIPTION,date=(self.instant-timedelta(days=days)).isoformat()) | fields

    def test_extended_windows_apply_after_gating_and_respect_config(self):
        rows = [
            self.vacancy('PHP Pending', days=8),
            self.vacancy('PHP Recent Pending', days=6),
            self.vacancy('PHP Supported', days=29, description=DESCRIPTION+'We offer visa sponsorship.'),
            self.vacancy('PHP Turkey', location='Izmir',days=29),
            self.vacancy('PHP Old Turkey', location='Izmir',days=31),
            self.vacancy('PHP Remote', location='Berlin', days=29, work_mode='remote',remote_scope='remote'),
        ]
        self.radar.ingest(rows,'test', self.instant)
        self.assertEqual({job['title'] for job in self.radar.jobs()},{'PHP Recent Pending','PHP Supported','PHP Turkey','PHP Remote'})
        recent = next(job for job in self.radar.jobs() if job['title']=='PHP Recent Pending')
        rules=criteria.load() | {'freshness_days':{'check_first':5,'eligible':25}}
        self.assertFalse(self.radar.fresh(recent, self.instant, rules=rules))
        with self.assertRaises(ValueError):
            criteria.validate({'freshness_days':{'check_first':20,'eligible':10}})

    def test_himalayas_location_time_zone_and_expiry(self):
        def fixture(locations, zones=None, expire=3):
            return dict(title='PHP Developer',companyName='Fixture',description=DESCRIPTION,
                        applicationLink='https://himalayas.app/example?utm_source=api',locationRestrictions=locations,
                        timezoneRestrictions=zones, pubDate=int(self.instant.timestamp()),
                        expiryDate=int((self.instant+timedelta(days=expire)).timestamp()))
        payload={'jobs':[fixture(['Turkey']),fixture([]),fixture(['US']),fixture(['EU']),
                         fixture(['EMEA'],[-5]),fixture(['Turkey'],expire=-1)]}
        rows=parse_remote('Himalayas',payload)
        self.assertEqual([row['remote_scope'] for row in rows],['remote','remote','blocked','blocked','blocked','remote'])
        self.assertTrue(rows[0]['date_approximate'])
        job=normalize(rows[-1],'Himalayas')
        job.update(evaluate(job))
        self.assertEqual(job['application_url'],'https://himalayas.app/example?utm_source=api')
        self.assertFalse(self.radar.fresh(job,self.instant))

    def test_remoteok_metadata_location_and_unspecified(self):
        row=dict(position='PHP Developer',company='Fixture',url='https://remoteok.com/job/1',
                 description=DESCRIPTION,date=self.instant.isoformat())
        rows=parse_remote('Remote OK',[{'legal':'metadata'},*(row | {'location':location}
            for location in ('Worldwide','EMEA','Türkiye','US Only','EU Only','Europe',''))])
        self.assertEqual([evaluate(normalize(job,'Remote OK'))['eligibility_tag'] for job in rows],
                         ['remote','remote','remote','blocked','blocked','check_first','check_first'])
        conflict=row | {'location':'Worldwide','description':'Remote within the EU only.'}
        self.assertFalse(evaluate(normalize(parse_remote('Remote OK',[conflict])[0],'Remote OK'))['eligible'])

    def test_sponsorship_refusal_and_application_question_are_not_offers(self):
        criteria.save({'location': NEEDS_VISA | {'look_in': ['EUROPE', 'US']}})
        us=self.vacancy(location='United States',description='TN Visa. No Visa Transfer or Sponsorship Available.')
        uk=self.vacancy(location='United Kingdom',description='Whether you will require visa sponsorship now or in the future.')
        self.assertEqual(evaluate(normalize(us | {'description':'No Visa Transfer or Sponsorship Available.'},'test'))['eligibility_tag'],'blocked')
        # "TN Visa." refuses nothing, so the user reads it.
        self.assertEqual(evaluate(normalize(us,'test'))['eligibility_tag'],'check_first')
        self.assertEqual(evaluate(normalize(uk,'test'))['eligibility_tag'],'check_first')

    def test_remote_scope_explicit_exclusions_unknowns_and_zones(self):
        cases={
            'Europe only':'check_first', 'Europe & Middle East':'check_first', 'Middle East':'check_first',
            'MENA':'check_first', 'Asia':'check_first', 'EU timezones':'check_first',
            'Worldwide except US':'remote', 'Worldwide except Turkey':'blocked',
            'UTC+3':'remote', 'GMT+3':'remote', 'CET +/- 3 hours':'remote',
            'UTC+1 to UTC+4':'remote', 'UTC-8 to UTC-5':'blocked', 'UTC+1':'check_first',
            'GMT+5':'check_first', 'GMT+6':'blocked', 'UTC+99':'check_first',
            'US-only':'blocked', 'Americas':'blocked', 'LATAM':'blocked',
            'North America':'blocked', 'UK-only':'blocked', 'EU':'blocked',
            'European Union':'blocked', 'APAC':'blocked',
        }
        for label, expected in cases.items():
            with self.subTest(label=label):
                self.assertEqual(remote_scope([label]),expected)
        self.assertEqual(remote_scope(['Germany','France']), 'blocked')
        self.assertEqual(remote_scope(['Germany','Türkiye']), 'remote')
        self.assertEqual(remote_scope(['Germany','Unclear territory']), 'check_first')
        row={'location':'CET +/- 3 hours','position':'PHP Engineer','company':'Example'}
        self.assertEqual(parse_remote('Remote OK',[row])[0]['remote_scope'],'remote')
        row['location']='Europe only'
        self.assertEqual(evaluate(normalize(parse_remote('Remote OK',[row])[0] | {'url':'https://example.com/1'},'Remote OK'))['eligibility_tag'],'check_first')

    def test_himalayas_zone_distance_rule_keeps_close_offsets_for_review(self):
        jobs=[{'locationRestrictions':[],'timezoneRestrictions':offsets} for offsets in ([3], [1,2], [-8,-5], [1,5], [None])]
        self.assertEqual([job['remote_scope'] for job in parse_remote('Himalayas',{'jobs':jobs})],
                         ['remote','check_first','blocked','check_first','check_first'])
        close=jobs[1] | {'title':'PHP Engineer','companyName':'Example','applicationLink':'https://example.com/job',
                         'description':'Fully remote worldwide.'}
        row=parse_remote('Himalayas',{'jobs':[close]})[0]
        self.assertEqual(evaluate(normalize(row,'Himalayas'))['eligibility_tag'],'check_first')

    def test_ats_parsers_choose_first_publication_and_flag_updated(self):
        recent=self.instant.isoformat()
        published=(self.instant-timedelta(days=5)).isoformat()
        common=dict(title='PHP Backend', absolute_url='https://example.com/1', content=DESCRIPTION,
                    location={'name':'Ankara'},updated_at=recent)
        gh=parse_ats('greenhouse','Fixture',{'jobs':[common,common | {'first_published':published}]})
        self.assertEqual([(row['date'],row['date_approximate']) for row in gh],[(recent,True),(published,False)])
        lever=parse_ats('lever','Fixture',[dict(text='PHP Backend',hostedUrl='https://example.com/2',
                      descriptionPlain=DESCRIPTION,createdAt=int(self.instant.timestamp()*1000),workplaceType='remote',
                      categories={'location':'Istanbul'}, country='TR')])[0]
        self.assertFalse(lever['date_approximate'])
        self.assertEqual((lever['countries'],lever['work_mode']),(['TR'],'remote'))
        ashby=parse_ats('ashby','Fixture',{'jobs':[dict(title='PHP Backend',jobUrl='https://example.com/3',
                       location='Ankara',descriptionPlain=DESCRIPTION,publishedAt=published,isRemote=True)]})[0]
        self.assertEqual(ashby['date'],published)

    def test_duplicate_merges_source_aliases_and_preserves_exact_date(self):
        first=self.vacancy('PHP Engineer',url='https://example.com/a',work_mode='remote')
        self.radar.ingest([first],'Freehire')
        original=self.radar.jobs()[0]
        self.client.patch('/api/jobs/'+str(original['id']), json={'disposition':'saved'})
        copy=first | {'company':'Example by Agency','title':'PHP  Engineer','url':'https://example.com/b',
                      'description':DESCRIPTION+'Published via Agency.','date_approximate':True}
        self.radar.ingest([copy],'Remote OK')
        job=self.radar.jobs()[0]
        self.assertEqual(len(self.radar.jobs()),1)
        self.assertEqual((job['id'],job['disposition'],job['published_at']),(original['id'],'saved',original['published_at']))
        self.assertNotIn('date_approximate',job)
        self.assertCountEqual(job['sources'],['Freehire','Remote OK'])
        for city,url in [('Paris','c'),('Berlin','d')]:
            self.radar.ingest([first | {'location':city, 'work_mode':'onsite','url':'https://example.com/'+url}], 'Board')
        self.assertEqual(len(self.radar.jobs()),3)

    def test_linkedin_links_are_manual_and_manual_paste_uses_existing_gates(self):
        links=self.client.get('/api/jobs/linkedin-searches').json()
        self.assertEqual({row['group'] for row in links},{'P1','P2','P3'})
        self.assertIn('LinkedIn',SOURCES)  # A source now, off until switched on. The links below stay manual.
        self.assertTrue(any(row['keywords']=='Symfony Backend Developer' and row['location']=='Turkey' for row in links))
        remote=next(row for row in links if row['work_mode']=='remote')
        self.assertEqual(parse_qs(urlsplit(remote['url']).query)['f_WT'],['2'])
        for link in links:
            params=parse_qs(urlsplit(link['url']).query)
            self.assertEqual((params['f_TPR'],params['sortBy']),(['r604800'],['DD']))
        with patch('next_chapter.jobs.job_search.threading') as threads:
            thread = threads.Thread
            ran = threading.Event()
            threading.Thread(target=ran.set).start()  # another caller, as the web server is
            self.assertTrue(ran.wait(5))
            response=self.client.post('/api/jobs/manual',json={
                'url':'https://www.linkedin.com/jobs/view/1234?trk=feed',
                'description':'Title: PHP Engineer\nCompany: Example\nLocation: Izmir\n'+DESCRIPTION,
            })
            self.assertEqual(response.status_code,201)
            self.assertTrue(response.json()['queued'])
            self.assertEqual(response.json()['job']['disposition'],'saved')
            self.assertEqual(response.json()['job']['id'],response.json()['id'])
            job=self.client.get('/api/jobs').json()[0]
            self.assertEqual((job['source'],job['date_basis']),('Manual','captured'))
            thread.return_value.start.assert_called_once()
            queued = thread.call_args.kwargs
        grade={job['id']:dict(score=90,reason='Verified PHP match',gaps=[],eligibility_note='Ankara')}
        with patch.object(self.radar,'evaluation_revision',return_value=('Verified PHP experience','fixture')), \
                patch('next_chapter.jobs.job_search.evaluate_with_claude',return_value=grade):
            queued['target'](*queued['args'])
            self.assertEqual(self.client.get('/api/jobs/today').json()[0]['id'],job['id'])
            self.assertEqual(self.client.get(f"/api/jobs/{job['id']}/preparation").status_code,200)
        self.assertEqual(self.client.post('/api/jobs/manual',json={'url':'https://example.com','description':'Role missing title'}).status_code,400)

    def test_watchlist_uses_one_read_per_board_and_reports_failures(self):
        rules=criteria.load() | {'company_watchlist':[['One','greenhouse','one'],['Two','lever','two']]}
        def public_read(url):
            if '/one/' in url:
                return '{"jobs":[]}'
            raise OSError('offline')
        with patch('next_chapter.jobs.job_supply.criteria.current',return_value=rules), patch('next_chapter.jobs.job_supply.fetch',side_effect=public_read) as fetch:
            rows, errors, detail=watchlist()
        self.assertEqual(fetch.call_count,2)
        self.assertEqual(rows,[])
        self.assertEqual(len(errors),1)
        self.assertIn('1/2',detail)
