"""The job search follows the stored role: its rules, words, queries, company boards and saving."""
import json
import os
import re
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient
from next_chapter.jobs import criteria
from next_chapter.jobs import role
from next_chapter.web.app import create_app
from next_chapter.applications.application_review import sponsor_query
from next_chapter.jobs.job_gates import required_years
from next_chapter.jobs.job_search import JobRadar, evaluate
from next_chapter.jobs.job_sources import collect
from next_chapter.jobs.job_supply import parse_ats, remote_jobs, watchlist
from test_location import ALEX, NEEDS_VISA, job, live_as
from test_role import AI, ALEX_ROLE, EMPTY_ROLE, PRESETS, work_as

SENTENCE = 'Choose your role in Settings first.'
DEVOPS_ROLE = dict(role='devops', technologies=['Kubernetes', 'Terraform', 'AWS'], years=5, level='mid')


def judge(title, description='', **fields):
    return evaluate(job('Lisbon, Portugal', description, title=title, **fields))


def finds(name, text, apart=False):
    return bool(re.search(criteria.whole_word(name, apart), text, re.I))


class RuleTests(unittest.TestCase):
    def setUp(self):
        live_as(self, ALEX)

    def test_no_role_leaves_neutral_rules(self):
        criteria.use_role(EMPTY_ROLE | {'technologies': ['Symfony'], 'years': 9, 'level': 'junior'}, None)
        rules = criteria.current()
        for key in ('stacks', 'common_terms', 'term_patterns', 'title_points', 'gap_terms', 'company_watchlist', 'search_queries', 'experience_years'):
            with self.subTest(key=key):
                self.assertFalse(rules[key])
        self.assertEqual((rules['no_primary_cap'], rules['missing_description_cap'], rules['other_title_cap']), (59, 59, 74))
        self.assertEqual(rules['senior_title_pattern'], criteria.DEFAULTS['senior_title_pattern'])
        self.assertIsNone(re.search(rules['relevant_pattern'], 'Backend Developer'))
        self.assertEqual([criteria.queries_for(source) for source in criteria.QUERY_SOURCES], [[]] * 4)

    def test_no_role_scores_nothing_and_says_why(self):
        criteria.use_role(EMPTY_ROLE, None)
        found = judge('Symfony Backend Developer', 'Symfony and PHP. Fluent German required.')
        self.assertEqual((found['score'], found['gaps'], found['eligible']), (0, [SENTENCE], False))
        self.assertIn('german', found['warnings'][0])
        # Not even the user's own file scores a job then.
        criteria.save({'stacks': {'own': {'terms': {'PHP': 50}, 'primary_terms': ['PHP']}}})
        found = judge('PHP Developer', 'PHP')
        self.assertEqual((found['score'], found['gaps'], found['eligible']), (0, [SENTENCE], True))

    def test_a_role_without_technologies_works_on_titles(self):
        work_as(self, technologies=[])
        backend, engineer, other = judge('Backend Developer', 'Symfony, PHP, Java, Docker.'), judge('Software Engineer', 'Java'), judge('Accountant', 'Java')
        self.assertEqual([found['score'] for found in (backend, engineer, other)], [8, 4, 0])
        self.assertEqual(backend['gaps'], ['You listed no technologies, so only the title was scored.'])
        rules = criteria.current() | {'title_points': [{'pattern': 'backend', 'points': 90}]}
        self.assertEqual(evaluate(job('Lisbon', title='Backend Developer'), rules)['score'], 59)

    def test_points_by_position(self):
        work_as(self)
        for name, points in zip(ALEX_ROLE['technologies'], (34, 22, 14, 10, 6, 3, 3, 3)):
            with self.subTest(name=name):
                found = judge('Accountant', f'We use {name} here.')
                self.assertEqual((found['score'], found['evidence']), (points, [name]))
                self.assertEqual('None of your main technologies found: Symfony, PHP, Python.' in found['gaps'], points < 14)
        self.assertEqual(judge('PHP Accountant', '-')['score'], 8 + 22)
        work_as(self, technologies=['Rust', 'Zig', 'Elm', *(f'Tool{n}' for n in range(27))])
        everything = ' '.join(f'Tool{n}' for n in range(27))
        self.assertEqual(judge('Backend Developer', everything)['score'], 59)
        self.assertEqual(judge('Backend Developer', everything + ' Zig')['score'], 100)

    def test_a_short_list_of_technologies_can_reach_apply(self):
        for expected in ((85,), (52, 33), (41, 26, 18), (36, 23, 15, 10), (34, 22, 14, 10, 6)):
            names = ALEX_ROLE['technologies'][:len(expected)]
            with self.subTest(technologies=names):
                work_as(self, technologies=names)
                self.assertEqual(criteria.current()['stacks']['main']['terms'], dict(zip(names, expected)))
                for title, points in (('Backend Developer', 8), ('Software Engineer', 4)):
                    found = judge(title, f"We use {', '.join(names)}.")
                    self.assertEqual((found['score'], found['level_tag'], found['eligibility_tag']), (points + sum(expected), '', ''))
                    self.assertGreaterEqual(found['score'], 75)
                    self.assertEqual(judge(title, 'We build things.')['score'], points)

    def test_a_title_of_another_kind_stops_below_apply(self):
        for role_id, technologies, title, score in (
                ('backend', ['Java', 'Spring Boot'], 'Recruiter', 74), ('backend', ['Java'], 'Accountant', 74),
                ('devops', ['Kubernetes', 'Docker', 'AWS'], 'Backend Developer', 74), ('devops', ['Kubernetes', 'Docker', 'AWS'], 'DevOps Engineer', 93),
                ('devops', ['Kubernetes', 'Docker', 'AWS'], 'Cloud Engineer', 89), ('backend', ['Java', 'Spring Boot'], 'Java Specialist', 93)):
            with self.subTest(role=role_id, title=title):
                work_as(self, role=role_id, technologies=technologies)
                self.assertEqual(judge(title, f"Work with {' and '.join(technologies)}.")['score'], score)
        work_as(self, technologies=['Java'])
        # The user may change the cap, and a title with a main technology of their own rules is not under it.
        self.assertEqual(evaluate(job('Lisbon', 'Java', title='Recruiter'), criteria.current() | {'other_title_cap': 65})['score'], 65)
        own = criteria.current() | {'stacks': {'own': {'terms': {'Elm': 90}, 'primary_terms': ['Elm'], 'title_terms': ['Elm']}}}
        self.assertEqual([evaluate(job('Lisbon', 'Elm', title=title), own)['score'] for title in ('Elm Specialist', 'Recruiter')], [90, 74])
        with self.assertRaisesRegex(ValueError, 'other_title_cap'):
            criteria.validate({'other_title_cap': 101})

    def test_every_shipped_role_gives_valid_rules(self):
        for entry in PRESETS:
            for technologies in ([], entry['technologies'][:1], entry['technologies'], ['C++', '.NET', 'a|b(', 'go']):
                for level in role.LEVELS:
                    with self.subTest(role=entry['id'], technologies=technologies[:4], level=level):
                        work_as(self, role=entry['id'], technologies=technologies, level=level)
                        rules = criteria.current()
                        criteria.validate(rules)
                        self.assertEqual(rules.keys(), criteria.DEFAULTS.keys())
                        for title in entry['titles']:
                            self.assertRegex(title, re.compile(rules['relevant_pattern'], re.I))
                        self.assertNotRegex('Head Chef', re.compile(rules['relevant_pattern'], re.I))

    def test_a_title_of_one_word_adds_no_role_word(self):
        entry = role.preset('backend') | {'titles': ['Programmer', 'Coder', 'Backend Developer', 'API Developer']}
        self.addCleanup(criteria.use_role, EMPTY_ROLE, None)
        criteria.use_role(ALEX_ROLE | {'technologies': []}, entry)
        self.assertEqual([judge(title, '-')['score'] for title in ('Accountant (Lisbon)', 'Programmer', 'Backend Developer')], [0, 4, 4])

    def test_the_role_decides_the_ranking(self):
        kubernetes = 'Platform Engineer', 'Run Kubernetes with Terraform on AWS.'
        php = 'PHP Developer', 'Build PHP and Symfony services.'
        work_as(self)
        self.assertGreater(judge(*php)['score'], judge(*kubernetes)['score'])
        work_as(self, **DEVOPS_ROLE)
        self.assertGreater(judge(*kubernetes)['score'], judge(*php)['score'])

    def test_gaps(self):
        posting = 'Backend Developer', 'Symfony with Docker, Kafka, docker, KUBERNETES, JavaScript and Go to market plans.'
        work_as(self)
        self.assertEqual(judge(*posting)['gaps'], ['Kubernetes: not in your technologies', 'Kafka: not in your technologies'])
        work_as(self, technologies=['Symfony', 'kafka'])
        self.assertEqual(judge(*posting)['gaps'], ['Docker: not in your technologies', 'Kubernetes: not in your technologies'])
        work_as(self, technologies=[])
        self.assertEqual(criteria.current()['gap_terms'], [])

    def test_an_ai_technology_the_user_did_not_pick_is_no_gap(self):
        live_as(self, ALEX)
        names = {name.casefold() for name in AI}
        for entry in PRESETS:
            with self.subTest(role=entry['id']):
                work_as(self, role=entry['id'], technologies=entry['technologies'][:1])
                self.assertEqual({name.casefold() for name in criteria.current()['gap_terms']} & names, set())
                found = judge(entry['titles'][0], f"{entry['technologies'][0]}. We use {', '.join(AI)}.")
                self.assertEqual([gap for gap in found['gaps'] if gap.partition(':')[0].casefold() in names], [])

    def test_every_ai_technology_is_found_as_itself(self):
        for name in AI:
            with self.subTest(name):
                self.assertTrue(finds(name, f'You work with {name} every day.'))

    def test_short_ai_names_are_not_found_inside_other_words(self):
        live_as(self, ALEX)
        for name, named, unnamed in (
                ('AI', 'You have experience with AI tools.', 'You maintain our email service for Thai users. MAINTAIN THE EMAIL.'),
                ('RAG', 'You build RAG pipelines.', 'You leverage our storage, and clean with a rag. STORAGE, LEVERAGE.'),
                ('Cursor', 'We write code with Cursor.', 'You know cursor-based pagination.')):
            with self.subTest(name):
                work_as(self, technologies=[name])
                self.assertEqual(judge('Backend Developer', named)['evidence'], [name])
                self.assertEqual(judge('Backend Developer', unnamed)['evidence'], [])

    def test_levels(self):
        def outcome(title, **fields):
            found = judge(title, 'Symfony', **fields)
            return 'hidden' if not found['eligible'] else found['level_tag']

        cases = {
            'Senior Backend Developer': ('', 'stretch', ''), 'Sr. Backend Developer': ('', 'stretch', ''),
            'Lead Backend Developer': ('stretch', 'stretch', ''), 'Staff Backend Developer': ('stretch', 'stretch', ''),
            'Software Architect': ('stretch', 'stretch', ''), 'Backend Manager': ('stretch', 'stretch', 'stretch'),
            'Head of Backend': ('stretch', 'stretch', 'stretch'), 'Director Backend': ('stretch', 'stretch', 'stretch'),
            'Entry-level Backend Developer': ('hidden', '', 'hidden'), 'Backend Intern': ('hidden', 'hidden', 'hidden'),
            'Backend Trainee': ('hidden', 'hidden', 'hidden'), 'Werkstudent Backend': ('hidden', 'hidden', 'hidden'),
            'Backend Apprentice': ('hidden', 'hidden', 'hidden'), 'Backend Developer': ('', '', ''),
        }
        for title, (as_today, junior, lead) in cases.items():
            for level, expected in {'': as_today, 'mid': as_today, 'senior': as_today, 'junior': junior, 'lead': lead}.items():
                with self.subTest(title=title, level=level):
                    work_as(self, level=level)
                    self.assertEqual(outcome(title), expected)
        # The same for the level that a source gives beside the title.
        for level, expected in {'': 'hidden', 'mid': 'hidden', 'junior': '', 'lead': 'hidden'}.items():
            work_as(self, level=level)
            with self.subTest(level=level):
                self.assertEqual(outcome('Backend Developer', seniority='Entry level'), expected)
                self.assertEqual(outcome('Backend Developer', employment_type='Internship'), 'hidden')

    def test_years(self):
        asks = 'Backend Developer', 'Symfony. At least 7 years of experience.'
        for years, tag in ((5, 'stretch'), (6, ''), (1, 'stretch'), (0, '')):
            with self.subTest(years=years):
                work_as(self, years=years)
                found = judge(*asks)
                self.assertEqual((found['required_years'], found['level_tag']), (7, tag))

    def test_years_of_a_technology_count_as_experience(self):
        self.assertIsNone(required_years('7 years of Symfony'))
        self.assertEqual(required_years('7 years of Symfony', ['PHP', 'Symfony']), 7)
        self.assertEqual(required_years('7 years in C++.', ['C++']), 7)
        for field in ('software', 'back-end', 'frontend', 'full stack', 'mobile', 'data', 'cloud', 'infrastructure', 'web'):
            with self.subTest(field=field):
                self.assertEqual(required_years(f'7+ years of {field}'), 7)
        self.assertIsNone(required_years('7 years of holidays', ['PHP']))
        # Read like the technologies of the posting itself.
        for name, text in (('C', 'Our founders bring 20 years of C-level leadership'), ('R', 'With 20 years of R&D behind us'),
                           ('R', 'With 20 years of R and D behind us'), ('Go', '20 years of go to market work'), ('React', '20 years in react mode')):
            with self.subTest(text=text):
                self.assertIsNone(required_years(text, [name]))
        for name, text in (('C', '9 years of C'), ('R', '9 Years of R'), ('Go', '9 YEARS IN Go'), ('.NET', '9 years of ASP.NET'), ('PHP', '9 years of php')):
            with self.subTest(text=text):
                self.assertEqual(required_years(text, [name]), 9)
        self.assertIsNone(required_years('9 years of PostgreSQL', ['SQL']))
        self.assertIsNone(required_years('A Plus: 9 years of Go', ['Go']))
        work_as(self)
        self.assertEqual(judge('Backend Developer', '9 years of Redis')['required_years'], 9)


class WordTests(unittest.TestCase):
    def test_technologies(self):
        for name, text, expected in (
            ('Go', 'go to market', False), ('Go', 'Our Go-to-market team', False), ('Go', 'Go To Market Lead', False),
            ('Go', 'We use Go to build services.', True), ('Go', 'Go/Rust', True),
            ('go', 'go to market', False), ('go', 'We write Go.', True), ('R', 'our r value', False), ('R', 'the R&D team', False),
            ('R', 'Python or R', True), ('C', 'C# and C++', False), ('C', 'C/C++', True), ('C#', 'c# services', True),
            ('c#', 'C#/.NET', True), ('C++', 'modern C++.', True), ('.NET', 'the .net platform', True), ('Node.js', 'NODE.JS', True),
            ('Node.js', 'nodexjs', False), ('Java', 'JavaScript', False), ('SQL', 'PostgreSQL', False), ('React', 'React+Redux', True),
            ('symfony', 'Symfony', True), ('PHP', 'php', True),
            ('Objective-C', 'Objective-C++', False), ('Objective-C', 'Swift/Objective-C', True),
            ('C', 'our Series C.', False), ('C', 'a series C round', False), ('C', 'C-level selling', False), ('C', 'the C-Suite', False),
            ('C', 'C level leaders', False), ('C', 'C, Rust', True), ('C', 'embedded C and Python', True), ('C', 'C & C++', True), ('c', 'in C.', True),
            ('R', 'an R & D team', False), ('R', 'R and D', False), ('R', 'R and Databricks', True), ('R', 'R & Python', True),
            ('React', 'You react quickly', False), ('React', 'We use React.', True), ('react', 'We use React.', True), ('react', 'You react', False),
            ('React Native', 'react native', True), ('Swift', 'a swift reply', False), ('Spring', 'in spring', False), ('Spring Boot', 'spring boot', True),
            ('Excel', 'you excel at it', False), ('Tableau', 'Tableau or Power BI', True), ('Angular', 'angular, typescript', True),
            ('go', 'You go ahead', False), ('Go', 'Go ahead and apply!', True),  # A known limit, see JOB_SEARCH.md.
            ('.NET', 'ASP.NET Core', True), ('.NET', 'VB.NET', True), ('.NET', 'Asp.Net', True), ('.NET', '.NET8', True), ('.net', 'ASP.NET', True),
            ('.NET', '.NETwork', False), ('.NET', 'see acme.net', False), ('.NET', 'dotnet', False), ('.NET MAUI', '.net maui', True)):
            with self.subTest(name=name, text=text):
                self.assertEqual(finds(name, text), expected)

    def test_titles_apart_together_and_with_a_hyphen(self):
        for name, spellings in {
            'Backend': ('Backend', 'Back-end', 'back end', 'BACKEND'), 'Frontend': ('front-end', 'Front End'),
            'Full Stack': ('Full Stack', 'Fullstack', 'Full-stack'), 'Fullstack': ('Full Stack', 'full-stack'),
            'DevOps': ('devops', 'Dev-Ops', 'Dev Ops'), 'Software Engineer': ('software engineer', 'Software-Engineer')}.items():
            for spelling in spellings:
                with self.subTest(name=name, spelling=spelling):
                    self.assertTrue(finds(name, f'Senior {spelling} (Lisbon)', apart=True))
        self.assertFalse(finds('Backend', 'Feedback endpoint', apart=True))
        self.assertFalse(finds('Software Engineer', 'Software Engineering Manager', apart=True))

    def test_points_for_the_words_of_a_title(self):
        live_as(self, ALEX)
        work_as(self)
        for title, points in (('Back-end Developer', 8), ('Engineer (Backend)', 8), ('Backend Guild Office Manager', 0), ('PHP Kellner', 8),
                              ('Software Engineer', 4), ('server side engineer', 4),
                              ('Engineer, Software', 0)):
            with self.subTest(title=title):
                self.assertEqual(judge(title, '-')['score'] - (22 if 'PHP' in title else 0), points)
        work_as(self, role='fullstack', technologies=[])
        self.assertEqual(judge('Fullstack Developer', '-')['score'], 8)

    def test_the_role_word_comes_from_the_first_title_and_needs_a_job_word(self):
        live_as(self, ALEX)
        for role_id, points in {
            'backend': {'Head of Backend': 8, 'Backend Architect': 8, 'Backend Tech Lead': 8, 'Backend Recruiter': 0, 'Backend Headhunter': 0, 'Overhead Backend Clerk': 0},
            'mobile': {'Mobile Developer': 8, 'Mobile App Engineer': 8, 'iOS Developer': 4, 'Android Developer': 4, 'Mobile Crane Operator': 0},
            'devops': {'DevOps Engineer': 8, 'Site Reliability Engineer': 4, 'DevOps Recruiter': 0},
            'data': {'Data Engineer': 8, 'Data Scientist': 8, 'Senior Data Platform Engineer': 8, 'BI Developer': 4,
                     'Data Entry Clerk': 0, 'Data Center Technician': 0}}.items():
            work_as(self, role=role_id, technologies=[])
            for title, expected in points.items():
                with self.subTest(role=role_id, title=title):
                    self.assertEqual(judge(title, '-')['score'], expected)

    def test_job_words_in_other_languages(self):
        live_as(self, ALEX)
        work_as(self, technologies=[])
        for title in ('Backend Geliştirici', 'BACKEND GELİŞTİRİCİ', 'Backend Gelistirici', 'Backend Yazılım Mühendisi', 'Backend Uzmanı', 'BACKEND UZMANI',
                      'Backend Entwickler (m/w/d)', 'Backend-Entwickler*in', 'Softwareentwickler Backend', 'Ingenieur Backend', 'Développeur Back-end',
                      'DEVELOPPEUR BACKEND', 'Ingénieure Backend', 'Desarrollador Backend', 'Ingeniero de Software Backend', 'Desenvolvedora Back End',
                      'Engenheiro Backend', 'Programador Backend', 'Sviluppatore Backend', 'Backend Ontwikkelaar', 'Programista Backend', 'Inżynier Backend'):
            with self.subTest(title=title):
                self.assertEqual(judge(title, '-')['score'], 8)
        for title in ('Backend Verkäufer', 'Entwickler', 'Geliştirici', 'Backend Praktikum'):
            with self.subTest(title=title):
                self.assertEqual(judge(title, '-')['score'], 0)

    def test_a_job_word_of_its_own_role_counts_without_the_file(self):
        live_as(self, ALEX)
        entry = role.preset('backend') | {'titles': ['Backend Wizard', 'Backend Engineer', 'Software Wizard', 'API Wizard']}
        self.addCleanup(criteria.use_role, EMPTY_ROLE, None)
        criteria.use_role(ALEX_ROLE | {'technologies': []}, entry)
        self.assertEqual([judge(title, '-')['score'] for title in ('Senior Wizard, Backend', 'Backend Witch')], [8, 0])

    def test_the_job_words_file(self):
        languages = json.loads((Path(__file__).resolve().parents[1] / 'content' / 'job-words.json').read_text(encoding='utf-8'))
        for language, words in languages.items():
            with self.subTest(language=language):
                self.assertEqual([word for word in words if not re.fullmatch(r'[^\W\d_]{3,}', word) or word != word.lower()], [])
                self.assertEqual(len(set(words)), len(words))

    def test_an_everyday_name_in_a_title_in_capitals(self):
        live_as(self, ALEX)
        work_as(self, role='frontend', technologies=['React'])
        for title, score in (('SENIOR REACT DEVELOPER', 93), ('REACT DEVELOPER (m/w/d)', 93), ('Senior REACT Developer', 0), ('senior react developer', 0),
                             ('Senior React Developer', 93), ('OFFICE MANAGER', 0)):
            with self.subTest(title=title):
                found = judge(title, 'YOU REACT QUICKLY to tickets.')
                self.assertEqual((found['score'], found['evidence']), (score, ['React'] if score else []))
                rows = parse_ats('greenhouse', 'Acme Corp', {'jobs': [dict(title=title, absolute_url='https://jobs.example.com/1', content='REACT')]})
                self.assertEqual(len(rows), bool(score))
        work_as(self, technologies=['Java', 'R'])
        self.assertEqual(judge('GO DEVELOPER', 'Java')['gaps'], ['Go: not in your technologies'])
        for title, evidence in (('R DEVELOPER', ['R']), ('R&D DEVELOPER', []), ('HEAD OF GO TO MARKET', [])):
            with self.subTest(title=title):
                found = judge(title, '-')
                self.assertEqual((found['evidence'], [gap for gap in found['gaps'] if gap.startswith('Go')]), (evidence, []))

    def test_everyday_words_in_a_posting(self):
        live_as(self, ALEX)

        def outcome(technologies, title, description, **fields):
            work_as(self, role=fields.pop('role', 'backend'), technologies=technologies)
            found = judge(title, description, **fields)
            return found['score'], found['evidence'], [gap for gap in found['gaps'] if 'not in your' in gap]

        self.assertEqual(outcome(['Go'], 'Backend Developer', 'We write Go services.'), (93, ['Go'], []))
        self.assertEqual(outcome(['C'], 'Account Executive', 'We just raised our Series C. C-level selling.'), (0, [], []))
        self.assertEqual(outcome(['React'], 'Support Agent', 'You react quickly to tickets.', role='frontend'), (0, [], []))
        self.assertEqual(outcome(['Java', 'Python'], 'Backend Developer', 'Java and Python. You can go ahead and apply!'), (93, ['Java', 'Python'], []))
        self.assertEqual(outcome(['C#', '.NET', 'SQL'], 'Software Engineer', 'We build ASP.NET Core and ASP.NET MVC apps.'), (4 + 26, ['.NET'], []))
        # A tag of the source is the name itself, whatever its case.
        self.assertEqual(outcome(['React'], 'Frontend Developer', 'See the tags.', role='frontend', skills=['react']), (93, ['React'], []))

    def test_every_everyday_name_is_spelled_with_a_capital_and_listed_once(self):
        names = json.loads((Path(__file__).resolve().parents[1] / 'content' / 'everyday-names.json').read_text(encoding='utf-8'))
        self.assertEqual(len(criteria.EVERYDAY), len(names))
        self.assertEqual([name for name in names if not name[0].isupper()], [])
        shipped = {name.casefold(): name for entry in PRESETS for name in entry['technologies']}
        self.assertEqual([name for name in names if shipped.get(name.casefold(), name) != name], [])


class QueryTests(unittest.TestCase):
    def setUp(self):
        live_as(self, NEEDS_VISA)

    def queries(self, source):
        return {group: queries for group, queries in criteria.query_groups(source)}

    def test_the_whole_table(self):
        work_as(self)
        europe, turkey = 'Europe', 'Turkey'
        self.assertEqual(self.queries('linkedin'), {
            'p1': [['Symfony Backend Developer', europe], ['Symfony Backend Developer', europe, 'remote'], ['Symfony visa sponsorship', europe],
                   ['Symfony Backend Developer', turkey], ['Backend Developer', turkey]],
            'p2': [['Backend Developer', europe, 'remote'], ['Backend Engineer', turkey]],
            'p3': [['PHP Backend Developer', europe], ['PHP Backend Developer', europe, 'remote'], ['PHP Backend Developer', turkey]]})
        self.assertEqual(self.queries('freehire'), {'p1': [['Symfony', 'eu'], ['Symfony', 'TR']],
                                                    'p2': [['Backend Developer', 'eu'], ['Backend Developer', 'TR']], 'p3': [['PHP', 'eu'], ['PHP', 'TR']]})
        self.assertEqual(self.queries('wearedevelopers'), {'p1': ['Symfony'], 'p2': [], 'p3': ['PHP']})
        self.assertEqual(self.queries('kariyer'), {'p1': ['Symfony', 'Backend Developer'], 'p2': [], 'p3': ['PHP']})

    def test_lines_that_miss_a_word_drop_out(self):
        work_as(self, technologies=['Symfony'])
        self.assertEqual([len(self.queries('linkedin')[group]) for group in ('p1', 'p2', 'p3')], [5, 2, 0])
        self.assertEqual((criteria.queries_for('wearedevelopers'), criteria.queries_for('kariyer')), (['Symfony'], ['Symfony', 'Backend Developer']))
        work_as(self, technologies=[])
        self.assertEqual(self.queries('linkedin'), {'p1': [['Backend Developer', 'Turkey']], 'p3': [],
                                                    'p2': [['Backend Developer', 'Europe', 'remote'], ['Backend Engineer', 'Turkey']]})
        self.assertEqual((criteria.queries_for('wearedevelopers'), criteria.queries_for('kariyer')), ([], ['Backend Developer']))

    def test_no_query_twice(self):
        work_as(self, technologies=['backend developer', 'PHP'])
        self.assertEqual(self.queries('kariyer'), {'p1': ['backend developer'], 'p2': [], 'p3': ['PHP']})
        self.assertEqual(self.queries('freehire')['p2'], [])

    def test_sponsorship_only_for_a_user_who_needs_a_visa(self):
        work_as(self)
        for person, asked in ((NEEDS_VISA, True), (NEEDS_VISA | {'look_in': ['EU']}, True), (NEEDS_VISA | {'look_in': ['US']}, False),
                              (NEEDS_VISA | {'visa_free': ['EU']}, False), (ALEX, False)):
            with self.subTest(person=person):
                live_as(self, person)
                self.assertEqual(any('sponsorship' in words for words, *_ in criteria.queries_for('linkedin')), asked)
                self.assertEqual(bool(criteria.placed('linkedin', sponsor_query(), person)), asked)

    def test_the_proposal_needs_a_role_and_a_technology(self):
        work_as(self)
        self.assertEqual(sponsor_query(), ['Symfony Backend Developer work permit sponsorship', '{europe:visa}'])
        work_as(self, technologies=[])
        self.assertEqual(sponsor_query(), [])
        criteria.use_role(EMPTY_ROLE, None)
        self.assertEqual(sponsor_query(), [])

    def test_the_boards_with_a_search_of_their_own(self):
        def asked(run, field):
            urls = []
            with patch('next_chapter.jobs.job_supply.fetch', side_effect=lambda url: urls.append(url) or '{"jobs": []}'), \
                    patch('next_chapter.jobs.job_sources.fetch', side_effect=lambda url: urls.append(url) or ''):
                run()
            return [parse_qs(urlsplit(url).query)[field][0] for url in urls]

        for changes, himalayas, relocate in ((ALEX_ROLE, ['Symfony', 'Backend', 'PHP'], ['Backend']),
                                             (DEVOPS_ROLE, ['Kubernetes', 'DevOps', 'Terraform'], ['DevOps']),
                                             (ALEX_ROLE | {'technologies': []}, ['Backend'], ['Backend'])):
            with self.subTest(changes=changes):
                work_as(self, **changes)
                self.assertEqual(asked(lambda: remote_jobs('Himalayas'), 'q'), himalayas)
                self.assertEqual(asked(lambda: collect('Relocate.me', {}), 'query'), relocate)

    def test_relocate_reads_a_short_name_in_a_lower_case_address(self):
        live_as(self, ALEX)
        for name, address, fetched in (('Go', 'senior-go-developer-123', True), ('R', 'r-programmer-123', True), ('C', 'embedded-c-programmer-123', True),
                                       ('React', 'react-programmer-123', True), ('PHP', 'php-programmer-123', True),
                                       ('Go', 'go-to-market-manager-123', False), ('Go', 'office-manager-123', False)):
            with self.subTest(name=name, address=address):
                work_as(self, technologies=[name])
                page = f'https://relocate.me/germany/berlin/acme-corp/{address}'
                with patch('next_chapter.jobs.job_sources.fetch', return_value=f'<a href="{page}">Job</a>'), \
                        patch('next_chapter.jobs.job_sources.details', return_value=([], [])) as details:
                    collect('Relocate.me', {})
                self.assertEqual(details.call_args.args[0], [page] if fetched else [])

    def test_landing_reads_the_title_and_the_skills_apart(self):
        live_as(self, ALEX)
        work_as(self, role='frontend', technologies=['React'])
        for title, skill, kept in (('SENIOR REACT DEVELOPER', 'Sass', 1), ('Product Designer', 'React', 1), ('Product Designer', 'Sass', 0)):
            with self.subTest(title=title, skill=skill):
                url = 'https://landing.jobs/at/acme/1'
                offer = dict(id=1, title=title, company_name='Acme Corp', url=url, published_at='2026-12-01', skills=[{'name': skill}])
                page = f'<script id="initial-search-results" type="application/json">{json.dumps({"offers": [offer]})}</script>'
                with patch('next_chapter.jobs.job_sources.fetch', return_value=page):
                    self.assertEqual(len(collect('Landing.jobs', {url: {'description': 'Work with us.'}})[0]), kept)

    def test_a_source_that_is_gone_is_named(self):
        with self.assertRaisesRegex(ValueError, 'newjob.Tech'):
            collect('newjob.Tech', {})


class CompanyBoardTests(unittest.TestCase):
    def kept(self, *jobs):
        rows = parse_ats('greenhouse', 'Acme Corp', {'jobs': [
            dict(title=title, absolute_url='https://jobs.example.com/1', content=description) for title, description in jobs]})
        return [row['title'] for row in rows]

    def test_which_jobs_stay(self):
        live_as(self, ALEX)
        jobs = [('PHP Specialist', 'Work with us.'), ('Back-end Engineer', '&lt;p&gt;Build PHP services.&lt;/p&gt;'), ('Software Engineer', 'Python'),
                ('Backend Engineer', 'Build Java services with Docker.'), ('Office Manager', 'Our stack is PHP.')]
        work_as(self)
        self.assertEqual(self.kept(*jobs), ['PHP Specialist', 'Back-end Engineer', 'Software Engineer'])
        work_as(self, technologies=[])
        self.assertEqual(self.kept(*jobs), ['Back-end Engineer', 'Software Engineer', 'Backend Engineer'])

    def test_a_role_word_without_a_job_word_does_not_stay(self):
        live_as(self, ALEX)
        for role_id, kept, dropped in (('data', 'Senior Data Platform Engineer', ('Data Entry Clerk', 'Data Center Technician')),
                                       ('mobile', 'Mobile Developer', ('Mobile Crane Operator',))):
            with self.subTest(role=role_id):
                work_as(self, role=role_id, technologies=[])
                self.assertEqual(self.kept(*((title, 'Work with us.') for title in (kept, *dropped))), [kept])

    def test_an_empty_watchlist_says_so(self):
        live_as(self, ALEX)
        self.assertEqual(watchlist(), ([], [], 'Your company watchlist is empty.'))


class RouteTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(criteria.use_role, EMPTY_ROLE, None)
        self.root = Path(folder.name)
        self.file = self.root / 'search-criteria.json'
        environment = patch.dict(os.environ, {'JOB_CRITERIA_FILE': str(self.file)})
        environment.start()
        self.addCleanup(environment.stop)
        self.start()
        self.client.put('/api/location', json=ALEX)

    def start(self):
        self.app = create_app(self.root / 'tracker.db', calendar_path=self.root / 'calendar.json')
        self.client = TestClient(self.app, base_url='http://localhost', follow_redirects=False)
        self.radar = self.app.state.job_radar

    def choose(self, stored):
        self.assertEqual(self.client.put('/api/role', json=stored).status_code, 200)

    def rules(self):
        return self.client.get('/api/jobs/criteria').json()['criteria']

    def paste(self):
        return self.client.post('/api/jobs/manual', json={
            'url': 'https://jobs.example.com/7', 'title': 'Symfony Backend Developer', 'company': 'Acme Corp', 'location': 'Lisbon, Portugal',
            'description': 'Build Symfony and PHP services. Fluent German is a plus.'}).json()

    def test_no_role_stops_before_anything_starts(self):
        with patch('next_chapter.jobs.job_sources.fetch', side_effect=AssertionError('downloaded')), patch.object(
            JobRadar, 'check_source', side_effect=AssertionError('checked a source')), patch(
            'next_chapter.jobs.job_search.evaluate_with_claude', side_effect=AssertionError('called the AI')):
            result = self.radar.run(force=True)
            self.assertEqual((result['errors'], result['checked_sources']), ([SENTENCE], []))
            with self.assertRaisesRegex(RuntimeError, re.escape(SENTENCE)):
                self.radar.evaluate_candidates()
            response = self.client.post('/api/jobs/search', json={})
            self.assertEqual((response.status_code, response.json()['error']), (400, SENTENCE))
        self.assertIsNone(self.radar.settings()['last_run_day'])
        self.assertEqual(self.client.get('/api/jobs/status').json()['run_error'], SENTENCE)
        self.choose(ALEX_ROLE)
        self.assertEqual(self.client.get('/api/jobs/status').json()['run_error'], '')

    def test_a_job_pasted_without_a_role_is_kept_and_scored_later(self):
        with patch('next_chapter.jobs.job_search.threading') as threads:
            thread = threads.Thread
            ran = threading.Event()
            threading.Thread(target=ran.set).start()  # another caller, as the web server is
            self.assertTrue(ran.wait(5))
            pasted = self.paste()
        thread.assert_not_called()
        self.assertEqual((pasted['queued'], pasted['eligible'], pasted['job']['score'], pasted['job']['gaps']), (False, True, 0, [SENTENCE]))
        self.assertEqual(pasted['warnings'], ['Preferred language: german.'])
        self.choose(ALEX_ROLE)
        stored = self.radar.jobs()[0]
        self.assertEqual((stored['score'], stored['evidence'], stored['gaps']), (8 + 34 + 22, ['Symfony', 'PHP'], []))
        self.choose(DEVOPS_ROLE)
        self.assertEqual(self.radar.jobs()[0]['gaps'], ['None of your main technologies found: Kubernetes, Terraform, AWS.'])

    def test_the_stored_role_is_in_use_after_a_restart(self):
        self.choose(DEVOPS_ROLE)
        criteria.use_role(EMPTY_ROLE, None)
        # The start can judge stored jobs again, so the role has to be there before the job search is.
        with patch('next_chapter.jobs.job_search.JobRadar', side_effect=lambda database: self.assertEqual(criteria.missing(), '') or JobRadar(database)):
            self.start()
        self.assertEqual(self.rules()['stacks']['main']['primary_terms'], ['Kubernetes', 'Terraform', 'AWS'])

    def test_a_broken_roles_file_does_not_stop_the_start(self):
        self.choose(DEVOPS_ROLE)
        broken = self.root / 'roles.json'
        broken.write_text('{')
        self.addCleanup(role.presets.cache_clear)
        role.presets.cache_clear()
        with patch.object(role, 'CONTENT_PATH', broken), self.assertLogs('next_chapter.web.app', 'WARNING'):
            self.start()
        self.assertEqual(self.client.get('/api/jobs/status').json()['run_error'], SENTENCE)

    def test_a_refused_role_changes_nothing(self):
        self.choose(ALEX_ROLE)
        before = self.rules()
        self.assertEqual(self.client.put('/api/role', json=DEVOPS_ROLE | {'years': 61}).status_code, 400)
        self.assertEqual(self.rules(), before)

    def test_an_untouched_save_stores_only_the_location(self):
        self.choose(ALEX_ROLE)
        saved = self.client.put('/api/jobs/criteria', json=self.rules()).json()
        self.assertEqual(json.loads(self.file.read_text()), {'location': ALEX})
        self.assertFalse(saved['custom'])
        # The page compares these two to notice that the rules changed after it loaded them.
        self.assertEqual(saved['revision'], self.client.get('/api/jobs/criteria').json()['revision'])
        self.choose(DEVOPS_ROLE)
        self.assertNotEqual(saved['revision'], self.client.get('/api/jobs/criteria').json()['revision'])
        rules = self.rules()
        self.assertEqual(rules['stacks']['main']['label'], 'Kubernetes, Terraform, AWS')
        self.assertIn('Docker', rules['gap_terms'])

    def test_internships_shown_and_hidden_again_follow_the_level(self):
        self.choose(ALEX_ROLE)
        rules = self.rules()
        role_pattern = rules['exclude_title_pattern']
        saved = self.client.put('/api/jobs/criteria', json=rules | {'exclude_title_pattern': ''}).json()['criteria']
        self.assertEqual((saved['exclude_title_pattern'], json.loads(self.file.read_text()).keys()), ('', {'location', 'exclude_title_pattern'}))
        # The box sends the rules without the key when it is ticked again.
        del saved['exclude_title_pattern']
        saved = self.client.put('/api/jobs/criteria', json=saved).json()
        self.assertEqual((saved['criteria']['exclude_title_pattern'], saved['custom']), (role_pattern, False))
        self.assertEqual(json.loads(self.file.read_text()), {'location': ALEX})
        self.choose(ALEX_ROLE | {'level': 'junior'})
        self.assertEqual(self.rules()['exclude_title_pattern'], criteria.LEVEL_RULES['junior']['exclude_title_pattern'])

    def test_a_change_survives_a_new_role_until_reset(self):
        self.choose(ALEX_ROLE)
        rules = self.rules()
        # A term taken out stays out, and the terms of the next role do not come in.
        rules['common_terms'] = {'Docker': 9}
        del rules['search_queries']['p3']
        rules['search_queries']['p1'] = {'freehire': ['Symfony']}
        rules['no_primary_cap'] = 40
        rules['company_watchlist'] = [['Acme Corp', 'greenhouse', 'acme']]
        saved = self.client.put('/api/jobs/criteria', json=rules).json()
        self.assertTrue(saved['custom'])
        self.assertEqual(saved['criteria']['common_terms'], {'Docker': 9})
        self.assertEqual(json.loads(self.file.read_text()).keys(), {'location', 'common_terms', 'search_queries', 'no_primary_cap', 'company_watchlist'})
        self.choose(DEVOPS_ROLE | {'technologies': [f'Tool {n}' for n in range(8)]})
        rules = self.rules()
        self.assertEqual((rules['common_terms'], rules['no_primary_cap'], len(rules['company_watchlist'])), ({'Docker': 9}, 40, 1))
        self.assertEqual(rules['stacks']['main']['primary_terms'], ['Tool 0', 'Tool 1', 'Tool 2'])
        self.assertEqual(criteria.queries_for('freehire'), [['Symfony', 'eu'], ['Symfony', 'PT'], ['Backend Developer', 'eu'], ['Backend Developer', 'PT']])
        self.assertEqual(criteria.queries_for('wearedevelopers'), [])
        reset = self.client.post('/api/jobs/criteria/reset', json={}).json()
        self.assertFalse(reset['custom'])
        self.assertEqual((reset['criteria']['common_terms'], reset['criteria']['no_primary_cap'], reset['criteria']['company_watchlist']),
                         ({'Tool 5': 3, 'Tool 6': 3, 'Tool 7': 3}, 59, []))
        self.assertEqual(reset['criteria']['location'], ALEX)


if __name__ == '__main__':
    unittest.main()
