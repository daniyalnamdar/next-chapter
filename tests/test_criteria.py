import json
import os
import tempfile
import unittest
from datetime import datetime, timezone

from fastapi.testclient import TestClient
from next_chapter.jobs import criteria
from next_chapter.web.app import create_app
from next_chapter.jobs.job_search import evaluate, normalize
from test_location import NEEDS_VISA
from test_role import work_as


def vacancy(**overrides):
    job = dict(title='Backend Developer', company='Test company', url='https://example.com/jobs/1', location='Berlin, Germany',
               countries=['DE'], work_mode='hybrid', date=datetime.now(timezone.utc).isoformat(),
               description='Build REST APIs with PostgreSQL and Docker on AWS.')
    job.update(overrides)
    return job


def result(**overrides):
    return evaluate(normalize(vacancy(**overrides), 'test'))


class CriteriaTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.previous = os.environ.get('JOB_CRITERIA_FILE')
        os.environ['JOB_CRITERIA_FILE'] = self.folder.name + '/search-criteria.json'
        criteria.save({'location': NEEDS_VISA})
        work_as(self)

    def tearDown(self):
        if self.previous is None:
            os.environ.pop('JOB_CRITERIA_FILE', None)
        else:
            os.environ['JOB_CRITERIA_FILE'] = self.previous
        self.folder.cleanup()

    def test_a_skill_is_never_both_a_match_and_a_gap(self):
        found = result(title='Python Developer', description='Python, Django, Laravel and Kafka services.')
        self.assertEqual(found['evidence'], ['Python', 'Django'])
        self.assertEqual(found['gaps'], ['Kafka: not in your technologies', 'Laravel: not in your technologies'])

    def test_a_job_without_a_main_technology_stays_under_the_cap(self):
        found = result(title='Java Software Engineer', description='Java Spring services. Django, PostgreSQL, Docker, AWS, Redis.')
        self.assertLessEqual(found['score'], 59)
        self.assertIn('None of your main technologies found: Symfony, PHP, Python.', found['gaps'])

    def test_a_job_with_the_whole_stack_keeps_full_range(self):
        found = result(title='Symfony Backend Developer', description='Symfony PHP Python Django PostgreSQL Redis Docker AWS. Visa sponsorship available.')
        self.assertGreaterEqual(found['score'], 85)

    def test_software_engineer_title_counts_when_stack_matches(self):
        plain = result(title='Software Engineer', description='PHP and Symfony services.')
        backend = result(title='Backend Engineer', description='PHP and Symfony services.')
        self.assertTrue(plain['eligible'])
        self.assertEqual(backend['score'] - plain['score'], 4)

    def test_internships_are_not_a_fit(self):
        found = result(title='Software Engineer Intern', description='PHP Symfony.')
        self.assertFalse(found['eligible'])
        self.assertIn('Internship', found['warnings'][0])

    def test_us_role_without_stated_visa_sponsorship_is_check_first(self):
        criteria.save({'location': NEEDS_VISA | {'look_in': ['EUROPE', 'US']}})
        base = dict(location='Austin, TX', countries=['US'], work_mode='onsite', title='Python Developer')
        silent = result(description='Python Django role.', **base)
        self.assertEqual((silent['eligible'], silent['eligibility_tag']), (True, 'check_first'))
        offered = result(description='Python Django role. Visa sponsorship is available for the right candidate.', **base)
        self.assertTrue(offered['eligible'])
        self.assertEqual(offered['eligibility_tag'], 'sponsorship')
        refused = result(description='Python Django role. We do not offer visa sponsorship.', **base)
        self.assertFalse(refused['eligible'])
        self.assertIn('no visa sponsorship', refused['warnings'][0])
        authorised = result(description='Python Django role. Must be authorized to work in the United States. Visa sponsorship available.', **base)
        # An offer next to the requirement is for the user to read.
        self.assertEqual((authorised['eligible'], authorised['eligibility_tag']), (True, 'check_first'))

    def test_us_location_is_detected_from_state_or_name(self):
        self.assertEqual(normalize(vacancy(location='Remote, United States', countries=[]), 'test')['countries'], ['US'])
        self.assertEqual(normalize(vacancy(location='Denver, CO', countries=[]), 'test')['countries'], ['US'])
        self.assertEqual(normalize(vacancy(location='Leipzig, DE', countries=[]), 'test')['countries'], ['DE'])

    def test_us_can_be_switched_off(self):
        data = criteria.load()
        data['location']['look_in'] = ['EUROPE']
        criteria.save(data)
        found = result(location='Austin, TX', countries=['US'], title='Python Developer', description='Python Django. Visa sponsorship available.')
        self.assertFalse(found['eligible'])

    def test_turkey_and_europe_rules_are_unchanged(self):
        for location, country, mode, eligible in [('Izmir', 'TR', 'onsite', True), ('Istanbul', 'TR', 'hybrid', True), ('Ankara', 'TR', 'hybrid', False), ('Ankara', 'TR', 'remote', True), ('Berlin', 'DE', 'onsite', True), ('Remote', '', 'remote', False)]:
            found = result(location=location, countries=[country] if country else [], work_mode=mode)
            self.assertEqual(found['eligible'], eligible, location)

    def test_editing_weights_changes_scores(self):
        before = result(title='Python Developer', description='Python Django.')['score']
        data = criteria.load()
        data['stacks']['main']['terms']['Python'] = 4
        criteria.save(data)
        after = result(title='Python Developer', description='Python Django.')['score']
        self.assertEqual(before - after, 10)

    def test_validation_rejects_mistakes(self):
        for bad in ({'surprise': 1}, {'relevant_pattern': '('}, {'no_primary_cap': 101},
                    {'stacks': {'x': {'terms': {'a': 'high'}}}}, {'search_queries': {'linkedin': ['not a pair']}},
                    {'search_queries': {'nope': []}}):
            with self.assertRaises(ValueError, msg=str(bad)):
                criteria.validate(bad)

    def test_broken_file_falls_back_to_defaults(self):
        with open(os.environ['JOB_CRITERIA_FILE'], 'w') as handle:
            handle.write('{not json')
        self.assertEqual(criteria.load()['no_primary_cap'], 59)

    def test_save_keeps_a_backup_of_the_previous_file(self):
        criteria.save({'no_primary_cap': 50})
        criteria.save({'no_primary_cap': 55})
        backup = json.load(open(os.environ['JOB_CRITERIA_FILE'] + '.bak'))
        self.assertEqual(backup['no_primary_cap'], 50)


class CriteriaApiTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.previous = os.environ.get('JOB_CRITERIA_FILE')
        os.environ['JOB_CRITERIA_FILE'] = self.folder.name + '/search-criteria.json'
        self.app = create_app(database=self.folder.name + '/tracker.sqlite3', calendar_path=self.folder.name + '/calendar.json')
        work_as(self)
        self.client = TestClient(self.app, base_url='http://localhost', follow_redirects=False)
        self.radar = self.app.state.job_radar

    def tearDown(self):
        self.radar.stop.set()
        if self.radar.thread:
            self.radar.thread.join(timeout=1)
        if self.previous is None:
            os.environ.pop('JOB_CRITERIA_FILE', None)
        else:
            os.environ['JOB_CRITERIA_FILE'] = self.previous
        self.folder.cleanup()

    def test_save_rescored_jobs_and_preserve_decisions(self):
        criteria.save({'location': NEEDS_VISA})
        self.radar.ingest([vacancy(title='Python Developer', description='Python Django REST PostgreSQL Docker AWS.')], 'test')
        job = self.radar.jobs()[0]
        self.client.patch('/api/jobs/' + str(job['id']), json={'disposition': 'saved'})
        before = self.radar.jobs()[0]
        payload = self.client.get('/api/jobs/criteria').json()
        self.assertFalse(payload['custom'])
        rules = payload['criteria']
        rules['stacks']['main']['max_score'] = 30
        response = self.client.put('/api/jobs/criteria', json=rules)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['changed'], 1)
        after = self.radar.jobs()[0]
        self.assertEqual(after['score'], 30)
        self.assertLess(after['score'], before['score'])
        self.assertEqual(after['disposition'], 'saved')
        self.assertEqual(after['published_at'], before['published_at'])
        self.assertTrue(after['criteria_revision'])

    def test_invalid_criteria_are_rejected_and_nothing_changes(self):
        response = self.client.put('/api/jobs/criteria', json={'relevant_pattern': '('})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(os.path.exists(os.environ['JOB_CRITERIA_FILE']))

    def test_reset_restores_defaults(self):
        self.client.put('/api/jobs/criteria', json={'no_primary_cap': 10})
        self.assertEqual(self.client.get('/api/jobs/criteria').json()['criteria']['no_primary_cap'], 10)
        reset = self.client.post('/api/jobs/criteria/reset', json={}).json()
        self.assertFalse(reset['custom'])
        self.assertEqual(reset['criteria']['no_primary_cap'], 59)

    def test_ai_ranked_jobs_keep_raw_score_but_get_new_gates(self):
        criteria.save({'location': NEEDS_VISA})
        self.radar.ingest([vacancy()], 'test')
        job = self.radar.jobs()[0]
        with self.radar.connect() as conn:
            data = json.loads(conn.execute('SELECT data FROM discovered_jobs WHERE id=?', (job['id'],)).fetchone()['data'])
            data.update(ranking_method='Codex + upstream rank methodology', score=91)
            conn.execute('UPDATE discovered_jobs SET data=? WHERE id=?', (json.dumps(data), job['id']))
        response = self.client.post('/api/jobs/rescore', json={})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['rescored'], 1)
        self.assertEqual(response.json()['changed'], 1)
        after = self.radar.jobs()[0]
        self.assertEqual((after['score'], after['ai_score']), (74, 91))
        self.assertEqual(after['eligibility_tag'], 'check_first')
        self.assertEqual(self.client.post('/api/jobs/rescore', json={}).json()['changed'], 0)


if __name__ == '__main__':
    unittest.main()
