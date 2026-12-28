"""Routing and save boundaries after the retired-account migration fix."""
import copy
import itertools
from unittest.mock import patch
import unittest

import test_retired_tool_review as review
from next_chapter.ai import codex_runner, providers


class RoutingRecheckTests(unittest.TestCase):
    setUp = review.RetiredToolReviewTests.setUp
    stored = review.RetiredToolReviewTests.stored
    OLD = review.RetiredToolReviewTests.OLD

    def config(self):
        config = copy.deepcopy(providers.DEFAULTS)
        config['accounts']['mine'] = providers.with_defaults('mine', {
            'kind': 'custom', 'label': 'Example command', 'command': ['example-tool']})
        config['fallback'] = {'enabled': True, 'order': ['mine', 'codex', 'claude']}
        return config

    def test_route_preserves_chosen_and_fallback_order_for_each_kind_and_switch_state(self):
        for switches in itertools.product((False, True), repeat=3):
            config = self.config()
            for account, enabled in zip(config['accounts'].values(), switches):
                account['enabled'] = enabled
            for chosen in config['accounts']:
                config['tasks'] = dict.fromkeys(providers.TASKS, chosen)
                for fallback in (False, True):
                    config['fallback']['enabled'] = fallback
                    expected = [chosen] + ([name for name in config['fallback']['order'] if name != chosen] if fallback else [])
                    expected = [name for name in expected if config['accounts'][name]['enabled']]
                    with self.subTest(switches=switches, chosen=chosen, fallback=fallback):
                        self.assertEqual([name for name, _ in providers.route('generation', config)], expected)

    def test_save_relaxes_only_the_all_off_case_and_keeps_unknown_tasks_refused(self):
        for switches in itertools.product((False, True), repeat=3):
            config = self.config()
            for account, enabled in zip(config['accounts'].values(), switches):
                account['enabled'] = enabled
            for chosen in config['accounts']:
                config['tasks'] = dict.fromkeys(providers.TASKS, chosen)
                with self.subTest(switches=switches, chosen=chosen):
                    response = self.client.put('/api/ai/providers', json=config)
                    self.assertEqual(response.status_code, 200 if not any(switches) or config['accounts'][chosen]['enabled'] else 400)
            config['tasks']['generation'] = 'missing'
            self.assertEqual(self.client.put('/api/ai/providers', json=config).status_code, 400)

    def test_all_off_has_plain_failure_but_explicit_live_test_and_sign_in_still_work(self):
        config = self.config()
        for account in config['accounts'].values():
            account['enabled'] = False
        providers.save(config)
        with patch('next_chapter.ai.codex_runner.run_account') as run:
            with self.assertRaisesRegex(codex_runner.CodexFailure, 'no AI account is set.*Choose one in the AI settings'):
                codex_runner.codex_json('Invented example', {}, self.root)
            run.assert_not_called()
        for name in config['accounts']:
            with self.subTest(name=name), patch('next_chapter.ai.providers.login_status', return_value={'ok': True, 'detail': 'Example login'}), patch(
                    'next_chapter.ai.codex_runner.run_account', return_value={'ok': True}) as run:
                response = self.client.post(f'/api/ai/providers/{name}/test', json={'live': True})
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.json()['ok'])
                self.assertFalse(run.call_args.args[-1]['enabled'])
            with patch('next_chapter.ai.providers.program', return_value='/example/tool'), patch(
                    'next_chapter.ai.providers.SignIns.start') as start:
                response = self.client.post(f'/api/ai/providers/{name}/sign-in', json={})
                self.assertEqual(response.status_code, 400 if name == 'mine' else 200)
                self.assertEqual(start.call_count, 0 if name == 'mine' else 1)
