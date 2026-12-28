import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRECTORIES = {'.git', '.venv', 'data', 'node_modules', '__pycache__'}
BLOCKED_SUFFIXES = {'.sqlite3', '.db', '.pdf', '.docx', '.xlsx', '.ics', '.pyc', '.bak'}
MAX_BYTES = 300_000
EMAIL = re.compile(r'(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})')
ALLOWED_DOMAINS = {'example.com', 'example.org', 'users.noreply.github.com'}
HOME_PATH = re.compile(r'/(?:Users|home)/[^/\r\n]+/|[A-Z]:\\+Users\\+[^\\\r\n]+\\', re.I)


def repository_files(root):
    try:
        result = subprocess.run(['git', 'ls-files', '-z', '--cached', '--others', '--exclude-standard'],
                                cwd=root, capture_output=True, check=True)
    except (FileNotFoundError, subprocess.CalledProcessError):
        for directory, folders, files in os.walk(root):
            folders[:] = [folder for folder in folders if folder not in SKIP_DIRECTORIES]
            yield from ((Path(directory) / file).relative_to(root) for file in files)
    else:
        yield from (Path(os.fsdecode(file)) for file in set(result.stdout.split(b'\0')) if file)


def violations(root, files):
    for relative in sorted(files):
        if relative.parts[0] == 'data':
            yield f'{relative}:1: personal data file'
            continue
        if relative.suffix.lower() in BLOCKED_SUFFIXES:
            yield f'{relative}:1: blocked file extension'
            continue
        path = root / relative
        if path.is_symlink() or not path.is_file():
            continue
        if path.stat().st_size > MAX_BYTES:
            yield f'{relative}:1: file exceeds 300 KB'
            continue
        for number, line in enumerate(path.read_text(encoding='utf-8', errors='replace').splitlines(), 1):
            if any(domain.lower() not in ALLOWED_DOMAINS for domain in EMAIL.findall(line)):
                yield f'{relative}:{number}: email outside allowed domains'
            if HOME_PATH.search(line):
                yield f'{relative}:{number}: absolute home path'


class RepositoryPrivacyTests(unittest.TestCase):
    def test_repository_contains_no_personal_data(self):
        findings = list(violations(ROOT, repository_files(ROOT)))
        self.assertEqual(findings, [], '\n'.join(findings))

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def write(self, relative, content=''):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return Path(relative)

    def test_walks_the_folder_without_git(self):
        for folder in SKIP_DIRECTORIES:
            self.write(f'{folder}/sample.txt')
        file = self.write('docs/sample.txt')
        with patch('subprocess.run', side_effect=FileNotFoundError):
            self.assertEqual(list(repository_files(self.root)), [file])

    def test_detects_email_outside_allowed_domains(self):
        file = self.write('sample.txt', 'alex@example.com alex@example.org alex@users.noreply.github.com\n'
                          'alex' + '@outside.test')
        self.assertEqual(list(violations(self.root, [file])), ['sample.txt:2: email outside allowed domains'])

    def test_detects_absolute_home_paths(self):
        paths = ['/Users' + '/alex/project', '/home' + '/alex/project',
                 'C:\\Users' + '\\Alex Morgan\\project', 'C:\\\\Users' + '\\\\alex\\\\project']
        file = self.write('paths.txt', '\n'.join(paths))
        self.assertEqual(list(violations(self.root, [file])),
                         [f'paths.txt:{line}: absolute home path' for line in range(1, 5)])

    def test_detects_data_file(self):
        file = self.write('data/nested/sample.txt')
        self.assertEqual(list(violations(self.root, [file])), ['data/nested/sample.txt:1: personal data file'])

    def test_detects_blocked_extensions(self):
        for suffix in BLOCKED_SUFFIXES:
            with self.subTest(suffix=suffix):
                file = self.write(f'sample{suffix}')
                self.assertEqual(list(violations(self.root, [file])), [f'{file}:1: blocked file extension'])

    def test_detects_oversized_file(self):
        file = self.write('sample.txt', 'A' * MAX_BYTES)
        self.assertEqual(list(violations(self.root, [file])), [])
        self.write('sample.txt', 'A' * (MAX_BYTES + 1))
        self.assertEqual(list(violations(self.root, [file])), ['sample.txt:1: file exceeds 300 KB'])
