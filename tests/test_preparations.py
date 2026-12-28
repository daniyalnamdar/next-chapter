import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from next_chapter.web.app import create_app
from next_chapter.jobs.location import NOT_SET
from next_chapter.materials.preparations import PreparationStore, company_folder
from test_location import ALEX, at, live_as
from test_user_profile import EMPTY_PROFILE, FULL_PROFILE


def generated(kind='resume'):
    return dict(assessment=dict(score=80,strengths=['Symfony'],gaps=[],blockers=[],responsibilities=['APIs: Atlas','Reliability: Beacon','Security: permissions'],changes=['Prioritized APIs']),
        resume=dict(headline='Backend Developer | PHP & Symfony',summary='Backend developer specializing in Symfony APIs and production systems.',
            skills=['PHP, Symfony'],experience=[dict(heading='Acme Corp | Backend Developer',context='March 2020 - June 2025 | Lisbon',bullets=['Built verified production APIs.'])],
            projects=[],education=['M.Sc., Example University'],languages=['English (Advanced)']),
        letter='Dear Hiring Team,\n\nI am applying for your backend role. My Symfony API experience is relevant to your work.\n\nSincerely,\nAlex Morgan',
        answer='I have relevant Symfony API development experience.',questions=[],evidence=[dict(claim='Symfony',source_quote='Symfony')])


class PreparationTests(unittest.TestCase):
    def setUp(self):
        live_as(self, ALEX)
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.app=create_app(database=self.root/'tracker.sqlite3',calendar_path=self.root/'calendar.json')
        self.client=TestClient(self.app, base_url='http://localhost', follow_redirects=False);self.store=self.app.state.preparations;self.store.career=self.root
        self.assertEqual(self.client.put('/api/profile', json=FULL_PROFILE).status_code, 200)
        self.radar=self.app.state.job_radar
        self.radar.ingest([dict(title='Symfony Backend Developer',company='Acme',url='https://example.com/jobs/one',location='Berlin, Germany',countries=['DE'],description='Symfony PHP API backend role with Docker and PHPUnit testing. We develop secure reliable REST API services.')],'test')
        self.job=self.radar.jobs()[0]['id']

    def tearDown(self):
        for thread in self.store.threads:thread.join(timeout=3)
        self.tmp.cleanup()

    def run_generation(self,kind='resume',body=None):
        def render(path,kind,data,contact_profile):path.write_bytes(b'%PDF-1.4 test immutable material')
        with patch.object(self.store,'sources',return_value=('Symfony','preferences','baseline')),patch.object(self.store,'generate',return_value=body or generated(kind)),patch.object(self.store,'render',side_effect=render):
            task=self.store.enqueue(self.job,kind,'Why this role?' if kind=='answer' else '')
            self.store.threads[-1].join(timeout=3)
        return self.store.bundle(self.job),task

    def test_safe_folder(self):
        self.assertNotIn('/',company_folder('../Acme/unsafe'))
        with self.assertRaises(ValueError):company_folder('..')

    def test_create_packet_does_not_create_application(self):
        p=self.client.get(f'/api/jobs/{self.job}/preparation').json()
        self.assertEqual(p['job']['company'],'Acme');self.assertEqual(p['revisions'],[])
        self.assertEqual(self.client.get('/api/applications').json(),[])

    def test_packet_discloses_fixed_claude_model_and_effort(self):
        with patch.dict('os.environ',{},clear=True):
            runtime=self.client.get(f'/api/jobs/{self.job}/preparation').json()['generator']
            self.assertEqual(runtime['model'],'sonnet')
            self.assertEqual(runtime['reasoning_effort'],'medium')
            self.assertEqual(runtime['model_source'],'app default')
        with patch.dict('os.environ',{'JOB_CLAUDE_MODEL':'opus'}):
            runtime=self.client.get(f'/api/jobs/{self.job}/preparation').json()['generator']
            self.assertEqual(runtime['model'],'sonnet')
            self.assertEqual(runtime['model_source'],'app default')

    def test_requires_resume_for_letter_and_answer(self):
        for kind in ['cover_letter','answer']:
            with self.assertRaisesRegex(ValueError,'resume first'):self.store.enqueue(self.job,kind,'Why?')

    def test_complete_description_required(self):
        with self.assertRaises(ValueError):self.store.update_context(self.job,'Too short','')
        self.client.post('/api/jobs/import',json={'source':'test','jobs':[dict(title='PHP',company='Other',url='https://example.com/empty')]})
        empty=self.radar.jobs()[0]['id']
        with self.assertRaisesRegex(ValueError,'Full job description'):self.store.enqueue(empty,'resume')

    def test_context_stored_only_for_job(self):
        self.store.update_context(self.job,'A complete PHP job description '*5,'I have a referral for this company.')
        self.assertEqual(self.store.bundle(self.job)['context'],'I have a referral for this company.')
        self.assertFalse((self.root/'profile.md').exists())

    def test_missing_or_blank_profile_reports_preparation_error(self):
        expected = 'Your profile is missing. Add profile.md to the workspace folder.'
        for profile in (None, ' \n'):
            with self.subTest(profile=profile):
                if profile is not None:
                    (self.root / 'profile.md').write_text(profile)
                with patch.object(self.store, 'company_check') as research:
                    self.store.enqueue(self.job, 'resume')
                    self.store.threads[-1].join(3)
                    task = self.client.get(f'/api/jobs/{self.job}/preparation').json()['tasks'][0]
                    self.assertEqual((task['status'], task['error']), ('failed', expected))

                    self.store.enqueue_packets([{'id': self.job}], launch=False)
                    self.store.run_packets(self.store.queue)
                    packet = self.store.queue_progress()[0]
                    self.assertEqual((packet['status'], packet['error']), ('failed', expected))
                    research.assert_not_called()

    def test_unreadable_profile_reports_missing_profile_message(self):
        (self.root / 'profile.md').mkdir()
        self.store.enqueue(self.job, 'resume')
        self.store.threads[-1].join(3)
        task = self.store.bundle(self.job)['tasks'][0]
        self.assertEqual((task['status'], task['error']),
                         ('failed', 'Your profile is missing. Add profile.md to the workspace folder.'))

    def test_missing_name_stops_resume_and_packet_before_any_ai_call(self):
        self.assertEqual(self.client.put('/api/profile', json=EMPTY_PROFILE).status_code, 200)
        expected = 'Your name is missing. Add it to your profile in Settings.'
        with patch.object(self.store, 'company_check') as research, patch('next_chapter.materials.preparations.codex_json') as model:
            self.store.enqueue(self.job, 'resume')
            self.store.threads[-1].join(3)
            task = self.store.bundle(self.job)['tasks'][0]
            self.assertEqual((task['status'], task['error']), ('failed', expected))

            self.store.enqueue_packets([{'id': self.job}], launch=False)
            self.store.run_packets(self.store.queue)
            packet = self.store.queue_progress()[0]
            self.assertEqual((packet['status'], packet['error']), ('failed', expected))
            research.assert_not_called()
            model.assert_not_called()

    def test_preparation_without_preferences_or_original_cv_uses_shipped_rules(self):
        (self.root / 'profile.md').write_text('Symfony')
        rules = (Path(__file__).resolve().parents[1] / 'content' / 'materials-instructions.md').read_text()
        with patch('next_chapter.materials.preparations.codex_json', side_effect=[generated(), dict(approved=True, issues=[])]) as model, \
                patch.object(self.store, 'render', side_effect=lambda path, *_: path.write_bytes(b'%PDF draft')):
            self.store.enqueue(self.job, 'resume')
            self.store.threads[-1].join(3)

        task = self.client.get(f'/api/jobs/{self.job}/preparation').json()['tasks'][0]
        self.assertEqual(task['status'], 'done', task['error'])
        prompt = model.call_args_list[0].args[0]
        self.assertIn(rules, prompt)
        self.assertIn('"preferences": ""', prompt)
        self.assertIn('"original_resume": ""', prompt)
        self.assertIn('for the candidate, "Alex Morgan"', prompt.splitlines()[0])
        self.assertIn('"candidate_name": "Alex Morgan"', model.call_args_list[1].args[0])

    def test_unreadable_original_cv_reports_existing_error(self):
        (self.root / 'profile.md').write_text('Symfony')
        (self.root / 'cv.pdf').write_text('Invalid PDF')
        with self.assertRaisesRegex(RuntimeError, 'Original resume could not be read; no facts will be guessed.'):
            self.store.sources()

    def test_resume_filename_and_immutable_versions(self):
        first,_=self.run_generation();second,_=self.run_generation()
        self.assertEqual(len(second['revisions']),2)
        paths=[self.store.material(r['id']) for r in second['revisions']]
        self.assertNotEqual(paths[0],paths[1]);self.assertEqual(paths[0].name,'Alex-Morgan-resume.pdf')
        self.assertTrue((self.root/'tmp/Acme/Alex-Morgan-resume.pdf').exists())
        self.assertEqual(self.client.get('/api/applications').json(),[])

    def test_letters_answers_use_saved_resume_and_persist(self):
        first,_=self.run_generation();rid=first['revisions'][0]['id']
        second,_=self.run_generation('cover_letter');third,_=self.run_generation('answer')
        self.assertEqual(second['revisions'][0]['resume_revision_id'],rid)
        self.assertEqual(third['revisions'][0]['resume_revision_id'],rid)
        self.assertEqual(third['revisions'][0]['question'],'Why this role?')
        self.assertFalse(third['revisions'][0]['file_path'])

    def test_pdf_filenames_use_the_current_profile_and_keep_older_paths(self):
        bundle, _ = self.run_generation()
        first = self.store.material(bundle['revisions'][0]['id'])
        self.assertEqual(first.name, 'Alex-Morgan-resume.pdf')
        profile = FULL_PROFILE | {'name': "Zoë  O'Neil-Smith"}
        self.assertEqual(self.client.put('/api/profile', json=profile).status_code, 200)
        for kind in ('resume', 'cover_letter'):
            with self.subTest(kind=kind):
                bundle, _ = self.run_generation(kind)
                material = self.store.material(bundle['revisions'][0]['id'])
                self.assertEqual(material.name, f"Zoë-ONeil-Smith-{kind.replace('_', '-')}.pdf")
        self.assertTrue(first.is_file())
        self.assertEqual(self.store.material(bundle['revisions'][-1]['id']), first)

    def test_confirmation_attaches_exact_snapshot_without_overwrite(self):
        first,_=self.run_generation();original=first['revisions'][0]['id']
        self.run_generation('cover_letter');self.run_generation('answer')
        response=self.client.post(f'/api/jobs/{self.job}/applied',json={'date_applied':'2026-09-30'})
        app_id=response.json()['application_id']
        p=self.client.get(f'/api/applications/{app_id}/materials').json()
        self.assertEqual(sum(r['at_submission'] for r in p['revisions']),3)
        self.assertEqual(self.client.get('/api/applications').json()[0]['materials']['answers'],1)
        self.run_generation()
        self.client.post(f'/api/jobs/{self.job}/applied',json={'date_applied':'2026-09-30'})
        p=self.store.bundle(self.job)
        self.assertFalse(p['revisions'][0]['at_submission'])
        self.assertTrue(next(r for r in p['revisions'] if r['id']==original)['at_submission'])
        self.assertEqual(len(self.client.get('/api/applications').json()),1)

    def test_materials_carry_the_day_the_user_sent_them(self):
        first,_=self.run_generation()
        app_id=self.client.post(f'/api/jobs/{self.job}/applied',json={'date_applied':'2026-09-30'}).json()['application_id']
        self.run_generation()
        p=self.client.get(f'/api/applications/{app_id}/materials').json()
        self.assertEqual(p['submission']['date_applied'],'2026-09-30')
        sent=[r for r in p['revisions'] if r['at_submission']]
        self.assertEqual([r['id'] for r in sent],[first['revisions'][0]['id']])
        self.assertNotEqual(p['revisions'][0]['id'],sent[0]['id'])
        self.assertTrue(sent[0]['download_url'] and sent[0]['preview_url'])

    def test_a_letter_holds_only_the_fact_check_notes_of_its_own_audit(self):
        letter=generated()|{'letter':'Dear Hiring Team,\n\n'+'Backend work matters here. '*65+'\n\nSincerely,\nAlex Morgan'}
        def assessment(kind,draft,notes):
            replies=[json.loads(json.dumps(draft)),dict(approved=True,issues=[],assessment_notes=notes)]
            with patch.object(self.store,'sources',return_value=('Symfony','preferences','baseline')), \
                    patch('next_chapter.materials.preparations.codex_json',side_effect=replies), \
                    patch.object(self.store,'render',side_effect=lambda path,*args:path.write_bytes(b'%PDF-1.4 test')):
                self.store.enqueue(self.job,kind);self.store.threads[-1].join(timeout=3)
            bundle=self.store.bundle(self.job)
            self.assertEqual(bundle['tasks'][0]['status'],'done',bundle['tasks'][0]['error'])
            return bundle['revisions'][0]['body']['assessment']
        resume=assessment('resume',generated(),['A note on the résumé'])
        self.assertEqual(resume.pop('audit_notes'),['A note on the résumé'])
        self.assertEqual(assessment('cover_letter',letter,[]),resume)
        self.assertEqual(assessment('cover_letter',letter,['A note on the letter']),resume|{'audit_notes':['A note on the letter']})

    def test_needs_info_never_writes_document(self):
        body=generated();body['questions']=['What is your expected salary?']
        packet,_=self.run_generation(body=body)
        self.assertEqual(packet['tasks'][0]['status'],'needs_info');self.assertEqual(packet['revisions'],[])

    def test_failure_preserves_previous_resume(self):
        packet,_=self.run_generation();original=self.store.material(packet['revisions'][0]['id'])
        with patch.object(self.store,'sources',side_effect=RuntimeError('CLI unavailable')):
            self.store.enqueue(self.job,'resume');self.store.threads[-1].join(timeout=3)
        packet=self.store.bundle(self.job)
        self.assertEqual(len(packet['revisions']),1);self.assertEqual(packet['tasks'][0]['status'],'failed')
        self.assertTrue(original.exists())

    def test_checksum_and_safe_download(self):
        packet,_=self.run_generation();revision=packet['revisions'][0]['id']
        response=self.client.get(f'/api/materials/{revision}/download')
        self.assertEqual(response.status_code,200);response.close()
        self.store.material(revision).write_bytes(b'tampered')
        self.assertEqual(self.client.get(f'/api/materials/{revision}/download').status_code,409)
        self.assertEqual(self.client.get('/api/materials/9999/download').status_code,404)

    def test_render_retry_reuses_audited_draft(self):
        with patch.object(self.store,'sources',return_value=('Symfony','preferences','baseline')),patch.object(self.store,'generate',return_value=generated()) as model,patch.object(self.store,'render',side_effect=RuntimeError('render failed')):
            self.store.enqueue(self.job,'resume');self.store.threads[-1].join(3)
            self.assertEqual(model.call_count,1)
        def render(path,kind,data,contact_profile):path.write_bytes(b'%PDF retry')
        with patch.object(self.store,'sources',return_value=('Symfony','preferences','baseline')),patch.object(self.store,'generate') as model,patch.object(self.store,'render',side_effect=render):
            self.store.enqueue(self.job,'resume');self.store.threads[-1].join(3)
            model.assert_not_called()
        self.assertEqual(self.store.bundle(self.job)['tasks'][0]['status'],'done')

    def test_interrupted_audit_is_saved_privately_and_resumes_without_drafting(self):
        from next_chapter.materials.preparations import AUDIT_SCHEMA
        with patch.object(self.store,'sources',return_value=('Symfony','preferences','baseline')),patch('next_chapter.materials.preparations.codex_json',side_effect=[generated(),RuntimeError('Source audit: Codex usage or rate limit reached')]):
            task=self.store.enqueue(self.job,'resume');self.store.threads[-1].join(3)
        packet=self.client.get(f'/api/jobs/{self.job}/preparation').json()
        self.assertEqual(packet['tasks'][0]['resume_stage'],'source_audit')
        self.assertIsNone(packet['tasks'][0]['result'])
        self.assertEqual(packet['revisions'],[])
        self.assertFalse((self.root/'tmp').exists())
        # Another interrupted retry must also preserve the draft for later.
        for response in [RuntimeError('Source audit: temporarily unavailable'),dict(approved=True,issues=[])]:
            with patch.object(self.store,'sources',return_value=('Symfony','preferences','baseline')),patch('next_chapter.materials.preparations.codex_json',side_effect=[response]) as model,patch.object(self.store,'render',side_effect=lambda path,*args:path.write_bytes(b'%PDF audited')):
                retry=self.client.post(f'/api/jobs/{self.job}/preparation/retry',json={'task_id':task})
                self.assertEqual(retry.status_code,202)
                self.store.threads[-1].join(3)
                self.assertEqual(model.call_count,1)
                self.assertIs(model.call_args.args[1],AUDIT_SCHEMA)
                task=retry.json()['task_id']
        packet=self.store.bundle(self.job)
        self.assertEqual(packet['tasks'][0]['status'],'done')
        self.assertEqual(len(packet['revisions']),1)

    def test_changed_context_discards_pending_audit(self):
        from next_chapter.materials.preparations import SCHEMA
        with patch.object(self.store,'sources',return_value=('Symfony','preferences','baseline')),patch('next_chapter.materials.preparations.codex_json',side_effect=[generated(),RuntimeError('Source audit: quota')]):
            self.store.enqueue(self.job,'resume');self.store.threads[-1].join(3)
        self.store.update_context(self.job,'Updated complete Symfony PHP job description. '*4,'New confirmation')
        with patch.object(self.store,'sources',return_value=('Symfony','preferences','baseline')),patch('next_chapter.materials.preparations.codex_json',side_effect=RuntimeError('fresh draft')) as model:
            self.store.enqueue(self.job,'resume');self.store.threads[-1].join(3)
            self.assertIs(model.call_args.args[1],SCHEMA)

    def test_changed_facts_discard_pending_audit(self):
        from next_chapter.materials.preparations import SCHEMA
        with patch.object(self.store,'sources',return_value=('Symfony','preferences','baseline')),patch('next_chapter.materials.preparations.codex_json',side_effect=[generated(),RuntimeError('Source audit: quota')]):
            self.store.enqueue(self.job,'resume');self.store.threads[-1].join(3)
        with patch.object(self.store,'sources',return_value=('Symfony updated','preferences','baseline')),patch('next_chapter.materials.preparations.codex_json',side_effect=RuntimeError('fresh draft')) as model:
            self.store.enqueue(self.job,'resume');self.store.threads[-1].join(3)
            self.assertIs(model.call_args.args[1],SCHEMA)

    def interrupted_audit(self):
        with patch.object(self.store, 'sources', return_value=('Symfony', '', '')), \
                patch('next_chapter.materials.preparations.codex_json', side_effect=[generated(), RuntimeError('Source audit: quota')]):
            self.store.enqueue(self.job, 'resume')
            self.store.threads[-1].join(3)
        self.assertEqual(self.store.bundle(self.job)['tasks'][0]['resume_stage'], 'source_audit')

    def next_step(self):
        """The first AI call of a retry: a new draft, or the audit of the saved one. It is interrupted again."""
        with patch.object(self.store, 'sources', return_value=('Symfony', '', '')), \
                patch('next_chapter.materials.preparations.codex_json', side_effect=RuntimeError('Quota')) as model:
            self.store.enqueue(self.job, 'resume')
            self.store.threads[-1].join(3)
        return model.call_args.args[1]

    def test_changed_location_discards_pending_audit(self):
        from next_chapter.materials.preparations import AUDIT_SCHEMA, SCHEMA
        self.interrupted_audit()
        self.assertIs(self.next_step(), AUDIT_SCHEMA)
        live_as(self, ALEX, visa_free=['PT', 'EU', 'GB'])
        self.assertIs(self.next_step(), SCHEMA)

    def test_day_of_the_draft_and_of_its_checkpoint_follow_the_local_clock(self):
        from next_chapter.materials.preparations import AUDIT_SCHEMA, SCHEMA
        # In UTC both evenings are already the next day.
        evening = datetime(2026, 7, 14, 22, 30, tzinfo=timezone(timedelta(hours=-5)))
        with at(evening):
            self.interrupted_audit()
        with at(evening + timedelta(hours=1)):
            self.assertIs(self.next_step(), AUDIT_SCHEMA)
        with at(evening + timedelta(hours=2)):
            self.assertIs(self.next_step(), SCHEMA)
        with at(evening), patch('next_chapter.materials.preparations.codex_json', side_effect=RuntimeError('Quota')) as model:
            with self.assertRaisesRegex(RuntimeError, 'Quota'):
                self.store.generate('resume', dict(context='', question=''), 'Symfony', '', '', candidate_name='Alex Morgan',area=ALEX)
        self.assertIn('\nTODAY: 2026-07-14\n', model.call_args.args[0])

    def test_no_home_country_starts_no_preparation(self):
        self.store.enqueue_packets([{'id': self.job}], launch=False)
        with patch.object(self.store, 'sources', side_effect=RuntimeError('test failure')):
            with self.store.connect() as conn:
                conn.execute("UPDATE preparation_tasks SET status='failed'")
            self.store.enqueue(self.job, 'resume')
            self.store.threads[-1].join(3)
        failed = {task['kind']: task['id'] for task in self.store.bundle(self.job)['tasks']}
        self.assertEqual(failed.keys(), {'packet', 'resume'})
        live_as(self, ALEX, country='')
        url = f'/api/jobs/{self.job}/preparation'
        with patch.object(self.store, 'start_thread') as thread:
            for path, payload in [(url + '/generate', {'kind': 'resume'}), (url + '/packet', {}), ('/api/jobs/preparation/queue', {}),
                                  (url + '/retry', {'task_id': failed['packet']}), (url + '/retry', {'task_id': failed['resume']})]:
                with self.subTest(path=path, payload=payload):
                    response = self.client.post(path, json=payload)
                    self.assertEqual((response.status_code, response.json()), (400, {'error': NOT_SET}))
            thread.assert_not_called()
        self.assertEqual(len(self.store.bundle(self.job)['tasks']), 2)

    def test_home_country_removed_while_a_packet_waits(self):
        self.store.enqueue_packets([{'id': self.job}], launch=False)
        live_as(self, ALEX, country='')
        with patch.object(self.store, 'company_check') as research:
            self.store.run_packets(self.store.queue)
            research.assert_not_called()
        packet = self.store.queue_progress()[0]
        self.assertEqual((packet['status'], packet['error']), ('failed', NOT_SET))

    def test_home_country_removed_while_a_single_step_waits(self):
        with patch.object(self.store, 'start_thread'):
            task = self.store.enqueue(self.job, 'resume')
        live_as(self, ALEX, country='')
        with patch.object(self.store, 'sources', return_value=('Symfony', '', '')), \
                patch.object(self.store, 'company_check') as research, patch('next_chapter.materials.preparations.codex_json') as model:
            self.store.run(task)
            research.assert_not_called()
            model.assert_not_called()
        step = self.store.bundle(self.job)['tasks'][0]
        self.assertEqual((step['status'], step['error']), ('failed', NOT_SET))

    def test_changed_materials_instructions_discard_pending_audit(self):
        from next_chapter.materials.preparations import SCHEMA
        rules = self.root / 'materials-instructions.md'
        rules.write_text('Use verified facts.')
        with patch('next_chapter.materials.preparations.MATERIALS_INSTRUCTIONS', rules), \
                patch.object(self.store, 'sources', return_value=('Symfony', '', '')):
            with patch('next_chapter.materials.preparations.codex_json', side_effect=[generated(), RuntimeError('Source audit: quota')]):
                self.store.enqueue(self.job, 'resume')
                self.store.threads[-1].join(3)
            self.assertEqual(self.store.bundle(self.job)['tasks'][0]['resume_stage'], 'source_audit')
            rules.write_text('Use verified facts and keep the writing concise.')
            with patch('next_chapter.materials.preparations.codex_json', side_effect=RuntimeError('Fresh draft')) as model:
                self.store.enqueue(self.job, 'resume')
                self.store.threads[-1].join(3)
            self.assertIs(model.call_args.args[1], SCHEMA)

    def test_interrupted_correction_does_not_restart_repair_allowance(self):
        from next_chapter.materials.preparations import SCHEMA, AUDIT_SCHEMA
        # The first audit rejects a claim, then quota interrupts drafting its correction.
        with patch.object(self.store,'sources',return_value=('Symfony','preferences','baseline')),patch('next_chapter.materials.preparations.codex_json',side_effect=[generated(),dict(approved=False,issues=['Correct attribution']),RuntimeError('Draft generation: quota')]):
            self.store.enqueue(self.job,'resume');self.store.threads[-1].join(3)
        self.assertEqual(self.store.bundle(self.job)['tasks'][0]['resume_stage'],'draft_correction')
        with patch.object(self.store,'sources',return_value=('Symfony','preferences','baseline')),patch('next_chapter.materials.preparations.codex_json',side_effect=[generated(),dict(approved=False,issues=['Still unsupported'])]) as model:
            self.store.enqueue(self.job,'resume');self.store.threads[-1].join(3)
            self.assertEqual([call.args[1] for call in model.call_args_list],[SCHEMA,AUDIT_SCHEMA])
            self.assertIn('Correct attribution',model.call_args_list[0].args[0])
        packet=self.store.bundle(self.job)
        self.assertEqual(packet['tasks'][0]['status'],'failed')
        self.assertIn('Still unsupported',packet['tasks'][0]['error'])
        self.assertIsNone(packet['tasks'][0]['resume_stage'])
        self.assertEqual(packet['revisions'],[])

    def test_retry_uses_failed_task_question_and_rejects_foreign_id(self):
        with patch.object(self.store,'sources',side_effect=RuntimeError('test failure')):
            task=self.store.enqueue(self.job,'resume');self.store.threads[-1].join(3)
        with patch.object(self.store,'enqueue',return_value=999) as enqueue:
            response=self.client.post(f'/api/jobs/{self.job}/preparation/retry',json={'task_id':task})
            self.assertEqual(response.status_code,202)
            enqueue.assert_called_once_with(self.job,'resume','',150)
        self.assertEqual(self.client.post(f'/api/jobs/{self.job+1}/preparation/retry',json={'task_id':task}).status_code,404)

    def test_changed_sources_do_not_reuse_audited_checkpoint(self):
        with patch.object(self.store,'sources',return_value=('Symfony','preferences','baseline')),patch.object(self.store,'generate',return_value=generated()),patch.object(self.store,'render',side_effect=RuntimeError('render failed')):
            self.store.enqueue(self.job,'resume');self.store.threads[-1].join(3)
        with patch.object(self.store,'sources',return_value=('Symfony updated','preferences','baseline')),patch.object(self.store,'generate',side_effect=RuntimeError('fresh generation')) as model:
            self.store.enqueue(self.job,'resume');self.store.threads[-1].join(3)
            model.assert_called_once()

    def test_review_marker(self):
        packet,_=self.run_generation();revision=packet['revisions'][0]['id']
        self.client.post(f'/api/materials/{revision}/review',json={})
        self.assertTrue(self.store.bundle(self.job)['revisions'][0]['reviewed_at'])

    def test_limits_and_invalid_kinds(self):
        for kind,question,limit in [('other','',150),('answer','',150),('resume','',1)]:
            with self.assertRaises(ValueError):self.store.enqueue(self.job,kind,question,limit)

    def test_duplicate_generation_rejected(self):
        bundle=self.store.ensure(self.job)
        with self.store.connect() as conn:conn.execute("INSERT INTO preparation_tasks(bundle_id,kind,status,params,created_at,updated_at) VALUES(?,'resume','running','{}','','')",(bundle['id'],))
        with self.assertRaisesRegex(ValueError,'Another preparation'):self.store.enqueue(self.job,'resume')

    def test_audit_repairs_once_against_original_sources(self):
        params=dict(job=self.radar.jobs()[0],context='',resume=None,question='',max_words=150)
        first=generated();second=generated()
        responses=[first,dict(approved=False,issues=['Correct metric wording']),second,dict(approved=True,issues=[])]
        with patch('next_chapter.materials.preparations.codex_json',side_effect=responses) as model:
            result=self.store.generate('resume',params,'Symfony','preferences','baseline',candidate_name='Alex Morgan',area=ALEX)
        self.assertEqual(model.call_count,4)
        self.assertIn('audit_feedback',model.call_args_list[2].args[0])
        self.assertEqual(result['assessment']['score'],80)

    def test_audit_stops_after_one_correction(self):
        params=dict(job=self.radar.jobs()[0],context='',resume=None,question='',max_words=150)
        responses=[generated(),dict(approved=False,issues=['Unsupported']),generated(),dict(approved=False,issues=['Still unsupported'])]
        with patch('next_chapter.materials.preparations.codex_json',side_effect=responses) as model:
            with self.assertRaisesRegex(ValueError,'Source audit'):self.store.generate('resume',params,'Symfony','prefs','baseline',candidate_name='Alex Morgan',area=ALEX)
        self.assertEqual(model.call_count,4)

    def test_assessment_notes_do_not_block_the_document(self):
        params=dict(job=self.radar.jobs()[0],context='',resume=None,question='',max_words=150)
        responses=[generated(),dict(approved=False,issues=[],assessment_notes=['Say no verified Laravel experience'])]
        with patch('next_chapter.materials.preparations.codex_json',side_effect=responses) as model:
            result=self.store.generate('resume',params,'Symfony','prefs','baseline',candidate_name='Alex Morgan',area=ALEX)
        self.assertEqual(model.call_count,2)
        self.assertEqual(result['assessment']['audit_notes'],['Say no verified Laravel experience'])

    def test_quotes_tolerate_formatting_but_not_invention(self):
        from next_chapter.materials.preparations import plain,quote_found
        sources=plain("Built **Atlas**'s export\nservice for reports \u2013 40+ formats")
        self.assertTrue(quote_found('built Atlas\u2019s export service for reports - 40+ formats.',sources))
        self.assertTrue(quote_found('Built Atlas\u2019s export ... 40+ formats',sources))
        self.assertFalse(quote_found('Built the entire platform',sources))
        self.assertFalse(quote_found(' ... ',sources))

    def test_incomplete_document_not_captured_on_submission(self):
        bundle=self.store.ensure(self.job)
        with self.store.connect() as conn:
            conn.execute("INSERT INTO preparation_revisions(bundle_id,kind,body,profile_snapshot,job_snapshot,context,created_at) VALUES(?,'resume',?,'verified','{}','','')",(bundle['id'],json.dumps(generated())))
        self.assertEqual(self.store.bundle(self.job)['revisions'],[])
        response=self.client.post(f'/api/jobs/{self.job}/applied',json={'date_applied':'2026-09-30'})
        packet=self.store.bundle(self.job);self.assertEqual(packet['revisions'],[])
        self.assertEqual(self.store.summary(response.json()['application_id'])['resumes'],0)


if __name__=='__main__':unittest.main()
