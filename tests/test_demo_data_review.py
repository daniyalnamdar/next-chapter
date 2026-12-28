"""Task 24 review: destination boundaries and a fresh, offline first visit."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts' / 'demo_data.py'
VARIABLES = ('TRACKER_DATABASE', 'TRACKER_CALENDAR', 'JOB_CAREER_WORKSPACE',
             'JOB_CRITERIA_FILE', 'JOB_PROVIDERS_FILE')


def variables(folder):
    names = ('tracker.sqlite3', 'calendar-data.json', 'workspace', 'search-criteria.json', 'ai-providers.json')
    return {name: str(folder / filename) for name, filename in zip(VARIABLES, names)}


# All subprocesses have an empty HOME and no tool on PATH. The audit hook also
# catches an attempted connection even when application code catches its error.
CHILD = r'''
import json, os, runpy, sys
from pathlib import Path
sys.dont_write_bytecode = True
script, argument, mode, protected = sys.argv[1:]
destination = Path(argument).resolve()
protected = [Path(protected).resolve()]
if mode == 'protectdata':
    protected.append(Path(script).resolve().parents[1] / 'data')
outbound, writes = [], set()

def audit(event, args):
    if event in ('socket.connect', 'socket.connect_ex', 'socket.getaddrinfo', 'socket.sendto'):
        outbound.append(event)
        raise AssertionError('review blocked an outbound request')
    if event == 'subprocess.Popen':
        command = args[1]
        # A copied script still uses the installed app's renderer.
        from next_chapter.materials import preparations
        renderer = Path(preparations.__file__).with_name('render_materials.py')
        if not (len(command) == 4 and command[0] == sys.executable and Path(command[1]) == renderer):
            outbound.append('unexpected program')
            raise AssertionError('review blocked a non-renderer process')
    path_events = ('open', 'os.listdir', 'os.scandir', 'sqlite3.connect',
                   'os.mkdir', 'os.remove', 'os.rmdir', 'os.rename')
    path = args[0] if args and event in path_events else None
    if isinstance(path, (str, bytes, os.PathLike)):
        path = Path(os.fsdecode(path)).resolve()
        if event in ('open', 'os.listdir', 'os.scandir', 'sqlite3.connect') and any(
                path.is_relative_to(folder) for folder in protected):
            raise AssertionError('review blocked access to repository data')
        writing = event in ('sqlite3.connect', 'os.mkdir', 'os.remove', 'os.rmdir', 'os.rename')
        if event == 'open':
            writing = bool(args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC))
        if writing:
            writes.add(str(path))
            assert path.is_relative_to(destination), ('write outside destination', str(path))

sys.addaudithook(audit)

def checked_app(*args, **kwargs):
    app = original_app(*args, **kwargs)
    client = TestClient(app, base_url='http://localhost')
    response = client.get('/api/ai/status')
    assert response.status_code == 200, response.text
    accounts = response.json()['accounts']
    assert accounts and all(account['found'] is False for account in accounts.values()), accounts
    return app

if mode == 'read':
    from fastapi.testclient import TestClient
    from next_chapter.web.app import create_app as original_app
    app = checked_app(os.environ['TRACKER_DATABASE'], os.environ['TRACKER_CALENDAR'])
    client = TestClient(app, base_url='http://localhost')
    generated = []
    def no_generation(*args, **kwargs):
        generated.append(True)
        raise AssertionError('first visit tried to generate a lesson')
    app.state.prep_writer.generator = no_generation
    pages = {}
    for name in ('daily', 'news', 'prep/overview', 'jobs/status', 'jobs', 'sources', 'applications', 'reports/weekly'):
        response = client.get('/api/' + name)
        assert response.status_code == 200, (name, response.text)
        pages[name] = response.json()
    calendar = client.post('/api/calendar/refresh', json={'force': False}).json()
    assert calendar['connected'] is False, calendar
    assert app.state.job_radar.daily_due(startup=True) is False
    assert not generated, generated
    pages['outbound'] = outbound
    print('REVIEW=' + json.dumps(pages))
else:
    module = runpy.run_path(script)
    globals_ = module['build'].__globals__
    original_build = globals_['build']
    def build(folder):
        from fastapi.testclient import TestClient as Client
        import next_chapter.web.app as web
        global TestClient, original_app
        TestClient, original_app = Client, web.create_app
        web.create_app = checked_app
        if mode == 'fail':
            original_request = Client.request
            requests = []
            def request(self, method, url, *args, **kwargs):
                requests.append(url)
                if len(requests) == 10:
                    raise RuntimeError('injected halfway failure')
                return original_request(self, method, url, *args, **kwargs)
            Client.request = request
        original_build(folder)
    globals_['build'] = build
    sys.argv = [script, argument]
    module['main']()
    assert not outbound, outbound
    print('REVIEW=' + json.dumps({'outbound': outbound, 'writes': sorted(writes)}))
'''


def snapshot(folder):
    return {str(path.relative_to(folder)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in folder.rglob('*') if path.is_file()}


class DemoDataReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.root = Path(temporary.name).resolve()
        cls.home, cls.elsewhere = cls.root / 'home', cls.root / 'shell-data'
        cls.home.mkdir()
        cls.elsewhere.mkdir()
        cls.environment = dict(os.environ, PATH='/usr/bin:/bin', HOME=str(cls.home),
                               JOB_PDF_PYTHON=sys.executable, PYTHONDONTWRITEBYTECODE='1',
                               **variables(cls.elsewhere))
        cls.folder = cls.root / 'demo with spaces'
        cls.built = cls.run_script(cls.folder.name)
        if cls.built.returncode:
            raise AssertionError(cls.built.stderr)

    @classmethod
    def run_script(cls, target, mode='script', script=SCRIPT, environment=None):
        return subprocess.run([sys.executable, '-B', '-c', CHILD, str(script), str(target), mode, str(ROOT / 'data')],
                              cwd=cls.root, env=environment or cls.environment,
                              capture_output=True, text=True, timeout=120)

    def copied_script(self, name):
        repository = self.root / name
        (repository / 'scripts').mkdir(parents=True)
        script = repository / 'scripts' / SCRIPT.name
        shutil.copyfile(SCRIPT, script)
        return repository, script

    def test_relative_destination_ignores_shell_data_and_all_writes_stay_inside(self):
        self.assertEqual(list(self.home.iterdir()), [])
        self.assertEqual(list(self.elsewhere.iterdir()), [])
        report = json.loads(self.built.stdout.split('REVIEW=')[-1])
        self.assertTrue(report['writes'])
        self.assertEqual(report['outbound'], [])
        self.assertTrue(all(Path(path).is_relative_to(self.folder) for path in report['writes']))

    def test_nonempty_directory_and_file_are_refused_without_changes(self):
        before = snapshot(self.folder)
        for target in (self.folder, self.folder / 'tracker.sqlite3'):
            with self.subTest(target=target.name):
                refused = self.run_script(target)
                self.assertEqual(refused.returncode, 1, refused.stdout + refused.stderr)
                self.assertIn('nothing was changed', refused.stderr)
        self.assertEqual(snapshot(self.folder), before)

    def test_symlinks_cannot_redirect_destination_into_repository_data(self):
        for kind in ('directory', 'dangling', 'parent'):
            with self.subTest(kind=kind):
                repository, script = self.copied_script('fake-repository-link-' + kind)
                outside = repository / 'data'
                alias = self.root / ('alias-' + kind)
                if kind != 'dangling':
                    outside.mkdir()
                alias.symlink_to(outside, target_is_directory=True)
                target = alias / 'nested' if kind == 'parent' else alias
                refused = self.run_script(target, script=script)
                self.assertEqual(refused.returncode, 1, 'symlink into repository data was accepted: ' +
                                 refused.stdout[:256])
                self.assertFalse(outside.exists() and any(outside.iterdir()))

    def test_repository_data_itself_is_a_forbidden_destination(self):
        repository, script = self.copied_script('fake-repository-root')
        target = repository / 'data'
        refused = self.run_script(target, script=script)
        self.assertEqual(refused.returncode, 1, 'repository data was accepted: ' +
                         refused.stdout[:256])
        self.assertFalse(target.exists() and any(target.iterdir()))

    def test_new_folder_inside_repository_data_is_a_forbidden_destination(self):
        repository, script = self.copied_script('fake-repository-child')
        (repository / 'data').mkdir()
        sentinel = repository / 'data' / 'existing.txt'
        sentinel.write_text('invented existing data', encoding='utf-8')
        target = repository / 'data' / 'screenshots'
        refused = self.run_script(target, script=script)
        self.assertEqual(refused.returncode, 1, 'repository data child was accepted: ' +
                         refused.stdout[:256])
        self.assertEqual(sentinel.read_text(encoding='utf-8'), 'invented existing data')
        self.assertFalse(target.exists() and any(target.iterdir()))

    def test_existing_repository_data_is_rejected_without_reading_it(self):
        repository, script = self.copied_script('fake-repository-existing')
        target = repository / 'data'
        target.mkdir()
        sentinel = target / 'existing.txt'
        sentinel.write_text('invented existing data', encoding='utf-8')
        refused = self.run_script(target, mode='protectdata', script=script)
        self.assertEqual(refused.returncode, 1)
        self.assertNotIn('review blocked access to repository data', refused.stderr)
        self.assertEqual(sentinel.read_text(encoding='utf-8'), 'invented existing data')

    def test_partial_failure_leaves_a_folder_that_a_second_run_refuses(self):
        target = self.root / 'interrupted'
        failed = self.run_script(target, mode='fail')
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn('injected halfway failure', failed.stderr)
        before = snapshot(target)
        self.assertTrue(before)
        again = self.run_script(target)
        self.assertEqual(again.returncode, 1)
        self.assertIn('nothing was changed', again.stderr)
        self.assertEqual(snapshot(target), before)

    def test_repository_guard_handles_capitals_dot_parts_and_middle_links(self):
        repository, script = self.copied_script('fake-repository-extra')
        alias = self.root / 'middle-link'
        alias.symlink_to(repository, target_is_directory=True)
        targets = [repository, repository / 'not-created' / 'deeper',
                   repository / 'scripts' / '..' / 'new-folder',
                   alias / 'not-created' / '..' / 'new-folder']
        capitals = repository.with_name(repository.name.upper())
        if capitals.exists() and capitals.samefile(repository):
            targets.append(capitals / 'new-folder')
        for target in targets:
            with self.subTest(target=str(target)):
                refused = self.run_script(target, script=script)
                self.assertEqual(refused.returncode, 1, refused.stderr)
                self.assertIn('in the repository', refused.stderr)
        self.assertEqual({path.name for path in repository.iterdir()}, {'scripts'})

    def test_fresh_first_day_visit_has_the_reported_counts_and_no_automatic_outbound_work(self):
        read = self.run_script(self.folder, mode='read', environment=self.environment | variables(self.folder))
        self.assertEqual(read.returncode, 0, read.stderr)
        pages = json.loads(read.stdout.split('REVIEW=')[-1])
        self.assertEqual(pages['outbound'], [])
        self.assertEqual(pages['daily']['errors'], [])
        self.assertIs(pages['jobs/status']['settings']['enabled'], False)
        self.assertEqual({row['name']: row['on'] for row in pages['sources']['sources'] if 'notice' in row}, dict.fromkeys(('Kariyer.net', 'Relocate.me', 'Landing.jobs', 'LinkedIn'), False))
        jobs = [row for row in pages['jobs'] if row['disposition'] in ('new', 'saved')]
        self.assertEqual(len(jobs), 16)
        sources = {source for job in jobs for source in job['sources']}
        self.assertGreaterEqual(len(sources), 4, sorted(sources))
        self.assertEqual(sum(len(job['sources']) == 2 for job in jobs), 1)
        self.assertEqual(len(pages['applications']), 12)
        self.assertEqual(len({row['status'] for row in pages['applications']}), 6)
        self.assertEqual(pages['prep/overview']['counts']['learned'], 4)


if __name__ == '__main__':
    unittest.main()
