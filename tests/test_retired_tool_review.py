"""Independent checks for saved accounts after retiring a built-in tool."""
import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from next_chapter.ai import codex_runner, providers
from next_chapter.web.app import create_app


class RetiredToolReviewTests(unittest.TestCase):
    OLD = 'antigravity'

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        home = self.root / 'home'
        home.mkdir()
        environment = {
            'PATH': '/usr/bin:/bin', 'HOME': str(home), 'JOB_CODEX_MODEL': '', 'CODEX_HOME': '',
            'TRACKER_DATABASE': str(self.root / 'tracker.sqlite3'),
            'TRACKER_CALENDAR': str(self.root / 'calendar.json'),
            'JOB_CAREER_WORKSPACE': str(self.root / 'workspace'),
            'JOB_CRITERIA_FILE': str(self.root / 'criteria.json'),
            'JOB_PROVIDERS_FILE': str(self.root / 'providers.json'),
        }
        for replacement in (
            patch.dict(os.environ, environment),
            patch('subprocess.run', side_effect=AssertionError('Unexpected tool process')),
            patch('subprocess.Popen', side_effect=AssertionError('Unexpected tool process')),
        ):
            replacement.start()
            self.addCleanup(replacement.stop)
        self.app = create_app(environment['TRACKER_DATABASE'], environment['TRACKER_CALENDAR'])
        self.addCleanup(self.app.state.job_radar.stop.set)
        self.client = TestClient(self.app, base_url='http://localhost')
        # This is always the first request; no real installed tool can be checked.
        response = self.client.get('/api/ai/status')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.json()['accounts']), {'claude', 'codex'})
        self.assertTrue(all(state['found'] is False for state in response.json()['accounts'].values()))
        self.addCleanup(codex_runner.clear_last_used)

    def stored(self, accounts=None, tasks=None, order=None, fallback=True):
        saved = {
            'accounts': copy.deepcopy(accounts if accounts is not None else {
                'claude': {'kind': 'claude', 'label': 'Example Claude', 'model': 'opus', 'effort': 'high'},
                'codex': {'kind': 'codex', 'label': 'Example Codex', 'model': 'example-model', 'effort': 'low'},
                self.OLD: {'kind': self.OLD, 'enabled': True},
            }),
            'tasks': tasks if tasks is not None else dict.fromkeys(providers.TASKS, self.OLD),
            'fallback': {'enabled': fallback, 'order': order if order is not None else [self.OLD, 'codex', 'claude']},
        }
        text = json.dumps(saved, indent=2) + '\n'
        providers.path().write_text(text, encoding='utf-8')
        return saved, text

    def test_stored_shapes_are_removed_without_changing_other_choices_or_the_file(self):
        for account_id, account in (
            (self.OLD, {'kind': self.OLD, 'enabled': True}),
            (self.OLD, {'kind': self.OLD, 'enabled': False}),
            (self.OLD, {'enabled': True}),
            (self.OLD, {'enabled': False}),
            ('old-work', {'kind': self.OLD, 'model': 'old-model'}),
        ):
            for tasks in ({'generation': account_id, 'audit': 'claude', 'ranking': 'codex'},
                          dict.fromkeys(providers.TASKS, account_id)):
                with self.subTest(account_id=account_id, account=account, tasks=tasks):
                    saved, text = self.stored(accounts={
                        'claude': {'kind': 'claude', 'model': 'opus'},
                        'codex': {'kind': 'codex', 'model': 'example-model'}, account_id: account,
                    }, tasks=tasks, order=[account_id, 'codex', 'claude'])
                    config = providers.load()
                    self.assertEqual(set(config['accounts']), {'claude', 'codex'})
                    self.assertEqual(config['accounts']['claude']['model'], 'opus')
                    self.assertEqual(config['accounts']['codex']['model'], 'example-model')
                    self.assertEqual(config['tasks'], {task: 'codex' if name == account_id else name
                                                     for task, name in saved['tasks'].items()})
                    self.assertEqual(config['fallback']['order'], ['codex', 'claude'])
                    self.assertEqual(providers.path().read_text(), text)

    def test_implicit_old_builtin_and_an_old_only_file_keep_unrelated_tasks(self):
        for accounts in (None, {self.OLD: {'enabled': False}}):
            with self.subTest(accounts=accounts):
                saved = {'tasks': {'generation': self.OLD, 'audit': 'codex'},
                         'fallback': {'enabled': False, 'order': [self.OLD]}}
                if accounts is not None:
                    saved['accounts'] = accounts
                providers.path().write_text(json.dumps(saved))
                config = providers.load()
                self.assertEqual(config['tasks'], {'generation': 'claude', 'audit': 'codex', 'ranking': 'claude'})
                self.assertEqual(config['fallback'], {'enabled': False, 'order': []})

    def test_routes_and_status_do_not_expose_or_start_either_old_account(self):
        _, text = self.stored(accounts={self.OLD: {'kind': self.OLD}, 'old-work': {'kind': self.OLD}},
                              order=[self.OLD, 'old-work', 'codex'])
        for url in ('/', '/api/setup', '/api/ai/providers', '/api/ai/status'):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertNotIn(self.OLD, response.text.lower())
                self.assertNotIn('old-work', response.text)
        for name in (self.OLD, 'old-work'):
            for method, action, body in (('POST', 'test', {'live': True}), ('POST', 'sign-in', {}), ('DELETE', 'sign-in', {})):
                with self.subTest(name=name, method=method, action=action):
                    response = self.client.request(method, f'/api/ai/providers/{name}/{action}', json=body)
                    self.assertEqual((response.status_code, response.json()['error']), (404, 'Unknown account.'))
        self.assertEqual(providers.path().read_text(), text)

    def test_tasks_and_explicit_old_account_ids_never_reach_the_runner(self):
        for fallback in (False, True):
            self.stored(fallback=fallback)
            for task in providers.TASKS:
                for account_id in (None, self.OLD):
                    with self.subTest(fallback=fallback, task=task, account_id=account_id), patch(
                            'next_chapter.ai.codex_runner.run_account', return_value={'ok': True}) as run:
                        result = codex_runner.codex_json('Invented example', {}, self.root, task=task, account_id=account_id)
                        self.assertEqual(result, {'ok': True})
                        self.assertEqual(run.call_args.args[-1]['kind'], 'codex')
                        self.assertEqual(codex_runner.last_used()['account'], 'codex')

    def test_fallback_skips_retired_entries_and_keeps_the_other_order(self):
        self.stored(accounts={self.OLD: {'kind': self.OLD}, 'old-work': {'kind': self.OLD}},
                    tasks=dict.fromkeys(providers.TASKS, 'claude'), order=[self.OLD, 'old-work', 'codex', 'claude'])
        with patch('next_chapter.ai.codex_runner.run_account', side_effect=[
                codex_runner.CodexFailure('Example usage limit', 'usage'), {'ok': True}]) as run:
            self.assertEqual(codex_runner.codex_json('Invented example', {}, self.root), {'ok': True})
        self.assertEqual([call.args[-1]['kind'] for call in run.call_args_list], ['claude', 'codex'])
        self.assertEqual(codex_runner.last_used(), {'account': 'codex', 'label': 'Codex', 'fallback': True})

    def test_eight_accounts_and_nine_including_the_retired_builtin_save_with_a_backup(self):
        for retired in (False, True):
            with self.subTest(retired=retired):
                accounts = {
                    'claude': {'kind': 'claude', 'model': 'opus', 'effort': 'high'},
                    'codex': {'kind': 'codex', 'home': str(self.root / 'login'), 'model': 'example-model'},
                    **{f'work-{number}': {'kind': 'custom', 'label': f'Example {number}', 'command': ['example-tool', str(number)]}
                       for number in range(6)},
                }
                order = list(accounts)
                if retired:
                    accounts[self.OLD] = {'kind': self.OLD}
                    order.insert(0, self.OLD)
                tasks = {'generation': 'work-2', 'audit': 'codex', 'ranking': 'work-5'}
                _, text = self.stored(accounts=accounts, tasks=tasks, order=order)
                config = self.client.get('/api/ai/providers').json()['config']
                self.assertEqual(len(config['accounts']), 8)
                self.assertEqual(config['tasks'], tasks)
                self.assertEqual(config['fallback']['order'], [name for name in order if name != self.OLD])
                response = self.client.put('/api/ai/providers', json=config)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(json.loads(providers.path().read_text()), config)
                self.assertEqual(providers.load(), config)
                self.assertEqual(providers.path().with_suffix('.json.bak').read_text(), text)

    def test_explicit_retired_kind_is_refused_and_neither_file_nor_backup_changes(self):
        self.stored()
        backup = providers.path().with_suffix('.json.bak')
        backup.write_text('Example previous backup')
        before = providers.path().read_bytes()
        for name in (self.OLD, 'old-work'):
            config = providers.load()
            config['accounts'][name] = {'kind': self.OLD}
            response = self.client.put('/api/ai/providers', json=config)
            self.assertEqual((response.status_code, response.json()['error']),
                             (400, f'Account {name}: kind must be claude, codex or custom.'))
            self.assertEqual(providers.path().read_bytes(), before)
            self.assertEqual(backup.read_text(), 'Example previous backup')

    def test_migrated_tasks_choose_an_enabled_account_outside_the_remaining_order(self):
        self.stored(accounts={'claude': {'kind': 'claude', 'enabled': False},
                              'codex': {'kind': 'codex', 'enabled': True}, self.OLD: {'kind': self.OLD}},
                    order=[self.OLD])
        config = providers.load()
        self.assertEqual(config['tasks'], dict.fromkeys(providers.TASKS, 'codex'))
        response = self.client.put('/api/ai/providers', json=config)
        self.assertEqual(response.status_code, 200, response.text)

    def test_removing_the_only_enabled_account_does_not_run_a_disabled_account(self):
        self.stored(accounts={'claude': {'kind': 'claude', 'enabled': False},
                              'codex': {'kind': 'codex', 'enabled': False}, self.OLD: {'kind': self.OLD}},
                    order=[self.OLD, 'claude', 'codex'])
        with patch('next_chapter.ai.codex_runner.run_account', return_value={'ok': True}) as run:
            try:
                codex_runner.codex_json('Invented example', {}, self.root)
            except codex_runner.CodexFailure:
                pass  # A clear request to choose an account is fine when none is enabled.
        self.assertFalse(any(not call.args[-1]['enabled'] for call in run.call_args_list),
                         'Migration started an account the user had switched off')

    def test_builtin_discovery_and_account_environments_keep_their_previous_rules(self):
        config = providers.load()
        for name in ('claude', 'codex'):
            with self.subTest(name=name), patch('next_chapter.ai.providers.shutil.which', return_value=None) as which:
                providers.program(config['accounts'][name])
                self.assertEqual(which.call_args.args, (name,))
                self.assertEqual('path' in which.call_args.kwargs, name == 'claude')
        claude = config['accounts']['claude'] | {'home': str(self.root / 'ignored')}
        codex = config['accounts']['codex'] | {'home': str(self.root / 'codex-login')}
        self.assertIsNone(providers.account_env(claude))
        self.assertEqual(providers.account_env(codex)['CODEX_HOME'], codex['home'])
        self.assertEqual(providers.sign_in_command(codex), f'CODEX_HOME={codex["home"]} codex login')

    def test_an_old_id_explicitly_reused_for_codex_is_still_a_codex_account(self):
        config = providers.load()
        config['accounts'][self.OLD] = {'kind': 'codex', 'label': 'Example Codex account'}
        response = self.client.put('/api/ai/providers', json=config)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(providers.load()['accounts'][self.OLD]['kind'], 'codex')


if __name__ == '__main__':
    unittest.main()
