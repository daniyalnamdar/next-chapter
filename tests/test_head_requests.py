"""A HEAD request reaches no route, because a route that also writes could take it for a write."""
import re
from unittest.mock import patch

from fastapi.routing import APIRoute
from test_fact_sheet import IDLE, FactSheetTestCase, make_pdf
from test_user_profile import EMPTY_PROFILE, FULL_PROFILE


class HeadRequestTests(FactSheetTestCase):
    def test_head_starts_no_draft(self):
        self.upload(make_pdf())
        with patch('next_chapter.materials.fact_sheet.codex_json') as ai:
            for headers in ({'Origin': 'https://example.com'}, {}):
                with self.subTest(headers):
                    result = self.client.head('/api/fact-sheet/draft', headers=headers)
                    self.assertEqual(result.status_code, 405)
        self.assertIsNone(self.app.state.fact_sheet_drafts.thread)
        ai.assert_not_called()
        self.assertEqual(self.client.get('/api/fact-sheet/draft').json(), IDLE)

    def test_head_saves_no_profile(self):
        self.assertEqual(self.client.request('HEAD', '/api/profile', json=FULL_PROFILE).status_code, 405)
        self.assertEqual(self.client.get('/api/profile').json(), EMPTY_PROFILE)

    def test_no_route_is_reached(self):
        paths = {re.sub(r'\{\w+(:int)?\}', '1', route.path) for route in self.app.routes}
        self.assertLessEqual({'/', '/static/1', '/api/applications', '/api/jobs/1', '/api/prep/items/1', '/api/connect/people/1'}, paths)
        with patch.object(APIRoute, 'handle', side_effect=AssertionError('a route was reached')) as handle:
            for path in (*paths, '/static/app.js', '/no-such-page'):
                with self.subTest(path):
                    self.assertEqual(self.client.head(path).status_code, 405)
        handle.assert_not_called()
