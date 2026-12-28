import json
import os
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from next_chapter.web.app import create_app
from next_chapter.ai.codex_runner import codex_json, safe_failure
from next_chapter.jobs.job_search import JobRadar
from test_location import NEEDS_VISA, live_as
from test_role import work_as


def setUpModule():
    """No test here can find a real claude or codex, or this computer's saved accounts, even when a check breaks."""
    folder = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(folder.cleanup)
    environment = patch.dict('os.environ', {'PATH': folder.name, 'HOME': folder.name, 'JOB_PROVIDERS_FILE': folder.name + '/none.json'})
    environment.start()
    unittest.addModuleCleanup(environment.stop)
    os.environ.pop('JOB_CODEX_MODEL', None)


class InboxTests(unittest.TestCase):
    def setUp(self):
        live_as(self, NEEDS_VISA)
        self.tmp = tempfile.TemporaryDirectory()
        self.app = create_app(database=Path(self.tmp.name)/'test.sqlite3', calendar_path=Path(self.tmp.name)/'calendar.json')
        work_as(self)
        self.client = TestClient(self.app, base_url='http://localhost', follow_redirects=False)
        self.radar = self.app.state.job_radar

    def tearDown(self):
        self.radar.stop.set()
        if self.radar.thread:self.radar.thread.join(1)
        self.tmp.cleanup()

    def add(self, suffix, date, description='Symfony PHP'):
        self.radar.ingest([dict(title='Backend '+suffix,company='Example',url='https://example.com/'+suffix,
            location='Berlin',countries=['DE'],date=date,description=description)],'LinkedIn')

    def test_publication_order_overrides_score(self):
        self.add('old','2026-09-29','Symfony PHP API Platform Docker PHPUnit Redis AWS')
        self.add('new','2026-10-04','PHP')
        self.add('unknown','')
        self.assertEqual([j['title'] for j in self.client.get('/api/jobs').json()],['Backend new','Backend old','Backend unknown'])

    def test_visit_is_persisted_and_read_requests_do_not_change_it(self):
        self.assertIsNone(self.client.post('/api/jobs/visit',json={}).json()['previous_visit'])
        with self.radar.connect() as conn:
            saved=conn.execute("SELECT value FROM job_monitor_settings WHERE key='last_visit'").fetchone()[0]
        self.client.get('/api/jobs');self.client.get('/api/jobs/status')
        self.assertEqual(self.client.post('/api/jobs/visit',json={}).json()['previous_visit'],json.loads(saved))

    def test_source_health_preserves_last_success_after_failure(self):
        def linkedin():
            return next(source for source in self.client.get('/api/jobs/status').json()['sources'] if source['source']=='LinkedIn')
        self.client.put('/api/sources',json={'off':[],'opt_in':['LinkedIn']})  # Its line shows its health only when on.
        self.radar.health('LinkedIn','ok','worked')
        success=linkedin()['last_success_at']
        self.radar.health('LinkedIn','blocked','429')
        self.assertEqual(linkedin()['last_success_at'],success)
        self.assertEqual(linkedin()['status'],'blocked')
        self.radar.health('LinkedIn','ok','recovered')
        self.assertEqual(linkedin()['status'],'ok')

    def test_no_ai_or_fetch_after_daily_run_finished(self):
        with patch.object(self.radar,'evaluate_candidates',return_value=[]) as ai,patch.object(self.radar,'check_source',return_value=([],[],'fixture')) as fetch:
            self.radar.run()
            source_calls = fetch.call_count
            self.assertTrue(self.radar.run()['skipped'])
            self.assertEqual(fetch.call_count,source_calls)
            ai.assert_called_once()

    def test_direct_observed_link_survives_aggregator_refresh(self):
        job=dict(title='PHP',company='Example',url='https://example.com/careers/1',location='Berlin',description='Symfony PHP',date='2026-10-01')
        self.radar.ingest([job],'Company career pages')
        job.update(url='https://board.example/1',description='',date='2026-10-04')
        self.radar.ingest([job],'freehire')
        row=self.radar.jobs()[0]
        self.assertEqual(row['url'],'https://example.com/careers/1')
        self.assertEqual(row['description'],'Symfony PHP')
        self.assertEqual(row['published_at'],'2026-10-01')
        self.assertEqual(len(row['source_urls']),2)

    def test_applied_cannot_be_reset(self):
        self.add('new','2026-10-04')
        job=self.radar.jobs()[0]
        self.client.post(f"/api/jobs/{job['id']}/applied",json={'date_applied':'2026-10-04'})
        self.assertNotEqual(self.client.patch(f"/api/jobs/{job['id']}",json={'disposition':'new'}).status_code,200)
        self.assertEqual(self.radar.jobs()[0]['disposition'],'applied')


class CodexRunnerTests(unittest.TestCase):
    def test_model_failure_is_actionable_and_does_not_echo_prompt(self):
        result=subprocess.CompletedProcess([],1,'', 'private candidate facts\nERROR: {"error":{"message":"The model is not supported when using Codex with a ChatGPT account."}}')
        with patch('next_chapter.ai.codex_runner.shutil.which',return_value='/bin/codex'),patch('next_chapter.ai.codex_runner.subprocess.run',return_value=result):
            with self.assertRaisesRegex(RuntimeError,'JOB_CODEX_MODEL') as error:codex_json('secret',{},'/tmp','Source audit',account_id='codex')
        self.assertNotIn('private candidate',str(error.exception))
        self.assertIn('Source audit',str(error.exception));self.assertIn('exit 1',str(error.exception))

    def test_default_model_and_valid_json(self):
        def run(args,**kwargs):
            self.assertNotIn('--model',args)
            Path(args[args.index('-o')+1]).write_text('{"ok":true}')
            return subprocess.CompletedProcess(args,0,'','')
        with patch('next_chapter.ai.codex_runner.shutil.which',return_value='/bin/codex'),patch('next_chapter.ai.codex_runner.subprocess.run',side_effect=run):
            self.assertEqual(codex_json('test',{},'/tmp',account_id='codex'),{'ok':True})

    def test_model_override_is_preserved(self):
        def run(args,**kwargs):
            self.assertEqual(args[args.index('--model')+1],'custom-supported-model')
            Path(args[args.index('-o')+1]).write_text('{"ok":true}')
            return subprocess.CompletedProcess(args,0,'','')
        with patch.dict('os.environ',{'JOB_CODEX_MODEL':'custom-supported-model'}),patch('next_chapter.ai.codex_runner.shutil.which',return_value='/bin/codex'),patch('next_chapter.ai.codex_runner.subprocess.run',side_effect=run):
            self.assertEqual(codex_json('test',{},'/tmp',account_id='codex'),{'ok':True})

    def test_timeout_and_missing_result(self):
        for result,message in [(subprocess.TimeoutExpired('codex',300),'timed out'),(subprocess.CompletedProcess([],0,'',''),'no structured result')]:
            kwargs={'side_effect':result} if isinstance(result,Exception) else {'return_value':result}
            with patch('next_chapter.ai.codex_runner.shutil.which',return_value='/bin/codex'),patch('next_chapter.ai.codex_runner.subprocess.run',**kwargs):
                with self.assertRaisesRegex(RuntimeError,message):codex_json('test',{},'/tmp',account_id='codex')

    def test_safe_error_categories(self):
        for text,expected in [('ERROR: usage_limit reached','allowance'),('ERROR: 401 Unauthorized','codex login'),('ERROR: stream disconnected','connection'),('ERROR: invalid_json_schema','schema')]:
            self.assertIn(expected,safe_failure(text))
