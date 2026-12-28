import json
import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from fastapi.testclient import TestClient
from next_chapter.web.app import create_app
from next_chapter.jobs.job_search import evaluate, normalize
from test_location import NEEDS_VISA, live_as
from test_role import work_as


def vacancy(**overrides):
    return dict(title='Symfony Backend Developer',company='Test company',url='https://example.com/jobs/1',location='Berlin, Germany',countries=['DE'],work_mode='hybrid',date=datetime.now(timezone.utc).isoformat(),description='Symfony PHP API Platform REST MySQL PostgreSQL Redis RabbitMQ AWS Docker PHPUnit CI/CD',**overrides)


class JobSearchTests(unittest.TestCase):
    def setUp(self):
        live_as(self, NEEDS_VISA)
        self.folder = tempfile.TemporaryDirectory()
        self.app = create_app(database=self.folder.name+'/tracker.sqlite3',calendar_path=self.folder.name+'/calendar.json')
        work_as(self)
        self.client = TestClient(self.app, base_url='http://localhost', follow_redirects=False)
        self.radar = self.app.state.job_radar

    def tearDown(self):
        self.radar.stop.set()
        if self.radar.thread:
            self.radar.thread.join(timeout=1)
        self.folder.cleanup()

    def test_location_rules(self):
        for location,country,mode,eligible in [('Izmir','TR','onsite',True),('Istanbul','TR','hybrid',True),('Ankara','TR','hybrid',False),('Ankara','TR','remote',True),('Berlin','DE','onsite',True),('New York','US','remote',False),('Remote','','remote',False)]:
            job = vacancy();job.update(location=location,countries=[country] if country else [],work_mode=mode)
            self.assertEqual(evaluate(normalize(job,'test'))['eligible'],eligible,location)

    def test_deduplication_and_repost_age(self):
        job = vacancy();job['date']='2026-01-01'
        self.radar.ingest([job],'first')
        job.update(url='https://other.example/123',date='2026-09-30')
        result = self.radar.ingest([job],'second')
        self.assertEqual(result['added'],0)
        rows = self.radar.jobs();self.assertEqual(len(rows),1)
        self.assertTrue(rows[0]['published_at'].startswith('2026-01-01'))
        self.assertEqual(rows[0]['sources'],['first','second'])

    def test_unknown_date_not_fresh(self):
        job=vacancy();job['date']=''
        self.radar.ingest([job],'test')
        self.assertFalse(self.radar.fresh(self.radar.jobs()[0]))
        self.assertTrue(self.radar.jobs()[0]['first_seen'])

    def test_no_description_score_capped(self):
        job=vacancy();job['description']=''
        self.assertLessEqual(evaluate(normalize(job,'test'))['score'],59)

    def test_missing_stack_and_eligibility_visible(self):
        job=vacancy();job.update(description='Laravel, fluent German required. Must have right to work. No sponsorship.')
        result=evaluate(normalize(job,'test'))
        self.assertTrue(any('Laravel' in s for s in result['gaps']))
        self.assertTrue(result['warnings'])

    def test_discovery_does_not_create_application(self):
        response=self.client.post('/api/jobs/import',json={'source':'test','jobs':[vacancy()]})
        self.assertEqual(response.status_code,200)
        self.assertEqual(self.client.get('/api/applications').json(),[])
        job=self.radar.jobs()[0]
        self.client.patch('/api/jobs/'+str(job['id']),json={'disposition':'saved'})
        self.assertEqual(self.client.get('/api/applications').json(),[])

    def test_confirm_application_once(self):
        self.radar.ingest([vacancy()],'test');job=self.radar.jobs()[0]
        for _ in range(2):
            response=self.client.post('/api/jobs/'+str(job['id'])+'/applied',json={'date_applied':datetime.now(timezone.utc).date().isoformat()})
            self.assertEqual(response.status_code,200)
        self.assertEqual(len(self.client.get('/api/applications').json()),1)

    def test_invalid_import_and_settings(self):
        job=vacancy();job['url']='javascript:alert(1)'
        self.assertEqual(self.radar.ingest([job],'test')['invalid'],1)
        self.assertEqual(self.client.put('/api/jobs/settings',json={'interval_minutes':1}).status_code,400)
        self.assertEqual(self.client.put('/api/jobs/settings',json={'enabled':'yes'}).status_code,400)

    def test_notifications_removed_from_api(self):
        self.radar.ingest([vacancy()],'test')
        self.assertNotIn('telegram_configured', self.client.get('/api/jobs/status').json())
        self.assertNotIn('alert_sent', self.client.get('/api/jobs').json()[0])
        self.assertNotIn('immediate_score', self.radar.settings())

    def test_health_reports_failures(self):
        self.client.put('/api/sources',json={'off':[],'opt_in':['Kariyer.net']})
        with patch.object(self.radar,'check_source',side_effect=RuntimeError('source unavailable')):
            result=self.radar.run()
        self.assertTrue(result['errors'])
        sources=self.client.get('/api/jobs/status').json()['sources']
        self.assertEqual(sources[0]['status'],'blocked')
        self.assertTrue(all(s['enabled'] for s in sources if s['source'] not in ('AI evaluation','LinkedIn','Relocate.me','Landing.jobs')))  # Off until switched on.
        self.assertEqual(next(s for s in sources if s['source']=='Kariyer.net')['status'],'blocked')

    def test_closed_job_does_not_alert(self):
        job=vacancy();job['active']=False
        self.radar.ingest([job],'test')
        self.assertFalse(self.radar.jobs()[0]['eligible'])

    def test_cross_origin_mutation_rejected(self):
        response=self.client.post('/api/jobs/import',json={'jobs':[]},headers={'Origin':'https://other.example'})
        self.assertEqual(response.status_code,403)

    def test_settings_and_inbox_persist(self):
        self.radar.ingest([vacancy()],'test')
        self.client.put('/api/jobs/settings',json={'max_age_days':3})
        from next_chapter.jobs.job_search import JobRadar
        reopened=JobRadar(self.radar.path)
        self.assertEqual(len(reopened.jobs()),1)
        self.assertEqual(reopened.settings()['max_age_days'],3)


if __name__=='__main__':
    unittest.main()
