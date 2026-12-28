import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from next_chapter.ai import codex_runner
from next_chapter.ai import providers
from next_chapter.web.app import create_app
from next_chapter.ai.codex_runner import CodexFailure, codex_json, generator_settings

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = {'type': 'object', 'properties': {'ok': {'type': 'boolean'}}, 'required': ['ok']}
PROMPT = 'private facts of Alex Morgan'


def setUpModule():
    """No test here can find a real claude or codex, or this computer's saved accounts, even when a check breaks."""
    folder = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(folder.cleanup)
    environment = patch.dict('os.environ', {'PATH': folder.name, 'HOME': folder.name, 'JOB_PROVIDERS_FILE': folder.name + '/none.json'})
    environment.start()
    unittest.addModuleCleanup(environment.stop)
    os.environ.pop('JOB_CODEX_MODEL', None)


class SettingsCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        environment = patch.dict('os.environ', {'JOB_PROVIDERS_FILE': str(self.folder / 'ai-providers.json')})
        environment.start()
        self.addCleanup(environment.stop)

    def save(self, name='claude', task=None, **fields):
        """Save the current settings with one account changed, and that account as the choice for every task."""
        config = providers.load()
        config['accounts'][name] = config['accounts'].get(name, {}) | fields
        if config['accounts'][name].get('enabled', True):
            config['tasks'] = dict.fromkeys(config['tasks'], task or name)
        return providers.save(config)

    def make_client(self):
        app = create_app(database=self.folder / 'tracker.sqlite3', calendar_path=self.folder / 'calendar.json')
        self.addCleanup(app.state.job_radar.stop.set)
        return TestClient(app, base_url='http://localhost', follow_redirects=False)


class DefaultTests(SettingsCase):
    def test_built_in_accounts(self):
        config = providers.load()
        self.assertEqual(config['accounts'], {
            'claude': {'label': 'Claude Code', 'kind': 'claude', 'home': '', 'enabled': True, 'model': 'sonnet', 'effort': 'medium'},
            'codex': {'label': 'Codex', 'kind': 'codex', 'home': '', 'enabled': True, 'model': '', 'effort': 'medium'},
        })
        self.assertEqual(set(config['tasks'].values()), {'claude'})
        self.assertEqual(config['fallback'], {'enabled': False, 'order': ['claude', 'codex']})

    def test_older_file_with_other_ids_keeps_working(self):
        saved = {
            'accounts': {
                'claude': {'label': 'My Claude', 'kind': 'claude', 'home': '', 'enabled': True},
                'first': {'label': 'First', 'kind': 'codex', 'home': '', 'enabled': True},
                'second': {'label': 'Second', 'kind': 'codex', 'home': '~/.codex-second', 'enabled': True},
            },
            'tasks': {'generation': 'first', 'audit': 'second', 'ranking': 'claude'},
            'fallback': {'enabled': True, 'order': ['first', 'second', 'claude']},
        }
        providers.path().write_text(json.dumps(saved))
        config = providers.load()
        self.assertEqual(config['tasks'], saved['tasks'])
        # The built-in tools always have a row, and a fallback that was switched on earlier sends nothing to a new one.
        self.assertEqual(list(config['accounts']), ['claude', 'codex', 'first', 'second'])
        self.assertEqual([name for name, _ in providers.route('audit')], ['second', 'first', 'claude'])
        self.assertEqual([(a['model'], a['effort']) for a in config['accounts'].values()],
                         [('sonnet', 'medium'), ('', 'medium'), ('', 'medium'), ('', 'medium')])
        self.assertEqual(config['accounts']['claude']['label'], 'My Claude')

    def test_saving_without_a_built_in_account_can_be_loaded_again(self):
        providers.save({'accounts': {'work': {'kind': 'claude', 'label': 'Work'}},
                        'tasks': dict.fromkeys(providers.TASKS, 'work')})
        self.assertEqual(list(providers.load()['accounts']), ['claude', 'codex', 'work'])
        self.assertEqual(generator_settings()['model'], 'sonnet')

    def test_six_accounts_besides_the_built_in_tools(self):
        accounts = {f'work-{n}': {'kind': 'codex'} for n in range(6)}
        self.assertEqual(len(providers.save({'accounts': accounts})['accounts']), 8)
        self.assertEqual(len(providers.save(providers.load())['accounts']), 8)
        for bad in (accounts | {'one-more': {'kind': 'codex'}}, {}):
            with self.assertRaisesRegex(ValueError, 'at most 6 besides'):
                providers.save({'accounts': bad})


class ModelAndEffortTests(SettingsCase):
    def test_accepted_values(self):
        for model in ('', 'opus', 'vendor/model:tag@2026-01_v1.5', 'm' * 60):
            self.assertEqual(self.save(model=model)['accounts']['claude']['model'], model)
        for effort in ('', 'low', 'medium', 'high', 'xhigh', 'max'):
            self.assertEqual(self.save(effort=effort)['accounts']['claude']['effort'], effort)

    def test_refused_values_name_the_field_and_are_not_saved(self):
        for fields, message in [({'model': 'm' * 61}, 'model must be'), ({'model': 'two words'}, 'model must be'),
                                *(({'model': f'a{sign}b'}, 'model must be') for sign in ';$`"\'\\(é\u0430'),
                                ({'model': '--dangerously-skip-permissions'}, 'not start with -'), ({'model': '-'}, 'not start with -'),
                                ({'model': 'opus\n'}, 'model must be'),
                                ({'model': None}, 'model must be'), ({'model': 5}, 'model must be'),
                                ({'effort': 'extreme'}, 'effort must be'), ({'effort': None}, 'effort must be'),
                                ({'effort': ['low']}, 'effort must be'), ({'kind': ['codex']}, 'kind must be')]:
            with self.subTest(fields), self.assertRaisesRegex(ValueError, message):
                self.save(**fields)
        self.assertFalse(providers.path().exists())

    def command(self, name):
        """The arguments the account's tool would get."""
        def run(args, **kwargs):
            self.args = args
            if '-o' in args:
                Path(args[args.index('-o') + 1]).write_text('{"ok": true}')
            return subprocess.CompletedProcess(args, 0, json.dumps({'structured_output': {'ok': True}}), '')
        with patch('next_chapter.ai.codex_runner.shutil.which', return_value='/bin/tool'), patch('next_chapter.ai.codex_runner.subprocess.run', side_effect=run):
            self.assertEqual(codex_json(PROMPT, SCHEMA, '/tmp', account_id=name), {'ok': True})
        return self.args

    def test_claude_command(self):
        args = self.command('claude')
        self.assertEqual((args[args.index('--model') + 1], args[args.index('--effort') + 1]), ('sonnet', 'medium'))
        self.save(model='opus', effort='high')
        args = self.command('claude')
        self.assertEqual((args[args.index('--model') + 1], args[args.index('--effort') + 1]), ('opus', 'high'))
        self.assertEqual(generator_settings(), dict(model='opus', reasoning_effort='high', model_source='AI settings'))
        self.save(model='', effort='')
        args = self.command('claude')
        self.assertNotIn('--model', args)
        self.assertNotIn('--effort', args)
        self.assertEqual(generator_settings(), dict(model='tool default', reasoning_effort='default', model_source='AI settings'))

    def test_codex_command(self):
        args = self.command('codex')
        self.assertNotIn('--model', args)
        self.assertEqual(args[args.index('-c') + 1], 'model_reasoning_effort="medium"')
        self.assertEqual(generator_settings('codex'), dict(model='tool default', reasoning_effort='medium', model_source='app default'))
        self.save('codex', model='example-model', effort='xhigh')
        args = self.command('codex')
        self.assertEqual(args[args.index('--model') + 1], 'example-model')
        self.assertEqual(args[args.index('-c') + 1], 'model_reasoning_effort="xhigh"')
        self.save('codex', model='', effort='')
        self.assertNotIn('-c', self.command('codex'))

    def test_environment_variable_wins_for_codex_only(self):
        self.save('codex', model='example-model')
        with patch.dict('os.environ', {'JOB_CODEX_MODEL': 'from-environment'}):
            args = self.command('codex')
            self.assertEqual(args[args.index('--model') + 1], 'from-environment')
            self.assertEqual(generator_settings(), dict(model='from-environment', reasoning_effort='medium', model_source='JOB_CODEX_MODEL'))
            args = self.command('claude')
            self.assertEqual(args[args.index('--model') + 1], 'sonnet')

    def test_model_failure_names_the_chosen_model_only(self):
        self.save(model='opus')
        denied = subprocess.CompletedProcess([], 1, json.dumps({'is_error': True, 'result': 'model not found'}), '')
        with patch('next_chapter.ai.codex_runner.shutil.which', return_value='/bin/claude'), patch('next_chapter.ai.codex_runner.subprocess.run', return_value=denied):
            with self.assertRaisesRegex(CodexFailure, 'model opus') as error:
                codex_json(PROMPT, SCHEMA, '/tmp')
        self.assertNotIn('sonnet', str(error.exception).lower())


class CallersAccountTests(SettingsCase):
    def used(self, account_id):
        with patch('next_chapter.ai.codex_runner.run_account', return_value={'ok': True}) as run:
            codex_json(PROMPT, SCHEMA, '/tmp', task='ranking', account_id=account_id)
        return run.call_args.args[-1]['label']

    def test_existing_account_is_used(self):
        self.save('codex')
        self.assertEqual(self.used('claude'), 'Claude Code')

    def test_missing_account_uses_the_route(self):
        self.save('codex')
        self.assertEqual(self.used('missing'), 'Codex')

    def test_switched_off_account_uses_the_route(self):
        self.save('codex')
        self.save('claude', enabled=False)
        self.assertEqual(self.used('claude'), 'Codex')

    def test_no_usable_account_is_a_plain_failure(self):
        with patch('next_chapter.ai.providers.route', return_value=[]), self.assertRaisesRegex(CodexFailure, 'no AI account is set'):
            codex_json(PROMPT, SCHEMA, '/tmp', account_id='missing')


class CustomCommandTests(SettingsCase):
    def use(self, body, *arguments):
        """Save an account that runs a small Python script."""
        script = self.folder / 'tool.py'
        script.write_text('import json, os, sys\nprompt = sys.stdin.read()\n' + body)
        self.save('mine', kind='custom', label='My tool', command=[sys.executable, str(script), *arguments])

    def failed_call(self, *expected):
        """Not named fail: unittest calls that method itself."""
        with self.assertRaises(CodexFailure) as error:
            codex_json(PROMPT, SCHEMA, '/tmp', 'Draft generation')
        for text in ('Draft generation', 'My tool', *expected):
            self.assertIn(text, str(error.exception))
        for text in ('private', 'Alex', 'secret output'):
            self.assertNotIn(text, str(error.exception))
        return error.exception

    def test_command_rules(self):
        for command, message in [(None, '1 to 20'), ([], '1 to 20'), (['x'] * 21, '1 to 20'), ('x', '1 to 20'),
                                 (['x', 5], '300 characters'), (['x', 'a' * 301], '300 characters'),
                                 (['x', 'a\0b'], '300 characters'), ([' '], 'start with a program')]:
            with self.subTest(command), self.assertRaisesRegex(ValueError, 'command.*' + message):
                self.save('mine', kind='custom', command=command)
        self.assertEqual(self.save('mine', kind='custom', command=['x'] + ['a' * 300] * 19)['accounts']['mine']['label'], 'mine')

    def test_schema_file_replaces_the_placeholder(self):
        self.use('schema = json.load(open(sys.argv[1]))\n'
                 'print(json.dumps({"ok": True, "schema": schema, "prompt": prompt, "rest": sys.argv[2:], "folder": os.getcwd()}))',
                 '{schema}', 'x{schema}', '$HOME; echo')
        result = codex_json(PROMPT, SCHEMA, '/tmp')
        self.assertEqual(result['schema'], SCHEMA)
        self.assertEqual(result['prompt'], PROMPT)
        self.assertEqual(result['rest'], ['x{schema}', '$HOME; echo'])
        self.assertIn('job-custom-', result['folder'])
        self.assertFalse(Path(result['folder']).exists())
        self.assertEqual(codex_runner.last_used(), dict(account='mine', label='My tool', fallback=False))
        self.assertEqual(generator_settings()['model_source'], 'custom command')

    def test_schema_joins_the_prompt_without_a_placeholder(self):
        self.use('print(json.dumps({"ok": True, "prompt": prompt}))')
        prompt = codex_json(PROMPT, SCHEMA, '/tmp')['prompt']
        self.assertTrue(prompt.startswith(PROMPT))
        self.assertIn('single JSON object', prompt)
        self.assertTrue(prompt.endswith(json.dumps(SCHEMA)))

    def test_answers_that_are_not_the_object_asked_for(self):
        # The list and the text hold the required key, so only the check for an object refuses them.
        for answer in ('secret output', '["ok"]', '"ok"', 'null', '{"other": "secret output"}', '{"ok": true} secret output', ''):
            with self.subTest(answer):
                self.use(f'print({answer!r})')
                self.failed_call('exit 0', 'category schema')

    def test_exit_code_and_category(self):
        self.use('print("secret output", prompt)\nprint("ERROR: usage limit, secret output", prompt, file=sys.stderr)\nsys.exit(7)')
        self.assertEqual(self.failed_call('exit 7', 'category usage').category, 'usage')
        self.use('print("{\\"ok\\": true}")\nsys.exit(3)')
        self.failed_call('exit 3', 'category other')

    def test_timeout_and_missing_program(self):
        self.use('')
        with patch('next_chapter.ai.codex_runner.subprocess.run', side_effect=subprocess.TimeoutExpired(PROMPT, 300, 'secret output')) as run:
            self.failed_call('timed out', 'no exit code', 'category connection')
        self.assertEqual(run.call_args.kwargs['timeout'], 300)
        self.assertNotIn('shell', run.call_args.kwargs)
        self.save('mine', command=[str(self.folder / 'missing')])
        self.failed_call('not found', 'no exit code', 'category other')


    def test_example_in_the_docs_works(self):
        example = (ROOT / 'docs' / 'ai-settings.md').read_text().split('```python\n')[1].split('```')[0]
        script = self.folder / 'my-tool.py'
        script.write_text(example)
        self.save('mine', kind='custom', label='My tool', command=[sys.executable, str(script), '{schema}'])
        self.assertEqual(codex_json(PROMPT, SCHEMA, '/tmp'), {'ok': True})
        with self.assertRaisesRegex(CodexFailure, 'exit 1, category schema'):
            codex_json(PROMPT, SCHEMA | {'required': ['ok', 'more']}, '/tmp')


class FailureNoteTests(SettingsCase):
    def test_every_failed_call_has_the_words_the_page_looks_for(self):
        words = 'previous materials are preserved'
        self.assertIn(f'/{words}/i.test(task.error', (ROOT / 'src' / 'next_chapter' / 'web' / 'static' / 'preparations.js').read_text())
        self.save('mine', kind='custom', command=['tool'])
        for name in ('claude', 'codex', 'mine'):
            for outcome in (None, subprocess.TimeoutExpired('tool', 300), OSError(), subprocess.CompletedProcess([], 1, '', ''),
                            subprocess.CompletedProcess([], 0, '', '')):
                with self.subTest(name, outcome=outcome), patch('next_chapter.ai.codex_runner.shutil.which', return_value=outcome and '/bin/tool'), \
                        patch('next_chapter.ai.codex_runner.subprocess.run', side_effect=[outcome]), self.assertRaises(CodexFailure) as error:
                    codex_json(PROMPT, SCHEMA, '/tmp', account_id=name)
                self.assertIn(words, str(error.exception).lower())


class StatusTests(SettingsCase):
    def status(self, found=True, version='2.0 (Tool)\nmore', code=0, claude=True, codex=True):
        """The route's answer when every program behaves as described."""
        self.commands = []

        def run(args, **kwargs):
            self.commands.append(args[1:])
            if args[1:] == ['--version']:
                self.assertEqual(kwargs['timeout'], 10)
                if isinstance(version, Exception):
                    raise version
                return subprocess.CompletedProcess(args, code, version, '')
            if args[1:] == ['auth', 'status']:
                return subprocess.CompletedProcess(args, 0, json.dumps({'loggedIn': claude, 'authMethod': 'example'}), '')
            self.assertEqual(args[1:], ['login', 'status'])
            return subprocess.CompletedProcess(args, 0 if codex else 1, '', 'Logged in' if codex else 'Not logged in')
        client = self.make_client()
        with patch('next_chapter.ai.providers.shutil.which', side_effect=lambda name, path=None: f'/bin/{name}' if found else None), \
                patch('next_chapter.ai.providers.subprocess.run', side_effect=run), patch('next_chapter.ai.codex_runner.run_account') as call:
            response = client.get('/api/ai/status')
        call.assert_not_called()
        self.assertEqual(response.status_code, 200)
        return response.json()['accounts']

    def test_found_and_signed_in(self):
        accounts = self.status()
        self.assertEqual(accounts, {
            'claude': dict(found=True, version='2.0 (Tool)', signed_in=True, detail='Signed in (example).',
                           signing_in=False, sign_in_failed=False, sign_in_command='claude auth login'),
            'codex': dict(found=True, version='2.0 (Tool)', signed_in=True, detail='Signed in.',
                          signing_in=False, sign_in_failed=False, sign_in_command='codex login'),
        })
        self.assertCountEqual(self.commands, [['--version'], ['auth', 'status'], ['--version'], ['login', 'status']])

    def test_signed_out(self):
        accounts = self.status(claude=False, codex=False)
        self.assertEqual([a['signed_in'] for a in accounts.values()], [False, False])
        self.assertIn('codex login', accounts['codex']['detail'])

    def test_not_found(self):
        self.save('mine', kind='custom', command=['tool'])
        for name, account in self.status(found=False).items():
            self.assertEqual((account['found'], account['version']), (False, ''))
            self.assertEqual(account['signed_in'], None if name == 'mine' else False)
            self.assertIn('PATH', account['detail'])
        self.assertEqual(self.commands, [])

    def test_version_that_fails_or_is_long(self):
        for outcome in (dict(code=1), dict(version=subprocess.TimeoutExpired('tool', 10)), dict(version=OSError()), dict(version='')):
            with self.subTest(outcome):
                account = self.status(**outcome)['codex']
                self.assertEqual((account['found'], account['version'], account['signed_in']), (True, '', True))
        self.assertEqual(self.status(version='v' * 100)['codex']['version'], 'v' * 80)

    def test_custom_command_is_never_run(self):
        calls = self.folder / 'calls'
        script = self.folder / 'stand-in'
        script.write_text(f'#!/bin/sh\necho "$@" >> "{calls}"\necho \'{{"ok": true}}\'\n')
        script.chmod(0o700)
        self.save('mine', kind='custom', label='My tool', command=[str(script), 'work'])
        account = self.make_client().get('/api/ai/status').json()['accounts']['mine']
        self.assertEqual(account, dict(found=True, version='', signed_in=None, signing_in=False, sign_in_failed=False, sign_in_command='',
                                       detail='The program was found; the app cannot check the sign-in of a custom command.'))
        self.assertFalse(calls.exists())
        codex_json(PROMPT, SCHEMA, '/tmp')
        self.assertEqual(calls.read_text(), 'work\n')

    def test_one_broken_account_does_not_hide_the_others(self):
        client = self.make_client()
        check = providers.account_status

        def broken(account):
            if account['kind'] == 'codex':
                raise RuntimeError('unexpected')
            return check(account)
        with patch('next_chapter.ai.providers.account_status', side_effect=broken), self.assertLogs('next_chapter.web.app', 'ERROR'):
            response = client.get('/api/ai/status')
        self.assertEqual(response.status_code, 200)
        accounts = response.json()['accounts']
        self.assertIn('PATH', accounts['claude']['detail'])
        self.assertEqual(accounts['codex'], dict(found=False, version='', signed_in=False, detail='This account could not be checked.',
                                                 signing_in=False, sign_in_failed=False, sign_in_command='codex login'))

    def test_claude_is_also_found_in_the_users_own_bin_folder(self):
        with patch('next_chapter.ai.providers.shutil.which') as which:
            providers.program(providers.load()['accounts']['claude'])
        self.assertEqual(which.call_args.args, ('claude',))
        self.assertTrue(which.call_args.kwargs['path'].endswith(str(Path.home() / '.local/bin')))


class RetiredToolTests(SettingsCase):
    """A file saved while the app still had Antigravity."""
    OLD = {'label': 'Antigravity', 'kind': 'antigravity', 'home': '', 'enabled': True, 'model': '', 'effort': ''}

    def write(self, **saved):
        providers.path().write_text(json.dumps(saved))
        return providers.path().read_text()

    def stored(self, **saved):
        return self.write(**{
            'accounts': {'claude': {'kind': 'claude', 'label': 'My Claude'}, 'antigravity': self.OLD,
                         'agy-work': {'kind': 'antigravity'}, 'mine': {'kind': 'custom', 'label': 'My tool', 'command': ['my-tool']}},
            'tasks': {'generation': 'antigravity', 'audit': 'agy-work', 'ranking': 'mine'},
            'fallback': {'enabled': True, 'order': ['antigravity', 'codex', 'agy-work', 'mine']}, **saved})

    def test_it_is_ignored_and_the_rest_is_kept_without_a_rewrite(self):
        text = self.stored()
        config = providers.load()
        self.assertEqual(list(config['accounts']), ['claude', 'codex', 'mine'])
        self.assertEqual(config['accounts']['claude']['label'], 'My Claude')
        # As for a removed tool: the first one in the fallback order that is switched on.
        self.assertEqual(config['tasks'], {'generation': 'codex', 'audit': 'codex', 'ranking': 'mine'})
        self.assertEqual(config['fallback'], {'enabled': True, 'order': ['codex', 'mine']})
        self.assertEqual(providers.path().read_text(), text)

    def test_the_status_and_the_list_do_not_show_it(self):
        text = self.stored()
        client = self.make_client()
        with patch('next_chapter.ai.providers.shutil.which', return_value=None):
            status = client.get('/api/ai/status')
        self.assertEqual(set(status.json()['accounts']), {'claude', 'codex', 'mine'})
        self.assertEqual(set(client.get('/api/ai/providers').json()['config']['accounts']), {'claude', 'codex', 'mine'})
        self.assertEqual(providers.path().read_text(), text)

    def test_the_next_save_keeps_everything_else(self):
        self.stored()
        client = self.make_client()
        config = client.get('/api/ai/providers').json()['config']
        self.assertEqual(client.put('/api/ai/providers', json=config).status_code, 200)
        self.assertEqual(json.loads(providers.path().read_text()), config)
        self.assertEqual(providers.load(), config)

    def test_a_file_with_no_other_account_keeps_its_choices(self):
        self.write(accounts={'antigravity': {'enabled': False}}, tasks={'audit': 'codex'})
        self.assertEqual(providers.load()['tasks']['audit'], 'codex')
        self.write(tasks={'audit': 'antigravity', 'ranking': 'codex'})
        self.assertEqual(providers.load()['tasks'], {'generation': 'claude', 'audit': 'claude', 'ranking': 'codex'})

    def test_with_every_tool_off_nothing_starts_and_the_choices_can_be_saved(self):
        off = {'enabled': False}
        self.write(accounts={'claude': off, 'codex': off, 'antigravity': self.OLD}, tasks={'generation': 'antigravity'})
        providers.save(providers.load())
        with patch('next_chapter.ai.codex_runner.run_account') as run, self.assertRaisesRegex(CodexFailure, 'Choose one in the AI settings'):
            codex_json(PROMPT, SCHEMA, '/tmp')
        run.assert_not_called()

    def test_creating_or_saving_one_is_refused(self):
        client = self.make_client()
        for name in ('antigravity', 'work'):
            config = providers.load()
            config['accounts'][name] = self.OLD
            response = client.put('/api/ai/providers', json=config)
            self.assertEqual((response.status_code, response.json()['error']),
                             (400, f'Account {name}: kind must be claude, codex or custom.'))
        self.assertFalse(providers.path().exists())


class NotInstalledTests(SettingsCase):
    """Fallback passes over an account whose program is not on this computer. No program is, unless a test says so."""
    MISSING = {'claude': 'Claude Code CLI is missing', 'codex': 'Codex CLI is missing',
               'mine': 'program was not found'}

    def setUp(self):
        super().setUp()
        self.save('mine', kind='custom', label='My tool', command=['my-tool'])

    def choose(self, *order, fallback=True):
        config = providers.load()
        config['tasks'] = dict.fromkeys(config['tasks'], order[0])
        config['fallback'] = {'enabled': fallback, 'order': list(order)}
        providers.save(config)

    def failure(self, **options):
        with self.assertRaises(CodexFailure) as error:
            codex_json(PROMPT, SCHEMA, '/tmp', **options)
        return error.exception

    def test_each_kind_is_passed_over(self):
        script = self.folder / 'works'
        script.write_text('#!/bin/sh\necho \'{"ok": true}\'\n')
        script.chmod(0o700)
        self.save('works', kind='custom', label='Works', command=[str(script)])
        for name in self.MISSING:
            with self.subTest(name):
                self.choose(name, 'works')
                self.assertEqual(codex_json(PROMPT, SCHEMA, '/tmp'), {'ok': True})
                self.assertEqual(codex_runner.last_used(), dict(account='works', label='Works', fallback=True))

    def test_a_usage_limit_reaches_the_third_tool_when_the_second_is_not_there(self):
        self.choose('claude', 'codex', 'mine')
        answers = {'/bin/claude': (1, {'is_error': True, 'result': 'usage limit'}), '/bin/my-tool': (0, {'ok': True})}

        def run(args, **kwargs):
            code, answer = answers[args[0]]
            return subprocess.CompletedProcess(args, code, json.dumps(answer), '')
        with patch('next_chapter.ai.codex_runner.shutil.which', side_effect=lambda name, path=None: None if name == 'codex' else '/bin/' + name), \
                patch('next_chapter.ai.codex_runner.subprocess.run', side_effect=run):
            self.assertEqual(codex_json(PROMPT, SCHEMA, '/tmp'), {'ok': True})
            self.assertEqual(codex_runner.last_used()['account'], 'mine')
            answers['/bin/my-tool'] = (1, {})
            self.assertIn('Tried in order: Claude Code: usage limit; Codex: not installed; My tool: other.', str(self.failure()))

    def test_when_none_is_there_each_is_named(self):
        self.choose('claude', 'codex', 'mine')
        self.assertTrue(str(self.failure()).endswith(
            'Tried in order: Claude Code: not installed; Codex: not installed; My tool: not installed.'))

    def test_it_still_stops_without_fallback_and_for_an_account_asked_for_by_name(self):
        for name, words in self.MISSING.items():
            others = [other for other in self.MISSING if other != name]
            for fallback, options in ((False, {}), (True, {'account_id': name})):
                with self.subTest(name, fallback=fallback):
                    self.choose(*([name, *others] if not options else [*others, name]), fallback=fallback)
                    failure = self.failure(**options)
                    self.assertIn(words, str(failure))
                    self.assertNotIn('Tried in order', str(failure))
                    self.assertEqual(failure.category, 'other')

    def test_a_program_that_is_there_and_cannot_start_stops_the_task(self):
        for name in self.MISSING:
            others = [other for other in self.MISSING if other != name]
            self.choose(name, *others)
            with self.subTest(name), patch('next_chapter.ai.codex_runner.shutil.which', side_effect=lambda program, path=None: '/bin/' + program), \
                    patch('next_chapter.ai.codex_runner.subprocess.run', side_effect=OSError) as run:
                self.assertRegex(str(self.failure()), 'could not start(?!.*Tried in order)')
            self.assertEqual(run.call_count, 1)


class SignInTests(SettingsCase):
    """Stand-ins for the two tools. Each is signed in when the file ``signed-in`` is there."""
    WAIT = 'exec sleep 30'

    def setUp(self):
        super().setUp()
        self.bin = self.folder / 'bin'
        self.bin.mkdir()
        environment = patch.dict('os.environ', {'PATH': f'{self.bin}:/bin:/usr/bin'})
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop('CODEX_HOME', None)
        with patch('next_chapter.ai.providers.atexit') as at_exit:
            self.client = self.make_client()
        self.stop_all = at_exit.register.call_args.args[0]
        self.addCleanup(self.stop_all)
        self.calls = self.folder / 'calls'

    def install(self, *names, login=WAIT):
        for name in names:
            script = self.bin / name
            script.write_text(f"""#!/bin/sh
case "$*" in
  --version) echo 1.0;;
  "auth status") test -e "{self.folder}/signed-in" && echo '{{"loggedIn": true}}';;
  "login status") test -e "{self.folder}/signed-in";;
  *) echo "{name} $* home=$CODEX_HOME" >> "{self.calls}"
     {login};;
esac
""")
            script.chmod(0o700)

    def process(self, name):
        return self.stop_all.__self__.processes[name]

    def lines(self):
        return self.calls.read_text().splitlines() if self.calls.exists() else []

    def until(self, condition):
        for _ in range(200):
            if condition():
                return
            time.sleep(0.02)
        self.fail('It did not happen within 4 seconds.')

    def sign_in(self, name, method='post', **options):
        return self.client.request(method, f'/api/ai/providers/{name}/sign-in', **options or {'json': {}})

    def state(self, name):
        account = self.client.get('/api/ai/status').json()['accounts'][name]
        return account['signing_in'], account['sign_in_failed'], account['signed_in']

    def test_each_tool_starts_its_own_sign_in_once_and_cancel_stops_it(self):
        self.install('claude', 'codex')
        for name, line in (('claude', 'claude auth login home='), ('codex', 'codex login home=')):
            with self.subTest(name):
                self.assertEqual(self.state(name), (False, False, False))
                for _ in range(2):
                    response = self.sign_in(name)
                    self.assertEqual((response.status_code, response.json()), (200, {'signing_in': True}))
                self.until(lambda: line in self.lines())
                self.assertEqual(self.state(name), (True, False, False))
                process = self.process(name)
                self.assertEqual(self.sign_in(name, 'delete').json(), {'signing_in': False})
                self.assertIsNotNone(process.poll())
                self.assertEqual(self.state(name), (False, False, False))
                self.assertEqual(self.lines().count(line), 1)

    def test_a_codex_account_uses_its_own_login_folder(self):
        self.install('codex')
        home = self.folder / 'work login'
        self.save('work', task='claude', kind='codex', label='Codex work', home=str(home))
        self.assertEqual(self.sign_in('work').status_code, 200)
        self.until(lambda: f'codex login home={home}' in self.lines())
        self.assertTrue(home.is_dir())
        # The account with the normal login has a sign-in of its own.
        self.assertEqual(self.state('codex'), (False, False, False))
        for home, command in (('~/.codex-work', 'CODEX_HOME=~/.codex-work codex login'), ('', 'codex login'), ('/x y/$z', "CODEX_HOME='/x y/$z' codex login"),
                              ('/x;y', "CODEX_HOME='/x;y' codex login"), ('~.codex-work', '')):
            self.assertEqual(providers.sign_in_command({'kind': 'codex', 'home': home}), command)

    def test_what_cannot_sign_in_is_refused_with_a_sentence(self):
        self.save('mine', kind='custom', command=['/bin/sh'], task='claude')
        self.install('codex')
        self.assertEqual(self.sign_in('unknown').status_code, 404)
        self.assertEqual(self.sign_in('unknown', 'delete').status_code, 404)
        config = json.loads(providers.path().read_text())
        config['accounts']['work'] = {'kind': 'codex', 'home': '~.codex-work'}
        providers.path().write_text(json.dumps(config))
        with patch('next_chapter.ai.providers.subprocess.Popen', side_effect=OSError('secret output')) as start:
            for name, method, words in (('mine', 'post', 'command of your own'), ('mine', 'delete', 'command of your own'), ('claude', 'post', 'not on this computer'),
                                        ('work', 'post', 'cannot be used'), ('codex', 'post', 'Run codex login in a terminal')):
                with self.subTest(name, method=method):
                    response = self.sign_in(name, method)
                    self.assertEqual(response.status_code, 400)
                    self.assertIn(words, response.json()['error'])
                    self.assertNotIn('secret', response.json()['error'])
        self.assertEqual(start.call_count, 1)

    def test_a_sign_in_that_ends_without_one_says_so_until_that_changes(self):
        self.install('codex', login='exit 1')
        failed, signed_in = (False, True, False), self.folder / 'signed-in'
        self.sign_in('codex')
        self.until(lambda: self.state('codex') == failed)
        self.assertEqual(self.state('codex'), failed)
        # Cancel ends it.
        self.sign_in('codex', 'delete')
        self.assertEqual(self.state('codex'), (False, False, False))
        # So does a sign-in, also one from a terminal, and it does not come back after a sign-out.
        self.sign_in('codex')
        self.until(lambda: self.state('codex') == failed)
        signed_in.touch()
        self.assertEqual(self.state('codex'), (False, False, True))
        signed_in.unlink()
        self.assertEqual(self.state('codex'), (False, False, False))
        # So does a new start.
        self.sign_in('codex')
        self.until(lambda: self.state('codex') == failed)
        self.install('codex')
        self.sign_in('codex')
        self.assertEqual(self.state('codex'), (True, False, False))

    def test_a_sign_in_that_works_is_seen(self):
        self.install('codex', login=f'touch "{self.folder}/signed-in"')
        self.sign_in('codex')
        self.until(lambda: self.state('codex') == (False, False, True))

    def test_a_sign_in_that_ends_during_the_check_has_not_failed(self):
        self.install('codex')
        self.sign_in('codex')
        process = self.process('codex')
        check = providers.account_status

        def slow(account):
            state = check(account)
            if account['kind'] == 'codex':
                process.kill()
                process.wait()
            return state
        with patch('next_chapter.ai.providers.account_status', side_effect=slow):
            self.assertEqual(self.state('codex'), (True, False, False))

    def test_it_is_stopped_after_five_minutes_and_when_the_app_ends(self):
        self.assertEqual(providers.SIGN_IN_SECONDS, 300)
        self.install('codex')
        with patch('next_chapter.ai.providers.SIGN_IN_SECONDS', 0.3):
            self.sign_in('codex')
        process = self.process('codex')
        # Nobody asks for the status: the page may be closed.
        self.until(lambda: process.returncode is not None)
        self.assertEqual(self.state('codex'), (False, True, False))
        self.sign_in('codex')
        process = self.process('codex')
        self.stop_all()
        self.assertIsNotNone(process.returncode)

    def test_the_tool_gets_no_input_and_its_output_is_thrown_away(self):
        self.install('codex', login='echo "https://example.com/?code=secret"; echo secret-error >&2; cat; exit 1')
        with patch('next_chapter.ai.providers.subprocess.Popen', wraps=subprocess.Popen) as start, self.assertNoLogs('next_chapter.web.app', 'DEBUG'):
            self.sign_in('codex')
            self.until(lambda: self.state('codex') == (False, True, False))
        options = next(call.kwargs for call in start.call_args_list if call.args[0][1:] == ['login'])
        self.assertEqual({options[name] for name in ('stdin', 'stdout', 'stderr')}, {subprocess.DEVNULL})
        self.assertNotIn('secret', self.client.get('/api/ai/status').text)
        for file in self.folder.glob('*'):
            if file.is_file():
                self.assertNotIn(b'secret', file.read_bytes())

    def test_a_page_of_another_site_cannot_start_or_stop_one(self):
        self.install('codex')
        with patch('next_chapter.ai.providers.subprocess.Popen') as start:
            # What a plain form or link of another page can send, with and without the header that names that page.
            for options, kind in (({'data': {'a': 'b'}}, {}), ({'content': '{}'}, {'Content-Type': 'text/plain'}), ({}, {}), ({'content': b''}, {'Content-Type': 'multipart/form-data'})):
                for headers in ({}, {'Origin': 'https://example.com'}, {'Origin': 'null'}):
                    with self.subTest(options, kind=kind, headers=headers):
                        response = self.sign_in('codex', headers=headers | kind, **options)
                        self.assertEqual(response.status_code, 403 if headers else 400)
            self.assertEqual(self.sign_in('codex', json={}, headers={'Origin': 'https://example.com'}).status_code, 403)
            self.assertEqual(self.sign_in('codex', json={}, headers={'Host': 'example.com'}).status_code, 400)
            self.assertEqual(self.client.get('/api/ai/providers/codex/sign-in').status_code, 405)
        start.assert_not_called()


class RouteTests(SettingsCase):
    def test_custom_account_is_saved_and_a_bad_one_is_refused(self):
        client = self.make_client()
        config = client.get('/api/ai/providers').json()['config']
        config['accounts']['mine'] = {'kind': 'custom', 'label': 'My tool', 'command': ['tool', '{schema}']}
        self.assertEqual(client.put('/api/ai/providers', json=config).status_code, 200)
        self.assertEqual(providers.load()['accounts']['mine']['command'], ['tool', '{schema}'])
        for bad in (config | {'accounts': {'mine': {'kind': 'custom'}}}, config | {'tasks': []}, config | {'tasks': None},
                    config | {'tasks': {'audit': []}}, config | {'fallback': {'order': 5}}, []):
            response = client.put('/api/ai/providers', json=bad)
            self.assertEqual(response.status_code, 400)
            self.assertTrue(response.json()['error'].endswith(('.', 'account: []')))
        with patch('next_chapter.ai.providers.login_status', return_value=dict(ok=True, detail='')), patch('next_chapter.ai.codex_runner.run_account') as run:
            self.assertEqual(client.post('/api/ai/providers/unknown/test', json={'live': True}).status_code, 404)
        run.assert_not_called()

    def test_live_test_succeeds_only_for_true(self):
        client = self.make_client()
        for answer, expected in ((True, True), ('false', False), ('true', False), (1, False), (False, False), (None, False)):
            with self.subTest(answer), patch('next_chapter.ai.providers.login_status', return_value=dict(ok=True, detail='')), \
                    patch('next_chapter.ai.codex_runner.run_account', return_value={'ok': answer}):
                result = client.post('/api/ai/providers/claude/test', json={'live': True}).json()
            self.assertIs(result['ok'], expected)


class SafeSaveTests(SettingsCase):
    def refused(self, message, **fields):
        """A PUT with this change on one account is refused, and every saved file stays as it was."""
        client = self.make_client()
        self.save(model='first')
        self.save(model='second')
        config = providers.load()
        config['accounts']['mine'] = {'kind': 'custom', 'label': 'My tool', 'command': ['tool']} | fields
        before = {file.name: file.read_bytes() for file in self.folder.glob('ai-providers*')}
        self.assertEqual(set(before), {'ai-providers.json', 'ai-providers.json.bak'})
        for _ in range(2):
            response = client.put('/api/ai/providers', content=json.dumps(config), headers={'Content-Type': 'application/json'})
            self.assertEqual(response.status_code, 400)
            self.assertRegex(response.json()['error'], message)
        self.assertEqual({file.name: file.read_bytes() for file in self.folder.glob('ai-providers*')}, before)
        self.assertEqual(list(self.folder.glob('tmp*')), [])

    def test_text_that_cannot_be_written(self):
        self.refused('Account mine: label contains', label='Work \ud83d')
        self.refused('Account mine: command contains', command=['tool', 'x\ud83d'])

    def test_home_that_cannot_be_used(self):
        for home in ('~.codex-work', 'a\0b', '/x\ud83d'):
            with self.subTest(home):
                self.refused('Account mine: home ', kind='codex', home=home)

    def test_a_write_that_stops_halfway_keeps_the_saved_file(self):
        self.save(model='first')
        before = providers.path().read_bytes()

        def stop(source, target):
            self.assertEqual(providers.path().read_bytes(), before)
            raise OSError('disk full')
        with patch('next_chapter.online_io.os.replace', side_effect=stop), self.assertRaises(OSError):
            self.save(model='second')
        self.assertEqual(providers.path().read_bytes(), before)
        self.assertEqual(list(self.folder.glob('tmp*')), [])
        self.assertEqual(self.save(model='second')['accounts']['claude']['model'], 'second')
        self.assertEqual((self.folder / 'ai-providers.json.bak').read_bytes(), before)


class UnusableLoginFolderTests(SettingsCase):
    def setUp(self):
        super().setUp()
        # As an earlier version could save it.
        providers.path().write_text(json.dumps({
            'accounts': {'claude': {'kind': 'claude'}, 'work': {'kind': 'codex', 'label': 'Codex work', 'home': '~.codex-work'}},
            'tasks': dict.fromkeys(providers.TASKS, 'work')}))

    def test_status_reports_it_for_that_account_only(self):
        done = subprocess.CompletedProcess([], 0, '{"loggedIn": true}', '')
        with patch('next_chapter.ai.providers.shutil.which', return_value='/bin/tool'), patch('next_chapter.ai.providers.subprocess.run', return_value=done):
            response = self.make_client().get('/api/ai/status')
        self.assertEqual(response.status_code, 200)
        accounts = response.json()['accounts']
        self.assertTrue(accounts['claude']['signed_in'])
        self.assertEqual((accounts['work']['found'], accounts['work']['signed_in']), (True, False))
        self.assertIn("home '~.codex-work' is not a folder path", accounts['work']['detail'])

    def test_task_fails_with_a_plain_sentence(self):
        with patch('next_chapter.ai.codex_runner.shutil.which', return_value='/bin/codex'), patch('next_chapter.ai.codex_runner.subprocess.run') as run, \
                self.assertRaisesRegex(CodexFailure, "Codex work cannot be used: home '~.codex-work' is not.*Previous materials are preserved"):
            codex_json(PROMPT, SCHEMA, '/tmp')
        run.assert_not_called()


class HostTests(SettingsCase):
    def test_only_this_computer_may_read_and_write(self):
        client = self.make_client()
        config = providers.load()
        for host in ('localhost', 'localhost:5055', '127.0.0.1', '127.0.0.1:5055'):
            with self.subTest(host):
                self.assertEqual(client.get('/api/ai/providers', headers={'Host': host}).status_code, 200)
                self.assertEqual(client.put('/api/ai/providers', headers={'Host': host}, json=config).status_code, 200)
        providers.path().unlink()
        for host in ('example.com', 'example.com:5055', 'localhost.example.com', '127.0.0.1.example.com',
                     '192.168.1.5:5055', '0.0.0.0', '[::1]', '[::1]:5055'):
            with self.subTest(host):
                self.assertEqual(client.get('/api/ai/providers', headers={'Host': host}).status_code, 400)
                # A page that points its own domain at this computer sends that domain as Host and as Origin.
                for origin in ({}, {'Origin': 'http://' + host}):
                    response = client.put('/api/ai/providers', headers={'Host': host} | origin, json=config)
                    self.assertEqual(response.status_code, 400)
        self.assertFalse(providers.path().exists())

    def test_writes_from_another_site_stay_refused(self):
        response = self.make_client().put('/api/profile', headers={'Origin': 'https://example.com'}, json={})
        self.assertEqual(response.status_code, 403)
        self.assertIn('Cross-origin', response.json()['error'])


if __name__ == '__main__':
    unittest.main()
