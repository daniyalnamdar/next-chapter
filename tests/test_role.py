import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from next_chapter.jobs import criteria
from next_chapter.jobs import role
from next_chapter.web.app import create_app


EMPTY_ROLE = dict(role='', technologies=[], years=0, level='')
FULL_ROLE = dict(role='devops', technologies=['Kubernetes', 'Terraform', 'Go'], years=5, level='senior')
# What Alex Morgan works with, for every test that depends on a role.
ALEX_ROLE = dict(role='backend', technologies=['Symfony', 'PHP', 'Python', 'Django', 'PostgreSQL', 'Docker', 'AWS', 'Redis'],
                 years=5, level='mid')
PRESETS = json.loads(role.CONTENT_PATH.read_text(encoding='utf-8'))
DEVOPS = next(entry for entry in PRESETS if entry['id'] == 'devops')
AI = ['LLM', 'Claude', 'Claude Code', 'Codex', 'ChatGPT', 'GitHub Copilot', 'Cursor', 'AI agents', 'RAG', 'MCP', 'OpenAI API', 'AI']


def work_as(test, **changes):
    """Declare the user's role for one test. create_app takes over the stored role, so call this after it."""
    stored = ALEX_ROLE | changes
    criteria.use_role(stored, role.preset(stored['role']))
    test.addCleanup(criteria.use_role, EMPTY_ROLE, None)


class RoleContentTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'roles.json'
        self.addCleanup(role.presets.cache_clear)

    def load(self, text):
        self.path.write_text(text, encoding='utf-8')
        role.presets.cache_clear()
        with patch.object(role, 'CONTENT_PATH', self.path):
            return role.presets()

    def test_shipped_roles(self):
        self.assertEqual([(entry['id'], entry['label']) for entry in PRESETS], [
            ('backend', 'Backend'), ('frontend', 'Frontend'), ('fullstack', 'Full-stack'),
            ('devops', 'DevOps / SRE'), ('mobile', 'Mobile'), ('data', 'Data')])
        for entry in PRESETS:
            with self.subTest(role=entry['id']):
                self.assertEqual(set(entry), {'id', 'label', 'summary', 'titles', 'technologies'})
                self.assertIsInstance(entry['summary'], str)
                self.assertTrue(0 < len(entry['summary']) <= 90)
                for field, least, most in (('titles', 4, 8), ('technologies', 12, 20)):
                    self.assertIsInstance(entry[field], list)
                    self.assertTrue(least <= len(entry[field]) <= most)
                    for item in entry[field]:
                        self.assertIsInstance(item, str)
                        self.assertEqual(item, item.strip())
                        self.assertTrue(1 <= len(item) <= 40)
                    self.assertEqual(len({item.casefold() for item in entry[field]}), len(entry[field]))

    def test_preset(self):
        self.assertEqual(role.preset('devops'), DEVOPS)
        self.assertIsNone(role.preset('astronaut'))
        self.assertIsNone(role.preset(''))

    def test_changing_a_preset_leaves_the_shared_copy_intact(self):
        role.preset('devops')['technologies'].clear()
        self.assertEqual(role.preset('devops'), DEVOPS)

    def test_file_is_read_once(self):
        role.presets.cache_clear()
        with patch.object(Path, 'read_text', autospec=True, side_effect=Path.read_text) as read:
            role.preset('backend')
            role.preset('data')
        self.assertEqual(read.call_count, 1)

    def test_a_broken_file_names_the_problem(self):
        first = PRESETS[0]
        broken = [
            ('line 1', '{'), ('list of roles', '{}'), ('list of roles', '[]'), ('Role 1 must be an object', '["backend"]'),
            ('missing the label', [{key: value for key, value in first.items() if key != 'label'}]),
            ("unknown field 'salary'", [first | {'salary': 1}]),
            ('Role 1 id must not be empty', [first | {'id': ''}]),
            ('Role 1 label must be text', [first | {'label': 7}]),
            ('Role 1 summary must be at most 90', [first | {'summary': 'A' * 91}]),
            ('Role 1 titles must be a list', [first | {'titles': 'Developer'}]),
            ('Role 1 titles must have 4 to 8', [first | {'titles': first['titles'][:3]}]),
            ('Role 1 technologies must have 12 to 20', [first | {'technologies': first['technologies'] + ['Rust']}]),
            ('Role 1 technologies must have 12 to 20 different', [first | {'technologies': ['Java'] + first['technologies'][:12]}]),
            ('Role 2 id repeats', [first, first]),
        ]
        for problem, content in broken:
            with self.subTest(problem=problem):
                with self.assertRaises(RuntimeError) as caught:
                    self.load(content if isinstance(content, str) else json.dumps(content))
                self.assertIn('content/roles.json', str(caught.exception))
                self.assertIn(problem, str(caught.exception))


class RoleApiTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / 'tracker.sqlite3'
        self.client = TestClient(create_app(self.database), base_url='http://localhost', follow_redirects=False)

    def test_never_saved(self):
        result = self.client.get('/api/role')
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json(), EMPTY_ROLE)

    def test_presets_route_answers_the_content_file(self):
        result = self.client.get('/api/role/presets')
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json(), PRESETS)

    def test_the_ai_technologies_are_one_list_beside_the_roles(self):
        result = self.client.get('/api/role/ai-technologies')
        self.assertEqual((result.status_code, result.json()), (200, AI))
        names = {name.casefold() for name in AI}
        for entry in PRESETS:
            with self.subTest(role=entry['id']):
                self.assertEqual(names & {name.casefold() for name in entry['technologies']}, set())

    def test_picked_ai_technologies_are_saved_like_any_other(self):
        picked = FULL_ROLE | {'technologies': ['Go', *AI]}
        self.assertEqual(self.client.put('/api/role', json=picked).json(), picked)
        self.assertEqual(self.client.get('/api/role').json(), picked)

    def test_save_trims_drops_repeats_and_persists(self):
        result = self.client.put('/api/role', json=FULL_ROLE | {
            'technologies': ['  Kubernetes ', 'Terraform', 'kubernetes', 'Go\n', 'TERRAFORM']})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json(), FULL_ROLE)
        self.assertEqual(TestClient(create_app(self.database), base_url='http://localhost', follow_redirects=False).get('/api/role').json(), FULL_ROLE)

    def test_repeats_do_not_count_towards_the_limit(self):
        tools = [f'Tool {n}' for n in range(30)]
        result = self.client.put('/api/role', json=FULL_ROLE | {'technologies': ['tool 0', *tools]})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()['technologies'], ['tool 0', *tools[1:]])

    def test_head_is_refused_and_saves_nothing(self):
        result = self.client.request('HEAD', '/api/role', json=FULL_ROLE)
        self.assertEqual(result.status_code, 405)
        self.assertEqual(result.content, b'')
        self.assertEqual(self.client.get('/api/role').json(), EMPTY_ROLE)

    def test_limits_are_inclusive(self):
        for payload in (EMPTY_ROLE, FULL_ROLE | {'years': 60, 'technologies': ['A' * 40] + [f'Tool {n}' for n in range(29)]}):
            with self.subTest(payload=payload):
                result = self.client.put('/api/role', json=payload)
                self.assertEqual(result.status_code, 200)
                self.assertEqual(result.json(), payload)

    def test_invalid_roles_leave_saved_role_intact(self):
        self.assertEqual(self.client.put('/api/role', json=FULL_ROLE).status_code, 200)
        invalid = [('role', []), ('salary', FULL_ROLE | {'salary': 1})]
        invalid.extend((field, {key: value for key, value in FULL_ROLE.items() if key != field}) for field in FULL_ROLE)
        invalid.extend((field, FULL_ROLE | {field: value}) for field, value in (
            ('role', 'astronaut'), ('role', 'Backend'), ('role', None), ('role', ['backend']),
            ('technologies', 'Go'), ('technologies', None), ('technologies', [7]), ('technologies', ['  ']),
            ('technologies', ['A' * 41]), ('technologies', ['Go\nRust']), ('technologies', ['Go\u2028Rust']),
            ('technologies', ['\ud800']), ('technologies', ['\u200b']), ('technologies', ['Go\tRust']),
            ('technologies', [f'Tool {n}' for n in range(31)]),
            ('years', -1), ('years', 61), ('years', 2.5), ('years', '5'), ('years', True), ('years', None),
            ('level', 'principal'), ('level', None), ('level', ['senior']),
        ))
        for field, payload in invalid:
            with self.subTest(field=field, payload=payload):
                result = self.client.put('/api/role', content=json.dumps(payload), headers={'Content-Type': 'application/json'})
                self.assertEqual(result.status_code, 400)
                self.assertIn(field, result.json()['error'].lower())
                self.assertEqual(self.client.get('/api/role').json(), FULL_ROLE)

    def test_write_requires_json_and_same_origin(self):
        self.assertEqual(self.client.put('/api/role', content='{}').status_code, 400)
        self.assertEqual(self.client.put('/api/role', json=FULL_ROLE,
                                         headers={'Origin': 'https://example.com'}).status_code, 403)
        self.assertEqual(self.client.get('/api/role').json(), EMPTY_ROLE)
