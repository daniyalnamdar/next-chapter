import sqlite3
import unittest
from datetime import date,timedelta
from fastapi.testclient import TestClient
import test_tracking
from next_chapter.web.app import create_app


class AgendaNotesTest(unittest.TestCase):
    setUp=test_tracking.TrackingTest.setUp
    tearDown=test_tracking.TrackingTest.tearDown
    sync=test_tracking.TrackingTest.sync

    def test_note_items_scoped_checkable_deletable_and_persistent(self):
        url='/api/daily-notes/'+self.today+'/items'
        first=self.client.post(url,json={'text':'First note'}).json()
        second=self.client.post(url,json={'text':'Second note'}).json()
        self.assertEqual(len(self.client.get(url).json()['items']),2)
        self.assertEqual(self.client.patch('/api/daily-notes/2000-01-01/items/'+str(first['id']),json={'done':True}).status_code,404)
        self.assertTrue(self.client.patch(url+'/'+str(first['id']),json={'done':True}).json()['done'])
        self.assertFalse(self.client.get('/api/daily-notes/'+self.today).json()['done'])
        self.client.put('/api/daily-notes/'+self.today,json={'done':True})
        self.assertFalse(self.client.get(url).json()['items'][1]['done'])
        self.assertEqual(self.client.request('DELETE', url+'/'+str(second['id']),json={}).status_code,200)
        fresh=TestClient(create_app(self.root/'data'/'tracker.sqlite3',calendar_path=self.calendar), base_url='http://localhost', follow_redirects=False)
        rows=fresh.get(url).json()['items']
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['text'],'First note')
        self.assertTrue(rows[0]['done'])
        self.assertTrue(fresh.get('/api/daily-notes/'+self.today).json()['done'])
        self.assertEqual(self.client.post(url,json={'text':'   '}).status_code,400)
        self.assertEqual(self.client.patch(url+'/'+str(first['id']),json={'done':'yes'}).status_code,400)

    def test_old_journal_preserved_once_as_item(self):
        self.client.put('/api/daily-notes/'+self.today,json={'text':'One\nTwo\nیادداشت','done':True})
        path=self.root/'data'/'tracker.sqlite3'
        fresh=TestClient(create_app(path,calendar_path=self.calendar), base_url='http://localhost', follow_redirects=False)
        url='/api/daily-notes/'+self.today+'/items'
        rows=fresh.get(url).json()['items']
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['text'],'One\nTwo\nیادداشت')
        self.assertFalse(rows[0]['done'])
        fresh.request('DELETE', url+'/'+str(rows[0]['id']),json={})
        again=TestClient(create_app(path,calendar_path=self.calendar), base_url='http://localhost', follow_redirects=False)
        self.assertEqual(again.get(url).json()['items'],[])
        self.assertTrue(again.get('/api/daily-notes/'+self.today).json()['done'])

    def test_week_agenda_uses_same_completion_and_monday_bounds(self):
        monday=date.today()-timedelta(days=date.today().weekday())
        events=[]
        for n in (-1,0,6,7):
            day=(monday+timedelta(days=n)).isoformat()
            events.append(self.event|dict(id='event-'+str(n),start=day+'T09:00:00',end=day+'T10:00:00'))
        self.sync(events)
        response=self.client.get('/api/tasks/week?date='+self.today).json()
        self.assertEqual(response['start'],monday.isoformat())
        self.assertEqual(len(response['tasks']),2)
        task=response['tasks'][0]
        self.client.patch('/api/tasks/'+task['key'],json={'done':True})
        self.assertTrue(self.client.get('/api/tasks?date='+task['day']).json()['tasks'][0]['done'])
        self.assertTrue(self.client.get('/api/tasks/week?date='+self.today).json()['tasks'][0]['done'])
        self.client.patch('/api/tasks/'+task['key'],json={'done':False})
        self.assertFalse(self.client.get('/api/tasks/week?date='+self.today).json()['tasks'][0]['done'])
        self.assertEqual(self.client.get('/api/tasks/week?date=9999-12-31').status_code,400)
