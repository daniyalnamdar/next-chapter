"""Trusted renderer: JSON text only, conventional PDF, extraction/layout checks."""
import html
import importlib.util
import json
import sys
from pathlib import Path

import pdfplumber
import reportlab
from pypdf import PdfReader
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, KeepTogether

# JOB_PDF_PYTHON may be a Python that has the PDF libraries but not this package.
if __name__ == '__main__' and not importlib.util.find_spec('next_chapter'):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from next_chapter.materials.user_profile import clean_headline


def safe(value):
    return html.escape(str(value)).replace('\u2011','-').replace('\u2013','-').replace('\u2014','-')


def build(kind,output,body):
    fontroot=Path(reportlab.__file__).parent/'fonts'
    pdfmetrics.registerFont(TTFont('Resume',str(fontroot/'Vera.ttf')))
    pdfmetrics.registerFont(TTFont('Resume-Bold',str(fontroot/'VeraBd.ttf')))
    pdfmetrics.registerFontFamily('Resume',normal='Resume',bold='Resume-Bold',italic='Resume',boldItalic='Resume-Bold')
    base=dict(fontName='Resume',fontSize=10.5,leading=14,alignment=TA_LEFT,textColor=colors.HexColor('#18212b'))
    styles={
        'body':ParagraphStyle('body',**base,spaceAfter=4),
        'bullet':ParagraphStyle('bullet',**base,leftIndent=10,firstLineIndent=-8,spaceAfter=3),
        'heading':ParagraphStyle('heading',fontName='Resume-Bold',fontSize=11,leading=15,spaceBefore=10,spaceAfter=5,keepWithNext=True),
        'role':ParagraphStyle('role',fontName='Resume-Bold',fontSize=10.5,leading=14,spaceBefore=5,spaceAfter=3,keepWithNext=True),
        'name':ParagraphStyle('name',fontName='Resume-Bold',fontSize=19,leading=23,spaceAfter=5),
        'contact':ParagraphStyle('contact',fontName='Resume',fontSize=9,leading=12,spaceAfter=2),
    }
    story=[]
    def p(text,style='body'):return Paragraph(safe(text).replace('\n','<br/>'),styles[style])
    profile = body['profile']
    name = profile['name']
    story.append(Paragraph(html.escape(name.upper()).replace('\n', '<br/>'), styles['name']))
    if kind=='resume':
        headline = clean_headline(body['resume']['headline'], name)
        if headline:
            story.append(p(headline))
    location = ', '.join(filter(None, (profile['city'], profile['country'])))
    contact = ' | '.join(filter(None, (location, profile['email'], profile['phone'])))
    if contact:
        story.append(p(contact, 'contact'))
    links = ' | '.join(f'<link href="{html.escape(link["url"])}">{safe(link["label"])}</link>'
                       for link in profile['links'])
    if links:
        story.append(Paragraph(links, styles['contact']))
    story.append(Spacer(1,5*mm))
    required = [' '.join(name.upper().split())]
    if kind=='resume':
        resume=body['resume']
        story.extend([p('PROFESSIONAL SUMMARY','heading'),p(resume['summary'])])
        story.append(p('TECHNICAL SKILLS','heading'))
        story.extend(p(skill) for skill in resume['skills'])
        for title,key in [('PROFESSIONAL EXPERIENCE','experience'),('PROJECTS','projects')]:
            if not resume[key]:continue
            story.append(p(title,'heading'));required.append(title)
            for group in resume[key]:
                prefix=[p(group['heading'],'role')]
                if group['context']:prefix.append(p(group['context']))
                if group['bullets']:prefix.append(p('• '+group['bullets'][0],'bullet'))
                story.append(KeepTogether(prefix))
                story.extend(p('• '+bullet,'bullet') for bullet in group['bullets'][1:])
        story.append(p('EDUCATION','heading'));required.append('EDUCATION')
        story.extend(p(item) for item in resume['education'])
        if resume['languages']:
            story.append(p('LANGUAGES','heading'));story.append(p(' | '.join(resume['languages'])))
    else:
        if kind!='cover_letter':raise ValueError('Only resumes and cover letters render to PDF.')
        story.extend(p(paragraph.strip()) for paragraph in body['letter'].split('\n\n') if paragraph.strip())
    def footer(canvas,doc):
        canvas.setFont('Resume',8);canvas.setFillColor(colors.HexColor('#526170'))
        canvas.drawRightString(A4[0]-18*mm,12*mm,str(doc.page))
    document=SimpleDocTemplate(str(output),pagesize=A4,rightMargin=18*mm,leftMargin=18*mm,topMargin=16*mm,bottomMargin=19*mm,
        title=f'{name} - ' + ('Resume' if kind=='resume' else 'Cover Letter'),author=name)
    document.build(story,onFirstPage=footer,onLaterPages=footer)
    reader=PdfReader(output)
    if not 1<=len(reader.pages)<=(2 if kind=='resume' else 1):
        raise ValueError('Content exceeds readable page limit; shorten the draft rather than shrinking text.')
    extracted=' '.join(' '.join(page.extract_text() or '' for page in reader.pages).split())
    if not all(term in extracted for term in required):raise ValueError('PDF text extraction failed required section checks.')
    with pdfplumber.open(output) as pdf:
        for page in pdf.pages:
            if not page.chars:raise ValueError('Empty or nonselectable PDF page.')
            if any(c['x0']<10*mm or c['x1']>page.width-10*mm or c['top']<8*mm or c['bottom']>page.height-8*mm for c in page.chars):
                raise ValueError('Text extends beyond safe page bounds.')
    link_count = sum(annotation.get_object().get('/Subtype') == '/Link'
                     for page in reader.pages for annotation in page.get('/Annots', []))
    if link_count < len(profile['links']):
        raise ValueError('Contact links missing.')
    print(json.dumps(dict(pages=len(reader.pages),selectable_text=True,links=link_count,body_font=10.5)))


if __name__=='__main__':build(sys.argv[1],Path(sys.argv[2]),json.load(sys.stdin))
