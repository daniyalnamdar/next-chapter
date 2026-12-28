"""The page, the static files and the routes of the job search, tracking, Prep and Connect."""
import ast
import asyncio
import gc
import os
import re
import sqlite3
import warnings
import weakref
from contextlib import closing
from io import StringIO
from pathlib import Path
from unittest import TestCase, main
from unittest.mock import patch

from fastapi.testclient import TestClient
from httpx2 import ASGITransport, AsyncClient
from next_chapter import connect, prep
from next_chapter.ai.codex_runner import CodexFailure
from next_chapter.web.answers import TERMINAL
from next_chapter.web.app import HERE, create_app
from test_guards import CRASHED, NOT_ALLOWED, NOT_FOUND, GuardsTestCase

ITEM = 'lc-two-sum'
JSON = {'Content-Type': 'application/json'}
# A route of each module that reads, and one that writes.
READS = {'job_search': '/api/jobs/status', 'tracking': '/api/tasks', 'prep': '/api/prep/overview', 'connect': '/api/connect'}
WRITES = {'job_search': '/api/jobs/settings', 'tracking': '/api/preferences/theme', 'prep': f'/api/prep/items/{ITEM}/note', 'connect': '/api/connect/pitch'}


class RoutesTestCase(GuardsTestCase):
    def setUp(self):
        super().setUp()
        self.keep_quiet(self.app)

    def keep_quiet(self, app):
        """No lesson is written in the background, and one that a test writes itself asks no AI tool."""
        self.enterContext(patch.object(app.state.prep_writer, 'submit'))
        self.enterContext(patch.object(app.state.prep_writer, 'generator', side_effect=CodexFailure('Not written.', 'auth')))

    def execute(self, query, *values):
        with closing(sqlite3.connect(self.root / 'tracker.sqlite3')) as conn, conn:
            return conn.execute(query, values).fetchall()


# The addresses whose one handler serves two methods, and the Allow header of each. One decorator per method must not change them.
TWO_METHODS = {
    '/api/profile': 'GET, HEAD, OPTIONS, PUT', '/api/writing-rules': 'GET, HEAD, OPTIONS, PUT', '/api/fact-sheet': 'GET, HEAD, OPTIONS, PUT',
    '/api/setup': 'GET, HEAD, OPTIONS, PUT', '/api/role': 'GET, HEAD, OPTIONS, PUT', '/api/daily-notes/2026-12-01': 'GET, HEAD, OPTIONS, PUT',
    '/api/jobs/preparation/queue': 'GET, HEAD, OPTIONS, POST', '/api/applications/999/interview-packs': 'GET, HEAD, OPTIONS, POST',
    '/api/daily-notes/2026-12-01/items': 'GET, HEAD, OPTIONS, POST', '/api/daily-notes/2026-12-01/items/999': 'DELETE, OPTIONS, PATCH',
    '/api/ai/providers/claude/sign-in': 'DELETE, OPTIONS, POST'}


class OpenApiTests(RoutesTestCase):
    def test_the_list_of_addresses_is_served_behind_the_guards(self):
        response = self.client.get('/openapi.json')
        self.assertEqual((response.status_code, response.headers['content-type']), (200, 'application/json'))
        self.assertEqual(response.json()['info']['title'], 'Next Chapter')
        self.assert_safe(response.headers)
        self.assertEqual(self.client.head('/openapi.json').status_code, 405)
        self.assert_refused(self.client.get('/openapi.json', headers={'Host': 'evil.example'}), 400, "Host 'evil.example' is not trusted.")
        for path in ('/docs', '/redoc', '/docs/oauth2-redirect'):
            with self.subTest(path):
                self.assert_refused(self.client.get(path), 404, NOT_FOUND)

    def test_it_lists_every_method_of_the_api_once(self):
        with warnings.catch_warnings():
            warnings.simplefilter('error')  # FastAPI warns about an operation ID that comes twice.
            paths = self.app.openapi()['paths']
        routes = [(route.path_format, method) for route in self.app.routes if route.path.startswith('/api/') for method in route.methods]
        self.assertEqual(sorted((path, method.upper()) for path, methods in paths.items() for method in methods), sorted(routes))
        names = [operation['operationId'] for methods in paths.values() for operation in methods.values()]
        self.assertEqual(len(names), len(set(names)))

    def test_a_wrong_method_on_an_address_with_two(self):
        for path, allow in TWO_METHODS.items():
            with self.subTest(path):
                options = self.client.options(path)
                self.assertEqual((options.status_code, options.headers['allow'], options.text), (200, allow, ''))
                self.assert_safe(options.headers)
            for method in {'GET', 'POST', 'PUT', 'PATCH', 'DELETE'} - {*allow.split(', ')}:
                with self.subTest(path, method=method):
                    response = self.client.request(method, path, json={})
                    self.assert_refused(response, 405, NOT_ALLOWED)
                    self.assertNotIn('allow', response.headers)


class PageTests(RoutesTestCase):
    def test_the_page_is_filled_for_the_stored_theme(self):
        light, dark = ('light', 'false', 'Dark mode'), ('dark', 'true', 'Light mode')
        for stored, (theme, pressed, label) in ((None, dark), ('light', light), ('dark', dark), ('purple', dark)):
            with self.subTest(stored):
                if stored:
                    self.execute("INSERT OR REPLACE INTO preferences VALUES ('theme', ?)", stored)
                page = self.client.get('/')
                self.assertEqual((page.status_code, page.headers['content-type']), (200, 'text/html; charset=utf-8'))
                self.assertIn(f'<html lang="en" data-theme="{theme}">', page.text)
                self.assertIn(f'aria-pressed="{pressed}"', page.text)
                self.assertIn(f'<span id="theme-label" class="sr-only">{label}</span>', page.text)
                self.assertNotIn('{{', page.text)
                self.assertTrue(page.text.endswith('</html>'))
                self.assert_safe(page.headers)

    def test_the_quote_credit_names_zenquotes_with_its_link(self):
        self.assertIn('href="https://zenquotes.io/" target="_blank" rel="noopener noreferrer" hidden>'
                      'Inspirational quotes provided by ZenQuotes API</a>', self.client.get('/').text)

    def test_static_files_come_from_their_folder_only(self):
        # Python's own list names the type of a script, and 3.11 has the older name. Browsers take both.
        for name, kinds in (('app.js', ('text/javascript; charset=utf-8', 'application/javascript')), ('app.css', ('text/css; charset=utf-8',))):
            file = self.client.get(f'/static/{name}')
            self.assertEqual(file.status_code, 200)
            self.assertIn(file.headers['content-type'], kinds)
            self.assertEqual(file.content, (HERE / 'static' / name).read_bytes())
            self.assert_safe(file.headers)
        for path in ('/static', '/static/', '/static/missing.js', '/static/..', '/static/../app.py', '/static/../templates/index.html', '/static//etc/passwd',
                     '/static/\0', '/static/' + 'a' * 5000):
            with self.subTest(path[:40]):
                status, headers, body = self.raw('GET', path)
                self.assertEqual((status, body.decode()), (404, '{"error":"' + NOT_FOUND + '"}\n'))
                self.assert_safe(headers)
        self.assertEqual(self.client.put('/static/app.js', json={}).status_code, 405)

    def test_only_a_plain_file_of_the_static_folder_is_served(self):
        folder = self.root / 'web' / 'static'
        (folder / 'folder').mkdir(parents=True)
        for file in (folder / 'app.js', folder / '.hidden.js', self.root / 'private.js'):
            file.write_text('// ' + file.name)
        os.mkfifo(folder / 'pipe.js')
        for name, target in (('outside.js', self.root / 'private.js'), ('inside.js', folder / 'app.js'), ('nowhere.js', folder / 'gone.js'), ('circle.js', folder / 'circle.js')):
            (folder / name).symlink_to(target)
        with patch('next_chapter.web.app.HERE', folder.parent):
            client = TestClient(create_app(self.root / 'tracker.sqlite3', self.root / 'calendar.json'), base_url='http://localhost', follow_redirects=False)
        with patch.object(TERMINAL, 'stream', StringIO()):
            for name in ('folder', '.hidden.js', 'pipe.js', 'outside.js', 'inside.js', 'nowhere.js', 'circle.js'):
                with self.subTest(name):
                    self.assert_refused(client.get(f'/static/{name}'), 404, NOT_FOUND)
        self.assertEqual((client.get('/static/app.js').status_code, client.get('/static/app.js').text), (200, '// app.js'))

    def test_a_static_file_gives_one_range_and_refuses_the_others(self):
        content = (HERE / 'static' / 'app.css').read_bytes()
        size = len(content)
        for wanted, part in (('bytes=0-9', slice(0, 10)), ('bytes=5-', slice(5, None)), ('bytes=-5', slice(-5, None)), (f'bytes={size - 1}-{size * 2}', slice(-1, None))):
            with self.subTest(wanted):
                response = self.client.get('/static/app.css', headers={'Range': wanted})
                self.assertEqual((response.status_code, response.content), (206, content[part]))
                self.assert_safe(response.headers)
        for wanted in (f'bytes={size}-', 'bytes=9-2', 'bytes=-0', 'bytes=-', 'bytes=0-1,5-6', 'items=0-5', 'x', '', 'bytes=' + '9' * 5000 + '-'):
            with self.subTest(wanted[:20]):
                self.assert_refused(self.client.get('/static/app.css', headers={'Range': wanted}), 416, 'The server cannot provide the requested range.')

    def test_many_static_files_at_once_do_not_wait_for_each_other(self):
        # A plain handler holds one of the 40 threads. One that asked for a second thread would wait forever here.
        async def load(count):
            async with AsyncClient(transport=ASGITransport(self.app), base_url='http://localhost') as client:
                return await asyncio.wait_for(asyncio.gather(*(client.get('/static/app.js') for _ in range(count))), 5)

        self.assertEqual({response.status_code for response in asyncio.run(load(100))}, {200})

    def test_a_doubled_slash_leads_to_a_static_file_too(self):
        response = self.client.get('/static//app.js')
        self.assertEqual((response.status_code, response.headers['location']), (308, 'http://localhost/static/app.js'))


class BrokenContentTests(RoutesTestCase):
    def broken(self, target, name):
        """A client of an app whose content file is missing, and every route of that module."""
        with patch.object(target, name, self.root / 'missing'), self.assertLogs('next_chapter.web.app', 'WARNING'):
            app = create_app(self.root / 'tracker.sqlite3', self.root / 'calendar.json')
        prefix = '/api/' + target.__name__.rpartition('.')[2]
        routes = [(method, re.sub(r'\{\w+(:int)?\}', '1', route.path)) for route in app.routes for method in route.methods
                  if (route.path + '/').startswith(prefix + '/')]
        self.assertEqual(len(routes), 6)
        return TestClient(app, base_url='http://localhost', follow_redirects=False), routes

    def test_every_route_of_the_module_answers_503_before_it_does_anything(self):
        for module, name, kind, body in ((prep, 'CURRICULUM_PATH', 'text/plain; charset=utf-8', prep.UNAVAILABLE),
                                         (connect, 'CONTENT_PATH', 'application/json', '{"error":"' + connect.UNAVAILABLE + '"}\n')):
            client, routes = self.broken(module, name)

            async def read():
                raise AssertionError('the body was read')

            async def unread(scope, _receive, send, app=client.app):
                await app(scope, read, send)

            watched = TestClient(unread, base_url='http://localhost', follow_redirects=False)
            with patch('next_chapter.web.app.sqlite3.connect', side_effect=AssertionError('the database was opened')):
                for method, path in routes:
                    with self.subTest(path, method=method):
                        response = watched.request(method, path, json=None if method == 'GET' else {})
                        self.assertEqual((response.status_code, response.headers['content-type'], response.text), (503, kind, body))
                        self.assert_safe(response.headers)

    def test_the_guards_come_first(self):
        for module, name in ((prep, 'CURRICULUM_PATH'), (connect, 'CONTENT_PATH')):
            client, routes = self.broken(module, name)
            for method, path in routes:
                with self.subTest(path, method=method):
                    self.assert_refused(client.request(method, path, json={}, headers={'Host': 'evil.example'}), 400, "Host 'evil.example' is not trusted.")
                    if method != 'GET':
                        self.assert_refused(client.request(method, path, json={}, headers={'Origin': 'http://evil.example'}), 403, 'Cross-origin writes are not allowed.')


class ModuleTests(RoutesTestCase):
    def test_every_module_stands_behind_the_guards(self):
        for module, path in WRITES.items():
            with self.subTest(module):
                self.assertEqual(self.client.head(path).status_code, 405)
                self.assertEqual(self.client.head(READS[module]).status_code, 405)
                self.assert_refused(self.client.put(path, json={}, headers={'Origin': 'http://evil.example'}), 403, 'Cross-origin writes are not allowed.')
                self.assert_refused(self.client.put(path, content='{}', headers={'Content-Type': 'text/plain'}), 400, 'Send application/json.')
                broken = self.client.put(path, content='{', headers=JSON)
                self.assertEqual(broken.status_code, 400)
                self.assert_safe(broken.headers)

    def test_a_name_in_the_address_does_not_choose_the_entry(self):
        entry = dict(kind='leetcode', name='Two Sum', date='2026-12-01')
        first = self.client.post('/api/activities', json=entry).json()
        second = self.client.post(f'/api/activities?activity_id={first["id"]}', json=entry | {'name': 'Three Sum'})
        self.assertEqual(second.status_code, 201)
        self.assertEqual([item['name'] for item in self.client.get('/api/activities').json()['items']], ['Three Sum', 'Two Sum'])

    def test_a_warning_and_a_crash_reach_the_terminal(self):
        with patch.object(TERMINAL, 'stream', StringIO()) as terminal:
            with patch('next_chapter.applications.tracking.task_row', side_effect=RuntimeError('boom')):
                self.client.post('/api/tasks/gym', json={})
            with patch.object(prep, 'CURRICULUM_PATH', self.root / 'missing'):
                create_app(self.root / 'tracker.sqlite3', self.root / 'calendar.json')
        self.assertRegex(terminal.getvalue(), r'(?m)^\[[-\d]+ [\d:,]+\] ERROR in answers: Exception on /api/tasks/gym \[POST\]\nTraceback ')
        self.assertIn('\nRuntimeError: boom\n', terminal.getvalue())
        self.assertRegex(terminal.getvalue(), r'(?m)^\[[-\d]+ [\d:,]+\] WARNING in prep: Could not load Prep curriculum: ')


class ConnectionTests(RoutesTestCase):
    def setUp(self):
        super().setUp()
        self.opened = opened = []
        real = sqlite3.connect

        class Watched(sqlite3.Connection):
            closed = False

            def close(self):
                self.closed = True
                super().close()

        def watched(*args, **options):
            conn = real(*args, **options, factory=Watched)
            opened.append(weakref.ref(conn))
            return conn

        self.enterContext(patch('sqlite3.connect', watched))

    def assert_connections(self, count):
        """This many were opened, and none is still open."""
        gc.collect()
        self.assertEqual(len(self.opened), count)
        self.assertEqual([conn() for conn in self.opened if conn() and not conn().closed], [])
        self.opened.clear()

    def test_a_request_has_one_connection_and_closes_it(self):
        fails = {'tracking': 'next_chapter.applications.tracking.iso_date', 'prep': 'next_chapter.prep.role_tracks', 'connect': 'next_chapter.connect.for_user'}
        for module, function in fails.items():
            with self.subTest(module):
                # Connect asks the job search for its list, and that opens connections of its own.
                with patch.object(self.app.state.job_radar, 'ranked_jobs', return_value=[]):
                    self.assertEqual(self.client.get(READS[module]).status_code, 200)
                self.assert_connections(1)
                with patch(function, side_effect=RuntimeError('boom')), patch.object(TERMINAL, 'stream', StringIO()):
                    self.assert_refused(self.client.get(READS[module]), 500, CRASHED)
                self.assert_connections(1)

    def test_the_job_search_leaves_no_connection_open(self):
        self.assertEqual(self.client.get(READS['job_search']).status_code, 200)
        self.assertTrue(self.opened)
        self.assert_connections(len(self.opened))
        with patch('next_chapter.jobs.job_search.active_sources', side_effect=RuntimeError('boom')), patch.object(TERMINAL, 'stream', StringIO()):
            self.assert_refused(self.client.get(READS['job_search']), 500, CRASHED)
        self.assertTrue(self.opened)
        self.assert_connections(len(self.opened))

    def test_the_lesson_writer_closes_its_own_connection(self):
        writer = self.app.state.prep_writer
        # A crash of the tool needs a second connection, to store that the lesson failed.
        for error, count, sentence in ((CodexFailure('Not written.', 'auth'), 1, 'Not written.'), (RuntimeError('boom'), 2, 'Writing failed. Press Retry.')):
            with self.subTest(error):
                self.client.post(f'/api/prep/items/{ITEM}/lesson', json={})
                self.assert_connections(1)
                writer.generator.side_effect = error
                writer.pending.put(ITEM)
                with patch.object(TERMINAL, 'stream', StringIO()):
                    writer.run()
                writer.generator.side_effect = None  # The error holds the frame, and the frame holds the connection.
                error.__traceback__ = None
                self.assert_connections(count)
                self.assertEqual(self.execute('SELECT status, error FROM prep_lessons WHERE item_id=?', ITEM), [('failed', sentence)])
                self.opened.clear()


class ImportTests(TestCase):
    def test_nothing_of_flask_is_imported(self):
        files = list(HERE.parent.rglob('*.py'))
        self.assertGreater(len(files), 30)
        for file in files:
            for node in ast.walk(ast.parse(file.read_text(encoding='utf-8'))):
                names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else [node.module or ''] if isinstance(node, ast.ImportFrom) else []
                for name in names:
                    self.assertNotIn(name.partition('.')[0].lower(), ('flask', 'werkzeug', 'jinja2', 'a2wsgi'), file)


if __name__ == '__main__':
    main()
