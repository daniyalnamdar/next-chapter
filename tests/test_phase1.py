import sqlite3
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from next_chapter.web.app import create_app
from next_chapter.jobs.criteria import load
from next_chapter.jobs.job_gates import language_gate, required_years
from next_chapter.jobs.job_search import JobRadar, evaluate, normalize
from test_criteria import vacancy
from test_location import NEEDS_VISA, live_as
from test_role import work_as


STRONG = 'Symfony PHP Python Django PostgreSQL Docker AWS Redis. '


class GateTests(unittest.TestCase):
    def setUp(self):
        live_as(self, NEEDS_VISA)
        work_as(self)

    def evaluate(self, description, **fields):
        return evaluate(normalize(vacancy(description=STRONG + description, **fields), 'test'))

    def test_europe_tags_and_precedence(self):
        cases = [
            ('We offer visa sponsorship.', {}, 'sponsorship'),
            ('EU Blue Card support is available.', {}, 'sponsorship'),
            ('Relocation assistance provided.', {}, 'check_first'),
            ('Work permit support available.', {}, 'sponsorship'),
            ('Çalışma izni desteği sağlıyoruz.', {}, 'sponsorship'),
            ('', {'visa_sponsorship': True}, 'sponsorship'),
            ('', {'work_mode': 'remote', 'location': 'Europe / EMEA'}, 'remote'),
            ('Fully remote from Turkey or anywhere in EMEA.', {}, 'remote'),
            ('Remote within Germany or Turkey.', {}, 'remote'),
            ('B2B contractors outside the EU are welcome.', {}, 'remote'),
            ('Must already have the right to work in Germany. We provide relocation assistance.', {}, 'check_first'),
            ('Must already have the right to work in Germany.', {}, 'blocked'),
            ('Applicants must hold EU/EEA citizenship.', {}, 'blocked'),
            ('You must already live in Germany.', {}, 'blocked'),
            ('No sponsorship is available.', {}, 'blocked'),
            ('Visa sponsorship is not available.', {}, 'blocked'),
            ('Relocation assistance is not offered.', {}, 'check_first'),
            ('Remote within Germany only.', {}, 'blocked'),
            ('EMEA team. Remote within the EU only.', {}, 'blocked'),
            ('Remote, but you must be based in Germany.', {}, 'blocked'),
            ('', {'work_mode': 'remote', 'location': 'Berlin, Germany'}, 'check_first'),
            ('', {'work_mode': 'remote', 'location': 'Europe'}, 'check_first'),
            ('We work with international customers.', {}, 'check_first'),
        ]
        for posting, fields, tag in cases:
            with self.subTest(posting=posting, fields=fields):
                found = self.evaluate(posting, **fields)
                self.assertEqual(found['eligibility_tag'], tag)
                self.assertEqual(found['eligible'], tag != 'blocked')
                self.assertTrue(found['eligibility_reason'])
                if tag == 'check_first':
                    self.assertEqual(found['score'], 74)

    def test_sponsorship_refusals_and_uncertainty(self):
        for quote, tag in [
            ('we don´t provide any relocation or work permit sponsorship support', 'blocked'),
            ('not able to provide visa sponsorship', 'blocked'),
            ('does not offer support or sponsorship', 'blocked'),
            ('not currently considering applicants who require new visa sponsorship', 'blocked'),
            ('can’t guarantee any individual outcome, we’ve successfully sponsored …', 'check_first'),
            ('can’t guarantee any individual outcome, we’ve successfully sponsored work visas.', 'sponsorship'),
            ('sponsorship details were not provided', 'check_first'),
            ('visa sponsorship details were not provided', 'check_first'),
        ]:
            with self.subTest(quote=quote):
                self.assertEqual(self.evaluate(quote)['eligibility_tag'], tag)

    def test_relocation_help_requires_separate_visa_evidence(self):
        for quote, fields, tag in [
            ('Relocation assistance to Toulouse when applicable', {}, 'check_first'),
            ('We offer an attractive relocation package to join us in our Preply Barcelona Hub', {}, 'check_first'),
            ('Lisbon office, on site, with relocation support', {}, 'check_first'),
            ('A Relocation Package: Includes visa support for those who need it', {}, 'sponsorship'),
            ('relocation provided … open to sponsoring work visas', {}, 'sponsorship'),
            ('', {'relocation_support': True}, 'check_first'),
            ('', {'relocation_support': True, 'visa_sponsorship': True}, 'sponsorship'),
            ('No relocation support. We provide visa sponsorship.', {}, 'sponsorship'),
        ]:
            with self.subTest(quote=quote, fields=fields):
                found = self.evaluate(quote, **fields)
                self.assertEqual(found['eligibility_tag'], tag)
                if tag == 'check_first':
                    self.assertEqual(found['eligibility_reason'],
                                     "The posting offers relocation help but doesn't state visa sponsorship: ask before applying.")

    def test_us_postings_follow_the_sponsorship_rules(self):
        live_as(self, NEEDS_VISA, look_in=['EUROPE', 'US'])
        fields = dict(location='Austin, TX', countries=['US'])
        silent = self.evaluate('Relocation package.', **fields)
        self.assertEqual((silent['eligible'], silent['eligibility_tag']), (True, 'check_first'))
        self.assertTrue(self.evaluate('Visa sponsorship offered.', **fields)['eligible'])
        self.assertEqual(self.evaluate('Visa sponsorship offered. Must be authorized to work in the US.', **fields)['eligibility_tag'], 'check_first')
        self.assertEqual(self.evaluate('Must be authorized to work in the US.', **fields)['eligibility_tag'], 'blocked')

    def test_remote_scope_is_not_broader_than_the_named_region(self):
        for posting, expected in [
            ('This is a fully remote role. You can work from anywhere in the EU.', 'blocked'),
            ('Remote position - work from anywhere in Germany.', 'blocked'),
            ('Remote, work from anywhere in Europe.', 'check_first'),
            ('Fully remote, we hire worldwide.', 'remote'),
            ('Fully remote, we hire worldwide in our engineering team.', 'remote'),
            ('Remote, you may work from anywhere within the EEA.', 'blocked'),
            ('Remote position - work from anywhere across Berlin.', 'blocked'),
            ('Work remotely from anywhere in Lyon.', 'blocked'),
            ('Remote from anywhere in Germany or Turkey.', 'remote'),
            ('Remote, work from anywhere in EMEA.', 'remote'),
        ]:
            with self.subTest(posting=posting):
                found = self.evaluate(posting, location='Berlin, Germany', work_mode='remote')
                self.assertEqual(found['eligibility_tag'], expected)
        found = self.evaluate('Remote, work from anywhere in Europe.', location='Remote, Europe', work_mode='remote')
        self.assertEqual(found['eligibility_tag'], 'check_first')

    def test_required_work_permit_allows_stacked_qualifiers(self):
        fields = dict(location='Warsaw, Poland', countries=['PL'], work_mode='hybrid')
        for posting in [
            'Candidates must have a valid work permit for Poland.',
            'Candidates must hold an existing work permit for Poland.',
            'Candidates must have the full right to work in Poland.',
        ]:
            with self.subTest(posting=posting):
                self.assertEqual(self.evaluate(posting, **fields)['eligibility_tag'], 'blocked')

    def test_required_years_have_experience_context(self):
        for posting, expected in [
            ('We have been building software for over 20 years. You have 3+ years of PHP experience.', 3),
            ('With 20 years in the market, we are a leading company.', None),
            ('5+ years of experience with PHP.', 5),
            ('At least 5 years in backend development.', 5),
            ('En az 5 yıl tecrübe.', 5),
        ]:
            with self.subTest(posting=posting):
                self.assertEqual(required_years(posting), expected)

    def test_local_language_posting_or_strength_requires_language(self):
        for posting, expected in [
            ('Wir suchen einen Backend-Entwickler (m/w/d). Sehr gute Deutschkenntnisse und Erfahrung mit PHP und Symfony.', (['german'], [])),
            ('Wir suchen einen Backend-Entwickler. Du arbeitest mit dem Team an unseren Produkten.', (['german'], [])),
            ('Wij zoeken een ontwikkelaar voor onze klanten. Deze functie past bij jouw ervaring.', (['dutch'], [])),
            ('Nous recrutons une personne pour notre équipe. Vous travaillerez avec les équipes dans cette entreprise.', (['french'], [])),
            ('Somos una empresa. Trabajarás con nuestros equipos para que esta plataforma llegue a los clientes.', (['spanish'], [])),
            ('Siamo una squadra in crescita. Lavorerai con i nostri sviluppatori nella nostra sede per questa posizione.', (['italian'], [])),
            ('Estamos buscando uma pessoa para trabalhar com nossa equipe. Você também vai cuidar dos projetos.', (['portuguese'], [])),
            ('Szukamy osoby do pracy jako programista. Nasz zespół będzie się z tobą kontaktować, jeśli spełniasz wymagania.', (['polish'], [])),
            ('Excellent German skills and good English.', (['german'], [])),
            ('A strong command of français is a plus.', ([], ['french'])),
            ('German is a plus.', ([], ['german'])),
            ('We are looking for someone who can work with our team and build PHP services.', ([], [])),
            ('Ekibimiz ile birlikte çalışacak ve yazılım geliştirme deneyimi olan birini arıyoruz.', ([], [])),
        ]:
            with self.subTest(posting=posting):
                self.assertEqual(language_gate(posting, NEEDS_VISA['languages']), expected)

    def test_language_requirements_and_preferences(self):
        for posting in ['Fluent German and English required.', 'Fluency in Polish is mandatory.',
                        'French (C1) required.', 'German: fluent.', 'German and Dutch are required.',
                        'Akıcı Almanca zorunludur.', 'İleri düzeyde Fransızca bilmek gereklidir.']:
            with self.subTest(posting=posting):
                found = self.evaluate(posting, location='Izmir', countries=['TR'])
                self.assertFalse(found['eligible'])
                self.assertIn('language', found['warnings'][0])
        for posting in ['German fluency is a plus.', 'Felemenkçe bilmek tercih sebebidir.',
                        'Fluent English required and French is a plus.', 'Fluent German and Dutch preferred.']:
            with self.subTest(posting=posting):
                found = self.evaluate(posting, location='Izmir', countries=['TR'])
                self.assertTrue(found['eligible'])
                self.assertGreaterEqual(found['score'], 75)
                self.assertTrue(any('Preferred' in warning for warning in found['warnings']))
        self.assertTrue(self.evaluate('Fluent English and Turkish required.', location='Izmir', countries=['TR'])['eligible'])

    def test_required_years_and_stretch_titles(self):
        for posting, years in [('5+ years of experience', 5), ('at least 6 years of experience', 6),
                               ('minimum 7 years of experience', 7), ('7–10 years in software development', 7),
                               ('en az 5 yıl deneyim', 5), ('7+ yıl deneyim', 7),
                               ('10 years of experience is a plus', None),
                               ('Our company was founded 10 years ago', None),
                               ('5+ years of experience required; 8+ years of experience preferred', 5)]:
            with self.subTest(posting=posting):
                found = self.evaluate('We offer visa sponsorship. ' + posting, title='Senior PHP Developer')
                self.assertEqual(found['required_years'], years)
                self.assertEqual(found['level_tag'], 'stretch' if years and years >= 7 else '')
                self.assertEqual(found['score'] == 74, years == 7)
        for title in ('Lead', 'Staff', 'Principal', 'Head', 'Manager', 'Director', 'Supervisor', 'Architect'):
            found = self.evaluate('We offer visa sponsorship.', title=title + ' PHP Engineer')
            self.assertEqual(found['score'], 74, title)
            self.assertIn(title, found['level_reason'])
        rules = load() | {'experience_years': 4}
        job = normalize(vacancy(description=STRONG + 'We offer visa sponsorship. At least 6 years of experience.'), 'test')
        self.assertEqual(evaluate(job, rules)['level_tag'], 'stretch')

    def test_imported_linkedin_fields_survive_other_sources(self):
        with tempfile.TemporaryDirectory() as folder:
            radar = JobRadar(Path(folder) / 'tracker.sqlite3')
            row = vacancy(id='1', url='https://www.linkedin.com/jobs/view/1')
            detail = {'seniority': 'Director', 'employmentType': 'Full-time', 'description': STRONG}
            radar.ingest([row | detail], 'LinkedIn')
            radar.ingest([row], 'another source')
            stored = radar.jobs()[0]
            self.assertEqual((stored['seniority'], stored['employment_type'], stored['level_tag']), ('Director', 'Full-time', 'stretch'))
        for field in ({'seniority': 'Entry level'}, {'employmentType': 'Internship'}):
            self.assertFalse(self.evaluate('Relocation provided.', **field)['eligible'])
        self.assertEqual(self.evaluate('Relocation provided.', seniority='Executive')['level_tag'], 'stretch')

    def test_ai_cannot_override_score_caps(self):
        with tempfile.TemporaryDirectory() as folder:
            radar = JobRadar(Path(folder) / 'tracker.sqlite3')
            radar.ingest([vacancy(description=STRONG)], 'test')
            job = radar.jobs()[0]
            ranked = {job['id']: {'score': 98, 'reason': 'Stack matches', 'gaps': [], 'eligibility_note': 'Confirm.'}}
            with patch('next_chapter.jobs.job_search.evaluate_with_claude', return_value=ranked), \
                    patch.object(radar, 'evaluation_revision', return_value=('Verified PHPUnit experience', 'fixture')):
                radar.evaluate_candidates()
                self.assertEqual(radar.jobs()[0]['evaluation']['score'], 74)
                self.assertEqual(radar.jobs()[0]['evaluation']['band'], 'Apply with gaps')
                self.assertEqual(radar.rescore_all()['changed'], 0)


class OutcomeTests(unittest.TestCase):
    def test_legacy_migration_and_rejection_round_trip(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'tracker.sqlite3'
            with sqlite3.connect(path) as conn:
                conn.execute('''CREATE TABLE applications (
                    id INTEGER PRIMARY KEY, company TEXT, role TEXT, job_url TEXT, date_applied TEXT,
                    status TEXT, last_contact_date TEXT, note TEXT, created_at TEXT, updated_at TEXT
                )''')
                conn.execute("INSERT INTO applications VALUES (1,'Example','Engineer','','2020-01-01','Rejected','','Original note','old','old')")
            create_app(database=path)
            client = TestClient(create_app(database=path), base_url='http://localhost', follow_redirects=False)
            old = client.get('/api/applications').json()[0]
            self.assertEqual((old['rejection_stage'], old['rejection_reason'], old['note'], old['updated_at']),
                             ('unknown', '', 'Original note', 'old'))
            payload = dict(company='Example', role='Engineer', date_applied=date.today().isoformat(), status='No response')
            self.assertEqual(client.post('/api/applications', json=payload).status_code, 201)
            self.assertEqual(len(client.get('/api/applications?status=No%20response').json()), 1)
            updated = payload | {'status': 'Rejected', 'rejection_stage': 'after_interview', 'rejection_reason': 'Hiring paused'}
            self.assertEqual(client.put('/api/applications/1', json=updated).status_code, 200)
            self.assertEqual(client.put('/api/applications/1', json=payload | {'status': 'Rejected'}).json()['rejection_reason'], 'Hiring paused')
            saved = client.get('/api/applications?status=Rejected').json()[0]
            self.assertEqual((saved['rejection_stage'], saved['rejection_reason']), ('after_interview', 'Hiring paused'))
            self.assertEqual(client.put('/api/applications/1', json=updated | {'rejection_stage': 'other'}).status_code, 400)
