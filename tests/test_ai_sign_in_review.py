import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from next_chapter.ai import providers
from next_chapter.web.app import create_app


class SignInRequestTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        folder = Path(temporary.name)
        environment = patch.dict('os.environ', {'JOB_PROVIDERS_FILE': str(folder / 'providers.json')})
        environment.start()
        self.addCleanup(environment.stop)
        with patch('next_chapter.ai.providers.atexit') as at_exit:
            self.app = create_app(database=folder / 'tracker.sqlite3', calendar_path=folder / 'calendar.json')
        self.addCleanup(self.app.state.job_radar.stop.set)
        self.addCleanup(at_exit.register.call_args.args[0])
        self.process = Mock(spec=subprocess.Popen)
        self.process.poll.return_value = None
        for replacement in (patch('next_chapter.ai.providers.subprocess.Popen', return_value=self.process),
                            patch('next_chapter.ai.providers.program', return_value='/example/codex'),
                            patch('next_chapter.ai.providers.threading.Timer')):
            replacement.start()
            self.addCleanup(replacement.stop)
        self.start = providers.subprocess.Popen
        self.url = '/api/ai/providers/codex/sign-in'

    def test_concurrent_posts_start_only_one_process(self):
        at_lookup = Barrier(2, timeout=5)

        def find_program(_account):
            at_lookup.wait()
            return '/example/codex'

        def start_one(_request):
            with TestClient(self.app, base_url='http://localhost', follow_redirects=False) as client:
                response = client.post(self.url, json={})
                return response.status_code, response.json()

        with patch('next_chapter.ai.providers.program', side_effect=find_program), ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(start_one, range(2)))

        self.assertEqual(results, [(200, {'signing_in': True})] * 2)
        self.start.assert_called_once()

    def test_delete_needs_local_origin_and_json(self):
        with TestClient(self.app, base_url='http://localhost', follow_redirects=False) as client:
            self.assertEqual(client.post(self.url, json={}).status_code, 200)
            for options, expected in (
                ({}, 400),
                ({'json': {}, 'headers': {'Origin': 'https://example.com'}}, 403),
                ({'json': {}, 'headers': {'Origin': 'null'}}, 403),
                ({'json': {}, 'headers': {'Host': 'example.com'}}, 400),
            ):
                with self.subTest(options=options):
                    self.assertEqual(client.request('DELETE', self.url, **options).status_code, expected)
            self.process.terminate.assert_not_called()

            preflight = client.options(self.url, headers={
                'Origin': 'https://example.com', 'Access-Control-Request-Method': 'DELETE',
            })
            self.assertNotIn('Access-Control-Allow-Origin', preflight.headers)
            self.process.terminate.assert_not_called()

            response = client.request('DELETE', self.url, json={}, headers={'Origin': 'http://localhost'})
            self.assertEqual((response.status_code, response.json()), (200, {'signing_in': False}))
            self.process.terminate.assert_called_once()
