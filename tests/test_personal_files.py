import io
import json
import os
import runpy
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import pdfplumber
from pypdf import PdfReader

from next_chapter.jobs import criteria
from next_chapter.ai import providers
from next_chapter.web.app import create_app
from scripts import export_calendar
from test_user_profile import EMPTY_PROFILE, FULL_PROFILE


ROOT = Path(__file__).resolve().parents[1]


class PersonalFileTests(unittest.TestCase):
    def test_defaults_resolve_inside_app_data_folder(self):
        data = ROOT / 'data'
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=True):
            app = create_app(database=Path(directory) / 'tracker.sqlite3')
            calendar = app.state.calendar_connection
            job_search = runpy.run_path(str(ROOT / 'src' / 'next_chapter' / 'jobs' / 'job_search.py'))
            self.assertEqual(calendar.calendar_path.resolve(), data / 'calendar-data.json')
            self.assertEqual(providers.path().resolve(), data / 'ai-providers.json')
            self.assertEqual(criteria.path().resolve(), data / 'search-criteria.json')
            self.assertEqual(job_search['CAREER'].resolve(), data / 'workspace')

    def test_settings_save_creates_parents_and_keeps_backup(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for module, variable, filename in (
                (providers, 'JOB_PROVIDERS_FILE', 'ai-providers.json'),
                (criteria, 'JOB_CRITERIA_FILE', 'search-criteria.json'),
            ):
                with self.subTest(variable=variable):
                    path = root / variable / filename
                    with patch.dict(os.environ, {variable: str(path)}):
                        module.save({})
                        original = path.read_bytes()
                        module.save({})
                    self.assertEqual(path.with_suffix('.json.bak').read_bytes(), original)

    def test_manual_calendar_export_uses_data_folder(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(export_calendar, 'ROOT', root), patch.object(sys, 'argv', ['export_calendar.py']), \
                    patch.object(sys, 'stdin', io.StringIO('[]')), redirect_stdout(io.StringIO()):
                export_calendar.main()
            self.assertEqual(json.loads((root / 'data' / 'calendar-data.json').read_text()), [])

    def test_renderer_supports_resume_and_cover_letter(self):
        body = {
            'resume': {
                'headline': 'Alex Morgan | Software developer',
                'summary': 'Builds tools for community organizations.',
                'skills': ['Python', 'SQLite'],
                'experience': [{
                    'heading': 'Example Studio | Developer',
                    'context': '2024–2026',
                    'bullets': ['Built a searchable community directory.'],
                }],
                'projects': [],
                'education': ['B.Sc., Example University'],
                'languages': ['English'],
            },
            'letter': 'Dear Hiring Team,\n\nI build tools for community organizations.',
        }
        profiles = (FULL_PROFILE, FULL_PROFILE | {'links': []}, EMPTY_PROFILE | {'name': 'Alex Morgan'})
        with tempfile.TemporaryDirectory() as directory:
            for kind in ('resume', 'cover_letter'):
                for index, profile in enumerate(profiles):
                    with self.subTest(kind=kind, profile=index):
                        output = Path(directory) / f'{kind}-{index}.pdf'
                        result = subprocess.run(
                            [sys.executable, str(ROOT / 'src' / 'next_chapter' / 'materials' / 'render_materials.py'), kind, str(output)],
                            input=json.dumps(body | {'profile': profile}), capture_output=True, text=True, timeout=30,
                        )
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual(json.loads(result.stdout), {
                            'pages': 1, 'selectable_text': True, 'links': len(profile['links']), 'body_font': 10.5,
                        })
                        reader = PdfReader(output)
                        self.assertEqual(reader.metadata.author, 'Alex Morgan')
                        self.assertEqual(reader.metadata.title,
                                         'Alex Morgan - ' + ('Resume' if kind == 'resume' else 'Cover Letter'))
                        page = reader.pages[0]
                        with pdfplumber.open(output) as pdf:
                            lines = pdf.pages[0].extract_text().splitlines()
                        self.assertEqual(lines[0], 'ALEX MORGAN')
                        if kind == 'resume':
                            self.assertEqual(lines[1], 'Software developer')
                        else:
                            self.assertNotIn('Software developer', lines)
                        contact = 'Lisbon, Portugal | alex.morgan@example.com | +1 (202) 555-0100'
                        self.assertEqual(contact in lines, bool(profile['city']))
                        self.assertEqual('Portfolio | Projects & code' in lines, bool(profile['links']))
                        self.assertEqual([annotation.get_object()['/A']['/URI'] for annotation in page.get('/Annots', [])],
                                         [link['url'] for link in profile['links']])

    def test_importing_the_renderer_leaves_the_search_path_as_it_was(self):
        code = 'import sys; before = list(sys.path); import next_chapter.materials.render_materials; sys.exit(sys.path != before)'
        result = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_renderer_runs_on_a_python_without_the_package(self):
        # Without site (-S) the installed package is not found; the PDF libraries come from the folder they are in.
        python = [sys.executable, '-S']
        environment = os.environ | {'PYTHONPATH': str(Path(pdfplumber.__file__).parents[1])}
        with tempfile.TemporaryDirectory() as directory:
            package = subprocess.run([*python, '-c', 'import next_chapter'], cwd=directory, env=environment, capture_output=True, text=True, timeout=30)
            self.assertIn("No module named 'next_chapter'", package.stderr)
            output = Path(directory) / 'letter.pdf'
            result = subprocess.run(
                [*python, str(ROOT / 'src' / 'next_chapter' / 'materials' / 'render_materials.py'), 'cover_letter', str(output)],
                input=json.dumps({'letter': 'Dear Hiring Team,\n\nI build tools for community organizations.', 'profile': FULL_PROFILE}),
                cwd=directory, env=environment, capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(PdfReader(output).metadata.author, 'Alex Morgan')
