import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from next_chapter.web.app import create_app


class WeeklyReportTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.database = root / 'tracker.sqlite3'
        self.app = create_app(self.database, calendar_path=root / 'calendar.json')
        self.client = TestClient(self.app, base_url='http://localhost', follow_redirects=False)
        clock = patch('next_chapter.applications.tracking.date', wraps=date)
        clock.start().today.return_value = date(2026, 12, 24)
        self.addCleanup(clock.stop)

    def report(self, week='2026-12-24'):
        response = self.client.get('/api/reports/weekly', params={'week': week})
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_report_groups_eight_weeks_and_preserves_legacy_values(self):
        with sqlite3.connect(self.database) as db:
            db.executemany("""
                INSERT INTO applications(company, role, date_applied, status) VALUES ('Example', 'Engineer', ?, 'Applied')
            """, [('2026-11-01',), ('2026-11-02',), ('2026-12-20',), ('2026-12-21',)])
            db.executemany("""
                INSERT INTO activities(kind, name, day, details) VALUES (?, 'Example', ?, ?)
            """, [
                ('networking', '2026-12-20', '{}'), ('networking', '2026-12-21', '{}'),
                ('interview', '2026-11-01', '{}'), ('interview', '2026-12-24', '{}'),
                ('interview', '2026-12-25', '{}'), ('leetcode', '2026-12-22', '{"topic":"Arrays"}'),
            ])
            db.executemany("""
                INSERT INTO tasks(key, day, title, start, end, category, done, active)
                VALUES (?, ?, 'Example', '', '', 'gym', ?, ?)
            """, [
                ('prior', '2026-12-20', 0, 1), ('done', '2026-12-21', 1, 1),
                ('planned', '2026-12-27', 0, 1), ('inactive', '2026-12-21', 1, 0),
            ])
        report = self.report()
        keys = ('applications', 'invites', 'interviews', 'practice_days', 'tasks_done', 'tasks_scheduled')
        self.assertEqual([week['start'] for week in report['trend']], [
            '2026-11-02', '2026-11-09', '2026-11-16', '2026-11-23', '2026-11-30',
            '2026-12-07', '2026-12-14', '2026-12-21',
        ])
        self.assertEqual([tuple(week[key] for key in keys) for week in report['trend']], [
            (1, 0, 0, 0, 0, 0),
            *((0, 0, 0, 0, 0, 0),) * 5,
            (1, 1, 0, 0, 0, 1),
            (1, 1, 1, 0, 1, 2),
        ])
        self.assertEqual(report['interviews_total'], 2)
        self.assertEqual(report['start'], '2026-12-21')
        self.assertEqual(report['end'], '2026-12-27')
        self.assertEqual(report['weeks'], ['2026-12-21', '2026-12-14', '2026-11-02', '2026-10-26'])
        self.assertEqual(report['metrics'], dict(applications=1, networking=1, interviews=1,
            leetcode=1, system_design=0, gym_done=1, gym_scheduled=2, tasks_done=1, tasks_scheduled=2))
        self.assertEqual(report['leetcode_topics'], {'Arrays': 1})
        self.assertEqual(report['completion_rate'], 50)
        self.assertEqual(report['days'], [
            dict(date=f'2026-12-{day}', done=int(day == 21), scheduled=int(day in (21, 27)))
            for day in range(21, 28)
        ])
        self.assertEqual(self.report('2026-12-20')['trend'][-1], report['trend'][-2])

    def test_practice_counts_distinct_review_days_and_first_learns(self):
        with sqlite3.connect(self.database) as db:
            db.executemany("INSERT INTO prep_reviews(item_id, day, rating) VALUES (?, ?, 'good')", [
                ('one', '2026-12-21'), ('two', '2026-12-21'), ('two', '2026-12-23'), ('one', '2026-12-20'),
            ])
            db.executemany("""
                INSERT INTO prep_progress(item_id, rung, learned_on, reviews, lapses, mastered)
                VALUES (?, 0, ?, 1, 0, ?)
            """, [('one', '2026-12-20', 1), ('two', '2026-12-21', 0)])
        report = self.report()
        self.assertEqual(report['practice'], dict(days=['2026-12-21', '2026-12-23'], reviews=3,
            new_lessons=1, learned_total=2, mastered_total=1))
        self.assertEqual([week['practice_days'] for week in report['trend'][-2:]], [1, 2])

    def test_goals_are_read_at_request_time_and_default_when_connect_is_unavailable(self):
        self.assertIsNotNone(self.app.state.connect_content)
        self.app.state.connect_content['weekly_goal'] = 20
        self.assertEqual(self.report()['goals'], dict(applications=10, invites=20, practice_days=5))
        self.app.state.connect_content = None
        self.assertEqual(self.report()['goals']['invites'], 15)
        self.app.state.connect_content = {'weekly_goal': None}
        self.assertEqual(self.report()['goals']['invites'], 15)
        del self.app.state.connect_content
        self.assertEqual(self.report()['goals']['invites'], 15)
