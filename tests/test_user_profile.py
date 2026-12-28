import json
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from next_chapter.web.app import create_app


EMPTY_PROFILE = dict(name='', email='', phone='', city='', country='', links=[])
FULL_PROFILE = dict(
    name='Alex Morgan', email='alex.morgan@example.com', phone='+1 (202) 555-0100',
    city='Lisbon', country='Portugal',
    links=[dict(label='Portfolio', url='https://example.com/portfolio'),
           dict(label='Projects & code', url='https://example.com/projects?view=all&sort=recent')],
)


class UserProfileTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / 'tracker.sqlite3'
        self.client = TestClient(create_app(self.database), base_url='http://localhost', follow_redirects=False)

    def test_default_profile(self):
        result = self.client.get('/api/profile')
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json(), EMPTY_PROFILE)

    def test_save_trims_fields_and_persists(self):
        payload = {key: f'  {value}  ' for key, value in FULL_PROFILE.items() if key != 'links'}
        payload['links'] = [{key: f'  {value}  ' for key, value in link.items()}
                            for link in FULL_PROFILE['links']]
        result = self.client.put('/api/profile', json=payload)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json(), FULL_PROFILE)
        self.assertEqual(TestClient(create_app(self.database), base_url='http://localhost', follow_redirects=False).get('/api/profile').json(), FULL_PROFILE)

    def test_invalid_profiles_leave_saved_profile_intact(self):
        self.assertEqual(self.client.put('/api/profile', json=FULL_PROFILE).status_code, 200)
        link = FULL_PROFILE['links'][0]
        invalid = [
            ('profile', []), ('name', {k: v for k, v in FULL_PROFILE.items() if k != 'name'}),
            ('nickname', FULL_PROFILE | {'nickname': 'Alex'}), ('city', FULL_PROFILE | {'city': 42}),
            ('name', FULL_PROFILE | {'name': 'A' * 101}),
            ('email', FULL_PROFILE | {'email': 'a' * 243 + '@example.com'}),
            ('phone', FULL_PROFILE | {'phone': '1' * 41}),
            ('city', FULL_PROFILE | {'city': 'A' * 81}),
            ('country', FULL_PROFILE | {'country': 'A' * 81}),
            ('phone', FULL_PROFILE | {'phone': '555.0100'}),
            ('links', FULL_PROFILE | {'links': {}}),
            ('links', FULL_PROFILE | {'links': [link] * 5}),
        ]
        invalid.extend(('email', FULL_PROFILE | {'email': address}) for address in
                       ('alex', '@example.com', 'alex@', 'alex@@example.com', 'alex@example', 'a lex@example.com'))
        invalid.extend((field, FULL_PROFILE | {'links': [item]}) for field, item in (
            ('links', 'Portfolio'), ('label', {'url': link['url']}), ('url', {'label': link['label']}),
            ('extra', link | {'extra': ''}), ('label', link | {'label': ''}),
            ('label', link | {'label': 'A' * 41}), ('label', link | {'label': 42}),
            ('url', link | {'url': 42}), ('url', link | {'url': 'https://example.com/' + 'a' * 300}),
            ('url', link | {'url': 'http://example.com'}), ('url', link | {'url': 'https:///path'}),
            ('url', link | {'url': 'https://example.com/with space'}),
            ('url', link | {'url': 'https://['}),
        ))
        for field, payload in invalid:
            with self.subTest(field=field, payload=payload):
                result = self.client.put('/api/profile', json=payload)
                self.assertEqual(result.status_code, 400)
                self.assertIn(field, result.json()['error'].lower())
                self.assertEqual(self.client.get('/api/profile').json(), FULL_PROFILE)

    def test_text_that_cannot_be_saved_names_the_field(self):
        self.assertEqual(self.client.put('/api/profile', json=FULL_PROFILE).status_code, 200)
        link = FULL_PROFILE['links'][0]
        for field, payload in [
            *((field, FULL_PROFILE | {field: 'A\ud800'}) for field in ('name', 'email', 'phone', 'city', 'country')),
            ('links label', FULL_PROFILE | {'links': [link | {'label': '\udfff'}]}),
            ('links url', FULL_PROFILE | {'links': [link | {'url': 'https://example.com/\ud800'}]}),
        ]:
            with self.subTest(field=field):
                result = self.client.put('/api/profile', content=json.dumps(payload), headers={'Content-Type': 'application/json'})
                self.assertEqual((result.status_code, result.json()),
                                 (400, {'error': f'{field} contains a character that cannot be saved.'}))
                self.assertEqual(self.client.get('/api/profile').json(), FULL_PROFILE)

    def test_write_requires_json_and_same_origin(self):
        self.assertEqual(self.client.put('/api/profile', content='{}').status_code, 400)
        self.assertEqual(self.client.put('/api/profile', json=FULL_PROFILE,
                                         headers={'Origin': 'https://example.com'}).status_code, 403)
        self.assertEqual(self.client.get('/api/profile').json(), EMPTY_PROFILE)
