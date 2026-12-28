import unittest
import test_tracking


class WorkflowTest(unittest.TestCase):
    setUp = test_tracking.TrackingTest.setUp
    tearDown = test_tracking.TrackingTest.tearDown
    sync = test_tracking.TrackingTest.sync
    def test_linked_contacts_and_minimal_prep(self):
        app = self.client.post('/api/applications', json=dict(company='Acme', role='Engineer', date_applied=self.today, status='Applied')).json()
        for kind in ('networking', 'interview'):
            response = self.client.post('/api/activities', json=dict(kind=kind, name='Alex', date=self.today, application_id=app['id']))
            self.assertEqual(response.status_code, 201)
            self.assertEqual(response.json()['application_id'], app['id'])
        for kind in ('leetcode', 'system_design'):
            response = self.client.post('/api/activities', json=dict(kind=kind, name='Quick entry', date=self.today))
            self.assertEqual(response.status_code, 201, response.json())
        metrics = self.client.get('/api/reports/weekly').json()['metrics']
        for key in ('networking', 'interviews', 'leetcode', 'system_design'):
            self.assertEqual(metrics[key], 1)

    def test_links_validated_and_retained(self):
        payload = dict(kind='leetcode', name='Two Sum', date=self.today, problem_url='https://leetcode.com/problems/two-sum/', solution_url='https://example.com/notes')
        response = self.client.post('/api/activities', json=payload)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()['solution_url'], payload['solution_url'])
        self.assertEqual(self.client.post('/api/activities', json=payload | {'problem_url': 'javascript:alert(1)'}).status_code, 400)
        self.assertEqual(self.client.post('/api/activities', json=dict(kind='networking', name='Alex', date=self.today, application_id=999)).status_code, 400)

    def test_quick_gym_completes_scheduled_task_once(self):
        self.sync([self.event])
        for _ in range(2):
            self.assertEqual(self.client.post('/api/tasks/gym', json={}).status_code, 200)
        metrics = self.client.get('/api/reports/weekly').json()['metrics']
        self.assertEqual((metrics['gym_done'], metrics['gym_scheduled']), (1, 1))

    def test_unscheduled_gym_survives_calendar_refresh(self):
        self.assertEqual(self.client.post('/api/tasks/gym', json={}).status_code, 200)
        tasks = self.sync([]).json()['tasks']
        self.assertEqual(len(tasks), 1)
        self.assertTrue(tasks[0]['done'])
        self.assertEqual(tasks[0]['source'], 'manual')
