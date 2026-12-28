import sqlite3
import unittest
from fastapi.testclient import TestClient
import test_tracking
from next_chapter.web.app import create_app


class ConsolidationTest(unittest.TestCase):
    setUp = test_tracking.TrackingTest.setUp
    tearDown = test_tracking.TrackingTest.tearDown
    sync = test_tracking.TrackingTest.sync

    def test_completion_is_independent_of_text_and_date(self):
        endpoint = '/api/daily-notes/'+self.today
        self.client.put(endpoint, json={'text':'My reflection'})
        self.assertTrue(self.client.put(endpoint,json={'done':True}).json()['done'])
        self.assertEqual(self.client.get(endpoint).json()['text'],'My reflection')
        self.assertTrue(self.client.put(endpoint,json={'text':'Edited'}).json()['done'])
        fresh = TestClient(create_app(self.root/'data'/'tracker.sqlite3',calendar_path=self.calendar), base_url='http://localhost', follow_redirects=False)
        self.assertTrue(fresh.get(endpoint).json()['done'])
        self.assertFalse(fresh.get('/api/daily-notes/2000-01-01').json()['done'])
        self.assertFalse(fresh.put(endpoint,json={'done':False}).json()['done'])
        self.assertEqual(fresh.put(endpoint,json={'done':'yes'}).status_code,400)

    def test_legacy_notes_migrate_once_without_losing_existing_content(self):
        task=self.sync([self.event]).json()['tasks'][0]
        path=self.root/'data'/'tracker.sqlite3'
        self.client.put('/api/daily-notes/'+self.today,json={'text':'Existing journal','done':True})
        with sqlite3.connect(path) as conn:
            conn.execute('UPDATE tasks SET note=? WHERE key=?',('Did legs',task['key']))
            conn.execute("INSERT INTO activities(kind,name,day) VALUES ('note','Remember to follow up',?)",(self.today,))
        fresh=TestClient(create_app(path,calendar_path=self.calendar), base_url='http://localhost', follow_redirects=False)
        note=fresh.get('/api/daily-notes/'+self.today).json()
        self.assertEqual(note['text'],'Existing journal\n\nGym: Did legs\n\nRemember to follow up')
        self.assertTrue(note['done'])
        fresh.put('/api/daily-notes/'+self.today,json={'text':'Rewritten'})
        again=TestClient(create_app(path,calendar_path=self.calendar), base_url='http://localhost', follow_redirects=False)
        self.assertEqual(again.get('/api/daily-notes/'+self.today).json()['text'],'Rewritten')
        self.assertEqual(again.get('/api/activities').json()['items'],[])
        self.assertEqual(again.post('/api/activities',json={'kind':'note','name':'Old flow','date':self.today}).status_code,400)
        self.assertEqual(again.patch('/api/tasks/'+task['key'],json={'note':'Old flow'}).status_code,400)

    def test_theme_persists_in_server_rendered_page(self):
        self.assertEqual(self.client.put('/api/preferences/theme',json={'theme':'dark'}).status_code,200)
        fresh=TestClient(create_app(self.root/'data'/'tracker.sqlite3',calendar_path=self.calendar), base_url='http://localhost', follow_redirects=False)
        self.assertIn(b'data-theme="dark"',fresh.get('/').content)
        self.assertEqual(fresh.put('/api/preferences/theme',json={'theme':'invalid'}).status_code,400)
        fresh.put('/api/preferences/theme',json={'theme':'light'})
        self.assertIn(b'data-theme="light"',fresh.get('/').content)
