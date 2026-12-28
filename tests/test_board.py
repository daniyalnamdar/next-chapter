import unittest
from fastapi.testclient import TestClient
import test_tracking
from next_chapter.web.app import create_app


class BoardTest(unittest.TestCase):
    setUp = test_tracking.TrackingTest.setUp
    tearDown = test_tracking.TrackingTest.tearDown
    sync = test_tracking.TrackingTest.sync

    def test_notes_are_separate_per_date_and_survive_restart(self):
        self.assertEqual(self.client.get('/api/daily-notes/2026-09-22').json()['text'], '')
        for day, text in [('2026-09-22', 'Yesterday\nیادداشت'), ('2026-09-23', 'Today')]:
            response = self.client.put('/api/daily-notes/'+day, json={'text':text})
            self.assertEqual(response.status_code, 200)
        fresh = TestClient(create_app(self.root/'data'/'tracker.sqlite3', calendar_path=self.calendar), base_url='http://localhost', follow_redirects=False)
        self.assertEqual(fresh.get('/api/daily-notes/2026-09-22').json()['text'], 'Yesterday\nیادداشت')
        self.assertEqual(fresh.get('/api/daily-notes/2026-09-23').json()['text'], 'Today')
        self.assertEqual(fresh.get('/api/activities').json()['items'], [])
        self.assertEqual(fresh.get('/api/tasks').json()['tasks'], [])

    def test_note_validation_and_clear(self):
        self.assertEqual(self.client.get('/api/daily-notes/2026-02-30').status_code, 400)
        for payload in [{'text':7}, {'text':'x'*200001}, []]:
            self.assertEqual(self.client.put('/api/daily-notes/'+self.today,json=payload).status_code,400)
        self.client.put('/api/daily-notes/'+self.today,json={'text':'Remember'})
        self.assertEqual(self.client.put('/api/daily-notes/'+self.today,json={'text':''}).json()['text'],'')

    def test_selected_date_schedule(self):
        self.sync([self.event])
        self.assertEqual(len(self.client.get('/api/tasks?date='+self.today).json()['tasks']),1)
        self.assertEqual(self.client.get('/api/tasks?date=2020-01-01').json()['tasks'],[])
