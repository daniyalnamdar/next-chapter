import json
import re
import sqlite3
import unittest
from contextlib import closing, contextmanager
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from fastapi import FastAPI
from fastapi.testclient import TestClient

from next_chapter.jobs import criteria
from next_chapter.web.app import init_applications
from next_chapter.applications.application_import import company_key
from next_chapter.connect import (AUDIENCES, CONTENT_PATH, GROUPS, UNAVAILABLE, company_searches, drafts_for, fill_name, for_user, load_content,
                                  message_role, register_connect, search_links, search_name, technology_pattern)
from next_chapter.jobs.job_search import JobRadar
from next_chapter.materials.preparations import PreparationStore
from next_chapter.prep import init_prep
from next_chapter.jobs.role import presets, save_role
from next_chapter.applications.tracking import init_tracking, register_tracking
from next_chapter.materials.user_profile import save_profile
from next_chapter.web.answers import ERRORS


BASE = '/api/connect'
TODAY = date(2026, 12, 24)
TAGS = ('', 'remote', 'sponsorship', 'check_first')
ROUTES = (('GET', ''), ('POST', '/people'), ('PUT', '/people/1'), ('POST', '/people/1/action'), ('POST', '/skips'), ('PUT', '/pitch'))
MISSING = object()
# The key the terminal names, where it is not the damaged one itself.
NAMED = {'roles': 'roles.general', 'role_words[0]': 'role_words', 'location.with_place.check_first': 'location.with_place'}
# One fault each: where it is in the content file, and what stands there.
FAULTS = (
    (('roles',), {}),
    (('roles', 'devops', 'about_plain'), "I'm {name}."),
    (('roles', 'devops', 'about_plain'), "I'm good at {tech}."),
    (('roles', 'devops', 'about'), "I'm {name}."),
    (('roles', 'general', 'about'), 'I work with {{tech}}.'),
    (('roles', 'general', 'about'), 'I work with {tech}}.'),
    (('roles', 'general', 'about_plain'), 'I work :}.'),
    (('roles', 'data'), 'I work with {tech}.'),
    (('searches', 0, 'label'), 'x {{x}}'),
    (('searches', 0, 'terms'), 'hiring {place}'),
    (('searches', 0, 'terms'), 'hiring {tech:{country}}'),
    (('audiences', 1, 'terms'), '{managers}'),
    (('audiences', 0, 'terms'), 'half a character \ud800'),
    (('audiences', 2, 'label'), ' \n '),
    (('role_words', 0), ' '),
    (('location', 'with_place', 'remote'), "I'm based in {city}."),
    (('location', 'without_place', 'remote'), "I'm based in {place}."),
    (('location', 'with_place', 'check_first'), "I'm based in {place}."),
    (('companies', 0, 'technologies'), 'PHP'),
    (('companies', 0, 'technologies'), [5]),
    (('notes', 'fit', 'manager'), '{hi} {pitch} Glad to connect.'),
    (('messages', 'fit', 'manager'), 'Good to meet you. {thanks}'),
    (('messages', 'fit', 'manager'), '{thanks} Good to meet you. {hi}'),
    (('follow_ups', 'fit'), '{hi} {about} Are you there?'),
    (('follow_ups', 'stack'), '{hi}'),
    (('follow_ups', 'stack'), '{hi} '),
    (('messages', 'applied', 'engineer'), MISSING),
    (('location', 'with_place', 'remote'), MISSING),
    (('weekly_goal',), MISSING),
    (('searches',), None),
)


def shipped():
    return json.loads(CONTENT_PATH.read_text(encoding='utf-8'))


def damaged(place, value):
    content = shipped()
    node = content
    for key in place[:-1]:
        node = node[key]
    if value is MISSING:
        del node[place[-1]]
    else:
        node[place[-1]] = value
    return content


def places(node, place=()):
    if isinstance(node, str):
        yield place
    for key, value in node.items() if isinstance(node, dict) else enumerate(node) if isinstance(node, list) else ():
        yield from places(value, (*place, key))


def terms(search):
    return parse_qs(urlsplit(search['linkedin']).query)['keywords'][0]


class ConnectTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'tracker.sqlite3'
        self.today = TODAY
        self.ranked = Mock(return_value=[])
        self.job_number = 0
        self.addCleanup(criteria.use_role, None, None)  # save_role also hands the role to the job search.
        with self.db() as conn:
            init_applications(conn)
            init_tracking(conn)
            init_prep(conn)
        JobRadar(self.path)
        PreparationStore(self.path)
        self.client = TestClient(self.app(), base_url='http://localhost', follow_redirects=False)

    @contextmanager
    def db(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def app(self, content_path=None):
        app = FastAPI(exception_handlers=ERRORS)
        app.state.job_radar = Mock(ranked_jobs=self.ranked)

        def db():
            with closing(sqlite3.connect(self.path, check_same_thread=False)) as conn:
                conn.row_factory = sqlite3.Row
                yield conn

        register_tracking(app, db, None)
        register_connect(app, db, today=lambda: self.today, content_path=content_path)
        return app

    def store(self, role='', technologies=(), city='', country=''):
        with self.db() as conn:
            save_role(conn, {'role': role, 'technologies': list(technologies), 'years': 5, 'level': ''})
            save_profile(conn, dict(name='Alex Morgan', email='alex.morgan@example.com', phone='', city=city,
                                    country=country, links=[]))

    def pitch(self, value):
        return self.client.put(BASE + '/pitch', content=json.dumps({'pitch': value}), headers={'Content-Type': 'application/json'})

    def drafts(self, tag='', company='Acme Corp', role='Platform Engineer', content=None):
        """Every note, message and follow-up as a contact named Alex gets it."""
        path = CONTENT_PATH
        if content:
            path = self.path.with_name('connect.json')
            path.write_text(json.dumps(content), encoding='utf-8')
        with self.db() as conn:
            mine = for_user(conn, load_content(path))
        return {(reason, audience, kind): fill_name(text, 'Alex Morgan') for reason in GROUPS for audience in AUDIENCES
                for kind, text in drafts_for(mine, reason, audience, company, role, tag, '').items()}

    def application(self, company, age=0, status='Applied', title='Senior PHP Developer (around 75k)'):
        with self.db() as conn:
            return conn.execute('INSERT INTO applications(company,role,date_applied,status) VALUES (?,?,?,?)',
                                (company, title, (self.today - timedelta(days=age)).isoformat(), status)).lastrowid

    def job(self, company, title='PHP Engineer', tag='', age=0, linked=None, band=None, skills=(), **overrides):
        self.job_number += 1
        url = f'https://example.test/jobs/{self.job_number}'
        seen = f'{(TODAY - timedelta(days=age)).isoformat()}T12:00:00+03:00'
        data = dict(company=company, title=title, eligibility_tag=tag, eligible=True, skills=skills,
                    evaluation={'band': band} if band else None) | overrides
        with self.db() as conn:
            job_id = conn.execute("""INSERT INTO discovered_jobs
                (fingerprint,url,data,first_seen,last_seen,disposition,application_id) VALUES (?,?,?,?,?,?,?)""",
                                  (url, url, json.dumps(data), seen, seen, 'new', linked)).lastrowid
        return data | {'id': job_id, 'application_id': linked}

    def revision(self, job_id, application_id, message, status='done'):
        with self.db() as conn:
            conn.execute("""INSERT INTO preparation_bundles
                (job_id,application_id,job_snapshot,created_at,updated_at) VALUES (?,?, '{}', '', '')
                ON CONFLICT(job_id) DO NOTHING""", (job_id, application_id))
            bundle = conn.execute('SELECT id FROM preparation_bundles WHERE job_id=?', (job_id,)).fetchone()['id']
            revision = conn.execute("""INSERT INTO preparation_revisions
                (bundle_id,kind,body,profile_snapshot,job_snapshot,context,created_at)
                VALUES (?,'resume',?,'{}','{}','','')""", (bundle, json.dumps({'outreach_message': message}))).lastrowid
            conn.execute("""INSERT INTO preparation_tasks
                (bundle_id,kind,status,params,revision_id,created_at,updated_at)
                VALUES (?,'resume',?,'{}',?,'','')""", (bundle, status, revision))

    def invite(self, **fields):
        response = self.client.post(BASE + '/people', json=dict(name='Alex Morgan', company='Examplia AS',
                                                                audience='recruiter') | fields)
        self.assertEqual(response.status_code, 201, response.json())
        return response.json()

    def action(self, entry, action):
        response = self.client.post(f"{BASE}/people/{entry['id']}/action", json={'action': action})
        self.assertEqual(response.status_code, 200, response.json())
        return response.json()

    def page(self):
        response = self.client.get(BASE)
        self.assertEqual(response.status_code, 200, response.json())
        return response.json()

    def groups(self):
        return {group['id']: group for group in self.page()['groups']}

    def names(self, key):
        return [target['company'] for target in self.groups()[key]['targets']]

    def test_company_and_role_cleaning(self):
        self.assertEqual(search_name('ÖRNEK OTOMOTİV SAN. VE TİC. A.Ş.'), 'ÖRNEK OTOMOTİV')
        self.assertEqual(search_name('Acme (an Example Company) – Recruiting'), 'Acme')
        self.assertEqual(search_name('Sample Works LLC'), 'Sample Works')
        self.assertEqual(search_name('LLC'), 'LLC')
        self.assertEqual(company_key(search_name('Examplia AS')), company_key(search_name('Examplia')))
        names = {'ÖRNEK TASARIM VE REKLAMCILIK TİCARET ANONİM ŞİRKETİ': 'ÖRNEK TASARIM VE REKLAMCILIK',
                 'DENEME GRUP DANIŞMANLIK İNŞAAT SANAYİ TİCARET LİMİTED ŞİRKETİ': 'DENEME GRUP DANIŞMANLIK İNŞAAT',
                 'MUSTER Software und Consulting GmbH & Co. KG': 'MUSTER Software und Consulting',
                 'Acme Sp. z o.o.': 'Acme', 'Sample & Example': 'Sample & Example'}
        for name, expected in names.items():
            self.assertEqual(search_name(name), expected)
        titles = {'Senior PHP Developer (around 75k)': 'Senior PHP Developer',
                  'Software Engineer, Acme': 'Software Engineer',
                  'Experienced PHP developer | Web-shop': 'Experienced PHP developer',
                  'Technical Lead [Remote] - Team': 'Technical Lead'}
        for title, expected in titles.items():
            self.assertEqual(message_role(title), expected)

    def test_groups_order_and_exclusions(self):
        self.store(technologies=['PHP', 'Symfony'])
        skipped = shipped()['skip_companies']
        older = self.application('Examplia AS', age=5)
        self.application('Sample Seven', age=1, status='Screening')
        self.application('A recent contact', age=0, status='Interview')
        self.application('Too old', age=31)
        self.application('Offer Co', status='Offer')
        self.application(skipped[0] + ' Talent')
        self.job('Examplia', linked=older)
        seed = self.job('Past Fit', band='Apply')
        self.today -= timedelta(days=1)
        self.invite(company='Past Fit LLC')
        self.invite(company='Past Stack Ltd')
        self.invite(company='A recent contact')
        self.today = TODAY
        self.invite(company='Today SAS')
        self.invite(company='Examplia')
        fits = [self.job('Examplia', band='Apply'), seed, self.job('Today', band='Apply'),
                self.job('Another Fit', tag='sponsorship', band='Apply with gaps'),
                self.job('Check First', tag='check_first', band='Apply'),
                self.job('Just Review', band='Review', title='Data Analyst'),
                self.job(skipped[1], band='Apply')]
        self.ranked.return_value = fits
        self.job('Past Stack', title='Symfony Engineer')
        self.job('Fresh Stack LLC', title='Symfony Engineer')
        self.job('Fresh Stack', title='PHP Developer')
        self.job('Skip me', title='PHP Developer')
        self.assertEqual(self.names('applied'), ['Sample Seven', 'A recent contact', 'Examplia'])
        groups = self.groups()
        self.assertEqual(groups['applied']['targets'][-1]['contacted'], 1)
        self.assertIsNotNone(groups['applied']['targets'][-1]['job_id'])
        self.assertIn('· Screening', groups['applied']['targets'][0]['line'])
        self.assertEqual(self.names('fit'), ['Today', 'Another Fit'])
        self.assertEqual(self.names('stack'), ['Skip me', 'Fresh Stack'])
        self.assertEqual(self.client.post(BASE + '/skips', json={'company': 'Skip me Inc'}).json()['until'], '2027-01-23')
        self.assertEqual(self.names('stack'), ['Fresh Stack'])
        self.today += timedelta(days=29)
        self.assertNotIn('Skip me', self.names('stack'))
        self.today += timedelta(days=1)
        self.assertIn('Skip me', self.names('stack'))

    def test_stack_matches_filters_priority_and_limits(self):
        self.store(technologies=['PHP', 'Symfony'])
        self.job('Symfony Skill', title='Backend Engineer', skills=['Symfony'], age=0)
        self.job('Symfony Title', title='Symfony / PHP Developer', age=5)
        self.job('PHP Skill', title='Softwareentwickler', skills=['PHP'], age=0)
        self.job('PHP Title', title='PHP Developer', age=1)
        self.job('Older Title', title='PHP Engineer', age=2)
        self.job('Loan team', title='Loan Processor', skills=['php'])
        self.job('Clinic', title='Psychiatrist', skills=['php'])
        self.job('Embedded', title='PHPMailer Engineer')
        self.job('Skipped', title='Symfony Developer', band='Skip')
        self.job('Ineligible', title='Symfony Developer', eligible=False)
        archived = self.job('Archived')
        applied = self.job('Applied', linked=self.application('Applied', status='Rejected'))
        with self.db() as conn:
            conn.execute("UPDATE discovered_jobs SET disposition='dismissed' WHERE id=?", (archived['id'],))
            conn.execute("UPDATE discovered_jobs SET disposition='saved' WHERE id=?", (applied['id'],))
        targets = self.groups()['stack']['targets']
        self.assertEqual([row['company'] for row in targets],
                         ['PHP Title', 'Older Title', 'Symfony Title', 'PHP Skill', 'Symfony Skill'])
        self.assertTrue(targets[2]['line'].endswith('hires for PHP, Symfony'))
        for index in range(12):
            self.job(f'Example {index}', title='PHP Engineer')
        group = self.groups()['stack']
        self.assertEqual((group['total'], len(group['targets'])), (17, 12))
        self.store(technologies=['Python'])
        self.job('Report maker', title='Data Analyst', skills=['python'])
        self.job('Model maker', title='Research Scientist', skills=['SQL', 'Python'])
        self.assertEqual(self.names('stack'), ['Model maker', 'Report maker'])
        self.store()
        self.assertEqual(self.groups()['stack'], {'id': 'stack', 'label': 'In your tech', 'total': 0, 'targets': []})

    def test_a_technology_matches_only_as_a_whole_term(self):
        found = [('PHP', 'PHP/Symfony Developer'), ('Symfony', 'PHP/Symfony Developer'), ('php', 'Senior PHP Developer'),
                 ('C', 'C/C++ Developer'), ('C++', 'C/C++ Developer'), ('C#', 'C#/.NET Developer'), ('.NET', 'C#/.NET Developer'),
                 ('Go', 'Engineer (Go)'), ('Go', 'Go-Entwickler'), ('PHP', 'PHP-Softwareentwickler'),
                 ('Java', 'Java- und Python-Entwickler'), ('React', 'React.js Developer'), ('Vue.js', 'VUE.JS Developer'),
                 ('Python', 'Python-focused Backend Engineer'), ('Java', 'Java-based Backend Engineer'), ('PHP', 'PHP-Programmierer'),
                 ('PHP', 'PHP-Spezialist'), ('PHP', 'Senior-PHP-Entwickler'), ('PHP', 'Backend-PHP-Entwickler'),
                 ('Java', 'Fullstack-Java-Developer'), ('React', 'Full-Stack-React Developer')]
        absent = [('R', 'R&D Engineer'), ('D', 'R&D Engineer'), ('Go', 'Google Engineer'), ('Go', 'Go-to-market Engineer'),
                  ('C', 'C++ Developer'), ('C', 'C# Developer'), ('C', 'Objective-C Developer'), ('C', 'C-level Assistant'),
                  ('R', 'R-rated Film Editor'), ('Go', 'Go-Live Engineer'), ('Spring', 'Fall&Spring Events Planner'),
                  ('Java', 'JavaScript Developer'), ('PHP', 'PHPMailer Engineer'), ('Vue.js', 'Vuexjs Developer')]
        for expected, cases in ((True, found), (False, absent)):
            for name, title in cases:
                with self.subTest(name=name, title=title):
                    pattern = technology_pattern(name, shipped()['role_words'])
                    self.assertEqual(bool(pattern.search(title.casefold())), expected)

    def test_links_and_drafts_with_three_locations(self):
        self.store(technologies=['PHP'], city='Lisbon', country='Portugal')
        app_id = self.application('Şahane Örnek LLC')
        self.job('Şahane Örnek LLC', title='Senior PHP Developer (Europe only)', linked=app_id, tag='remote')
        self.application('Local Co', age=1)
        self.ranked.return_value = [self.job('Visa Co', tag='sponsorship', band='Apply with gaps')]
        page = self.page()
        remote, local = page['groups'][0]['targets']
        self.assertEqual(remote['title'], 'Senior PHP Developer (Europe only)')
        visa = page['groups'][1]['targets'][0]
        match = remote['searches'][0]
        query = terms(match)
        self.assertEqual(query, '"Şahane Örnek" (recruiter OR "talent acquisition" OR "people partner")')
        self.assertEqual(parse_qs(urlsplit(match['google']).query)['q'], ['site:linkedin.com/in ' + query])
        for target, location in ((remote, 'and looking for remote work.'), (local, 'Lisbon, Portugal.'),
                                 (visa, 'and would need visa sponsorship.')):
            drafts = target['drafts']['recruiter']
            self.assertIn(location, drafts['message'])
            self.assertIn('{thanks}', drafts['message'])
            self.assertIn('{hi}', drafts['note'])
            self.assertNotIn('{company}', drafts['follow_up'])
            self.assertIn('Senior PHP Developer role' if target != visa else 'PHP Engineer role', drafts['note'])
        self.assertEqual([entry['audience'] for entry in visa['searches']], ['manager', 'recruiter', 'engineer'])
        self.assertEqual(page['companies'][0]['searches'][0]['audience'], 'engineer')
        self.assertNotIn('google', page['searches'][-1])
        self.assertIn('/content/', page['searches'][-1]['linkedin'])

    def test_role_and_technologies_choose_the_sentence_and_the_search_terms(self):
        self.application('Acme Corp')
        first_two = '("Kubernetes" OR "Terraform" OR '
        expected = {
            'devops': ("I'm a DevOps engineer working with Kubernetes and Terraform.",
                       first_two + '"DevOps Engineer" OR "Site Reliability Engineer")', 'head of infrastructure'),
            'data': ("I'm a data specialist working with Kubernetes and Terraform.",
                     first_two + '"Data Engineer" OR "Data Analyst")', 'head of data'),
            '': ('I work with Kubernetes and Terraform.', '("Kubernetes" OR "Terraform")', 'head of engineering'),
        }
        for role, (about, engineers, lead) in expected.items():
            with self.subTest(role=role):
                self.store(role, ['Kubernetes', 'Terraform', 'Go'])
                target = self.groups()['applied']['targets'][0]
                searches = {entry['audience']: terms(entry) for entry in target['searches']}
                self.assertEqual(searches['engineer'], '"Acme" ' + engineers)
                self.assertIn(f'"{lead}"', searches['manager'])
                for draft in target['drafts'].values():
                    self.assertIn(about, draft['note'])
                    self.assertIn(about, draft['message'])
        self.store('devops')
        self.assertIn("I'm a DevOps engineer. ", self.drafts()['applied', 'recruiter', 'message'])
        content = shipped()
        content['roles']['devops'] = {'about_plain': 'I keep systems running.'}
        self.assertIn('I keep systems running.', self.drafts(content=content)['applied', 'recruiter', 'message'])
        with self.db() as conn:
            manager = for_user(conn, load_content(self.path.with_name('connect.json')))['audiences']['manager']
        self.assertEqual(manager['terms'], content['roles']['general']['manager_terms'])
        del content['roles']['devops']
        self.store('devops', ['Kubernetes'])
        self.assertIn('I work with Kubernetes.', self.drafts(content=content)['applied', 'recruiter', 'message'])

    def test_drafts_read_well_with_nothing_stored(self):
        technologies = {name for role in presets().values() for name in role['technologies']}
        for tag in TAGS:
            for key, text in self.drafts(tag).items():
                with self.subTest(tag=tag, draft=key):
                    self.assertNotRegex(text, r'\{|\d{4}|  | [.,?]')
                    self.assertRegex(text, r'[a-z][.?]$')
                    for name in technologies:
                        self.assertIsNone(technology_pattern(name, []).search(text.casefold()), name)
        question = 'Are you the right person to ask about this role, or could you point me to who is?'
        app_id = self.application('Acme Corp', title='Platform Engineer')
        entry = self.invite(company='Acme Corp', reason='applied', application_id=app_id)
        self.assertEqual(entry['message'],
                         f'Thanks for connecting, Alex. I applied for the Platform Engineer role at Acme. {question}')
        self.assertIn('the open role at Examplia.', self.invite(reason='fit')['message'])
        page = self.page()
        self.assertEqual((page['searches'], page['companies'], page['pitch']), ([], [], ''))
        self.assertEqual([terms(entry) for entry in page['groups'][0]['targets'][0]['searches'] if entry['audience'] == 'engineer'],
                         ['"Acme"'])

    def test_place_and_tag_choose_the_location_sentence(self):
        places = {('Lisbon', 'Portugal'): 'Lisbon, Portugal', ('Lisbon', ''): 'Lisbon', ('', 'Portugal'): 'Portugal', ('', ''): ''}
        for (city, country), place in places.items():
            self.store(city=city, country=country)
            based = f"I'm based in {place}"
            sentences = {
                '': based + '.' if place else '',
                'remote': based + ' and looking for remote work.' if place else "I'm looking for remote work.",
                'sponsorship': (based + ', open to relocating, and would need visa sponsorship.' if place
                                else "I'm open to relocating and would need visa sponsorship."),
            }
            for tag in TAGS:
                with self.subTest(place=place, tag=tag):
                    drafts = self.drafts(tag)
                    # A job to check first names no visa need of its own.
                    sentence = sentences.get(tag, sentences[''])
                    self.assertIn(' '.join(filter(None, ('at Acme Corp.', sentence, 'Are you'))),
                                  drafts['applied', 'recruiter', 'message'])
                    self.assertEqual('visa' in ' '.join(drafts.values()), tag == 'sponsorship')

    def test_pitch_is_saved_checked_and_used_in_messages_only(self):
        own = self.invite(message='My own message')
        entry = self.invite()
        self.assertEqual(self.page()['pitch'], '')
        text = '{hi} {company} {0} }{ {thanks} I cut a release from a day to an hour'
        self.assertEqual((self.pitch(f' {text} ').status_code, self.page()['pitch']), (200, text))
        people = {person['id']: person for person in self.page()['people']}
        self.assertIn(f'Thanks for connecting, Alex. {text}. ', people[entry['id']]['message'])
        self.assertEqual(people[own['id']]['message'], 'My own message')
        emptied = self.client.put(f"{BASE}/people/{own['id']}", json={'message': ''}).json()
        self.assertIn(text, emptied['message'])
        for (_, _, kind), draft in self.drafts().items():
            self.assertEqual(text in draft, kind == 'message')
        sentences = {text: text for text in ('Is it fast? Yes!', 'It is fast (very fast.)', 'Ask me «anything.»', '„Schnell.“',
                                             '時間を短縮しました。', 'هل هو سريع؟', 'मैंने किया।')}
        sentences |= {'I cut deploy time,': 'I cut deploy time.', 'Results:': 'Results.', 'Results ;': 'Results.',
                      'It is fast -': 'It is fast.', 'It is fast —': 'It is fast.', 'It is "fast,",': 'It is "fast".',
                      'I write C++': 'I write C++.', 'Faster by 40%': 'Faster by 40%.'}
        sentences |= {text: text for text in ('I turned a 1h deploy into 5 min :)', 'I turned a 1h deploy into 5 min ;)',
                                              'It is fast :-)', '"It is fast :)"', '« Bravo ! »')}
        sentences |= {'It is fast :),': 'It is fast :)', '« It is fast , »': '« It is fast ».'}
        sentences |= dict.fromkeys(('.', '...', '- -', '«»', '👍', ':)'), '')
        for line, sentence in sentences.items():
            with self.subTest(line=line):
                self.assertEqual(self.pitch(line).json(), {'pitch': line})
                self.assertIn(' '.join(filter(None, ('at Acme Corp.', sentence, 'Are you'))),
                              self.drafts()['applied', 'recruiter', 'message'])
        limit = 'x' * 200
        self.assertEqual(self.pitch(limit).json(), {'pitch': limit})
        for bad in ('x' * 201, 'two\nlines', 'a\ttab', 'a\u200bhidden', 'a\ud800half', 5, None, ['x']):
            with self.subTest(pitch=ascii(bad)[:20]):
                result = self.pitch(bad)
                self.assertEqual(result.status_code, 400)
                self.assertRegex(result.json()['error'], r'^pitch (must|contains) .+\.$')
        for payload in ([], {}, {'pitch': 'x', 'more': 1}):
            self.assertEqual(self.client.put(BASE + '/pitch', json=payload).status_code, 400)
        self.assertEqual(self.page()['pitch'], limit)
        self.assertEqual(self.pitch('').json(), {'pitch': ''})
        self.assertNotIn('xx', self.drafts()['applied', 'recruiter', 'message'])

    def test_long_note_drops_the_about_sentence(self):
        self.store('devops', ['Kubernetes', 'Terraform'])
        about = "I'm a DevOps engineer working with Kubernetes and Terraform."
        key = ('applied', 'recruiter', 'note')
        room = 300 - len(self.drafts(company='')[key].replace('Hi Alex,', 'Hi,'))
        self.assertIn(about, self.drafts(company='x' * room)[key])
        dropped = self.drafts(company='x' * (room + 1))
        self.assertNotIn(about, dropped[key])
        self.assertIn(". I'd be glad to connect.", dropped[key])
        self.assertIn(about, dropped['applied', 'recruiter', 'message'])
        self.assertEqual(self.drafts()['applied', 'recruiter', 'short_note'],
                         "Hi Alex, I applied for the Platform Engineer role at Acme Corp. I'd be glad to connect.")

    def test_braces_in_a_company_or_contact_name_stay_text(self):
        self.application('{thanks} {role} Works', title='{hi} Engineer')
        draft = self.groups()['applied']['targets'][0]['drafts']['recruiter']
        self.assertEqual(draft['note'], "{hi} I applied for the {hi} Engineer role at {thanks} {role} Works. I'd be glad to connect.")
        entry = self.invite(name='{thanks} {0}', company='{hi} {}')
        self.assertIn("Thanks for connecting, {thanks}. I'd like to be on your radar for open roles at {hi} {}.", entry['message'])

    def test_searches_leave_out_what_the_user_has_not_set(self):
        def labels():
            return [entry['label'] for entry in self.page()['searches']]

        self.store('devops', ['Kubernetes'], country='Portugal')
        page = self.page()
        self.assertEqual(labels(), ['Recruiters who hire for Kubernetes', 'Leads of Kubernetes teams',
                                    'People who do your kind of work', 'Tech recruiters in Portugal',
                                    'Posts from people hiring for Kubernetes'])
        self.assertEqual(terms(page['searches'][3]), '("tech recruiter" OR "talent acquisition") "Portugal"')
        self.assertEqual(terms(page['searches'][4]), 'hiring ("Kubernetes")')
        self.store('devops', country='Costa \n  Rica')
        self.assertEqual(labels(), ['People who do your kind of work', 'Tech recruiters in Costa Rica'])
        self.assertIn('"Costa Rica"', terms(self.page()['searches'][1]))
        self.store(technologies=['Kubernetes'], city='Lisbon')
        self.assertNotIn('Tech recruiters in ', labels())
        self.assertEqual(len(labels()), 4)

    def test_companies_follow_the_technologies(self):
        self.store(technologies=['Java', 'symfony'])
        shown = self.page()['companies']
        self.assertEqual([entry['name'] for entry in shown],
                         [entry['name'] for entry in shipped()['companies'] if 'Symfony' in entry['technologies']])
        for technologies in (['Java', 'Sym'], []):
            self.store(technologies=technologies)
            self.assertEqual(self.page()['companies'], [])

    def test_shipped_content_names_no_technology_outside_the_companies(self):
        content = shipped()
        load_content(CONTENT_PATH)
        self.assertEqual(set(content['roles']), {'general', *presets()}, 'Each role needs its sentences, see docs/connect.md.')
        technologies = {name for role in presets().values() for name in role['technologies']}
        templates = [text for reason in GROUPS for field in ('notes', 'messages') for text in content[field][reason].values()]
        templates += content['follow_ups'].values()
        self.assertEqual(len(templates), 21)
        texts = [text for role in content['roles'].values() for text in role.values()]
        texts += [text for group in content['location'].values() for text in group.values()]
        for text in templates + texts:
            with self.subTest(text=text):
                self.assertNotRegex(text, r'\d')
                for name in technologies:
                    self.assertIsNone(technology_pattern(name, []).search(text.casefold()), name)
        for text in templates:
            # A sentence placeholder stands between two sentences, so an empty one leaves no gap.
            self.assertEqual(re.findall(r'(?<![.}] )\{(?:about|pitch|location)\}|\{(?:about|pitch|location)\}(?! )', text), [])

    def test_tailored_drafts_require_latest_finished_resume_without_year_words(self):
        app_id = self.application('Applied Co')
        app_bundle_job = self.job('Older listing', linked=app_id)
        job = self.job('Applied Co', linked=app_id)
        # The applied bundle can be tied to the application instead of its current job.
        self.revision(app_bundle_job['id'], app_id, 'Hi there,\n\nI’m applying for your team.\n\nI work on APIs.')
        self.revision(app_bundle_job['id'], app_id, 'Hi, Unfinished', status='running')
        fit = self.job('Fit Co', band='Apply')
        dated = self.job('Dated Co', band='Apply')
        self.job('No bundle')
        self.ranked.return_value = [fit, dated]
        self.revision(fit['id'], None, "Hello, I'm applying soon.")
        self.revision(dated['id'], None, 'Hi, Safe draft.')
        self.revision(dated['id'], None, 'Hi, I have five years of experience.')
        groups = self.groups()
        applied = groups['applied']['targets'][0]
        self.assertTrue(applied['tailored'])
        for draft in applied['drafts'].values():
            self.assertEqual(draft['message'], '{thanks} I applied for your team.\n\nI work on APIs.')
            self.assertTrue(draft['note'].startswith('{hi}'))
        fitted, rejected = groups['fit']['targets']
        self.assertEqual(fitted['drafts']['manager']['message'], "{thanks} I'm applying soon.")
        self.assertFalse(rejected['tailored'])
        self.assertNotIn('years', rejected['drafts']['recruiter']['message'])
        with self.db() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM preparation_bundles').fetchone()[0], 3)
        self.assertEqual(self.invite(reason='applied', job_id=job['id'], application_id=app_id)['message'],
                         'Thanks for connecting, Alex. I applied for your team.\n\nI work on APIs.')

    def test_contact_lifecycle(self):
        entry = self.invite()
        self.assertEqual((entry['stage'], entry['date'], entry['stage_date'], entry['next_check'], entry['follow_ups']),
                         ('invited', '2026-12-24', '2026-12-24', '2026-12-31', 0))
        self.assertIsNone(entry['due'])
        self.today += timedelta(days=7)
        self.assertEqual(self.page()['due'][0]['due'], 'accepted')
        deferred = self.action(entry, 'not_yet')
        self.assertEqual((deferred['stage_date'], deferred['next_check']), ('2026-12-24', '2027-01-07'))
        self.today += timedelta(days=7)
        accepted = self.action(entry, 'accepted')
        self.assertEqual((accepted['stage'], accepted['stage_date'], accepted['next_check'], accepted['due']),
                         ('connected', '2027-01-07', '2027-01-07', 'message'))
        sent = self.action(entry, 'message_sent')
        self.assertEqual((sent['stage'], sent['next_check'], sent['due']), ('messaged', '2027-01-14', None))
        self.today += timedelta(days=7)
        self.assertEqual(self.page()['due'][0]['due'], 'follow_up')
        followed = self.action(entry, 'follow_up_sent')
        self.assertEqual((followed['stage_date'], followed['next_check'], followed['follow_ups'], followed['due']),
                         ('2027-01-07', '', 1, None))
        reply = self.action(entry, 'replied')
        self.assertEqual((reply['stage'], reply['next_check']), ('replied', ''))
        self.today += timedelta(days=1)
        path = f"{BASE}/people/{entry['id']}"
        saved = self.client.put(path, json={'stage': 'replied', 'note': 'Thanks'}).json()
        self.assertEqual(saved['stage_date'], '2027-01-14')
        closed = self.client.put(path, json={'stage': 'closed'}).json()
        self.assertEqual((closed['stage'], closed['stage_date'], closed['next_check']), ('closed', '2027-01-15', ''))
        reset = self.client.put(path, json={'stage': 'messaged'}).json()
        self.assertEqual((reset['follow_ups'], reset['next_check']), (0, '2027-01-22'))

    def test_old_rows_week_counts_and_due_order(self):
        app_id = self.application('Legacy Co')
        for offset, name, application in ((-12, 'Older', app_id), (-11, 'Old', None), (-2, 'This week', None),
                                          (1, 'Future', None), (-4, 'Sunday', None)):
            with self.db() as conn:
                conn.execute("""INSERT INTO activities(kind,name,day,application_id,details)
                    VALUES ('networking',?,?,?,'{}')""",
                             (name, (self.today + timedelta(days=offset)).isoformat(), application))
        self.today -= timedelta(days=8)
        waiting = self.invite(name='Waiting')
        self.action(waiting, 'message_sent')
        self.today = TODAY
        self.action(self.invite(name='Accepted'), 'accepted')
        page = self.page()
        self.assertEqual(page['week'], {'sent': 2, 'today': 1, 'goal': 15, 'daily': 3})
        self.assertEqual([entry['name'] for entry in page['due']], ['Accepted', 'Waiting', 'Older', 'Old'])
        older, old = page['due'][-2:]
        self.assertEqual((older['stage'], older['audience'], older['reason'], older['company'], older['next_check']),
                         ('invited', 'recruiter', 'applied', 'Legacy Co', '2026-12-19'))
        self.assertEqual((old['company'], old['reason']), ('', 'stack'))
        self.assertIn('Thanks for connecting, Older.', older['message'])
        self.assertIn('Hi Older,', older['follow_up'])
        with patch('next_chapter.applications.tracking.date', wraps=date) as clock:
            clock.today.return_value = TODAY
            report = self.client.get('/api/reports/weekly?week=2026-12-24')
        self.assertEqual(report.json()['metrics']['networking'], 2)

    def test_activities_edit_preserves_connect_details(self):
        entry = self.invite(profile_url='https://example.test/in/alex', message='My own message', follow_up='My follow-up')
        self.action(entry, 'accepted')
        contact_path = f"{BASE}/people/{entry['id']}"
        with patch('next_chapter.applications.tracking.date', wraps=date) as clock:
            clock.today.return_value = TODAY
            response = self.client.put(f"/api/activities/{entry['id']}", json=dict(
                kind='networking', name='Edited name', date=entry['date'], platform='LinkedIn', note='My note'))
        self.assertEqual(response.status_code, 200, response.json())
        saved = next(person for person in self.page()['people'] if person['id'] == entry['id'])
        self.assertEqual(saved['profile_url'], entry['profile_url'])
        self.assertEqual(saved['message'], entry['message'])
        self.assertEqual(saved['follow_up'], entry['follow_up'])
        self.assertEqual((saved['stage'], saved['note'], saved['name']), ('connected', 'My note', 'Edited name'))
        self.assertEqual(self.client.put(contact_path, json={'note': 'Saved again'}).json()['stage_date'], '2026-12-24')

    def test_connect_save_keeps_the_platform(self):
        entry = self.invite()
        with patch('next_chapter.applications.tracking.date', wraps=date) as clock:
            clock.today.return_value = TODAY
            response = self.client.put(f"/api/activities/{entry['id']}", json=dict(
                kind='networking', name=entry['name'], date=entry['date'], platform='Email', note=''))
        self.assertEqual(response.status_code, 200, response.json())
        self.client.put(f"{BASE}/people/{entry['id']}", json={'note': 'Only a note'})
        self.action(entry, 'accepted')
        with self.db() as conn:
            details = json.loads(conn.execute('SELECT details FROM activities WHERE id=?', (entry['id'],)).fetchone()[0])
        self.assertEqual((details['platform'], details['note'], details['stage']), ('Email', 'Only a note', 'connected'))

    def test_validation_and_not_found(self):
        good = dict(name='A person', company='A company', audience='manager')
        samples = {
            'name': ('', 1, 'x' * 201), 'company': (' ', [], 'x' * 201),
            'audience': ('student', {}), 'reason': ('none', []), 'application_id': (True, 999, 2**63),
            'profile_url': ('javascript:alert(1)', 'https://', 'https://[', 'http://:80', 1, 'x' * 2049),
            'message': (2, 'x' * 5001), 'follow_up': (None, 'x' * 5001), 'note': (False, 'x' * 5001),
            'job_id': ('1',),
        }
        for field, bad_values in samples.items():
            for value in bad_values:
                with self.subTest(field=field, value=str(value)[:50]):
                    result = self.client.post(BASE + '/people', json=good | {field: value})
                    self.assertEqual(result.status_code, 400, result.json())
                    self.assertIsInstance(result.json()['error'], str)
        self.assertEqual(self.client.post(BASE + '/people', json=[]).status_code, 400)
        entry = self.invite()
        path = f"{BASE}/people/{entry['id']}"
        self.assertEqual(self.client.put(path, json={'stage': 'waiting'}).status_code, 400)
        self.assertEqual(self.client.post(path + '/action', json={'action': []}).status_code, 400)
        self.assertEqual(self.client.post(BASE + '/skips', json={'company': ''}).status_code, 400)
        with self.db() as conn:
            other = conn.execute("""INSERT INTO activities(kind,name,day,details)
                VALUES ('leetcode','Practice',?,'{}')""", (self.today.isoformat(),)).lastrowid
        for contact_id in (other, 999):
            self.assertEqual(self.client.put(f'{BASE}/people/{contact_id}', json={}).status_code, 404)
            self.assertEqual(self.client.post(f'{BASE}/people/{contact_id}/action', json={}).status_code, 404)

    def test_broken_and_missing_content_return_json_503(self):
        path = self.path.with_name('connect.json')
        for bad in (None, '{', '{}'):
            if bad is not None:
                path.write_text(bad, encoding='utf-8')
            with self.assertLogs(level='WARNING'):
                client = TestClient(self.app(path), base_url='http://localhost', follow_redirects=False)
            self.assert_unavailable(client)
        for place, value in FAULTS:
            with self.subTest(place=place, value=value):
                path.write_text(json.dumps(damaged(place, value)), encoding='utf-8')
                with self.assertLogs(level='WARNING') as logs:
                    client = TestClient(self.app(path), base_url='http://localhost', follow_redirects=False)
                self.assert_unavailable(client)
                key = ''.join(f'[{part}]' if isinstance(part, int) else f'.{part}' for part in place)[1:]
                self.assertIn(f': {NAMED.get(key, key)} in connect.json is missing or not valid.', logs.output[0])

    def assert_unavailable(self, client):
        for method, route in ROUTES:
            result = client.request(method, BASE + route, json={})
            self.assertEqual((result.status_code, result.json()), (503, {'error': UNAVAILABLE}))
        self.assertEqual(client.get('/api/activities').status_code, 200)

    def test_broken_roles_file_returns_json_503(self):
        self.addCleanup(presets.cache_clear)
        path = self.path.with_name('roles.json')
        for bad in (None, '{', '[]', '[{"id": "devops"}]'):
            if bad is not None:
                path.write_text(bad, encoding='utf-8')
            presets.cache_clear()
            with self.subTest(bad=bad), patch('next_chapter.jobs.role.CONTENT_PATH', path), self.assertLogs(level='WARNING') as logs:
                self.assert_unavailable(self.client)
            self.assertIn('content/roles.json is broken', logs.output[0])
        self.assertEqual(self.client.get(BASE).status_code, 200)

    def test_every_content_file_that_loads_can_be_used(self):
        self.store('devops', ['Kubernetes'], city='Lisbon', country='Portugal')
        path, loaded = self.path.with_name('connect.json'), 0
        with self.db() as conn:
            for place in places(shipped()):
                for value in ('', '{x}', '{{tech}}', '{tech:{country}}', '{tech}', '{place}', '{hi} {thanks} a', '\ud800'):
                    path.write_text(json.dumps(damaged(place, value)), encoding='utf-8')
                    try:
                        content = load_content(path)
                    except ValueError:
                        continue
                    loaded += 1
                    with self.subTest(place=place, value=value):
                        for role in (*presets(), ''):
                            conn.execute("UPDATE preferences SET value=json_set(value,'$.role',?) WHERE key='role'", (role,))
                            mine = for_user(conn, content)
                            for reason in GROUPS:
                                company_searches(mine, 'Acme', reason)
                                for audience in AUDIENCES:
                                    drafts_for(mine, reason, audience, 'Acme', 'Engineer', 'remote', '')
                            for entry in mine['searches']:
                                search_links(entry['terms'], entry['kind'])
        self.assertGreater(loaded, 0)
