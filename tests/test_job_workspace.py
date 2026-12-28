import subprocess
import unittest
from pathlib import Path

from next_chapter.jobs.job_search import normalize


class JobWorkspaceTests(unittest.TestCase):
    def test_description_preserves_html_sections_without_executable_markup(self):
        raw=dict(title='Developer',company='Example',url='https://example.com/job',
            description='<h2>Responsibilities</h2><ul><li>Build APIs</li><li>Test services</li></ul><p>Work with a team.</p><script>bad()</script>')
        description=normalize(raw,'test')['description']
        self.assertIn('\n',description)
        self.assertIn('• Build APIs',description)
        self.assertIn('• Test services',description)
        self.assertNotIn('bad()',description)
        self.assertNotIn('<script>',description)

    def test_description_block_parser_formats_flat_feed_text(self):
        root=Path(__file__).resolve().parents[1]
        code="""
const assert=require('node:assert/strict');
const {descriptionBlocks}=require('./src/next_chapter/web/static/job-description.js');
const blocks=descriptionBlocks('Intro. Main Responsibilities Build APIs; Test services; Core Requirements At least 3 years; PHP; Bonus Points For AWS; Docker');
assert.equal(blocks[0].text,'Intro.');
assert.ok(blocks.some(b=>b.kind==='heading'&&b.text==='Main Responsibilities'));
assert.ok(blocks.some(b=>b.kind==='list'&&b.items.includes('Test services')));
const polish=descriptionBlocks('Opis roli. *Zakres obowiązków* * Projektowanie API. * Tworzenie dokumentacji. *Wymagania obowiązkowe* * PHP. * Symfony.');
assert.ok(polish.some(b=>b.kind==='heading'&&b.text==='Zakres obowiązków'));
assert.ok(polish.some(b=>b.kind==='list'&&b.items.includes('Tworzenie dokumentacji.')));
const plain=descriptionBlocks('No structure here. Keep all the original wording.');
assert.equal(plain.map(b=>b.text).join(''),'No structure here. Keep all the original wording.');
const escaped=descriptionBlocks('<img src=x onerror=bad()>');
assert.equal(escaped[0].text,'<img src=x onerror=bad()>');
const long=Array.from({length:12},(_,i)=>'Sentence '+i+' explains a different part of the position and team.').join(' ');
const paragraphs=descriptionBlocks(long);
assert.ok(paragraphs.length>1);
assert.equal(paragraphs.map(b=>b.text).join(' '),long);
"""
        result=subprocess.run(['node','-e',code],cwd=root,capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
