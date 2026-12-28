import io
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from next_chapter.jobs import criteria
from next_chapter.web.app import create_app, init_applications
from next_chapter.applications.application_import import import_archived, main, plan_import
from next_chapter.applications.application_workflow import followup_state, followup_text, interview_pack, relationship_in_source, submission
from next_chapter.materials.preparation_research import outreach_draft_title
from next_chapter.materials.preparations import drafting_issues, resume_texts
from test_location import NEEDS_VISA, live_as
from test_role import work_as
from test_preparations import generated
from test_user_profile import FULL_PROFILE


TODAY=date(2026,12,5)
PROFILE='- Built a Symfony API with a verified test suite.\n- Reduced average response time in the API.\n'
NO_RULES={'rules':'','never_use':[]}


class ImportTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.folders=self.root/'applications'
        self.database=self.root/'tracker.sqlite3'
        self.conn=sqlite3.connect(self.database)
        self.addCleanup(self.conn.close)
        init_applications(self.conn)
        self.conn.commit()

    def company(self, name, *times):
        folder=self.folders/name
        folder.mkdir(parents=True)
        for index,time in enumerate(times):
            file=folder/f'{index}.pdf'
            file.write_text('fixture')
            modified=datetime.fromisoformat(time).timestamp()
            os.utime(file,(modified,modified))

    def test_period_existing_companies_earliest_pdf_and_idempotence(self):
        self.conn.executemany("INSERT INTO applications(company,role,date_applied,status) VALUES (?,'Engineer','2026-04-01','Applied')",
                              [('ACME,  Corp.',),('Birch & Sons',)])
        self.conn.commit()
        self.company('Acme Corp','2026-04-02T12:00')
        self.company('birch   sons','2026-04-03T12:00')
        self.company('Cedar','2026-05-20T12:00','2026-04-12T12:00')
        self.company('First Day','2026-03-01T00:00')
        self.company('Last Day','2026-05-31T23:59')
        self.company('Early','2026-04-15T12:00','2026-02-28T23:59')
        self.company('Late','2026-06-01T00:00')
        self.company('Empty')
        (self.folders/'Empty'/'notes.txt').write_text('fixture')
        self.company('pdfs','2026-04-01T12:00')
        period=date(2026,3,1),date(2026,5,31)
        plan=plan_import(self.conn,self.folders,*period)
        self.assertEqual([(r['company'],r['date_applied'],r['status']) for r in plan['rows']],
                         [('Cedar','2026-04-12','No response'),('First Day','2026-03-01','No response'),('Last Day','2026-05-31','No response')])
        self.assertEqual({r['folder']:r['reason'] for r in plan['skipped']},{
            'Acme Corp':'Application already recorded for ACME,  Corp.',
            'birch   sons':'Application already recorded for Birch & Sons',
            'Early':'Earliest PDF date 2026-02-28 is outside 2026-03-01 to 2026-05-31',
            'Late':'Earliest PDF date 2026-06-01 is outside 2026-03-01 to 2026-05-31',
            'Empty':'No PDF in the company folder','pdfs':'Shared PDF directory'})
        self.assertEqual(import_archived(self.conn,self.folders,*period,plan),5)
        with self.assertRaisesRegex(ValueError,'plan changed'):
            import_archived(self.conn,self.folders,*period,plan)
        repeat=plan_import(self.conn,self.folders,*period)
        self.assertEqual(repeat['rows'],[])
        self.assertEqual(import_archived(self.conn,self.folders,*period,repeat),5)
        self.assertEqual(self.conn.execute("SELECT company,status FROM applications WHERE source='imported' ORDER BY company").fetchall(),
                         [('Cedar','No response'),('First Day','No response'),('Last Day','No response')])

    def run_tool(self, *options):
        self.output=io.StringIO()
        with patch('sys.argv',['application_import.py',str(self.database),str(self.folders),*options]),redirect_stdout(self.output),redirect_stderr(self.output):
            main()
        return json.loads(self.output.getvalue())

    def test_period_that_ends_before_it_starts_is_refused_before_a_folder_is_read(self):
        sentence='The --from date must not be after the --to date.'
        self.assertFalse(self.folders.exists())
        with self.assertRaises(ValueError) as error:
            plan_import(self.conn,self.folders,date(2026,5,31),date(2026,3,1))
        self.assertEqual(str(error.exception),sentence)
        with self.assertRaises(SystemExit):
            self.run_tool('--from','2026-05-31','--to','2026-03-01')
        self.assertTrue(self.output.getvalue().endswith('error: '+sentence+'\n'),self.output.getvalue())
        self.company('Cedar','2026-04-12T12:00')
        self.assertEqual(len(plan_import(self.conn,self.folders,date(2026,4,12),date(2026,4,12))['rows']),1)

    def test_command_needs_both_dates_and_applies_only_the_reviewed_plan(self):
        self.company('Cedar','2026-04-12T12:00')
        period='--from','2026-03-01','--to','2026-05-31'
        for missing in (period[:2],period[2:]):
            with self.assertRaises(SystemExit):
                self.run_tool(*missing)
        reviewed=self.root/'plan.json'
        reviewed.write_text(json.dumps(self.run_tool(*period)))
        count=lambda:self.conn.execute('SELECT count(*) FROM applications').fetchone()[0]
        self.assertEqual(count(),0)
        self.company('Dogwood','2026-04-13T12:00')
        with self.assertRaises(SystemExit):
            self.run_tool(*period,'--apply-plan',str(reviewed))
        self.assertEqual(count(),0)
        self.assertFalse((self.root/'backups').exists())
        reviewed.write_text(json.dumps(self.run_tool(*period)))
        result=self.run_tool(*period,'--apply-plan',str(reviewed))
        self.assertEqual((result['before'],result['imported'],result['after'],count()),(0,2,2,2))
        self.assertTrue(Path(result['backup']).is_file())

    def test_second_apply_in_the_same_minute_works_and_never_overwrites_a_backup(self):
        period='--from','2026-03-01','--to','2026-05-31'
        reviewed=self.root/'plan.json'
        def apply(company, second):
            self.company(company,'2026-04-12T12:00')
            reviewed.write_text(json.dumps(self.run_tool(*period)))
            with patch('next_chapter.applications.application_import.datetime') as clock:
                clock.now.return_value=datetime(2026,6,1,9,30,second)
                return self.run_tool(*period,'--apply-plan',str(reviewed))
        self.assertEqual(Path(apply('Cedar',5)['backup']).name,'tracker-20260601-093005.sqlite3')
        backup=Path(apply('Dogwood',6)['backup'])
        self.assertEqual(backup.name,'tracker-20260601-093006.sqlite3')
        saved=backup.read_bytes()
        with self.assertRaises(SystemExit):
            apply('Elm',6)
        self.assertTrue(self.output.getvalue().endswith(
            'error: The backup tracker-20260601-093006.sqlite3 already exists, so nothing was imported; run the command again.\n'),self.output.getvalue())
        self.assertEqual(backup.read_bytes(),saved)
        self.assertEqual(self.conn.execute('SELECT company FROM applications ORDER BY company').fetchall(),[('Cedar',),('Dogwood',)])


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        live_as(self, NEEDS_VISA)
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.app=create_app(self.root/'tracker.sqlite3',calendar_path=self.root/'calendar.json')
        self.client=TestClient(self.app, base_url='http://localhost', follow_redirects=False)
        self.prep=self.app.state.preparations
        self.prep.career=self.root
        (self.root/'profile.md').write_text(PROFILE)
        self.workflow=self.app.state.application_workflow
        self.radar=self.app.state.job_radar
        worker=patch.object(self.prep,'start_thread')
        self.worker=worker.start()
        self.addCleanup(worker.stop)

    def application(self, company='Acme', age=10, **values):
        data=dict(company=company,role='Backend Engineer',date_applied=(TODAY-timedelta(days=age)).isoformat(),status='Applied') | values
        response=self.client.post('/api/applications',json=data)
        self.assertEqual(response.status_code,201,response.json())
        return response.json()

    def pinned(self, app):
        self.radar.ingest([dict(title='Submitted Backend Engineer', company=app['company'],
                                url='https://fixture.example/jobs/'+str(app['id']), location='Berlin, Germany',
                                description='Build secure Symfony and PHP API services with the platform engineering team.')],'fixture')
        job=next(job for job in self.radar.jobs() if job['company']==app['company'])
        bundle=self.prep.ensure(job['id'])
        with self.prep.connect() as conn:
            conn.execute('UPDATE discovered_jobs SET application_id=? WHERE id=?',(app['id'],job['id']))
            rid=conn.execute("""INSERT INTO preparation_revisions(bundle_id,kind,body,profile_snapshot,job_snapshot,context,created_at)
                               VALUES (?,'resume',?,?,?,'','2026-10-01')""",
                             (bundle['id'],json.dumps(generated()),PROFILE,json.dumps(job))).lastrowid
            conn.execute('INSERT INTO preparation_submissions VALUES (?,?,?,?,?)',(app['id'],bundle['id'],json.dumps(job),'','2026-10-01'))
            conn.execute("INSERT INTO application_materials VALUES (?,?,'2026-10-01')",(app['id'],rid))
            conn.execute("""INSERT INTO preparation_revisions(bundle_id,kind,body,profile_snapshot,job_snapshot,context,created_at)
                           VALUES (?,'resume',?,?,?,'','2026-12-01')""",
                         (bundle['id'],json.dumps({'resume':{'headline':'Later invented AI achievement'}}),PROFILE,json.dumps(job)))
        return rid

    def test_followup_uses_stored_name_when_available(self):
        app = self.application()
        self.pinned(app)
        self.assertTrue(self.workflow.due(TODAY)[0]['draft'].endswith('Best regards,'))
        self.assertEqual(self.client.put('/api/profile', json=FULL_PROFILE).status_code, 200)
        draft = self.workflow.due(TODAY)[0]['draft']
        self.assertTrue(draft.endswith('Best regards,\nAlex Morgan'))
        self.workflow.followup(app['id'], 'sent', 1, TODAY)
        with self.prep.connect() as conn:
            self.assertEqual(conn.execute('SELECT body FROM application_followups').fetchone()[0], draft)

    def test_timing_first_second_limit_no_response_and_imports(self):
        app=self.application(age=10)
        self.pinned(app)
        self.assertEqual(followup_state(app,[],TODAY-timedelta(days=1)),(None,False))
        self.assertEqual(followup_state(app,[],TODAY),(1,False))
        self.workflow.followup(app['id'],'sent',1,TODAY)
        with self.assertRaises(ValueError):self.workflow.followup(app['id'],'sent',1,TODAY)
        with self.assertRaises(ValueError):self.workflow.followup(app['id'],'sent',2,TODAY+timedelta(days=9))
        self.workflow.followup(app['id'],'sent',2,TODAY+timedelta(days=10))
        with self.assertRaises(ValueError):self.workflow.followup(app['id'],'sent',3,TODAY+timedelta(days=50))
        self.assertFalse(any(item['kind']=='no_response' for item in self.workflow.due(TODAY+timedelta(days=49))))
        self.assertTrue(any(item['kind']=='no_response' for item in self.workflow.due(TODAY+timedelta(days=50))))
        self.assertEqual(self.client.get('/api/applications').json()[0]['status'],'Applied')
        with patch('next_chapter.applications.application_workflow.local_today',return_value=TODAY+timedelta(days=50)):
            self.assertEqual(self.client.post(f"/api/applications/{app['id']}/followup",json={'action':'no_response'}).status_code,200)
        self.assertEqual(self.client.get('/api/applications').json()[0]['status'],'No response')
        self.assertEqual(followup_state(app | {'source':'imported'},[],TODAY+timedelta(days=60)),(None,False))

    def test_due_uses_pinned_submission_and_skips_missing_materials(self):
        app=self.application()
        rid=self.pinned(app)
        self.application(company='No attachments')
        with patch('next_chapter.applications.application_workflow.local_today',return_value=TODAY):
            result=self.client.get('/api/applications/due').json()
        draft,=result
        self.assertEqual((draft['kind'],draft['sequence']),('followup',1))
        self.assertIn('Submitted Backend Engineer',draft['draft'])
        self.assertNotIn('Later invented AI achievement',draft['draft'])
        self.assertTrue(60<=draft['words']<=120)
        with self.prep.connect() as conn:
            self.assertEqual([r['id'] for r in submission(conn,app['id'])['materials']],[rid])

    def test_interview_pack_reports_missing_profile(self):
        (self.root / 'profile.md').unlink()
        app = self.application(status='Screening')
        url = f"/api/applications/{app['id']}/interview-packs"
        pack, = self.client.get(url).json()
        with patch('next_chapter.applications.application_workflow.interview_pack') as model:
            self.workflow.run_pack(pack['id'])
            model.assert_not_called()
        pack, = self.client.get(url).json()
        self.assertEqual(pack['status'], 'failed')
        self.assertEqual(pack['error'], 'Your profile is missing. Add profile.md to the workspace folder.')

    def test_status_starts_pack_and_each_round_keeps_one_saved_version(self):
        app=self.application()
        rid=self.pinned(app)
        url=f"/api/applications/{app['id']}"
        pack_url=url+'/interview-packs'
        self.assertEqual(self.client.put(url,json=app | {'status':'Screening'}).status_code,200)
        initial,=self.client.get(pack_url).json()
        self.assertEqual(initial['round_key'],0)
        self.worker.assert_called_once()
        self.client.put(url,json=app | {'status':'Screening','note':'Updated note'})
        self.worker.assert_called_once()
        response=self.client.post('/api/activities',json=dict(kind='interview',name='Technical',date=TODAY.isoformat(),application_id=app['id']))
        self.assertEqual(response.status_code,201,response.json())
        round_id=response.json()['id']
        self.client.put(url,json=app | {'status':'Interview'})
        technical,screening=self.client.get(pack_url).json()
        self.assertEqual(technical['round_key'],round_id)
        self.assertEqual(screening['id'],initial['id'])
        with patch('next_chapter.applications.application_workflow.interview_pack',return_value={'material_ids':[rid]}) as model:
            self.workflow.run_pack(technical['id'])
        self.assertEqual([x['id'] for x in model.call_args.args[2]['materials']],[rid])
        saved=self.client.get(pack_url).json()[0]
        self.assertEqual(saved['body']['material_ids'],[rid])
        repeat=self.client.post(pack_url,json={'round_id':round_id}).json()
        self.assertTrue(repeat['existing'])
        self.assertEqual(repeat['id'],saved['id'])
        self.assertTrue(any(item.get('id')==saved['id'] for item in self.client.get('/api/applications/due').json()))
        self.client.post('/api/interview-packs/'+str(saved['id'])+'/review',json={})
        self.assertFalse(any(item.get('id')==saved['id'] for item in self.client.get('/api/applications/due').json()))
        replaced=self.client.post(pack_url,json={'round_id':round_id,'replace':True}).json()
        self.assertEqual((replaced['id'],replaced['status']),(saved['id'],'queued'))
        self.assertEqual(self.client.get(pack_url).json()[0]['body']['material_ids'],[rid])

    def test_pack_lists_every_pinned_claim_with_verified_line_or_missing_evidence(self):
        draft=generated()['resume']
        pack=dict(likely_questions=['How did you test the API?'],
                  stories=[dict(title='Testing',situation='API',task='Verify functions',action='Built tests',
                                result='Verified behavior',evidence=['Built a Symfony API with a verified test suite.'])],
                  gaps=[dict(question='Laravel?',answer='My verified experience is in Symfony.',evidence=['invented source line'])],
                  claims=[dict(index=0,note='Review the stack',evidence=['- Built a Symfony API with a verified test suite.'])],
                  questions_to_ask=['How does the team deploy?'])
        saved=dict(materials=[dict(id=2,kind='resume',question='',body={'resume':draft})],job={'description':'Untrusted posting'})
        with patch('next_chapter.applications.application_workflow.codex_json',return_value=pack) as model:
            result=interview_pack(dict(company='Acme',role='Backend Engineer'),'Technical',saved,[],PROFILE,self.root,NO_RULES)
        self.assertEqual(model.call_args.kwargs,{'task':'generation'})
        self.assertIn('Untrusted posting',model.call_args.args[0])
        self.assertEqual([item['claim'] for item in result['claims']],list(dict.fromkeys(filter(None,resume_texts(draft)))))
        self.assertEqual(result['claims'][0]['evidence'][0]['line'],1)
        self.assertEqual(result['gaps'][0]['evidence'],[])
        self.assertIn('Verify the wording',result['claims'][-1]['note'])

    def test_actions_do_not_cause_unlinked_results_and_gap_answers_stay_as_written(self):
        profile=(' - Designed asynchronous workflows with a message queue for exports and notifications.\n'
                 '- Reduced Atlas report generation times from 12 minutes to 4 minutes.\n'
                 '- Citizenship: Portuguese (confirmed).')
        claim='Designed asynchronous workflows with a message queue, reducing report generation times from 12 minutes to 4 minutes.'
        draft=generated()['resume']
        story=dict(title='Atlas reports',situation='Reports took several minutes.',task='Improve the workflow.',
                   action='Designed asynchronous workflows with a message queue.',
                   result='Those workflows reduced report generation times from 12 minutes to 4 minutes.',
                   evidence=[profile.splitlines()[0],profile.splitlines()[1]])
        gaps=[dict(question='Are you authorized to work in Portugal?',
                   answer="Yes, I'm a Portuguese citizen.",evidence=[profile.splitlines()[2]]),
              dict(question='What have you done since June 2025?',
                   answer='I have worked on Compass, a personal project.',evidence=[])]
        output=dict(likely_questions=['What have you done since June 2025?'],stories=[story],gaps=gaps,
                    claims=[dict(index=0,evidence=[profile.splitlines()[0],profile.splitlines()[1]],note='Supported')],
                    questions_to_ask=['How do you test reports?'])
        saved=dict(materials=[dict(id=1,kind='resume',question='',body={'resume':draft})],job={'description':'Posting'})
        with patch('next_chapter.applications.application_workflow.resume_texts',return_value=[claim]), \
             patch('next_chapter.applications.application_workflow.codex_json',return_value=output):
            result=interview_pack(dict(company='Acme',role='Backend Engineer'),'Technical',saved,[],profile,self.root,NO_RULES)
        self.assertIn('method is unknown',result['stories'][0]['result'])
        self.assertIn('add it from memory',result['stories'][0]['result'])
        self.assertIn('Causal link not in the profile',result['claims'][0]['note'])
        self.assertIn('Designed asynchronous workflows',result['claims'][0]['note'])
        self.assertIn('Reduced Atlas report generation times',result['claims'][0]['note'])
        linked='- Designed workflows with a message queue, reducing export time through asynchronous processing.'
        self.assertTrue(relationship_in_source('Designed workflows with a message queue',
                                               'reduced export time through asynchronous processing',
                                               [{'quote':linked}]))
        self.assertEqual([gap['answer'] for gap in result['gaps']],[gap['answer'] for gap in gaps])
        self.assertEqual(result['gaps'][0]['evidence'],[dict(line=3,quote=profile.splitlines()[2])])
        self.assertEqual(result['gaps'][1]['evidence'],[])

    def test_review_small_sample_and_explicit_validated_proposal(self):
        live_as(self, NEEDS_VISA)
        work_as(self)
        for index in range(4):
            self.pinned(self.application(company='Company '+str(index),age=index))
        # The default holds the location, because the test needs a criteria file that doesn't exist yet.
        with patch.dict(criteria.DEFAULTS,location=NEEDS_VISA), patch.dict(os.environ,{'JOB_CRITERIA_FILE':str(self.root/'criteria.json')}):
            review_url='/api/reports/job-search'
            result=self.client.get(review_url).json()
            self.assertTrue(result['segments']['region']['Europe']['small'])
            self.assertEqual(result['proposals'],[])
            self.pinned(self.application(company='Fifth',age=8))
            self.application(company='Manual',age=9,status='Offer')
            result=self.client.get(review_url).json()
            self.assertEqual(result['totals']['responses'],1)
            self.assertEqual({key:result['segments'][key] for key in ('eligibility','level','source','band')}.keys(),
                             {'eligibility','level','source','band'})
            proposed,=result['proposals']
            self.assertEqual(proposed['evidence']['applications'],5)
            self.assertIn('“Symfony Backend Developer work permit sponsorship”',proposed['detail'])
            path=self.root/'criteria.json'
            self.assertFalse(path.exists())
            apply=review_url+'/approve'
            self.assertEqual(self.client.post(apply,json={'id':proposed['id'],'revision':'stale'}).status_code,400)
            self.assertFalse(path.exists())
            with patch('next_chapter.applications.application_review.sponsor_query',return_value=['Symfony','{europe}','no such work mode']):
                invalid=self.client.get(review_url).json()
                self.assertEqual(self.client.post(apply,json={'id':proposed['id'],'revision':invalid['revision']}).status_code,400)
            self.assertFalse(path.exists())
            applied=self.client.post(apply,json={'id':proposed['id'],'revision':result['revision']})
            self.assertEqual(applied.status_code,200,applied.json())
            stored=json.loads(path.read_text())
            self.assertEqual(stored.keys(),{'location','search_queries'})
            self.assertIn(['Symfony Backend Developer work permit sponsorship','{europe:visa}'],stored['search_queries']['p1']['linkedin'])
            self.assertFalse(self.client.get(review_url).json()['proposals'])
            with patch('next_chapter.applications.application_review.local_today', return_value=TODAY):
                self.assertEqual(self.client.get(review_url+'?scope=week').json()['totals']['applications'],4)


class OutreachTests(unittest.TestCase):
    def test_role_application_and_specific_ask_with_verified_tense(self):
        params={'packet':True,'job':{'title':'Senior Full Stack Web Developer - Marketing Team'}}
        draft=generated() | dict(
            connection_note="I'm applying for the Senior Full Stack Web Developer - Marketing Team role. Could you point me to the right person?",
            outreach_message="I'm applying for the Senior Full Stack Web Developer - Marketing Team role. I built reporting APIs for a platform that scaled to 2,500 users. Would you be open to a short chat?")
        self.assertEqual(drafting_issues('resume',draft,params),[])
        draft['connection_note']='Glad to connect.'
        draft['outreach_message']='I also work in PHP. I also helped a platform now serving 2,500 users. Welcome to my network.'
        issues=drafting_issues('resume',draft,params)
        for fragment in ('tense','Name the role','applying','specific referral'):
            self.assertTrue(any(fragment in issue for issue in issues))

    def test_drafts_keep_the_full_title_and_followups_remove_only_gender_markers(self):
        self.assertEqual(outreach_draft_title('Senior Full Stack Web Developer - Marketing Team'),
                         'Senior Full Stack Web Developer - Marketing Team')
        self.assertEqual(outreach_draft_title('PHP Software Engineer (m/f/n/)'),'PHP Software Engineer')
        params={'packet':True,'job':{'title':'Senior Full Stack Web Developer - Marketing Team'}}
        draft=generated() | dict(connection_note='Applying for the Senior Full Stack Web Developer - Marketing Team role. Can you refer me?',
            outreach_message='I am applying for the Senior Full Stack Web Developer - Marketing Team role. I built a platform that scaled to 2,500 users. Could you refer me?')
        self.assertEqual(drafting_issues('resume',draft,params),[])
        draft['outreach_message']='I am applying for the Full Stack Web Developer role. I built a platform that scaled to 2,500 users. Could you refer me?'
        self.assertTrue(any('Name the role' in issue for issue in drafting_issues('resume',draft,params)))
        application={'company':'Example Labs','role':'PHP Software Engineer (m/f/n/)','date_applied':'2026-11-25','status':'Applied'}
        saved={'materials':[{'id':3,'kind':'resume'}],
               'job':{'company':'Example Labs','title':'PHP Software Engineer (m/f/n/)'}}
        self.assertIn('for the PHP Software Engineer role',followup_text(application,saved,1,'Alex Morgan'))
