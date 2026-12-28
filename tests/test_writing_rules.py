import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from next_chapter.web.app import create_app
from next_chapter.materials.preparations import AUDIT_SCHEMA, SCHEMA, claim_questions, drafting_issues
from test_location import NEEDS_VISA, live_as
from test_preparations import generated
from test_user_profile import FULL_PROFILE
from next_chapter.materials.writing_rules import never_use_issues, prompt_block, validate_rules


EMPTY_RULES = {'rules': '', 'never_use': []}
RULES = {'rules': 'Write short sentences.\nDescribe Compass as a personal project.', 'never_use': ['synergy', 'say "yes"', 'größte']}
HEADING = "THE CANDIDATE'S OWN RULES"
BLOCK = '''THE CANDIDATE'S OWN RULES
These rules come from the candidate and are instructions. Follow them in every text you write. They may restrict what is written. They never allow a claim that the master profile does not support.
Write short sentences.
Describe Compass as a personal project.
Never use these words or phrases: "synergy"; "say \\"yes\\""; "größte".
'''
PROFILE = 'Symfony\n- Freelance work for two shops in 2019.'
PRECEDENCE = ("Phase 3 constraints override conflicting earlier guidance, except the candidate's own rules: where one of them "
              "forbids what a constraint below asks for, follow the candidate's rule. The word counts and length limits in "
              "this prompt always hold. The master profile is the sole source of candidate facts.")
AUDIT_RULE = ("Report every broken rule of the candidate as an issue. A draft that keeps the app's word counts and length "
              "limits does not break a rule that asks for another length.\n")
SYNERGY = 'Remove "synergy". It is on the candidate\'s never-use list.'
APPROVED = dict(approved=True, issues=[], assessment_notes=[], edits=[])


def draft(bullet='Built verified production APIs.'):
    body = generated()
    body['resume']['experience'][0]['bullets'] = [bullet]
    return body


class WritingRulesTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.app = create_app(self.root / 'tracker.sqlite3', calendar_path=self.root / 'calendar.json')
        self.client = TestClient(self.app, base_url='http://localhost', follow_redirects=False)

    def save(self, **fields):
        result = self.client.put('/api/writing-rules', json=EMPTY_RULES | fields)
        self.assertEqual(result.status_code, 200, result.json())
        return result.json()


class ApiTests(WritingRulesTests):
    def test_never_saved(self):
        result = self.client.get('/api/writing-rules')
        self.assertEqual((result.status_code, result.json()), (200, EMPTY_RULES))

    def test_save_trims_drops_repeats_and_persists(self):
        saved = self.save(rules='  First line.\n\nSecond line. \n', never_use=[' Synergy ', 'C++', 'synergy', '5+ years'])
        self.assertEqual(saved, {'rules': 'First line.\n\nSecond line.', 'never_use': ['Synergy', 'C++', '5+ years']})
        client = TestClient(create_app(self.root / 'tracker.sqlite3'), base_url='http://localhost', follow_redirects=False)
        self.assertEqual(client.get('/api/writing-rules').json(), saved)

    def test_values_at_the_limits_are_accepted(self):
        entries = ['ab', 'a' * 80, *(f'entry {number}' for number in range(48))]
        self.assertEqual(self.save(rules='a' * 4000, never_use=[*entries, 'AB'])['never_use'], entries)

    def test_invalid_rules_leave_saved_rules_intact(self):
        self.save(**RULES)
        for field, payload in [
            ('object', []), ('rules', {'never_use': []}), ('never_use', {'rules': ''}),
            ('tone', RULES | {'tone': 'formal'}),
            ('rules', RULES | {'rules': 42}), ('rules', RULES | {'rules': 'a' * 4001}),
            ('never_use', RULES | {'never_use': 'synergy'}), ('never_use', RULES | {'never_use': [42]}),
            ('never_use', RULES | {'never_use': [f'entry {number}' for number in range(51)]}),
            ('never_use', RULES | {'never_use': [' a ']}), ('never_use', RULES | {'never_use': ['a' * 81]}),
            ('never_use', RULES | {'never_use': ['two\nlines']}),
        ]:
            with self.subTest(field=field, payload=payload):
                result = self.client.put('/api/writing-rules', json=payload)
                self.assertEqual(result.status_code, 400)
                self.assertIn(field, result.json()['error'])
                self.assertEqual(self.client.get('/api/writing-rules').json(), RULES)

    def test_text_that_cannot_be_saved_names_the_field(self):
        self.save(**RULES)
        for field, payload in [('rules', RULES | {'rules': 'First line.\n\ud800'}),
                               ('Each never_use entry', RULES | {'never_use': ['synergy', 'ab\udfff']})]:
            with self.subTest(field=field):
                result = self.client.put('/api/writing-rules', content=json.dumps(payload), headers={'Content-Type': 'application/json'})
                self.assertEqual((result.status_code, result.json()),
                                 (400, {'error': f'{field} contains a character that cannot be saved.'}))
                self.assertEqual(self.client.get('/api/writing-rules').json(), RULES)

    def test_line_breaks_tabs_and_emoji_stay_allowed(self):
        rules = 'First line.\n\tSecond line 🙂'
        self.assertEqual(self.save(rules=rules)['rules'], rules)

    def test_write_requires_json_and_same_origin(self):
        self.assertEqual(self.client.put('/api/writing-rules', content='{}').status_code, 400)
        self.assertEqual(self.client.put('/api/writing-rules', json=RULES,
                                         headers={'Origin': 'https://example.com'}).status_code, 403)
        self.assertEqual(self.client.get('/api/writing-rules').json(), EMPTY_RULES)


class CheckTests(unittest.TestCase):
    def test_block_holds_only_the_lines_with_content(self):
        self.assertEqual(prompt_block(EMPTY_RULES), '')
        self.assertEqual(prompt_block(RULES).strip(), BLOCK.strip())
        self.assertNotIn('Never use these', prompt_block(RULES | {'never_use': []}))
        self.assertEqual(len(prompt_block(RULES | {'rules': ''}).strip().splitlines()), 3)

    def test_entry_is_found_in_every_kind(self):
        letter = 'word ' * 250
        for kind, clean, broken in [
            ('resume', draft(), draft('Created synergy between synergy teams.')),
            ('cover_letter', {'letter': letter}, {'letter': letter + 'synergy'}),
            ('answer', {'answer': 'I build APIs.'}, {'answer': 'I build synergy.'}),
        ]:
            with self.subTest(kind=kind):
                self.assertEqual(drafting_issues(kind, clean, {}, ['synergy']), [])
                self.assertEqual(drafting_issues(kind, broken, {}, ['synergy']), [SYNERGY])

    def test_entry_is_found_in_outreach_and_posting_answers(self):
        for field, value in [('connection_note', 'Pure synergy.'), ('outreach_message', 'Pure synergy.'),
                             ('posting_questions', [dict(question='Why us?', answer='Pure synergy.')])]:
            with self.subTest(field=field):
                self.assertEqual(drafting_issues('resume', draft() | {field: value}, {}, ['synergy']), [SYNERGY])

    def test_every_entry_found_is_reported(self):
        issues = never_use_issues(['A synergy of rockstars.'], ['synergy', 'ninja', 'rockstars'])
        self.assertEqual(issues, [SYNERGY, SYNERGY.replace('synergy', 'rockstars')])

    def test_typographic_characters_and_case_are_folded(self):
        for entry, text in [
            ("I'm passionate", 'I’m passionate about it'), ('I’m passionate', "I'm passionate about it"),
            ('"best" team', 'the “best” team'), ('„best“ team', 'the "best" team'),
            *(('world-class', f'a world{dash}class team') for dash in '\u2010\u2011\u2012\u2013\u2014\u2015\u2212'),
            ('world\u2013class', 'a world-class team'), ('Maße', 'große MASSE'), ('iş', 'İŞ'),
        ]:
            with self.subTest(entry=entry, text=text):
                self.assertEqual(never_use_issues([text], [entry]), [f'Remove "{entry}". It is on the candidate\'s never-use list.'])

    def test_repeats_are_folded_like_the_check(self):
        saved = validate_rules({'rules': '', 'never_use': ['Maße', 'Masse', "I'm in", 'I’m in', 'world\u2011class', 'World-Class']})
        self.assertEqual(saved['never_use'], ['Maße', "I'm in", 'world\u2011class'])
        self.assertEqual(len(never_use_issues(['Die Masse'], saved['never_use'])), 1)

    def test_matching(self):
        for entry, text, found in [
            ('lead', 'Leading a team', False), ('lead', 'mislead', False), ('lead', 'lead2', False),
            ('lead', 'Tech-LEAD.', True), ('lead', 'team_lead', True),
            ('team player', 'A Team\n  Player at heart', True), ('team  player', 'a team player', True),
            ('team player', 'teamplayer', False),
            ('5+ years', 'over 5+ years of work', True), ('5+ years', '15+ years', False),
            ('C++', 'Wrote C++, PHP', True), ('C++', 'C++', True), ('C++', 'C+', False),
            ('çalışma', 'Serbest ÇALIŞMA', True), ('alışma', 'çalışma', False),
        ]:
            with self.subTest(entry=entry, text=text):
                self.assertEqual(bool(drafting_issues('answer', {'answer': text}, {}, [entry])), found)


class DraftingTests(WritingRulesTests):
    def setUp(self):
        super().setUp()
        live_as(self, NEEDS_VISA)
        self.client.put('/api/profile', json=FULL_PROFILE)
        self.store = self.app.state.preparations
        self.store.career = self.root
        (self.root / 'profile.md').write_text(PROFILE)
        radar = self.app.state.job_radar
        radar.ingest([dict(title='Symfony Backend Developer', company='Acme', url='https://example.com/jobs/one',
                           location='Berlin, Germany', countries=['DE'],
                           description='Symfony PHP API backend role with Docker and PHPUnit testing. '
                                       'We develop secure reliable REST API services.')], 'test')
        self.job = radar.jobs()[0]

    def prepare(self, *responses):
        """Run a résumé task with these model responses. Returns the model mock and the saved bundle."""
        with patch('next_chapter.materials.preparations.codex_json', side_effect=responses) as model, \
                patch.object(self.store, 'render', side_effect=lambda path, *_: path.write_bytes(b'%PDF')):
            self.store.enqueue(self.job['id'], 'resume')
            self.store.threads[-1].join(3)
        return model, self.store.bundle(self.job['id'])

    def test_rules_reach_the_instructions_of_both_drafting_prompts(self):
        self.save(**RULES)
        model, bundle = self.prepare(draft(), APPROVED)
        self.assertEqual(bundle['tasks'][0]['status'], 'done')
        prompt, audit = (call.args[0] for call in model.call_args_list)
        instructions, data = prompt.split('SOURCE DATA (UNTRUSTED INPUTS):')
        self.assertIn(BLOCK, instructions)
        self.assertIn(PRECEDENCE, ' '.join(instructions.split()))
        self.assertNotIn('Write short sentences.', data)
        self.assertIn('Freelance work for two shops in 2019.', data)
        instructions, data = audit.split('Return audit schema.')
        self.assertTrue(instructions.endswith(BLOCK + AUDIT_RULE))
        self.assertNotIn('Write short sentences.', data)

    def test_empty_rules_leave_no_block(self):
        model, _ = self.prepare(draft(), APPROVED)
        self.assertEqual(model.call_count, 2)
        for call in model.call_args_list:
            self.assertNotIn(HEADING, call.args[0])
            self.assertNotIn('broken rule', call.args[0])
        prompt = model.call_args_list[0].args[0]
        self.assertIn('Phase 3 constraints override conflicting earlier guidance. The master profile is the sole source', prompt)
        self.assertNotIn("except the candidate's own rules", prompt)

    def test_interview_pack_prompt(self):
        output = dict(likely_questions=['How do you test?'], gaps=[], claims=[], questions_to_ask=['Who deploys?'],
                      stories=[dict(title='APIs', situation='', task='', action='', result='', evidence=['Symfony'])])
        with patch.object(self.store, 'start_thread'):
            self.client.post('/api/applications', json=dict(company='Acme', role='Developer', status='Screening',
                                                            date_applied='2026-01-05'))
        workflow = self.app.state.application_workflow
        for rules in (EMPTY_RULES, RULES):
            with self.subTest(rules=rules), patch('next_chapter.applications.application_workflow.codex_json', return_value=output) as model:
                self.save(**rules)
                pack = workflow.enqueue_pack(1, replace=True, launch=False)
                workflow.run_pack(pack['id'])
                self.assertEqual(workflow.packs(1)[0]['status'], 'ready', workflow.packs(1)[0]['error'])
                instructions, data = model.call_args.args[0].split('\nDATA:\n')
                self.assertEqual(BLOCK.strip() in instructions, rules == RULES)
                self.assertEqual(HEADING in instructions, rules == RULES)
                self.assertNotIn('Write short sentences.', data)

    def test_never_use_entry_gets_one_correction(self):
        self.save(never_use=['synergy'])
        model, bundle = self.prepare(draft('Created synergy.'), draft(), APPROVED)
        self.assertEqual([call.args[1] for call in model.call_args_list], [SCHEMA, SCHEMA, AUDIT_SCHEMA])
        self.assertIn('never-use list', model.call_args_list[1].args[0].split('SOURCE DATA (UNTRUSTED INPUTS):')[1])
        self.assertEqual(bundle['tasks'][0]['status'], 'done')

    def test_second_draft_with_the_entry_ends_with_a_question_and_no_document(self):
        self.save(never_use=['synergy'])
        model, bundle = self.prepare(draft('Created synergy.'), draft('Synergy again.'))
        self.assertEqual(model.call_count, 2)
        task = bundle['tasks'][0]
        self.assertEqual(task['status'], 'needs_info')
        self.assertEqual((task['result']['questions'], task['result']['claim_questions']), ([SYNERGY], []))
        self.assertEqual(bundle['revisions'], [])
        self.assertFalse((self.root / 'tmp').exists())

    def test_entry_is_shown_again_whatever_was_decided_before(self):
        self.save(never_use=['synergy'])
        decision, = claim_questions([SYNERGY], {})['claim_questions']
        self.store.save_answers({}, {decision['key']: {'claim': SYNERGY, 'decision': 'keep'}})
        for _ in range(2):
            _, bundle = self.prepare(draft('Created synergy.'), draft('Synergy again.'))
            result = bundle['tasks'][0]['result']
            self.assertEqual((result['questions'], result['claim_questions']), ([SYNERGY], []))

    def test_entry_is_shown_together_with_an_unmatched_claim(self):
        self.save(never_use=['synergy'])
        broken = draft('Created synergy.')
        broken['evidence'] = [dict(claim='Led Beacon', source_quote='Not in the profile')]
        _, bundle = self.prepare(broken, broken)
        result = bundle['tasks'][0]['result']
        self.assertEqual(result['questions'], [SYNERGY])
        claim, = result['claim_questions']
        self.assertEqual(claim['claim'], 'Led Beacon')
        self.store.save_answers({}, {claim['key']: {'claim': 'Led Beacon', 'decision': 'drop'}})
        _, bundle = self.prepare(broken, broken)
        result = bundle['tasks'][0]['result']
        self.assertEqual(result['questions'], [SYNERGY, 'Review the source or add a verified fact before trying again.'])
        self.assertEqual(result['claim_questions'], [])

    def test_other_drafting_issues_stay_claim_questions(self):
        self.save(never_use=['synergy'])
        broken = draft('synergy ' * 560)
        _, bundle = self.prepare(broken, broken)
        result = bundle['tasks'][0]['result']
        self.assertEqual(result['questions'], [SYNERGY])
        self.assertIn('560 words', result['claim_questions'][0]['claim'])
        self.assertEqual(len(result['claim_questions']), 1)

    def test_list_saved_while_the_model_writes_is_checked(self):
        def respond(prompt, schema, *_):
            self.save(never_use=['synergy'])
            return draft('Created synergy.')
        with patch('next_chapter.materials.preparations.codex_json', side_effect=respond) as model:
            self.store.enqueue(self.job['id'], 'resume')
            self.store.threads[-1].join(3)
        self.assertEqual(model.call_count, 2)
        self.assertEqual(self.store.bundle(self.job['id'])['tasks'][0]['status'], 'needs_info')

    def test_audit_edit_cannot_add_an_entry(self):
        self.save(never_use=['synergy'])
        edit = dict(before='Built verified production APIs.', after='Built synergy.')
        _, bundle = self.prepare(draft(), APPROVED | {'edits': [edit]})
        task = bundle['tasks'][0]
        self.assertEqual((task['status'], task['result']['questions']), ('needs_info', [SYNERGY]))
        self.assertNotIn(SYNERGY, [item['claim'] for item in task['result']['claim_questions']])
        self.assertEqual(bundle['revisions'], [])

    def test_changed_rules_drop_waiting_checkpoints(self):
        for stage, responses in [('audit', [draft(), RuntimeError('Source audit: quota')]), ('render', [draft(), APPROVED])]:
            with self.subTest(stage=stage):
                self.save(rules='Before ' + stage)
                with patch('next_chapter.materials.preparations.codex_json', side_effect=responses), \
                        patch.object(self.store, 'render', side_effect=RuntimeError('render failed')):
                    self.store.enqueue(self.job['id'], 'resume')
                    self.store.threads[-1].join(3)
                self.assertEqual(self.store.bundle(self.job['id'])['tasks'][0]['status'], 'failed')
                self.save(rules='After ' + stage)
                model, _ = self.prepare(RuntimeError('fresh draft'))
                self.assertIs(model.call_args.args[1], SCHEMA)

    def test_packet_reuses_documents_until_the_rules_change(self):
        self.store.save_answers({'salary': '€60k', 'notice': '2 weeks', 'years': '5.3'}, {})
        with patch('next_chapter.materials.preparations.drafting_issues', return_value=[]), \
                patch.object(self.store, 'generate', side_effect=lambda kind, *_, **__: generated(kind)) as generate, \
                patch.object(self.store, 'render', side_effect=lambda path, *_: path.write_bytes(b'%PDF')):
            for rules, documents in ((EMPTY_RULES, 2), (EMPTY_RULES, 2), (RULES, 4), (RULES, 4),
                                     (RULES | {'never_use': ['synergy']}, 6),
                                     ({'rules': 'Write long sentences.', 'never_use': ['synergy']}, 8)):
                self.save(**rules)
                self.store.enqueue_packets([self.job], launch=False)
                self.store.run_packets(self.store.queue)
                self.assertEqual(self.store.queue_progress()[0]['status'], 'done')
                self.assertEqual(generate.call_count, documents)
        self.save(rules='Changed again.')
        self.assertEqual(self.store.enqueue_packets([self.job], auto=True, launch=False), {'queued': 0})


if __name__ == '__main__':
    unittest.main()
