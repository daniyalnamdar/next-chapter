"""The demo data script, run the way a user runs it, then read back through the app."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlsplit

from pypdf import PdfReader


SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'demo_data.py'
VARIABLES = ('TRACKER_DATABASE', 'TRACKER_CALENDAR', 'JOB_CAREER_WORKSPACE', 'JOB_CRITERIA_FILE', 'JOB_PROVIDERS_FILE')
# No network in either process, and the only program that may start is Python itself, for the PDF pages.
OFFLINE = """
import socket, subprocess, sys
def no_network(*args, **kwargs):
    raise AssertionError('a request was made')
socket.socket.connect = socket.getaddrinfo = no_network
popen = subprocess.Popen.__init__
def only_python(self, args, *rest, **kwargs):
    assert args[0] == sys.executable, args
    popen(self, args, *rest, **kwargs)
subprocess.Popen.__init__ = only_python
"""
BUILD = OFFLINE + """
import runpy
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name='__main__')
"""
READ = OFFLINE + """
import json, os
from fastapi.testclient import TestClient
from next_chapter.web.app import create_app
client = TestClient(create_app(os.environ['TRACKER_DATABASE'], os.environ['TRACKER_CALENDAR']), base_url='http://localhost')

def get(url):
    response = client.get(url)
    assert response.status_code == 200, (url, response.text)
    return response.json()

pages = {name: get('/api/' + path) for name, path in {
    'jobs': 'jobs', 'top': 'jobs/today', 'week': 'jobs/week', 'new': 'jobs/new-today', 'status': 'jobs/status',
    'applications': 'applications', 'due': 'applications/due', 'activities': 'activities', 'connect': 'connect',
    'prep': 'prep/overview', 'notebook': 'prep/notebook', 'report': 'reports/weekly', 'review': 'reports/job-search',
    'daily': 'daily', 'news': 'news', 'tasks': 'tasks', 'setup': 'setup', 'profile': 'profile', 'role': 'role',
    'location': 'location', 'cv': 'cv', 'facts': 'fact-sheet', 'sources': 'sources'}.items()}
calendar = client.post('/api/calendar/refresh', json={'force': False}).json()
assert calendar['warning'] is None, calendar['warning']
wrenmoor = next(row['id'] for row in pages['applications'] if row['company'] == 'Wrenmoor Systems')
pages['materials'] = get(f'/api/applications/{wrenmoor}/materials')
pages['packs'] = get(f'/api/applications/{wrenmoor}/interview-packs')
pages['pdfs'] = [client.get(row['preview_url']).status_code for row in pages['materials']['revisions'] if row['preview_url']]
pages['lessons'] = [get('/api/prep/items/' + row['id'])['lesson']['status']
                    for row in pages['prep']['next'] + pages['prep']['due'] + pages['notebook']['cards']]
print(json.dumps(pages))
"""


def variables(folder):
    names = ('tracker.sqlite3', 'calendar-data.json', 'workspace', 'search-criteria.json', 'ai-providers.json')
    return {variable: str(folder / name) for variable, name in zip(VARIABLES, names)}


def run(code, environment, cwd, *arguments):
    return subprocess.run([sys.executable, '-B', '-c', code, *arguments], env=environment, cwd=cwd,
                          capture_output=True, encoding='utf-8', timeout=120)


def snapshot(folder):
    return {str(path.relative_to(folder)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in folder.rglob('*') if path.is_file()}


class DemoDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.root = Path(temporary.name).resolve()
        cls.folder, cls.home, cls.elsewhere = cls.root / 'demo data', cls.root / 'home', cls.root / 'real'
        cls.home.mkdir()
        cls.elsewhere.mkdir()
        # The shell points at other data. The script must not follow it.
        cls.environment = dict(os.environ, PATH='/usr/bin:/bin', HOME=str(cls.home), **variables(cls.elsewhere))
        cls.built = run(BUILD, cls.environment, cls.home, str(SCRIPT), str(cls.folder))
        if cls.built.returncode:
            raise AssertionError(cls.built.stderr)
        cls.written = snapshot(cls.folder)
        read = run(READ, cls.environment | variables(cls.folder) | {'PYTHONDONTWRITEBYTECODE': '1'}, cls.home)
        if read.returncode:
            raise AssertionError(read.stderr)
        cls.pages = json.loads(read.stdout)

    def test_it_writes_only_in_the_folder_and_prints_how_to_start_the_app(self):
        self.assertEqual({path.name for path in self.root.iterdir()}, {'demo data', 'home', 'real'})
        self.assertEqual(list(self.home.iterdir()), [])
        self.assertEqual(list(self.elsewhere.iterdir()), [])
        command = next(line for line in self.built.stdout.splitlines() if line.startswith(VARIABLES[0]))
        for name, value in variables(self.folder).items():
            self.assertIn(f"{name}='{value}'", command)
        self.assertTrue(command.endswith(' -m next_chapter'))

    def test_a_folder_with_something_in_it_is_left_as_it_is(self):
        before = snapshot(self.folder)
        again = run(BUILD, self.environment, self.home, str(SCRIPT), str(self.folder))
        self.assertEqual(again.returncode, 1)
        self.assertIn('nothing was changed', again.stderr)
        self.assertEqual(snapshot(self.folder), before)
        # A file instead of a folder, and a folder whose parent is missing.
        for target in (self.folder / 'workspace' / 'profile.md', self.root / 'no' / 'such'):
            with self.subTest(target=target.name):
                refused = run(BUILD, self.environment, self.home, str(SCRIPT), str(target))
                self.assertEqual(refused.returncode, 1)
                self.assertIn('nothing was changed', refused.stderr)
        self.assertEqual(snapshot(self.folder), before)

    def test_nothing_is_made_in_the_repository_however_its_path_is_spelled(self):
        with tempfile.TemporaryDirectory() as temporary:
            repository = Path(temporary).resolve() / 'repository'
            (repository / 'scripts').mkdir(parents=True)
            # A copy of the script, so that a failure here writes nothing into the real repository.
            script = shutil.copy(SCRIPT, repository / 'scripts')
            # macOS takes the upper-case name for the same folder; elsewhere it is a folder that is missing.
            for target in (repository / 'demo', repository.with_name('REPOSITORY') / 'demo'):
                with self.subTest(target=target.parent.name):
                    refused = run(BUILD, self.environment, self.home, script, str(target))
                    self.assertEqual(refused.returncode, 1)
                    self.assertIn('nothing was changed', refused.stderr)
                    self.assertFalse(target.exists())

    def test_matches_hold_jobs_from_several_sources(self):
        inbox = [job for job in self.pages['jobs'] if job['disposition'] in ('new', 'saved')]
        sources = {source for job in inbox for source in job['sources']}
        self.assertEqual(len(inbox), 16)
        self.assertGreaterEqual(len(sources), 4)
        self.assertIn('LinkedIn', sources)
        self.assertEqual([job['company'] for job in inbox if len(job['sources']) == 2], ['Cindervale'])
        self.assertEqual(sum(job['disposition'] == 'saved' for job in inbox), 3)
        self.assertTrue(all(job['eligible'] and not job['evaluation']['stale'] for job in inbox))
        self.assertGreaterEqual(len({job['evaluation']['score'] for job in inbox}), 10)
        self.assertEqual(len(self.pages['top']), 10)
        self.assertGreaterEqual(len(self.pages['week']), 10)
        self.assertTrue(self.pages['new'])

    def test_applications_have_statuses_events_notes_and_things_to_do(self):
        rows = self.pages['applications']
        self.assertEqual(len(rows), 12)
        self.assertEqual({row['status'] for row in rows},
                         {'Applied', 'Screening', 'Interview', 'Offer', 'Rejected', 'No response'})
        self.assertGreaterEqual(sum(bool(row['note']) for row in rows), 10)
        self.assertEqual({item['kind'] for item in self.pages['due']}, {'followup', 'no_response', 'interview'})
        kinds = {item['kind'] for item in self.pages['activities']['items']}
        self.assertEqual(kinds, {'interview', 'networking', 'leetcode', 'system_design'})
        self.assertEqual({person['due'] for person in self.pages['connect']['people']}, {'accepted', 'message', None})
        self.assertTrue(all(group['total'] for group in self.pages['connect']['groups']))

    def test_one_application_has_its_materials_and_an_interview_pack(self):
        revisions = self.pages['materials']['revisions']
        self.assertEqual(sorted(row['kind'] for row in revisions), ['answer', 'answer', 'cover_letter', 'resume'])
        for row in revisions:
            self.assertEqual(row['body']['assessment']['score'], 84)
            self.assertTrue(row['body']['assessment']['gaps'])
            self.assertTrue(row['at_submission'])
            if row['kind'] != 'answer':
                self.assertTrue(row['body']['assessment']['audit_notes'])
        self.assertEqual(self.pages['pdfs'], [200, 200])
        [pack] = self.pages['packs']
        self.assertEqual(pack['status'], 'ready')
        self.assertEqual(len(pack['body']['stories']), 2)
        self.assertTrue(all(claim['evidence'] for claim in pack['body']['claims']))

    def test_the_other_screens_look_used(self):
        pages = self.pages
        self.assertEqual(pages['daily']['quote']['mode'], 'online')
        self.assertEqual(pages['daily']['errors'], [])
        self.assertEqual(len(pages['tasks']['tasks']), 4)
        self.assertEqual(pages['prep']['counts']['learned'], 4)
        self.assertTrue(pages['prep']['counts']['due'])
        self.assertTrue(pages['lessons'])
        self.assertEqual(set(pages['lessons']), {'ready'})  # So that opening one asks no AI tool.
        for metric in ('applications', 'networking', 'leetcode', 'tasks_done', 'tasks_scheduled'):
            self.assertTrue(pages['report']['metrics'][metric], metric)
        self.assertGreaterEqual(sum(week['applications'] > 0 for week in pages['report']['trend']), 6)
        self.assertEqual([len(pages['news']['sections'][name]['items']) for name in ('top', 'stack')], [4, 5])
        self.assertEqual(pages['setup'], dict(finished=True, cv=True, role=True, where=True))
        self.assertTrue(pages['cv']['present'])
        self.assertEqual(pages['role']['role'], 'backend')
        self.assertEqual(pages['location']['country'], 'DE')
        self.assertIs(pages['status']['settings']['enabled'], False)
        # The list shows jobs of some of these, but nobody pressed a switch, so a run in the demo reads none of them.
        self.assertEqual({row['name']: row['on'] for row in pages['sources']['sources'] if 'notice' in row}, dict.fromkeys(('Kariyer.net', 'Relocate.me', 'Landing.jobs', 'LinkedIn'), False))

    def test_every_address_is_an_example_one(self):
        emails, hosts = set(), set()
        for name in self.written:
            path = self.folder / name
            if path.suffix == '.pdf':
                reader = PdfReader(path)
                text = ' '.join(page.extract_text() for page in reader.pages)
                text += ' '.join(annotation.get_object()['/A']['/URI'] for page in reader.pages
                                 for annotation in page.get('/Annots', []))
            else:
                text = path.read_bytes().decode('utf-8', 'ignore')
            emails.update(re.findall(r'[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})', text))
            hosts.update(urlsplit(url).hostname for url in re.findall(r'https?://[^\s"\'<>\\)]+', text))
        self.assertEqual(emails, {'example.com'})
        self.assertEqual(hosts, {'example.com'})


if __name__ == '__main__':
    unittest.main()
