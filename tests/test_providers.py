import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from next_chapter.ai import codex_runner
from next_chapter.materials import preparations
from next_chapter.ai import providers
from next_chapter.web.app import create_app
from next_chapter.ai.codex_runner import CodexFailure, codex_json


def setUpModule():
    """No test here can find a real claude or codex, or this computer's saved accounts, even when a check breaks."""
    folder = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(folder.cleanup)
    environment = patch.dict('os.environ', {'PATH': folder.name, 'HOME': folder.name, 'JOB_PROVIDERS_FILE': folder.name + '/none.json'})
    environment.start()
    unittest.addModuleCleanup(environment.stop)
    os.environ.pop('JOB_CODEX_MODEL', None)


def usage_limit():
    return subprocess.CompletedProcess([], 1, '', 'ERROR: usage_limit reached')


def write_result(args, **kwargs):
    Path(args[args.index('-o') + 1]).write_text('{"ok":true}')
    return subprocess.CompletedProcess(args, 0, '', '')


WORK = {'label': 'Codex work', 'kind': 'codex', 'home': '~/.codex-work', 'enabled': True}


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.previous = os.environ.get('JOB_PROVIDERS_FILE')
        os.environ['JOB_PROVIDERS_FILE'] = self.folder.name + '/ai-providers.json'

    def tearDown(self):
        if self.previous is None:
            os.environ.pop('JOB_PROVIDERS_FILE', None)
        else:
            os.environ['JOB_PROVIDERS_FILE'] = self.previous
        self.folder.cleanup()

    def use_both(self, fallback=False, audit='codex-work'):
        data = providers.load()
        data['accounts']['codex-work'] = dict(WORK)
        data['tasks']['generation'] = 'codex'
        data['tasks']['audit'] = audit
        data['fallback']['order'] = ['codex', 'codex-work']
        data['fallback']['enabled'] = fallback
        providers.save(data)

    def test_defaults_use_claude(self):
        config = providers.load()
        self.assertEqual(config['tasks'], {'generation': 'claude', 'audit': 'claude', 'ranking': 'claude'})
        self.assertFalse(config['fallback']['enabled'])
        self.assertEqual([name for name, _ in providers.route('audit')], ['claude'])
        self.assertIsNone(providers.account_env(config['accounts']['claude']))
        self.assertIsNone(providers.account_env(config['accounts']['codex']))

    def test_claude_runs_without_tools_and_returns_structured_output(self):
        def run(args, **kwargs):
            self.assertEqual(args[args.index('--tools') + 1], '')
            self.assertEqual(args[args.index('--setting-sources') + 1], '')
            self.assertEqual(args[args.index('--model') + 1], 'sonnet')
            self.assertEqual(args[args.index('--effort') + 1], 'medium')
            self.assertEqual(kwargs['input'], 'x')
            return subprocess.CompletedProcess(args, 0, json.dumps({'is_error': False, 'structured_output': {'ok': True}}), '')
        with patch.dict('os.environ', {'JOB_PROVIDERS_FILE': os.environ['JOB_PROVIDERS_FILE']}, clear=True), \
                patch('next_chapter.ai.codex_runner.shutil.which', return_value='/bin/claude'), patch('next_chapter.ai.codex_runner.subprocess.run', side_effect=run):
            self.assertEqual(codex_json('x', {}, '/tmp', 'Draft generation'), {'ok': True})
        self.assertEqual(codex_runner.last_used()['label'], 'Claude Code')
        self.assertEqual(codex_runner.generator_settings()['model'], 'sonnet')

    def test_claude_failures_are_categorised_without_echoing_output(self):
        for result, expected in [({'is_error': True, 'result': 'Claude AI usage limit reached|private facts'}, 'usage or rate limit'),
                                 ({'is_error': True, 'result': 'Invalid API key · Please run /login private facts'}, 'claude auth login'),
                                 ({'is_error': False, 'result': 'private facts'}, 'exited unexpectedly')]:
            done = subprocess.CompletedProcess([], 1 if result['is_error'] else 0, json.dumps(result), '')
            with patch('next_chapter.ai.codex_runner.shutil.which', return_value='/bin/claude'), patch('next_chapter.ai.codex_runner.subprocess.run', return_value=done):
                with self.assertRaisesRegex(CodexFailure, expected) as error:
                    codex_json('x', {}, '/tmp', 'Source audit')
            self.assertNotIn('private facts', str(error.exception))

    def test_added_account_uses_its_own_login_folder(self):
        self.use_both()
        seen = []

        def run(args, **kwargs):
            seen.append(kwargs.get('env'))
            return write_result(args)
        with patch('next_chapter.ai.codex_runner.shutil.which', return_value='/bin/codex'), patch('next_chapter.ai.codex_runner.subprocess.run', side_effect=run):
            codex_json('x', {}, '/tmp', 'Draft generation', task='generation')
            codex_json('x', {}, '/tmp', 'Source audit', task='audit')
        self.assertIsNone(seen[0])
        self.assertEqual(seen[1]['CODEX_HOME'], str(Path('~/.codex-work').expanduser()))
        self.assertEqual(codex_runner.last_used()['label'], 'Codex work')

    def test_stage_selects_task_when_none_is_given(self):
        self.use_both()
        seen = []
        with patch('next_chapter.ai.codex_runner.shutil.which', return_value='/bin/codex'), patch('next_chapter.ai.codex_runner.subprocess.run', side_effect=lambda a, **k: (seen.append(k.get('env')), write_result(a))[1]):
            codex_json('x', {}, '/tmp', 'Source audit')
        self.assertIn('CODEX_HOME', seen[0])

    def test_no_fallback_unless_switched_on(self):
        self.use_both(fallback=False)
        with patch('next_chapter.ai.codex_runner.shutil.which', return_value='/bin/codex'), patch('next_chapter.ai.codex_runner.subprocess.run', return_value=usage_limit()) as run:
            with self.assertRaisesRegex(RuntimeError, 'usage or rate limit'):
                codex_json('x', {}, '/tmp', 'Source audit')
        self.assertEqual(run.call_count, 1)

    def test_fallback_moves_on_usage_limit_and_is_recorded(self):
        self.use_both(fallback=True, audit='codex')
        calls = []

        def run(args, **kwargs):
            calls.append(kwargs.get('env'))
            return usage_limit() if kwargs.get('env') is None else write_result(args)
        with patch('next_chapter.ai.codex_runner.shutil.which', return_value='/bin/codex'), patch('next_chapter.ai.codex_runner.subprocess.run', side_effect=run):
            self.assertEqual(codex_json('x', {}, '/tmp', 'Source audit'), {'ok': True})
        self.assertEqual(len(calls), 2)
        used = codex_runner.last_used()
        self.assertTrue(used['fallback'])
        self.assertEqual(used['label'], 'Codex work')

    def test_fallback_ignores_non_account_failures(self):
        self.use_both(fallback=True, audit='codex')
        bad = subprocess.CompletedProcess([], 1, '', 'ERROR: invalid_json_schema')
        with patch('next_chapter.ai.codex_runner.shutil.which', return_value='/bin/codex'), patch('next_chapter.ai.codex_runner.subprocess.run', return_value=bad) as run:
            with self.assertRaises(CodexFailure):
                codex_json('x', {}, '/tmp', 'Source audit')
        self.assertEqual(run.call_count, 1)

    def test_both_accounts_failing_reports_each(self):
        self.use_both(fallback=True, audit='codex')
        with patch('next_chapter.ai.codex_runner.shutil.which', return_value='/bin/codex'), patch('next_chapter.ai.codex_runner.subprocess.run', return_value=usage_limit()):
            with self.assertRaisesRegex(RuntimeError, 'Tried in order: Codex: usage limit; Codex work: usage limit'):
                codex_json('x', {}, '/tmp', 'Source audit')

    def test_added_account_sign_in_hint(self):
        self.use_both()
        denied = subprocess.CompletedProcess([], 1, '', 'ERROR: 401 Unauthorized')
        with patch('next_chapter.ai.codex_runner.shutil.which', return_value='/bin/codex'), patch('next_chapter.ai.codex_runner.subprocess.run', return_value=denied):
            with self.assertRaisesRegex(RuntimeError, r'CODEX_HOME=~/\.codex-work codex login'):
                codex_json('x', {}, '/tmp', 'Source audit')

    def test_validation(self):
        base = providers.load()
        for bad, message in [
            ({'tasks': {'nonsense': 'codex'}}, 'Unknown task'),
            ({'tasks': {'audit': 'codex-z'}}, 'unknown account'),
            ({'accounts': {'gem': {'kind': 'gemini'}}}, 'kind must be claude, codex or custom'),
            ({'fallback': {'enabled': 'yes'}}, 'true or false'),
            ({'other': 1}, 'may only contain'),
        ]:
            with self.assertRaisesRegex(ValueError, message):
                providers.save(bad)
        data = {'accounts': {**base['accounts'], 'codex-work': WORK | {'enabled': False}}, 'tasks': {'audit': 'codex-work'}}
        with self.assertRaisesRegex(ValueError, 'switched off'):
            providers.save(data)
        self.assertEqual(providers.load()['tasks'], base['tasks'])

    def test_broken_file_falls_back_to_defaults(self):
        Path(os.environ['JOB_PROVIDERS_FILE']).write_text('{broken')
        self.assertEqual(providers.load()['tasks']['audit'], 'claude')

    def test_provider_label_is_recorded_for_materials(self):
        with patch('next_chapter.materials.preparations.run_codex_json', return_value={}), patch('next_chapter.materials.preparations.last_used', return_value={'label': 'Codex work', 'fallback': True}):
            preparations.codex_json('x', preparations.AUDIT_SCHEMA)
        self.assertEqual(preparations._providers_used.labels['audit'], 'Codex work (fallback)')


class ProviderApiTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.previous = os.environ.get('JOB_PROVIDERS_FILE')
        os.environ['JOB_PROVIDERS_FILE'] = self.folder.name + '/ai-providers.json'
        self.app = create_app(database=self.folder.name + '/tracker.sqlite3', calendar_path=self.folder.name + '/calendar.json')
        self.client = TestClient(self.app, base_url='http://localhost', follow_redirects=False)

    def tearDown(self):
        radar = self.app.state.job_radar
        radar.stop.set()
        if radar.thread:
            radar.thread.join(timeout=1)
        if self.previous is None:
            os.environ.pop('JOB_PROVIDERS_FILE', None)
        else:
            os.environ['JOB_PROVIDERS_FILE'] = self.previous
        self.folder.cleanup()

    def test_read_and_change_choices(self):
        payload = self.client.get('/api/ai/providers').json()
        self.assertFalse(payload['custom'])
        self.assertEqual(set(payload['tasks']), {'generation', 'audit', 'ranking'})
        config = payload['config']
        config['accounts']['codex-work'] = WORK
        config['tasks']['audit'] = 'codex-work'
        response = self.client.put('/api/ai/providers', json=config)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get('/api/ai/providers').json()['config']['tasks']['audit'], 'codex-work')

    def test_bad_choice_is_rejected_without_saving(self):
        response = self.client.put('/api/ai/providers', json={'tasks': {'audit': 'codex-work'}})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(os.path.exists(os.environ['JOB_PROVIDERS_FILE']))

    def test_connection_test_reports_login_state(self):
        with patch('next_chapter.ai.providers.login_status', return_value=dict(ok=False, detail='Login folder ~/.codex-work does not exist yet.')):
            result = self.client.post('/api/ai/providers/codex/test', json={}).json()
            self.assertEqual(self.client.post('/api/ai/providers/missing/test', json={}).status_code, 404)
        self.assertFalse(result['ok'])
        self.assertIn('does not exist', result['detail'])

    def test_live_test_uses_only_the_chosen_account(self):
        config = providers.load()
        config['accounts']['codex-work'] = WORK | {'enabled': False}
        providers.save(config)
        with patch('next_chapter.ai.providers.login_status', return_value=dict(ok=True, detail='Logged in')), \
                patch('next_chapter.ai.codex_runner.run_account', return_value={'ok': True}) as live:
            result = self.client.post('/api/ai/providers/codex-work/test', json={'live': True}).json()
        self.assertTrue(result['ok'])
        self.assertEqual(live.call_count, 1)
        self.assertEqual(live.call_args.args[-1]['label'], 'Codex work')


if __name__ == '__main__':
    unittest.main()
