"""The app as a whole: the page, the static files, the shared objects and what every answer has."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from next_chapter.web.app import HERE, create_app

SHARED = ('job_radar', 'preparations', 'connect_content', 'application_workflow', 'fact_sheet_drafts', 'calendar_connection',
          'news_cache', 'prep_writer', 'reading_cache')


class ShellTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.app = create_app(self.root / 'tracker.sqlite3', self.root / 'calendar.json')
        self.client = TestClient(self.app, base_url='http://localhost', follow_redirects=False)

    def assert_safe(self, response):
        self.assertEqual((response.headers['cache-control'], response.headers['x-content-type-options']), ('no-store', 'nosniff'))
        self.assertIn("default-src 'self'", response.headers['content-security-policy'])

    def test_the_documentation_pages_of_fastapi_are_off(self):
        for path in ('/docs', '/redoc', '/docs/oauth2-redirect'):
            with self.subTest(path):
                response = self.client.get(path)
                self.assertEqual((response.status_code, list(response.json())), (404, ['error']))
                self.assert_safe(response)
                self.assertEqual(self.client.head(path).status_code, 405)

    def test_the_shared_objects_are_on_the_state_of_the_app(self):
        for name in SHARED:
            with self.subTest(name):
                self.assertIsNotNone(getattr(self.app.state, name, None))

    def test_a_file_download_arrives_whole(self):
        file = self.root / 'Alex Morgan CV.pdf'
        file.write_bytes(bytes(range(256)) * 1000)
        with patch.object(self.app.state.preparations, 'material', return_value=file):
            response = self.client.get('/api/materials/1/download')
        self.assertEqual((response.status_code, response.headers['content-type']), (200, 'application/pdf'))
        self.assertEqual(response.headers['content-disposition'], 'attachment; filename="Alex Morgan CV.pdf"')
        self.assertEqual(response.headers['content-length'], '256000')
        self.assertEqual(response.content, file.read_bytes())
        self.assert_safe(response)

    def test_the_page_and_a_static_file_arrive(self):
        page = self.client.get('/')
        self.assertEqual((page.status_code, page.headers['content-type']), (200, 'text/html; charset=utf-8'))
        self.assertIn('/static/app.js', page.text)
        self.assert_safe(page)
        script = self.client.get('/static/app.js')
        self.assertEqual(script.status_code, 200)
        self.assertEqual(script.content, (HERE / 'static' / 'app.js').read_bytes())
        self.assert_safe(script)
        unchanged = self.client.get('/static/app.js', headers={'If-None-Match': script.headers['etag']})
        self.assertEqual((unchanged.status_code, unchanged.content), (304, b''))

    def test_head_is_refused_without_a_body(self):
        for path in ('/', '/static/app.js', '/api/applications', '/no-such-page'):
            with self.subTest(path):
                response = self.client.head(path)
                self.assertEqual((response.status_code, response.content), (405, b''))
                self.assert_safe(response)

    def test_a_redirect_is_seen_and_not_followed(self):
        response = self.client.get('/api//profile')
        self.assertEqual(response.status_code, 308)
        self.assertEqual(response.headers['location'], 'http://localhost/api/profile')

    def test_a_body_over_two_megabytes_is_refused(self):
        limit = 2 * 1024 * 1024
        for size, status in ((limit, 400), (limit + 1, 413)):
            with self.subTest(size=size):
                body = json.dumps({'note': ''})
                body = json.dumps({'note': 'x' * (size - len(body))})
                self.assertEqual(len(body), size)
                response = self.client.post('/api/applications', content=body, headers={'Content-Type': 'application/json'})
                self.assertEqual(response.status_code, status)


if __name__ == '__main__':
    unittest.main()
