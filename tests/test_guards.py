"""The guards stand in front of every route, those of web/app.py and those that a module registers."""
import asyncio
import json
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from next_chapter.web.app import create_app

LIMIT = 2 * 1024 * 1024
BOTH = {'role': '/api/role', 'tracking': '/api/preferences/theme'}  # both take a PUT, and both refuse {}
NOT_FOUND = 'The requested URL was not found on the server. If you entered the URL manually please check your spelling and try again.'
NOT_ALLOWED = 'The method is not allowed for the requested URL.'
TOO_LARGE = 'The data value transmitted exceeds the capacity limit.'
CRASHED = 'The server encountered an internal error and was unable to complete your request. Either the server is overloaded or there is an error in the application.'
STORAGE = 'Could not save or load data. Please retry; your form has been kept.'


class GuardsTestCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.app = create_app(self.root / 'tracker.sqlite3', self.root / 'calendar.json')
        self.client = TestClient(self.app, base_url='http://localhost', follow_redirects=False)

    def assert_refused(self, response, status, sentence):
        self.assertEqual((response.status_code, response.json()), (status, {'error': sentence}))
        self.assertEqual(response.headers['content-type'], 'application/json')
        self.assert_safe(response.headers)

    def assert_safe(self, headers):
        self.assertEqual((headers['cache-control'], headers['x-content-type-options']), ('no-store', 'nosniff'))
        self.assertIn("default-src 'self'", headers['content-security-policy'])

    def raw(self, method, path, *messages, headers=(), host=b'localhost:5055', **scope):
        """A request that the test client cannot write: the status, the headers and the body of the answer."""
        waiting, sent = list(messages or [{'type': 'http.request', 'body': b''}]), []

        async def receive():
            return waiting.pop(0) if waiting else await asyncio.sleep(60)

        async def send(message):
            sent.append(message)

        headers = [*headers] if host is None else [(b'host', host), *headers]
        scope = {'type': 'http', 'asgi': {'version': '3.0', 'spec_version': '2.3'}, 'http_version': '1.1', 'method': method, 'scheme': 'http',
                 'path': path, 'raw_path': path.encode(), 'query_string': b'', 'root_path': '', 'server': ('127.0.0.1', 5055),
                 'client': ('127.0.0.1', 50000), 'headers': headers} | scope
        asyncio.run(self.app(scope, receive, send))
        answer_headers = {name.decode(): value.decode() for name, value in sent[0]['headers']}
        return sent[0]['status'], answer_headers, b''.join(message.get('body', b'') for message in sent[1:])


class RefusedRequestTests(GuardsTestCase):
    def test_only_this_computer_is_a_host(self):
        for side, path in BOTH.items():
            for host in ('evil.example', 'localhost.evil.example', 'LOCALHOST', 'localhost:70000', ''):
                with self.subTest(side, host=host):
                    self.assert_refused(self.client.put(path, json={}, headers={'Host': host}), 400, f'Host {host!r} is not trusted.')
            for host in ('localhost', 'localhost:5055', '127.0.0.1', '127.0.0.1:5055'):
                with self.subTest(side, host=host):
                    self.assertNotIn('trusted', self.client.put(path, json={}, headers={'Host': host}).text)

    def test_without_a_host_header_the_server_counts(self):
        for side, path in BOTH.items():
            with self.subTest(side):
                self.assertEqual(self.raw('GET', path, host=None)[0], self.client.get(path).status_code)
                for server, name in ((None, ''), (('/tmp/socket', None), '/tmp/socket:None'), (('evil.example', 5055), 'evil.example:5055')):
                    for method, headers in (('GET', []), ('PUT', [(b'content-type', b'application/json')]), ('PUT', [(b'origin', b'http://localhost')])):
                        status, answer_headers, body = self.raw(method, path, headers=headers, host=None, server=server)
                        self.assertEqual((status, json.loads(body)), (400, {'error': f'Host {name!r} is not trusted.'}))
                        self.assert_safe(answer_headers)
                self.assertEqual(self.raw('HEAD', path, host=None, server=None)[0], 405)

    def test_a_foreign_page_cannot_write(self):
        for side, path in BOTH.items():
            for origin in ('http://evil.example', 'http://localhost:5055', 'https://localhost', 'null'):
                with self.subTest(side, origin=origin):
                    self.assert_refused(self.client.put(path, json={}, headers={'Origin': origin}), 403, 'Cross-origin writes are not allowed.')
            for host, origin in (('localhost', 'http://localhost'), ('localhost:80', 'http://localhost'), ('127.0.0.1:5055', 'http://127.0.0.1:5055')):
                with self.subTest(side, origin=origin):
                    self.assertEqual(self.client.put(path, json={}, headers={'Host': host, 'Origin': origin}).status_code, 400)

    def test_a_write_is_sent_as_json(self):
        for side, path in BOTH.items():
            for kind in ('text/plain', 'application/x-www-form-urlencoded', 'text/json', ''):
                with self.subTest(side, kind=kind):
                    self.assert_refused(self.client.put(path, content='{}', headers={'Content-Type': kind}), 400, 'Send application/json.')
            for kind in ('application/json; charset=utf-8', 'Application/JSON', 'application/merge-patch+json'):
                with self.subTest(side, kind=kind):
                    self.assertNotEqual(self.client.put(path, content='{}', headers={'Content-Type': kind}).json()['error'], 'Send application/json.')

    def test_when_two_rules_apply_the_order_decides(self):
        evil, foreign, text = {'Host': 'evil.example'}, {'Origin': 'http://evil.example'}, {'Content-Type': 'text/plain'}
        long = {'Content-Length': str(LIMIT + 1)}
        cases = (('HEAD', evil | foreign, 405, None),
                 ('PUT', evil | foreign, 400, "Host 'evil.example' is not trusted."),
                 ('PUT', evil | text, 400, 'Send application/json.'),
                 ('PUT', foreign | text, 403, 'Cross-origin writes are not allowed.'),
                 ('PUT', text | long, 400, 'Send application/json.'),
                 ('PATCH', long, 405, NOT_ALLOWED),
                 ('PATCH', evil, 400, "Host 'evil.example' is not trusted."),
                 ('GET', evil, 400, "Host 'evil.example' is not trusted."))
        for side, path in BOTH.items():
            for method, headers, status, sentence in cases:
                with self.subTest(side, method=method, headers=headers):
                    response = self.client.request(method, path, content=b'{}', headers={'Content-Type': 'application/json'} | headers)
                    if sentence:
                        self.assert_refused(response, status, sentence)
                    else:
                        self.assertEqual((response.status_code, response.content), (status, b''))
        self.assert_refused(self.client.post('/no-such-page', content=b'{}', headers={'Content-Type': 'application/json'} | long), 404, NOT_FOUND)
        self.assert_refused(self.client.get('/no-such-page', headers=evil), 400, "Host 'evil.example' is not trusted.")

    def test_head_never_reaches_a_route(self):
        paths = [route.path.replace(':int', '').format(application_id=1, job_id=1, revision_id=1, pack_id=1, account_id='claude', item_id=1, activity_id=1, day='2026-12-27', key='x', name='app.js')
                 for route in self.app.routes]
        self.assertGreater(len(paths), 40)
        with patch.object(APIRoute, 'handle', side_effect=AssertionError('a route was reached')) as handle:
            for path in paths:
                with self.subTest(path):
                    response = self.client.head(path)
                    self.assertEqual(response.status_code, 405)
                    self.assert_safe(response.headers)
                    self.assertEqual(self.raw('head', path)[0], 405)
        handle.assert_not_called()

    def test_a_method_in_small_letters_is_the_same_method(self):
        status, _, body = self.raw('put', '/api/role')
        self.assertEqual((status, json.loads(body)), (400, {'error': 'Send application/json.'}))


class BodyTests(GuardsTestCase):
    def test_a_body_may_have_two_megabytes_and_not_one_byte_more(self):
        for side, path in BOTH.items():
            for size in (LIMIT, LIMIT + 1):
                body = b'{"a":"' + b'x' * (size - 8) + b'"}'
                pieces = [body[start:start + 100_000] for start in range(0, size, 100_000)]
                for length, content in (('with a length', body), ('without a length', iter(pieces))):
                    with self.subTest(side, size=size, length=length):
                        response = self.client.put(path, content=content, headers={'Content-Type': 'application/json'})
                        self.assertEqual('transfer-encoding' in response.request.headers, length == 'without a length')
                        if size > LIMIT:
                            self.assert_refused(response, 413, TOO_LARGE)
                        else:
                            self.assertEqual(response.status_code, 400)
                            self.assertNotEqual(response.json()['error'], TOO_LARGE)

    def test_a_length_of_thousands_of_digits_is_too_long(self):
        for side, path in BOTH.items():
            for digits in (21, 5000):
                length = (b'content-length', b'9' * digits)
                usual = [self.client.request(method, path, json={}).status_code for method in ('GET', 'HEAD', 'PATCH')]
                for method, wanted in zip(('GET', 'HEAD', 'PATCH', 'PUT'), (*usual, 413)):
                    with self.subTest(side, method=method, digits=digits):
                        status, headers, body = self.raw(method, path, headers=[(b'content-type', b'application/json'), length])
                        self.assertEqual(status, wanted)
                        self.assert_safe(headers)
                        if method == 'PUT':
                            self.assertEqual(json.loads(body), {'error': TOO_LARGE})
                status, _, body = self.raw('PUT', path, headers=[length])
                self.assertEqual((status, json.loads(body)), (400, {'error': 'Send application/json.'}))

    def test_a_body_without_a_length_is_read(self):
        headers = {'Content-Type': 'application/json'}
        self.assertEqual(self.client.put('/api/setup', content=iter([b'{"finished"', b': true}']), headers=headers).json()['finished'], True)
        self.assertEqual(self.client.put('/api/preferences/theme', content=iter([b'{"theme":', b' "dark"}']), headers=headers).status_code, 200)

    def test_a_cv_that_is_too_large_keeps_its_own_sentence(self):
        response = self.client.put('/api/cv', content=b'x' * (LIMIT + 1), headers={'Content-Type': 'application/json'})
        self.assert_refused(response, 400, 'The CV must be at most 1,400,000 bytes.')

    def test_half_a_body_does_not_pass_for_an_empty_one(self):
        # This route takes an empty body for {}, and would then empty the context.
        with patch.object(self.app.state.preparations, 'update_context') as update:
            status, _, body = self.raw('PUT', '/api/jobs/1/preparation', {'type': 'http.request', 'body': b'{"context":', 'more_body': True},
                                       {'type': 'http.disconnect'}, headers=[(b'content-type', b'application/json'), (b'content-length', b'50')])
        self.assertEqual((status, list(json.loads(body))), (400, ['error']))
        update.assert_not_called()


class AnswerTests(GuardsTestCase):
    def test_the_answers_of_the_frameworks_look_like_ours(self):
        for method, path, status, sentence in (
            ('GET', '/no-such-page', 404, NOT_FOUND), ('GET', '/api/role/', 404, NOT_FOUND),
            ('PUT', '/api/applications/x', 404, NOT_FOUND), ('GET', '/api/materials/x/download', 404, NOT_FOUND), ('PATCH', '/api/jobs/x', 404, NOT_FOUND),
            ('PATCH', '/api/role', 405, NOT_ALLOWED), ('GET', '/api/applications/1', 405, NOT_ALLOWED), ('DELETE', '/api/preferences/theme', 405, NOT_ALLOWED),
        ):
            with self.subTest(method=method, path=path):
                self.assert_refused(self.client.request(method, path, json={}), status, sentence)

    def test_odd_request_lines_get_the_guards_too(self):
        for method, path in (('OPTIONS', '*'), ('GET', 'http://localhost/api/role')):
            with self.subTest(path):
                status, headers, body = self.raw(method, path)
                self.assertEqual((status, json.loads(body)), (404, {'error': NOT_FOUND}))
                self.assert_safe(headers)
        self.assertEqual(self.raw('HEAD', '*')[0], 405)

    def test_a_number_that_is_too_long_is_an_unknown_address(self):
        paths = {route.path for route in self.app.routes if ':int}' in route.path}
        self.assertEqual(len(paths), 18)
        with self.assertNoLogs(level='ERROR'):
            for path in paths:
                for digits in (20, 30, 5000):
                    for method in ('GET', 'POST', 'PUT', 'PATCH', 'DELETE'):
                        with self.subTest(path, digits=digits, method=method):
                            address = re.sub(r'\{\w+:int\}', '9' * digits, path)
                            self.assert_refused(self.client.request(method, address, json={}), 404, NOT_FOUND)

    def test_a_number_may_have_the_digits_of_any_script(self):
        file = self.root / 'Alex-Morgan-resume.pdf'
        file.write_bytes(b'%PDF-')
        with patch.object(self.app.state.preparations, 'material', return_value=file) as material:
            for number in ('3', '003', '٣', '३'):
                self.assertEqual(self.client.get(f'/api/materials/{number}/download').status_code, 200)
                material.assert_called_with(3)

    def test_options_names_the_methods_of_an_address(self):
        for path, methods in (('/api/cv', {'GET', 'HEAD', 'OPTIONS', 'PUT', 'DELETE'}), ('/api/ai/providers/claude/sign-in', {'POST', 'DELETE', 'OPTIONS'}),
                              ('/api/preferences/theme', {'PUT', 'OPTIONS'})):
            with self.subTest(path):
                response = self.client.options(path)
                self.assertEqual((response.status_code, response.content, set(response.headers['allow'].split(', '))), (200, b'', methods))
                self.assert_safe(response.headers)

    def test_a_doubled_slash_leads_to_the_real_address(self):
        for path in ('/api//role?a=b', '/api///role?a=b'):
            response = self.client.get(path)
            self.assertEqual((response.status_code, response.headers['location']), (308, 'http://localhost/api/role?a=b'))
            self.assert_safe(response.headers)

    def test_the_first_value_counts_when_a_name_comes_twice(self):
        self.assertEqual(self.client.get('/api/applications?status=x&status=Applied').status_code, 400)
        self.assertEqual(self.client.get('/api/applications?status=Applied&status=x').status_code, 200)

    def test_a_crash_is_answered_and_logged(self):
        with patch('next_chapter.web.app.read_profile', side_effect=RuntimeError('boom')), self.assertLogs('next_chapter.web.app', 'ERROR') as logs:
            self.assert_refused(self.client.get('/api/profile'), 500, CRASHED)
        self.assertIn('Exception on /api/profile [GET]', logs.output[0])
        self.assertIn('RuntimeError: boom', logs.output[0])

    def test_a_download_keeps_the_name_and_the_range(self):
        for name, header in (('Alex-Morgan-resume.pdf', 'filename=Alex-Morgan-resume.pdf'), ('Alex Morgan CV.pdf', 'filename="Alex Morgan CV.pdf"'),
                             ('Zoë-Example-resume.pdf', "filename=Zoe-Example-resume.pdf; filename*=UTF-8''Zo%C3%AB-Example-resume.pdf")):
            file = self.root / name
            file.write_bytes(bytes(range(100)))
            with self.subTest(name), patch.object(self.app.state.preparations, 'material', return_value=file):
                for kind, disposition in (('download', 'attachment'), ('preview', 'inline')):
                    whole = self.client.get(f'/api/materials/1/{kind}')
                    self.assertEqual((whole.status_code, whole.content, whole.headers['content-type']), (200, file.read_bytes(), 'application/pdf'))
                    self.assertEqual(whole.headers['content-disposition'], f'{disposition}; {header}')
                    self.assertEqual(whole.headers['accept-ranges'], 'bytes')
                    self.assert_safe(whole.headers)
                for wanted, part in (('bytes=0-9', slice(0, 10)), ('bytes=90-', slice(90, None)), ('bytes=-5', slice(-5, None)), ('bytes=99-500', slice(99, None))):
                    answer = self.client.get('/api/materials/1/preview', headers={'Range': wanted})
                    self.assertEqual((answer.status_code, answer.content), (206, file.read_bytes()[part]))
                for wanted in ('bytes=100-', 'bytes=9-2', 'bytes=-0', 'bytes=-', 'bytes=0-1,5-6', 'x', ''):
                    self.assert_refused(self.client.get('/api/materials/1/preview', headers={'Range': wanted}), 416, 'The server cannot provide the requested range.')

    def test_a_range_of_thousands_of_digits_is_refused_in_our_words(self):
        file = self.root / 'Alex-Morgan-resume.pdf'
        file.write_bytes(bytes(range(100)))
        many = '9' * 5000
        with patch.object(self.app.state.preparations, 'material', return_value=file):
            for kind in ('download', 'preview'):
                for wanted in (f'bytes={many}-', f'bytes=0-{many}', f'bytes=-{many}'):
                    with self.subTest(kind, wanted=wanted[:10]):
                        self.assert_refused(self.client.get(f'/api/materials/1/{kind}', headers={'Range': wanted}), 416, 'The server cannot provide the requested range.')
                # An end far behind the file is still the end of the file.
                self.assertEqual(self.client.get(f'/api/materials/1/{kind}', headers={'Range': 'bytes=90-' + '9' * 20}).content, bytes(range(90, 100)))


class ConnectionTests(GuardsTestCase):
    def setUp(self):
        super().setUp()
        self.opened, self.closed = opened, closed = [], []
        connect = sqlite3.connect

        class Watched(sqlite3.Connection):
            def close(self):
                closed.append(self)
                super().close()

        def watched(*args, **options):
            opened.append((options, connect(*args, **options, factory=Watched)))
            return opened[-1][1]

        patcher = patch('next_chapter.web.app.sqlite3.connect', watched)
        patcher.start()
        self.addCleanup(patcher.stop)

    def assert_one_connection(self):
        self.assertEqual((len(self.opened), self.closed), (1, [self.opened[0][1]]))
        self.assertEqual(self.opened[0][0]['timeout'], 10)
        self.opened.clear()
        self.closed.clear()

    def test_each_request_has_one_connection_and_closes_it(self):
        self.assertEqual(self.client.get('/api/profile').status_code, 200)
        self.assert_one_connection()
        self.assertEqual(self.client.put('/api/writing-rules', json={}).status_code, 400)
        self.assert_one_connection()
        for error in (RuntimeError('boom'), sqlite3.OperationalError('database is locked')):
            with self.subTest(error), patch('next_chapter.web.app.read_profile', side_effect=error), self.assertLogs('next_chapter.web.app', 'ERROR'):
                self.assertGreaterEqual(self.client.get('/api/profile').status_code, 500)
            self.assert_one_connection()

    def test_the_connection_is_set_up_and_may_change_threads(self):
        found = []

        def read_profile(conn):
            thread = Thread(target=lambda: found.append((conn.execute('PRAGMA foreign_keys').fetchone()[0], conn.row_factory)))
            thread.start()
            thread.join()
            return {}

        with patch('next_chapter.web.app.read_profile', read_profile):
            self.assertEqual(self.client.get('/api/profile').status_code, 200)
        self.assertEqual(found, [(1, sqlite3.Row)])

    def test_a_database_error_has_its_sentence_on_every_route(self):
        with sqlite3.connect(self.root / 'tracker.sqlite3') as conn:
            conn.execute('ALTER TABLE preferences RENAME TO away')
        conn.close()
        for path in ('/api/role', '/'):
            with self.subTest(path), self.assertLogs('next_chapter.web.app', 'ERROR') as logs:
                self.assert_refused(self.client.get(path), 503, STORAGE)
            self.assertIn('Database error: no such table: preferences', logs.output[0])


if __name__ == '__main__':
    unittest.main()
