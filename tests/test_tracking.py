import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from next_chapter.web.app import create_app


class TrackingTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.calendar = self.root / 'calendar-data.json'
        self.app = create_app(self.root / 'data' / 'tracker.sqlite3', calendar_path=self.calendar)
        self.client = TestClient(self.app, base_url='http://localhost', follow_redirects=False)
        worker=patch.object(self.app.state.preparations,'start_thread')
        worker.start()
        self.addCleanup(worker.stop)
        self.today = date.today().isoformat()
        self.event = dict(id='gym-1', title='Gym', start=self.today+'T09:00:00', end=self.today+'T10:00:00', description='')

    def tearDown(self):
        self.temp.cleanup()

    def sync(self, events):
        self.calendar.write_text(json.dumps(events))
        return self.client.post('/api/calendar/refresh', json={})

    def test_task_completion_survives_calendar_edits_and_reload(self):
        task = self.sync([self.event]).json()['tasks'][0]
        result = self.client.patch('/api/tasks/'+task['key'], json={'done':True})
        self.client.put('/api/daily-notes/'+self.today, json={'text':'Did legs'})
        self.assertEqual(result.status_code, 200)
        moved = self.event | dict(title='Gym — strength', start=self.today+'T15:00:00', end=self.today+'T16:00:00')
        task = self.sync([moved]).json()['tasks'][0]
        self.assertTrue(task['done'])
        self.assertEqual(self.client.get('/api/daily-notes/'+self.today).json()['text'], 'Did legs')
        self.assertEqual(task['title'], 'Gym — strength')
        fresh = TestClient(create_app(self.root / 'data' / 'tracker.sqlite3', calendar_path=self.calendar), base_url='http://localhost', follow_redirects=False)
        self.assertTrue(fresh.get('/api/tasks').json()['tasks'][0]['done'])
        self.assertEqual(json.loads(self.calendar.read_text()), [moved])

    def test_removal_and_missing_file_preserve_history(self):
        yesterday = (date.today()-timedelta(days=1)).isoformat()
        old = self.event | dict(id='old', start=yesterday+'T09:00:00', end=yesterday+'T10:00:00')
        self.sync([old, self.event])
        self.calendar.unlink()
        self.assertTrue(self.client.post('/api/calendar/refresh', json={}).json()['warning'])
        self.assertEqual(len(self.client.get('/api/tasks').json()['tasks']), 1)
        self.sync([])
        self.assertEqual(self.client.get('/api/tasks').json()['tasks'], [])
        self.assertEqual(len(self.client.get('/api/tasks?date='+yesterday).json()['tasks']), 1)

    def test_fallback_preserves_same_title_when_time_changes(self):
        event = {k:v for k,v in self.event.items() if k!='id'}
        task = self.sync([event]).json()['tasks'][0]
        self.client.patch('/api/tasks/'+task['key'], json={'done':True})
        changed = self.sync([event | dict(start=self.today+'T11:00:00', end=self.today+'T12:00:00')]).json()['tasks'][0]
        self.assertTrue(changed['done'])

    def test_malformed_calendar_does_not_clear_tasks(self):
        self.sync([self.event])
        response = self.sync([self.event | dict(start='invalid')])
        self.assertTrue(response.json()['warning'])
        self.assertEqual(len(response.json()['tasks']), 1)
        self.assertEqual(self.client.patch('/api/tasks/missing',json={'done':True}).status_code,404)

    def test_weekly_report_uses_all_sources(self):
        application = self.client.post('/api/applications',json=dict(company='Acme',role='Engineer',date_applied=self.today,status='Interview')).json()
        records = [dict(kind='networking',name='A recruiter',date=self.today,platform='LinkedIn',note='Hello'),
                   dict(kind='interview',application_id=application['id'],name='Technical',date=self.today,notes='Team',reflection='Good'),
                   dict(kind='leetcode',name='Two Sum',topic='Arrays',difficulty='Easy',date=self.today,needs_review=True),
                   dict(kind='system_design',name='Caching',date=self.today,confidence=3,notes='LRU')]
        for row in records:
            self.assertEqual(self.client.post('/api/activities',json=row).status_code,201)
        task=self.sync([self.event]).json()['tasks'][0]
        self.client.patch('/api/tasks/'+task['key'],json={'done':True})
        report=self.client.get('/api/reports/weekly').json()
        for name in ['applications','networking','interviews','leetcode','system_design','gym_done','gym_scheduled','tasks_done','tasks_scheduled']:
            self.assertEqual(report['metrics'][name],1,name)
        self.assertEqual(report['leetcode_topics'],{'Arrays':1})
        self.assertEqual(report['completion_rate'],100)
        self.assertEqual(len(report['days']),7)
        self.assertEqual(self.client.get('/api/activities').json()['streak'],1)

    def test_interviews_must_link_to_real_application_and_logs_can_be_edited(self):
        self.assertEqual(self.client.post('/api/activities',json=dict(kind='interview',name='Phone',date=self.today)).status_code,400)
        self.assertEqual(self.client.post('/api/activities',json=dict(kind='interview',name='Phone',date=self.today,application_id=999)).status_code,400)
        data=dict(kind='networking',name='Alex',date=self.today,platform='Meetup')
        row=self.client.post('/api/activities',json=data).json()
        self.assertEqual(self.client.put('/api/activities/'+str(row['id']),json=data|dict(note='Follow up')).status_code,200)
        self.assertEqual(self.client.get('/api/activities?kind=networking').json()['items'][0]['note'],'Follow up')
        self.assertEqual(self.client.get('/api/reports/weekly?week=oops').status_code,400)

    def test_out_of_range_week_is_rejected(self):
        self.assertEqual(self.client.get('/api/reports/weekly?week=9999-12-31').status_code,400)

    def test_duplicate_stable_ids_do_not_reset_completion(self):
        task = self.sync([self.event]).json()['tasks'][0]
        self.client.patch('/api/tasks/'+task['key'], json={'done':True})
        duplicate = self.event | dict(start=self.today+'T15:00:00', end=self.today+'T16:00:00')
        result = self.sync([self.event, duplicate]).json()
        self.assertTrue(result['warning'])
        self.assertEqual(len(result['tasks']),1)
        self.assertTrue(result['tasks'][0]['done'])

    def test_report_starts_monday_and_excludes_prior_sunday(self):
        monday = date.today() - timedelta(days=date.today().weekday())
        for day in [monday - timedelta(days=1), monday]:
            response=self.client.post('/api/activities',json=dict(kind='networking',name='Contact',date=day.isoformat()))
            self.assertEqual(response.status_code,201)
        report=self.client.get('/api/reports/weekly?week='+self.today).json()
        self.assertEqual(report['start'],monday.isoformat())
        self.assertEqual(report['metrics']['networking'],1)


if __name__ == '__main__':
    unittest.main()
