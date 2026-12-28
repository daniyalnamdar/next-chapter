import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from next_chapter.web.app import create_app


class ApplicationsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'tracker.sqlite3'
        self.app = create_app(self.path)
        self.client = TestClient(self.app, base_url='http://localhost', follow_redirects=False)
        worker=patch.object(self.app.state.preparations,'start_thread')
        worker.start()
        self.addCleanup(worker.stop)
        self.record = dict(company='Acme', role='Software Engineer', job_url='https://example.com/jobs/1',
                           date_applied=date.today().isoformat(), status='Applied', last_contact_date='', note='')

    def tearDown(self):
        self.temp.cleanup()

    def add(self, **values):
        return self.client.post('/api/applications', json=self.record | values)

    def test_create_and_persist_across_instances(self):
        response = self.add(note='Follow up next week')
        self.assertEqual(response.status_code, 201)
        fresh = TestClient(create_app(self.path), base_url='http://localhost', follow_redirects=False).get('/api/applications').json()
        self.assertEqual(fresh[0]['note'], 'Follow up next week')
        self.assertEqual(fresh[0]['id'], response.json()['id'])
        self.assertIsNone(fresh[0]['days_since_last_contact'])

    def test_edit_retains_all_fields_and_calculates_contact_days(self):
        item = self.add().json()
        updated = self.record | dict(status='Interview', last_contact_date=(date.today() - timedelta(days=3)).isoformat(), note='Met team')
        response = self.client.put(f"/api/applications/{item['id']}", json=updated)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['days_since_last_contact'], 3)
        self.assertEqual(response.json()['status'], 'Interview')
        self.assertEqual(response.json()['job_url'], self.record['job_url'])

    def test_filter_search_and_sort(self):
        self.add(company='Zeta', status='Interview')
        self.add(company='Alpha')
        rows = self.client.get('/api/applications?sort=company&direction=asc').json()
        self.assertEqual([row['company'] for row in rows], ['Alpha', 'Zeta'])
        rows = self.client.get('/api/applications?status=Interview&q=zEt').json()
        self.assertEqual([row['company'] for row in rows], ['Zeta'])
        self.assertEqual(self.client.get('/api/applications?q=missing').json(), [])

    def test_invalid_input_does_not_write(self):
        for fields in [dict(company=' '), dict(role=''), dict(status='Other'), dict(date_applied='2026-02-30'),
                       dict(last_contact_date='tomorrow'), dict(job_url='javascript:alert(1)'), dict(company=42),
                       dict(date_applied=(date.today() + timedelta(days=1)).isoformat())]:
            with self.subTest(fields=fields):
                self.assertEqual(self.add(**fields).status_code, 400)
        self.assertEqual(self.client.get('/api/applications').json(), [])

    def test_malformed_payload_and_unknown_id(self):
        self.assertEqual(self.client.post('/api/applications', json=[]).status_code, 400)
        self.assertEqual(self.client.post('/api/applications', content='{', headers={'Content-Type': 'application/json'}).status_code, 400)
        self.assertEqual(self.client.put('/api/applications/999', json=self.record).status_code, 404)
        self.assertEqual(self.client.get('/api/applications?sort=garbage').status_code, 400)

    def test_cross_origin_write_blocked(self):
        response = self.client.post('/api/applications', json=self.record, headers={'Origin': 'https://untrusted.example'})
        self.assertEqual(response.status_code, 403)

    def test_shell_is_served(self):
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Applications', response.content)

    def test_an_edited_page_shows_without_a_restart(self):
        page = Path(self.temp.name) / 'templates' / 'index.html'
        page.parent.mkdir()
        with patch('next_chapter.web.app.HERE', Path(self.temp.name)):
            for text in ('Before the edit', 'After the edit'):
                page.write_text(text)
                self.assertEqual(self.client.get('/').text, text)


if __name__ == '__main__':
    unittest.main()
