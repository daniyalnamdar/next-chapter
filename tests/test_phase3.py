import hashlib
import json
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from fastapi.testclient import TestClient
from next_chapter.jobs import criteria
from next_chapter.web.app import create_app
from next_chapter.applications.application_workflow import local_today
from next_chapter.jobs.job_supply import parse_ats, parse_remote, remote_scope
from next_chapter.jobs.location import REGION_WORDS
from next_chapter.materials.preparation_research import (INPUT_QUESTIONS, REGION_NAMES, echoes, form_answers, letter_language, needs_letter,
                                                         outreach_links, research_pages, public_dns, trusted_domain, verify_support)
from next_chapter.materials.preparations import AUDIT_SCHEMA, SCHEMA, answered_form, apply_audit_edits, claim_questions, drafting_issues, judged
from test_location import ALEX, NEEDS_VISA, at, home, live_as, job as vacancy
from test_role import work_as
from test_preparations import generated
from test_user_profile import FULL_PROFILE


PROFILE = '- Citizenship: Turkish.\nSymfony API development.\n'
SUPPORT = 'We provide visa sponsorship for international hires.'
ABOUT = 'We build useful productivity software for teams.'
CAREERS = 'https://acme.com/careers'
VISA = 'https://acme.com/visas'
AMERICAN = home('US',visa_free=['US'])
POSTINGS = {
    'turkish': 'Ekibimize katılmak üzere PHP geliştirici arıyoruz. Bir takım ile çalışmak için deneyim sahibi olan ve sorumluluklar almak isteyen.',
    'portuguese': 'Estamos à procura de uma pessoa para trabalhar com a nossa equipa. Você vai criar serviços em PHP para os nossos clientes, com testes também.',
    'german': 'Wir suchen eine Person für unser Team. Du arbeitest mit PHP und Symfony und entwickelst APIs, die wir für unsere Kunden betreiben.',
    'english': 'We are looking for a developer to work with our PHP team.',
}


class ResearchRulesTests(unittest.TestCase):
    def setUp(self):
        live_as(self, NEEDS_VISA)
        work_as(self)

    def test_resolve_known_places_and_leave_unknown_open(self):
        for label in ('Toronto', 'Palo Alto', 'Kansas', 'New Hampshire', 'Québec', 'Nova Scotia', 'Houston', 'Calgary'):
            with self.subTest(label=label):
                self.assertEqual(remote_scope([label]), 'blocked')
        self.assertEqual(remote_scope(['Saint-Python']), 'check_first')
        self.assertEqual(remote_scope(['Toronto', 'Turkey']), 'remote')
        doc = [dict(position='Backend Engineer', location='Toronto, Ontario', company='Acme')]
        self.assertEqual(parse_remote('Remote OK', doc)[0]['remote_scope'], 'blocked')

    def test_trusted_domain_uses_posting_url_or_metadata_or_explicit_input(self):
        job = dict(company='Acme', url='https://job-boards.eu.greenhouse.io/acme/jobs/42',
                   description='Visit https://acme.com. Contact us at https://example.net.')
        self.assertEqual(trusted_domain(job), '')
        self.assertEqual(trusted_domain(job,'acme.com'), 'acme.com')
        self.assertEqual(trusted_domain(job,'https://jobs.lever.co/acme'), '')
        self.assertEqual(trusted_domain(job,'https://acme.com:444'), '')
        self.assertEqual(trusted_domain(job | dict(ats_company_website='https://acme.com/about')), 'acme.com')
        self.assertEqual(trusted_domain(job | dict(url='https://jobs.acme.co.uk/42')), 'jobs.acme.co.uk')
        row = dict(title='Backend Engineer', absolute_url=job['url'], content='Develop backend services with PHP.')
        payload = dict(company={'website':'https://acme.com'}, jobs=[row])
        self.assertEqual(parse_ats('greenhouse','Acme',payload)[0]['ats_company_website'], 'https://acme.com')

    def test_company_dns_rejects_nonpublic_addresses(self):
        with patch('next_chapter.materials.preparation_research.socket.getaddrinfo',return_value=[(None,None,None,None,('127.0.0.1',443))]):
            with self.assertRaisesRegex(ValueError,'public addresses'):
                public_dns('acme.com')

    def test_public_pages_bounded_same_origin_and_robots(self):
        home = '<a href="/about-us">About</a><a href="/careers">Careers</a><a href="https://offsite.com/visa">Other</a>'
        careers = '<a href="//offsite.com/visa">Other</a><a href="/visas">Visas</a><a href="/relocation">More</a>'
        html = {'https://acme.com/':home, CAREERS:careers, VISA:'<p>'+SUPPORT+'</p>'}
        rules = 'User-agent: *\nDisallow: /about-us\n'
        urls = []

        def download(url, **kwargs):
            urls.append(url)
            return rules if url.endswith('/robots.txt') else html[url]

        with patch('next_chapter.materials.preparation_research.public_dns'), patch('next_chapter.jobs.job_sources.download',side_effect=download):
            pages, missing = research_pages('acme.com')
        self.assertEqual(urls, ['https://acme.com/robots.txt','https://acme.com/',CAREERS,VISA])
        self.assertEqual(missing,['https://acme.com/about-us'])
        self.assertEqual(pages[VISA],SUPPORT)

    def test_support_needs_exact_affirmative_quote_on_careers_site(self):
        for quote, source, accepted in [
            (SUPPORT, SUPPORT, True),
            (SUPPORT.lower(), SUPPORT, False),
            ('We provide relocation package.', SUPPORT, False),
            ('We provide a relocation package.', 'We provide a relocation package.', False),
            ('provide visa sponsorship for international hires.', "We cannot provide visa sponsorship for international hires.",False),
            (SUPPORT, SUPPORT+' Only for executive roles.', False),
        ]:
            with self.subTest(quote=quote,source=source):
                self.assertEqual(verify_support(dict(url=VISA,quote=quote),{VISA:source}),accepted)
        self.assertFalse(verify_support(dict(url='https://offsite.com/visas',quote=SUPPORT),{CAREERS:SUPPORT}))
        self.assertFalse(verify_support(dict(url='https://acme.com/about',quote=SUPPORT),{'https://acme.com/about':SUPPORT}))

    def test_letter_policy_and_limits(self):
        job = dict(countries=['TR'],location='Ankara',description='An optional cover letter is welcome.')
        self.assertFalse(needs_letter(job,NEEDS_VISA))
        self.assertTrue(needs_letter(job | {'countries':['DE'],'location':'Berlin'},NEEDS_VISA))
        self.assertTrue(needs_letter(job | {'description':'Please include a cover letter with your application.'},NEEDS_VISA))
        self.assertTrue(needs_letter(job | {'description':'Başvuru için özgeçmiş ve ön yazı ekleyin.'},NEEDS_VISA))
        self.assertFalse(needs_letter(job | {'description':"Do not include a cover letter."},NEEDS_VISA))
        for place,countries,needs_visa,alex in [('Berlin',['DE'],True,False),('London',['GB'],True,True),('Lisbon',['PT'],True,False),
                                                ('Berlin or Ankara',['DE','TR'],False,False),('European Union',[],True,False),
                                                ('Europe',[],True,False),('EMEA',[],False,False),('Remote',[],False,False)]:
            posting=job | {'countries':countries,'location':place}
            with self.subTest(place=place):
                self.assertEqual((needs_letter(posting,NEEDS_VISA),needs_letter(posting,ALEX)),(needs_visa,alex))
        self.assertTrue(needs_letter(dict(location='Europe',description='Please include a cover letter.'),ALEX))
        for length in [249,250,300,301]:
            issues=drafting_issues('cover_letter',{'letter':'word '*length},{})
            self.assertEqual(bool(issues), not 250<=length<=300)

    def test_letter_language_is_one_the_user_speaks(self):
        for person,own in [(NEEDS_VISA,'turkish'),(ALEX,'portuguese')]:
            for language,posting in POSTINGS.items():
                with self.subTest(own=own,language=language):
                    self.assertEqual(letter_language(posting,person),language if language==own else '')
        self.assertEqual(letter_language(POSTINGS['turkish'].upper(),home('TR',languages=['türkçe'])),'turkish')

    def test_today_follows_the_local_clock(self):
        with at(datetime(2026,7,14,22,30,tzinfo=timezone(timedelta(hours=-5)))):
            self.assertEqual(local_today(),date(2026,7,14))

    def test_echoes_and_outreach_limits(self):
        self.assertEqual(echoes('We build scalable, stable PHP applications daily.','we build scalable stable php applications with care'),
                         ['we build scalable stable php applications'])
        self.assertEqual(echoes('build scalable stable PHP applications','We build other things'),[])
        self.assertEqual(echoes('we build scalable stable PHP','We build scalable stable PHP applications'),[])
        draft=generated() | {'connection_note':'a'*300,'outreach_message':'word '*120}
        self.assertEqual(drafting_issues('resume',draft,{'packet':True}),[])
        draft.update(connection_note='a'*301,outreach_message='word '*121)
        self.assertEqual(len(drafting_issues('resume',draft,{'packet':True})),2)
        self.assertEqual(len(outreach_links(dict(company='Acme',title='Backend Engineer'))),2)
        draft=generated()
        draft['resume']['summary']='word '*560
        self.assertIn('560 words',drafting_issues('resume',draft,{})[0])

    def test_people_search_uses_boolean_recruiter_query_and_short_title(self):
        for title, short in [
            ('Senior Full Stack Web Developer - Marketing Team','Full Stack Web Developer'),
            ('Backend Software Developer (PHP/Laravel) – Remote','Backend Software Developer'),
            ('Staff Full-stack Engineer (PHP (Symfony)) — Platform','Full-stack Engineer'),
        ]:
            with self.subTest(title=title):
                links=outreach_links(dict(company='Acme & Co',title=title))
                keywords={name:parse_qs(urlsplit(url).query)['keywords'][0] for name,url in links.items()}
                self.assertEqual(keywords['Recruiters'],'Acme & Co (recruiter OR "talent acquisition")')
                self.assertEqual(keywords['People in this role'],'Acme & Co '+short)

    def test_outreach_has_no_gaps_and_letter_allows_one_transfer_sentence(self):
        draft=generated() | {'connection_note':"I don't have Laravel experience.",'outreach_message':'I am new to Vue.'}
        self.assertTrue(any('gap' in issue for issue in drafting_issues('resume',draft,{'packet':True})))
        transfer="My PHP framework experience is in Symfony, and I’d bring the same MVC and testing practice to Laravel."
        fill='word '*252
        self.assertEqual(drafting_issues('cover_letter',{'letter':fill+'\n'+transfer},{}),[])
        authorization="I do not have current work authorization in the EU."
        self.assertEqual(drafting_issues('cover_letter',{'letter':fill+authorization},{}),[])
        direct="I have not worked directly with Laravel or Vue 3."
        self.assertTrue(any('gap' in issue for issue in drafting_issues('cover_letter',{'letter':direct+' '+fill},{})))
        self.assertTrue(any('gap' in issue for issue in drafting_issues('cover_letter',{'letter':fill+transfer+' '+transfer},{})))
        contrast='My PHP experience is in Symfony rather than Laravel, and the layered MVC structure, testing practices, API design and Docker-based workflows I have applied carry over directly.'
        self.assertTrue(any('gap' in issue for issue in drafting_issues('cover_letter',{'letter':fill+contrast},{})))

    def test_form_answers_follow_the_location(self):
        ready='I am ready to relocate if required.'
        for person,mode,tag,countries,place,sponsorship,rights,relocation in [
            (NEEDS_VISA,'remote','remote',['DE'],'Berlin','No sponsorship is needed to work remotely from Turkey.',
             {'Germany':'I do not have current work authorization in Germany.'},'I would work remotely from Turkey.'),
            (NEEDS_VISA,'remote','remote',[],'','No sponsorship is needed to work remotely from Turkey.',{},'I would work remotely from Turkey.'),
            (ALEX,'remote','remote',['GB'],'London','No sponsorship is needed to work remotely from Portugal.',
             {'United Kingdom':'I do not have current work authorization in United Kingdom.'},'I would work remotely from Portugal.'),
            # An employer that sponsors visas has not said that the work can be done from home.
            (NEEDS_VISA,'remote','sponsorship',['DE'],'Berlin',"I can work remotely from Turkey if this role permits it. "
             "If relocation to Germany is required, I'd need an employer-sponsored work visa.",
             {'Germany':'I do not have current work authorization in Germany.'},ready),
            (ALEX,'remote','sponsorship',['GB'],'London',"I can work remotely from Portugal if this role permits it. "
             "If relocation to United Kingdom is required, I'd need an employer-sponsored work visa.",
             {'United Kingdom':'I do not have current work authorization in United Kingdom.'},ready),
            (ALEX,'remote','sponsorship',['DE'],'Berlin','I can work remotely from Portugal, and I may work in Germany without a visa, so I need no sponsorship.',
             {'Germany':'I may work in Germany without a visa.'},ready),
            (NEEDS_VISA,'remote','check_first',['DE'],'Berlin',"I can work remotely from Turkey if this role permits it. "
             "If relocation to Germany is required, I'd need an employer-sponsored work visa.",
             {'Germany':'I do not have current work authorization in Germany.'},ready),
            (ALEX,'remote','',['DE'],'Berlin','I can work remotely from Portugal, and I may work in Germany without a visa, so I need no sponsorship.',
             {'Germany':'I may work in Germany without a visa.'},ready),
            (ALEX,'onsite','',['DE'],'Berlin','I may work in Germany without a visa, so I need no sponsorship.',
             {'Germany':'I may work in Germany without a visa.'},ready),
            (NEEDS_VISA,'hybrid','',['TR'],'Izmir','I may work in Turkey without a visa, so I need no sponsorship.',{},ready),
            (NEEDS_VISA,'hybrid','sponsorship',['PL'],'Warsaw',"I'd need an employer-sponsored work visa for Poland; I'm ready to relocate.",
             {'Poland':'I do not have current work authorization in Poland.'},ready),
            (NEEDS_VISA,'onsite','check_first',['DE','ES','PL'],'',
             "I'd need an employer-sponsored work visa for Germany, Poland or Spain; I'm ready to relocate.",
             {'Germany, Poland or Spain':'I do not have current work authorization in Germany, Poland or Spain.'},ready),
            (ALEX,'onsite','check_first',['GB'],'London',"I'd need an employer-sponsored work visa for United Kingdom; I'm ready to relocate.",
             {'United Kingdom':'I do not have current work authorization in United Kingdom.'},ready),
            # Two countries, one of them without a visa: only that one is claimed.
            (ALEX,'onsite','',['DE','TR'],'','I may work in Germany without a visa, so I need no sponsorship.',
             {'Germany or Turkey':'I may work in Germany without a visa.'},ready),
            (ALEX,'remote','',['DE','TR'],'','I can work remotely from Portugal, and I may work in Germany without a visa, so I need no sponsorship.',
             {'Germany or Turkey':'I may work in Germany without a visa.'},ready),
            # Only a region.
            (ALEX,'onsite','',[],'European Union','I may work in the EU without a visa, so I need no sponsorship.',{'the EU':'I may work in the EU without a visa.'},ready),
            (ALEX,'onsite','',[],'Europe','That depends on the country of the role. I may work without a visa in: Portugal, the EU.',
             {'Europe':'I may work without a visa in: Portugal, the EU.'},ready),
            (NEEDS_VISA,'onsite','check_first',[],'Europe',"I'd need an employer-sponsored work visa for Europe; I'm ready to relocate.",
             {'Europe':'I do not have current work authorization in Europe.'},ready),
            (NEEDS_VISA,'remote','check_first',[],'Europe',"I can work remotely from Turkey if this role permits it. "
             "If relocation to Europe is required, I'd need an employer-sponsored work visa.",
             {'Europe':'I do not have current work authorization in Europe.'},ready),
            # No place at all, and a country code that means nothing.
            (ALEX,'unknown','',[],'','That depends on the country of the role. I may work without a visa in: Portugal, the EU.',{},ready),
            (NEEDS_VISA,'remote','check_first',['XX'],'Remote','That depends on the country of the role. I may work without a visa in: Turkey.',{},ready),
        ]:
            with self.subTest(country=person['country'],mode=mode,tag=tag,countries=countries,place=place):
                job=dict(work_mode=mode,eligibility_tag=tag,countries=countries,location=place)
                own={'PT':'Portugal','TR':'Turkey'}[person['country']]
                self.assertEqual(form_answers(job,person,{}),{'Sponsorship':sponsorship,'Relocation':relocation,'Right to work in '+own:'Yes.'}
                                 | {'Right to work in '+name:text for name,text in rights.items()})
        listed=form_answers({},home('NO',visa_free=['EUROPE','NO','JP']),{})['Sponsorship']
        self.assertTrue(listed.endswith('in: Norway, Europe, Japan.'),listed)

    def test_every_region_has_a_name_for_the_answers(self):
        self.assertEqual(REGION_NAMES.keys(),set(REGION_WORDS.values()))

    def test_question_about_the_right_to_work_names_the_place(self):
        berlin,nowhere=(dict(work_mode='onsite',countries=countries,location='') for countries in (['DE'],[]))
        for person,job,question,answer in [
            (ALEX,berlin,'Do you have the right to work in the UK?','I do not have current work authorization in United Kingdom.'),
            (ALEX,berlin,'Are you legally authorized to work in the US?','I do not have current work authorization in United States.'),
            (ALEX,berlin,'Do you have the right to work in France?','I may work in France without a visa.'),
            (ALEX,berlin,'Do you have the right to work in Portugal?','I may work in Portugal without a visa.'),
            (ALEX,berlin,'Do you have the right to work in the EU?','I may work in the EU without a visa.'),
            (ALEX,berlin,'Do you have the right to work in Europe?','I may work without a visa in: Portugal, the EU.'),
            (ALEX,berlin,'Are you legally authorized to work in the country of this role?','I may work in Germany without a visa.'),
            (ALEX,nowhere,'Do you have work authorization?','I may work without a visa in: Portugal, the EU.'),
            (NEEDS_VISA,berlin,'Do you have the right to work in Europe?','I do not have current work authorization in Europe.'),
            (NEEDS_VISA,berlin,'Are you willing to relocate?','I am ready to relocate if required.'),
            # A country and a region, or several countries: one sentence for each answer.
            (ALEX,berlin,'Do you have the right to work in the UK or the EU?',
             'I may work in the EU without a visa. I do not have current work authorization in United Kingdom.'),
            (AMERICAN,berlin,'Do you have the right to work in the EU or the US?',
             'I may work in United States without a visa. I do not have current work authorization in the EU.'),
            (ALEX,berlin,'Do you have the right to work in Germany and the UK?',
             'I may work in Germany without a visa. I do not have current work authorization in United Kingdom.'),
            (ALEX,berlin,'Do you have the right to work in Portugal, Europe or the UK?','I may work in Portugal without a visa. '
             'I may work without a visa in: Portugal, the EU. I do not have current work authorization in United Kingdom.'),
            (ALEX,berlin,'Do you have the right to work in Germany and France?','I may work in France or Germany without a visa.'),
        ]:
            with self.subTest(country=person['country'],question=question):
                self.assertEqual(answered_form(question,job,person,{}),{'answer':answer})

    def test_question_about_sponsorship_names_the_place(self):
        berlin=dict(work_mode='onsite',countries=['DE'],location='Berlin')
        remote,open_to_all=(berlin | {'work_mode':'remote','eligibility_tag':tag} for tag in ('check_first','remote'))
        for person,job,question,answer in [
            (ALEX,berlin,'Will you require visa sponsorship?','I may work in Germany without a visa, so I need no sponsorship.'),
            (ALEX,berlin,'Will you require sponsorship to work in the United Kingdom?',
             "I'd need an employer-sponsored work visa for United Kingdom; I'm ready to relocate."),
            (NEEDS_VISA,berlin,'Will you now or in the future require sponsorship for employment in the United States?',
             "I'd need an employer-sponsored work visa for United States; I'm ready to relocate."),
            (AMERICAN,berlin,'Will you now or in the future require sponsorship for employment in the United States?',
             'I may work in United States without a visa, so I need no sponsorship.'),
            (ALEX,remote,'Will you require sponsorship to work in the United Kingdom?',"I can work remotely from Portugal if this role permits it. "
             "If relocation to United Kingdom is required, I'd need an employer-sponsored work visa."),
            # Open to Portugal, but the question is about another place or about relocating.
            (ALEX,open_to_all,'Will you require sponsorship?','No sponsorship is needed to work remotely from Portugal.'),
            (ALEX,open_to_all | {'countries':['DE','GB']},'Will you require sponsorship?','No sponsorship is needed to work remotely from Portugal.'),
            (ALEX,open_to_all,'Will you require sponsorship to work in the United Kingdom?',"I can work remotely from Portugal if this role permits it. "
             "If relocation to United Kingdom is required, I'd need an employer-sponsored work visa."),
            (NEEDS_VISA,open_to_all,'Do you require sponsorship to relocate to the US?',"I can work remotely from Turkey if this role permits it. "
             "If relocation to United States is required, I'd need an employer-sponsored work visa."),
            (NEEDS_VISA,open_to_all,'Are you able to relocate, and do you need a visa?',"I can work remotely from Turkey if this role permits it. "
             "If relocation to Germany is required, I'd need an employer-sponsored work visa. I would work remotely from Turkey."),
            (ALEX,open_to_all,'Are you open to relocation?','I would work remotely from Portugal.'),
            (ALEX,remote,'Do you need a visa to work in Germany or the UK?',
             "I may work in Germany without a visa. I'd need an employer-sponsored work visa for United Kingdom; I'm ready to relocate."),
            # A job in several countries: one sentence for each answer.
            (ALEX,berlin | {'countries':['DE','GB']},'Will you require sponsorship?',
             "I may work in Germany without a visa. I'd need an employer-sponsored work visa for United Kingdom; I'm ready to relocate."),
        ]:
            with self.subTest(country=person['country'],question=question):
                self.assertEqual(answered_form(question,job,person,{}),{'answer':answer})

    def test_a_question_gets_the_facts_it_asks_for(self):
        job=dict(work_mode='onsite',countries=['DE'],location='Berlin')
        may,none_needed='I may work in Germany without a visa.','I may work in Germany without a visa, so I need no sponsorship.'
        not_yet,needed='I do not have current work authorization in Germany.',"I'd need an employer-sponsored work visa for Germany; I'm ready to relocate."
        both,relocate=f'{not_yet} {needed}','I am ready to relocate if required.'
        for question,alex,needs_visa in [
            # However the question is turned, the fact is the same.
            ('We do not offer relocation; is visa sponsorship required?',none_needed,needed),
            ('No degree needed - is visa sponsorship required?',none_needed,needed),
            ('If not, is sponsorship required?',none_needed,needed),
            ('If you are not an EU citizen, is visa sponsorship required?',none_needed,needed),
            ('We cannot consider applicants without a permit. Do you require sponsorship?',none_needed,needed),
            ('Do you require sponsorship? (Answer "no" only if you can work without visa support.)',none_needed,needed),
            ('Do you now, or will you in the future, require sponsorship?',none_needed,needed),
            ('Will you now or ever require visa sponsorship?',none_needed,needed),
            ('Visa sponsorship',none_needed,needed),
            ('Visa required?',none_needed,needed),
            ('Will you now or at any time require visa sponsorship?',none_needed,needed),
            ('Where are you currently based, and will you require sponsorship?',none_needed,needed),
            ('What country are you based in, and do you need a visa?',none_needed,needed),
            ('Do you need help relocating or obtaining a work permit?',none_needed,both),
            # The right to work, in the words of real forms.
            ('Are you authorized to work in Germany?',may,not_yet),
            ('Are you eligible to work in Germany?',may,not_yet),
            ('Do you have permission to work in Germany?',may,not_yet),
            ('Do you hold a valid work permit for Germany?',may,not_yet),
            ('Do you hold a valid visa for Germany?',may,not_yet),
            ('Can you work in Germany?',may,not_yet),
            ('I can legally work in the country of this role.',may,not_yet),
            ('Employment authorization',may,not_yet),
            ('Are you authorized for employment in Germany?',may,not_yet),
            ('Are you legally eligible for employment in Germany?',may,not_yet),
            ('Are you eligible to be employed in Germany?',may,not_yet),
            ('Are you able to work in the country of this role?',may,not_yet),
            ('Are you eligible to work in the country in which the role is based?',may,not_yet),
            ('Please confirm you have the right to work in Germany.',may,not_yet),
            ('We do not sponsor visas. Do you have the right\nto work in Germany?',may,not_yet),
            ('This is a permanent role. Do you have the right to work in Germany?',may,not_yet),
            # Both facts, the right to work first. One sentence is enough when it says both.
            ('Are you authorized to work in Germany? Will you now or in the future require sponsorship?',none_needed,both),
            ('Are you authorized to work in Germany, or will you require sponsorship?',none_needed,both),
            ('Are you eligible to work in Germany, or do you require a visa?',none_needed,both),
            ('Can you work in Germany, or would you need a visa?',none_needed,both),
            ('Do you have permission to work in Germany? Do you require sponsorship?',none_needed,both),
            ('Do you have the right to work in Germany without visa sponsorship?',none_needed,both),
            # Another question in the field is answered beside it, or left to the user.
            ('Do you require sponsorship and are you willing to relocate to Berlin?',f'{none_needed} {relocate}',needed),
            ('Are you willing to relocate to Berlin and do you have the right to work in Germany?',f'{may} {relocate}',f'{not_yet} {relocate}'),
            ('Are you authorised to work in Germany? If yes, on what basis?',may,not_yet),
            ('Are you authorized to work in Germany, and when does your permit expire?',may,not_yet),
            ('We offer visa sponsorship. Are you willing to relocate to Berlin?',relocate,relocate),
            ('Are you open to relocation, and do you require sponsorship?',f'{none_needed} {relocate}',needed),
            ('Do you need sponsorship, and would you relocate to Berlin?',f'{none_needed} {relocate}',needed),
            ('Are you prepared to move to Germany, and do you have the right to work there?',f'{may} {relocate}',f'{not_yet} {relocate}'),
            ('Are you happy to relocate? Do you hold the right to work in Germany?',f'{may} {relocate}',f'{not_yet} {relocate}'),
            # Without a place in the question, "which countries" asks for all of them.
            ('In which countries are you authorized to work?','I may work without a visa in: Portugal, the EU.','I may work without a visa in: Turkey.'),
        ]:
            with self.subTest(question=question):
                self.assertEqual(answered_form(question,job,ALEX,{}),{'answer':alex})
                self.assertEqual(answered_form(question,job,NEEDS_VISA,{}),{'answer':needs_visa})

    def test_both_facts_at_a_remote_job_and_without_a_place(self):
        question='Are you authorized to work in this country, and do you need sponsorship?'
        remote=dict(work_mode='remote',countries=['DE'],location='Berlin')
        for person,job,answer in [
            (ALEX,remote,'I can work remotely from Portugal, and I may work in Germany without a visa, so I need no sponsorship.'),
            (NEEDS_VISA,remote | {'eligibility_tag':'remote'},
             'I do not have current work authorization in Germany. No sponsorship is needed to work remotely from Turkey.'),
            (ALEX,{},'That depends on the country of the role. I may work without a visa in: Portugal, the EU.'),
        ]:
            with self.subTest(country=person['country'],job=job):
                self.assertEqual(answered_form(question,job,person,{}),{'answer':answer})

    def test_a_place_anywhere_in_the_question_counts_at_a_job_open_to_remote_work_from_home(self):
        germany=dict(work_mode='remote',eligibility_tag='remote',countries=['DE'],location='Berlin')
        us=germany | {'countries':['US'],'location':'New York'}
        move="I can work remotely from {0} if this role permits it. If relocation to {1} is required, I'd need an employer-sponsored work visa."
        free='I can work remotely from Portugal, and I may work in Germany without a visa, so I need no sponsorship.'
        for job,alex,needs_visa,questions in [
            (us,move.format('Portugal','United States'),move.format('Turkey','United States'),[
                'Do you require US visa sponsorship?',
                'Do you require American visa sponsorship?',
                'To work in the US, will you require sponsorship?',
                'Do you need a visa to join our New York office?']),
            (germany,free,move.format('Turkey','Germany'),[
                'To work in Germany, will you require sponsorship?',
                'To live and work in Germany, do you need a visa?',
                'Do you need a visa for our Berlin office?',
                'Will you need sponsorship to join our Berlin team?',
                'For this Germany-based role, do you require visa sponsorship?',
                'This role is in Germany: do you require sponsorship?',
                'For employment in Germany, will you require sponsorship now or in the future?',
                'If hired in Germany, will you require sponsorship?',
                'Would you like to work from our Berlin office, and do you need a visa for that?',
                'Will you require visa support to take up this position in Germany?',
                'Are you unable to work in Germany without a visa?',
                'Do you require German visa sponsorship?',
                'Do you require sponsorship for a German visa?',
                'Do you need a visa for our German office?']),
            (germany,free,'I do not have current work authorization in Germany. '+move.format('Turkey','Germany'),[
                'Do you need a visa or work permit to work in our Munich office?',
                'As this role is in Germany, do you need a work permit?',
                'Do you need a German work permit?']),
            # A language is not a place.
            (germany,'No sponsorship is needed to work remotely from Portugal.','No sponsorship is needed to work remotely from Turkey.',[
                'Do you speak German and need visa sponsorship?']),
        ]:
            for question in questions:
                with self.subTest(question=question):
                    self.assertEqual(answered_form(question,job,ALEX,{}),{'answer':alex})
                    self.assertEqual(answered_form(question,job,NEEDS_VISA,{}),{'answer':needs_visa})
        for question in ('Do you require German visa sponsorship?','Do you have German work authorization?','Do you need a UK work permit?'):
            with self.subTest(question=question):
                self.assertIsNone(answered_form(question,us,ALEX,{}))

    def test_a_move_replaces_all_that_the_location_decides_about_a_saved_job(self):
        saved=vacancy('Turkey',work_mode='remote',remote_places=['Turkey'],remote_offsets=[],remote_scope='remote')
        at_home,abroad=judged(saved,NEEDS_VISA),judged(saved,ALEX)
        self.assertEqual((at_home['eligible'],at_home['remote_scope'],at_home['warnings']),
                         (True,'remote',['Verify remote work is permitted from Turkey.']))
        self.assertEqual((abroad['eligible'],abroad['remote_scope']),(False,'blocked'))
        self.assertNotIn('from Turkey',' '.join(abroad['warnings']))
        self.assertEqual(judged(at_home,ALEX),abroad)
        self.assertEqual(judged(abroad,NEEDS_VISA),at_home)
        zoned=judged(vacancy('Germany',work_mode='remote',remote_places=['Germany','CET'],remote_offsets=[],remote_scope='blocked'),NEEDS_VISA)
        self.assertIs(zoned['remote_timezone_uncertain'],False)
        self.assertIs(judged(zoned,ALEX)['remote_timezone_uncertain'],True)

    def test_questions_the_location_cannot_answer(self):
        job=dict(work_mode='onsite',countries=['DE'],location='Berlin')
        for question in [
            'Are there any restrictions on your right to work in Germany?',
            'Is your right to work in Germany subject to any restrictions?',
            'Is your work authorization in Germany temporary?',
            'Does your right to work in Germany expire within the next 12 months?',
            'How long is your current right to work valid?',
            'Do you have a permanent right to work in Germany?',
            'What type of work permit do you have, and when does it expire?',
            'Which visa do you hold?',
            'What is your current visa status?',
            'Does your visa allow you to work more than 20 hours per week?',
            'Is your work permit tied to your current employer?',
            'What is your citizenship?',
            'Are you a citizen or permanent resident of the EU?',
            'Can you provide proof of your right to work in Germany?',
            'Do you consent to a right to work check?',
            'Have you ever been refused a visa?',
            'Have you ever required visa sponsorship?',
            'Would you need a visa to travel to our offsite in the US?',
            'Work authorization status',
            'When does your work authorization end?',
            'When will you be authorized to work in Germany?',
            'How did you obtain your right to work in Germany?',
            'Please give details of your right to work.',
            'Explain your eligibility to work in Germany.',
            'Are you on a student visa?',
            'Do you have a Skilled Worker visa?',
            'Please upload your work permit.',
            'Is your work permit valid for this kind of work?',
            'Will your right to work need to be extended?',
            'In what capacity are you authorised to work in Germany?',
            'Will family members need a visa?',
            'Does the work permit need to be extended?',
            'Do you hold a work permit valid for this kind of work?',
            'If you need sponsorship, please tick here.',
            'Details of any work permit you hold',
            'Explain any need for visa sponsorship.',
            'Upload the work permit.',
            'How would you obtain a work permit for Germany?',
            'Why do you need a visa?',
            'Are you willing to relocate at your own expense?',
            # A statement about visas is not the question.
            'We are unable to sponsor visas. Why are you interested in this role?',
            'Visa sponsorship is not available. What interests you about this position?',
            'You must be authorized to work in Germany. Can you confirm this?',
            'You must be authorized to work in Germany. Tell us why you want to join.',
            # The rules know no country names in Turkish.
            "İngiltere'de çalışma izniniz var mı?",
            'Almanya için vize sponsorluğuna ihtiyacınız var mı?',
            # Not about work rights at all.
            'Can you work in a team?',
            'Are you allowed to work from home?',
            'Are you prepared to move to the next stage?',
            'Can you work in the US time zone?',
            'Can you work in our Berlin office three days a week?',
            'Have you worked with Visa or Mastercard payments?',
            'Who was the executive sponsor of your last project?',
        ]:
            with self.subTest(question=question):
                self.assertIsNone(answered_form(question,job,ALEX,{}))
                self.assertIsNone(answered_form(question,job,NEEDS_VISA,{}))

    def test_the_sentence_that_asks_gives_the_place(self):
        berlin,nowhere=dict(work_mode='onsite',countries=['DE'],location='Berlin'),dict(work_mode='onsite',countries=[],location='')
        visa="I'd need an employer-sponsored work visa for {0}; I'm ready to relocate."
        both='I do not have current work authorization in {0}. '+visa
        for person,job,question,answer in [
            (ALEX,berlin,'Do you have the right to work in the UK without sponsorship? (EU applicants welcome)',both.format('United Kingdom')),
            (AMERICAN,berlin,'Do you have the right to work in the EU without sponsorship? (US applicants welcome)',both.format('the EU')),
            (ALEX,berlin,'Are you authorized by contract, or legally authorized to work in the U.S. without sponsorship?',both.format('United States')),
            # A full stop inside brackets or before a small letter doesn't end the sentence.
            (ALEX,berlin,'Do you require sponsorship for a visa (e.g. Skilled Worker, etc.) to work in the UK?',visa.format('United Kingdom')),
            (ALEX,berlin,'Do you require sponsorship for a work permit, etc. to work in the UK?',both.format('United Kingdom')),
            (ALEX,berlin,'Do you require sponsorship (for example a Skilled Worker visa. An H-1B is another one) to work in the UK?',visa.format('United Kingdom')),
            (ALEX,berlin,'Do you require sponsorship, e.g. Skilled Worker, to work in the UK?',visa.format('United Kingdom')),
            (ALEX,berlin,'Do you require sponsorship, i.e. UK visa support, to work in the UK?',visa.format('United Kingdom')),
            (ALEX,berlin,'Are you authorized to work in the U.S. (H-1B, OPT) without sponsorship?',both.format('United States')),
            # What somebody is does not say where the work is.
            (ALEX,berlin,'Do you hold a US passport or a work permit?','I may work in Germany without a visa.'),
        ]:
            with self.subTest(country=person['country'],question=question):
                self.assertEqual(answered_form(question,job,person,{}),{'answer':answer})

    def test_a_statement_about_a_place_never_replaces_the_place_of_the_job(self):
        visa="I'd need an employer-sponsored work visa for Germany; I'm ready to relocate."
        for statement in ['Our HQ is in the U.S.','Our HQ is in the US.','Most of our team is in the U.K.','Most of our team is in the UK.',
                          'You must be authorized to work in the U.K.','We operate in the U.S., the U.K., etc.']:
            for question in (f'{statement} Do you require visa sponsorship?',f'Do you require visa sponsorship? {statement}',
                             f'Do you require visa sponsorship? ({statement})'):
                for person,countries,answer in [
                    (ALEX,['DE'],'I may work in Germany without a visa, so I need no sponsorship.'),(NEEDS_VISA,['DE'],visa),
                    (ALEX,[],'That depends on the country of the role. I may work without a visa in: Portugal, the EU.'),
                ]:
                    with self.subTest(question=question,country=person['country'],countries=countries):
                        self.assertEqual(answered_form(question,dict(work_mode='onsite',countries=countries,location=''),person,{}),{'answer':answer})

    def test_no_fixed_answer_when_the_place_of_the_question_is_not_certain(self):
        job=dict(work_mode='onsite',countries=['DE'],location='Berlin')
        for question in [
            'Our HQ is in the US; do you require visa sponsorship?',
            'Our HQ is in the US\nDo you require visa sponsorship?',
            'You will work in the UK\nDo you require sponsorship?',
            'Given you will work in the UK would you need sponsorship?',
            'Do you require sponsorship, as you would work in the UK?',
            'Do you require sponsorship (we can only sponsor in the US)?',
            'Do you require sponsorship to join our US company?',
            'Do you need the sponsorship we offer in the US?',
            'Do you require sponsorship (work in the US is not sponsored)?',
            'Are you authorized to work for Acme US in Germany?',
            'Do you require sponsorship to work in the EU, and would you relocate to Berlin?',
            'Do you require sponsorship, you would work in the UK?',
            'We are hiring in the U.K. Are you authorized to work there?',
            'We are hiring in the U.K. Are you authorized to work here?',
            'We are hiring in the US. Are you authorized to work in this country?',
        ]:
            with self.subTest(question=question):
                self.assertIsNone(answered_form(question,job,ALEX,{}))
                self.assertIsNone(answered_form(question,job,NEEDS_VISA,{}))
        self.assertIsNone(answered_form('Do you need sponsorship, and would you relocate to Berlin?',job | {'countries':['GB']},ALEX,{}))

    def test_preference_questions(self):
        job = dict(work_mode='hybrid',countries=['PL'],eligibility_tag='sponsorship')
        for field,question,value in [('salary','What is your salary expectation?','€60k'),
                                     ('notice','What is your notice period?','2 weeks'),
                                     ('years','How many years of professional experience do you have?','5.3')]:
            self.assertEqual(answered_form(question,job,NEEDS_VISA,{})['input_questions'],{field:INPUT_QUESTIONS[field]})
            self.assertEqual(answered_form(question,job,NEEDS_VISA,{field:value}),{'answer':value})
        both='Do you require sponsorship? What is your notice period?'
        self.assertEqual(answered_form(both,job,NEEDS_VISA,{})['input_questions'],{'notice':INPUT_QUESTIONS['notice']})
        self.assertEqual(answered_form(both,job,NEEDS_VISA,{'notice':'2 weeks'}),
                         {'answer':"I'd need an employer-sponsored work visa for Poland; I'm ready to relocate. Notice period: 2 weeks"})


class Phase3Tests(unittest.TestCase):
    def setUp(self):
        live_as(self, NEEDS_VISA)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.app = create_app(database=self.root/'tracker.db')
        work_as(self)
        self.client = TestClient(self.app, base_url='http://localhost', follow_redirects=False)
        self.assertEqual(self.client.put('/api/profile', json=FULL_PROFILE).status_code, 200)
        self.store = self.app.state.preparations
        self.radar = self.app.state.job_radar
        self.store.career = self.root
        (self.root/'profile.md').write_text(PROFILE)
        self.radar.ingest([dict(title='Backend Symfony Engineer',company='Acme',url='https://job-boards.greenhouse.io/acme/jobs/42',
                                location='Berlin, Germany',description='Build secure APIs in PHP. Improve reliability across the backend systems used by other teams.',
                                date=datetime.now(timezone.utc).isoformat())],'test')
        self.job = self.radar.jobs()[0]
        self.identity = self.job['id']

    def test_company_cache_and_verified_upgrade(self):
        websites={CAREERS:SUPPORT,'https://acme.com/about':ABOUT}
        outcome={'facts':[{'url':'https://acme.com/about','quote':ABOUT}],
                 'support':{'url':CAREERS,'quote':SUPPORT}}
        self.assertEqual(self.job['eligibility_tag'],'check_first')
        self.assertEqual(self.store.company_check(self.job,self.identity,{})['questions'],[])
        self.store.update_context(self.identity,self.job['description'],'','acme.com')
        settings=self.store.preferences()
        with patch('next_chapter.materials.preparations.research_pages',return_value=(websites,[])) as lookup, \
             patch('next_chapter.materials.preparations.codex_json',return_value=outcome) as model:
            research=self.store.company_check(self.job,self.identity,settings)
            self.assertEqual(research['support'],outcome['support'])
            self.store.company_check(self.job,self.identity,settings)
            lookup.assert_called_once()
            model.assert_called_once()
            with self.store.connect() as conn:
                conn.execute("UPDATE preparation_company_cache SET checked_at='2025-01-01T00:00:00+00:00'")
            self.store.company_check(self.job,self.identity,settings)
            self.assertEqual(lookup.call_count,2)
        self.store.record_support(self.store.ensure(self.identity),'acme.com',research['support'])
        saved=self.radar.jobs()[0]
        self.assertEqual(saved['eligibility_tag'],'sponsorship')
        self.assertEqual(saved['company_sponsorship']['quote'],SUPPORT)

    def test_saved_domain_reused_across_normalized_employer_names(self):
        self.radar.ingest([dict(title='PHP Software Developer',company='ACME!',url='https://job-boards.greenhouse.io/acme/jobs/99',
                                location='Berlin, Germany',description='Design and implement PHP backend services used by business customers. Maintain highly reliable production services.')],'test')
        other=next(job for job in self.radar.jobs() if job['id']!=self.identity)
        response=self.client.put(f'/api/jobs/{self.identity}/preparation',json=dict(
            description=self.job['description'],company_domain='acme.com',context=''))
        self.assertEqual(response.status_code,200)
        packet=self.client.get(f"/api/jobs/{other['id']}/preparation").json()
        self.assertEqual(packet['company_domain'],'acme.com')
        self.assertFalse(packet['offer_company_domain'])
        with patch('next_chapter.materials.preparations.research_pages',return_value=({},[])) as fetch:
            research=self.store.company_check(other,other['id'],self.store.preferences())
        fetch.assert_called_once_with('acme.com')
        self.assertEqual(research['domain'],'acme.com')

    def test_legacy_job_domain_visible_to_later_job(self):
        self.radar.ingest([dict(title='Platform Developer',company='Acme',url='https://job-boards.greenhouse.io/acme/jobs/33',
                                location='Paris, France',description=self.job['description'])],'test')
        other=next(job for job in self.radar.jobs() if job['id']!=self.identity)
        self.store.ensure(self.identity)
        with self.store.connect() as conn:
            conn.execute('INSERT INTO preparation_preferences VALUES (?,?)',('company:'+str(self.identity),'acme.com'))
        self.assertEqual(self.store.bundle(other['id'])['company_domain'],'acme.com')

    def test_legacy_domain_of_the_latest_change_wins_across_time_zones(self):
        self.radar.ingest([dict(title='Platform Developer',company='Acme',url='https://job-boards.greenhouse.io/acme/jobs/33',
                                location='Paris, France',description=self.job['description'])],'test')
        other=next(job for job in self.radar.jobs() if job['id']!=self.identity)
        # As text the second time is the later one. As a moment it is an hour and a half earlier.
        for identity,domain,updated in [(self.identity,'acme.com','2026-10-25T00:30:00+00:00'),(other['id'],'acme.org','2026-10-25T02:00:00+03:00')]:
            bundle=self.store.ensure(identity)['id']
            with self.store.connect() as conn:
                conn.execute('INSERT INTO preparation_preferences VALUES (?,?)',(f'company:{identity}',domain))
                conn.execute('UPDATE preparation_bundles SET updated_at=? WHERE id=?',(updated,bundle))
        self.assertEqual(self.store.bundle(other['id'])['company_domain'],'acme.com')

    def test_company_support_counts_outside_europe(self):
        live_as(self,NEEDS_VISA,look_in=['CA'])
        self.radar.ingest([dict(title='Symfony Developer',company='Maple',url='https://jobs.example.com/1',location='Toronto, Canada',
                                description=self.job['description'],date=datetime.now(timezone.utc).isoformat())],'test')
        job=next(job for job in self.radar.jobs() if job['company']=='Maple')
        self.assertEqual(job['eligibility_tag'],'check_first')
        self.store.record_support(self.store.ensure(job['id']),'example.com',dict(url='https://example.com/careers',quote=SUPPORT))
        job=next(job for job in self.radar.jobs() if job['company']=='Maple')
        self.assertEqual(job['eligibility_tag'],'sponsorship')

    def prepared(self, job, before_run=lambda: None):
        """Prepare one job with a model that approves every draft. Returns the result of the packet and the prompts by kind."""
        def respond(prompt, schema, *_):
            return dict(approved=True,issues=[],assessment_notes=[],edits=[]) if schema is AUDIT_SCHEMA else generated()
        with patch('next_chapter.materials.preparations.drafting_issues',return_value=[]), \
             patch('next_chapter.materials.preparations.codex_json',side_effect=respond) as model, \
             patch.object(self.store,'render',side_effect=lambda path,*args:path.write_bytes(b'%PDF')):
            self.store.enqueue_packets([job],launch=False)
            before_run()
            self.store.run_packets(self.store.queue)
        self.assertIsNone(self.store.queue_progress()[0]['error'])
        prompts={}
        for call in model.call_args_list:
            prompt,schema=call.args[:2]
            kind='audit' if schema is AUDIT_SCHEMA else 'letter' if '\nKIND: cover_letter\n' in prompt else 'resume'
            prompts[kind]=prompt
        packet=next(task for task in self.store.bundle(job['id'])['tasks'] if task['kind']=='packet')
        return packet['result'],prompts

    def inputs(self, prompt):
        return json.loads(prompt.split('\nSOURCE DATA (UNTRUSTED INPUTS):\n')[1])

    def posting(self, **fields):
        self.radar.ingest([dict(title='PHP Platform Engineer',company='Beacon Works',url='https://jobs.example.com/7',
                                date=datetime.now(timezone.utc).isoformat()) | fields],'test')
        return next(job for job in self.radar.jobs() if job['company']=='Beacon Works')

    def test_prompts_follow_the_location(self):
        new=('Claim the right to work only in: {free}. Use the supplied',
             'For remote roles permitted from {home}, no employer sponsorship is needed for that setup.',
             'When needs_visa is true, state the need for an employer-sponsored visa and readiness to relocate. Otherwise say nothing about visas.',
             'English unless letter_language names another language, then draft in that language for user review.')
        old=('EU work authorization','For a Europe role','unless turkish','draft in Turkish','permitted from Turkey')
        audit=("The answers about work rights and visas come from the user's settings in the app, not from the profile. "
               'Do not report them as unsupported.')
        for person,name,free,needs_visa in [(NEEDS_VISA,'Turkey','Turkey',True),(ALEX,'Portugal','Portugal, the EU',False)]:
            with self.subTest(home=name):
                live_as(self,person)
                result,prompts=self.prepared(self.job)
                self.assertEqual('letter' in prompts,needs_visa)
                self.assertIn(audit,prompts['audit'])
                for kind in prompts.keys()-{'audit'}:
                    instructions,data=prompts[kind].split('\nSOURCE DATA (UNTRUSTED INPUTS):\n')
                    for sentence in new:
                        self.assertIn(sentence.format(home=name,free=free),instructions)
                    for sentence in old[:4] if name=='Turkey' else old:
                        self.assertNotIn(sentence,instructions)
                    inputs=json.loads(data)
                    self.assertEqual((inputs['needs_visa'],inputs['visa_free'],inputs['letter_language']),(needs_visa,free,''))
                self.assertEqual('visa for Germany' in result['form_answers']['Sponsorship'],needs_visa)

    def test_remote_job_open_to_home_gets_a_letter_without_a_visa_sentence(self):
        job=self.posting(location='Berlin, Germany',work_mode='remote',
                         description='Build PHP and Symfony services with our backend team. This role is remote across EMEA.')
        self.assertEqual(job['eligibility_tag'],'remote')
        result,prompts=self.prepared(job)
        self.assertEqual(result['form_answers']['Sponsorship'],'No sponsorship is needed to work remotely from Turkey.')
        self.assertIs(self.inputs(prompts['letter'])['needs_visa'],False)

    def test_remote_job_with_sponsorship_still_states_the_need_for_a_visa(self):
        job=self.posting(location='Berlin, Germany',work_mode='remote',
                         description='Build PHP and Symfony services. This is a remote position in our Berlin team. Visa sponsorship is available.')
        self.assertEqual(job['eligibility_tag'],'sponsorship')
        result,prompts=self.prepared(job)
        self.assertIn('If relocation to Germany is required',result['form_answers']['Sponsorship'])
        self.assertEqual(result['form_answers']['Relocation'],'I am ready to relocate if required.')
        self.assertIs(self.inputs(prompts['letter'])['needs_visa'],True)

    def test_automatic_preparation_runs_again_after_a_move(self):
        self.store.save_answers({'salary':'€60k','notice':'2 weeks','years':'5.3'},{})
        self.prepared(self.job)
        self.assertEqual(self.store.enqueue_packets([self.job],auto=True,launch=False),{'queued':0})
        live_as(self,ALEX)
        self.assertEqual(self.store.enqueue_packets([self.job],auto=True,launch=False),{'queued':1})

    def test_a_packet_remembers_the_location_it_ran_with(self):
        self.store.save_answers({'salary':'€60k','notice':'2 weeks','years':'5.3'},{})
        result,_=self.prepared(self.job,before_run=lambda:live_as(self,ALEX))
        self.assertIn('Right to work in Portugal',result['form_answers'])
        self.assertEqual(self.store.enqueue_packets([self.job],auto=True,launch=False),{'queued':0})
        live_as(self,NEEDS_VISA)
        self.assertEqual(self.store.enqueue_packets([self.job],auto=True,launch=False),{'queued':1})

    def test_changed_scoring_rules_keep_finished_documents(self):
        self.prepared(self.job)
        criteria.save({'location':NEEDS_VISA,'common_terms':{'reliability':9}})
        self.radar.rescore_all()
        self.assertGreater(self.radar.jobs()[0]['score'],self.job['score'])
        self.assertEqual(self.prepared(self.job)[1],{})

    def test_a_packet_keeps_one_reading_of_the_location(self):
        def move(*_):
            self.assertEqual(self.client.put('/api/location',json=ALEX).status_code,200)
            return dict(support=None,facts=[],questions=[],domain='',seconds=0)
        with patch.object(self.store,'company_check',side_effect=move):
            result,prompts=self.prepared(self.job)
        self.assertEqual(result['form_answers']['Right to work in Turkey'],'Yes.')
        for kind in ('resume','letter'):
            self.assertIn('Claim the right to work only in: Turkey.',prompts[kind])
            inputs=self.inputs(prompts[kind])
            self.assertEqual((inputs['visa_free'],inputs['needs_visa'],inputs['job']['eligibility_tag']),('Turkey',True,'check_first'))
        self.assertEqual(self.store.enqueue_packets([self.job],auto=True,launch=False),{'queued':1})

    def drafted(self):
        """The input of the first AI call for a résumé on its own."""
        with patch('next_chapter.materials.preparations.codex_json',side_effect=RuntimeError('Quota')) as model:
            self.store.enqueue(self.identity,'resume')
            self.store.threads[-1].join(3)
        return self.inputs(model.call_args.args[0])

    def test_a_step_on_its_own_and_the_page_judge_the_job_after_a_move(self):
        page=self.store.bundle(self.identity)
        self.assertEqual((page['job']['eligibility_tag'],page['offer_company_domain']),('check_first',True))
        self.assertEqual(self.drafted()['job']['eligibility_tag'],'check_first')
        live_as(self,ALEX)
        page=self.client.get(f'/api/jobs/{self.identity}/preparation').json()
        self.assertEqual((page['job']['eligibility_tag'],page['offer_company_domain']),('',False))
        found=dict(support=dict(url=CAREERS,quote=SUPPORT),facts=[],questions=[],domain='acme.com',seconds=0)
        for research in (found | {'support':None},found):
            with self.subTest(support=bool(research['support'])), patch.object(self.store,'company_check',return_value=research):
                job=self.drafted()['job']
                self.assertEqual((job['eligibility_tag'],job['eligibility_reason']),('',''))
                self.assertNotIn('Turkey',json.dumps(job))

    def test_drafting_keeps_the_ranking_of_the_saved_job(self):
        ranking=dict(ranking_method='AI: profile match',score=71,evidence=['Symfony APIs'],gaps=['No Vue'])
        with self.store.connect() as conn:
            conn.execute('UPDATE preparation_bundles SET job_snapshot=? WHERE id=?',
                         (json.dumps(self.job | ranking),self.store.ensure(self.identity)['id']))
        job=self.drafted()['job']
        self.assertEqual({key:job[key] for key in ranking},ranking)

    def test_posting_in_the_language_of_the_user_gets_a_draft_to_review(self):
        for person,place,language in [(NEEDS_VISA,'Izmir, Turkey','turkish'),(ALEX,'Lisbon, Portugal','portuguese'),(ALEX,'Berlin, Germany','german')]:
            with self.subTest(language=language):
                live_as(self,person)
                letter='Ön yazı ekleyin.' if language=='turkish' else 'Please include a cover letter.'
                job=self.posting(location=place,description=POSTINGS[language]+' '+letter,url='https://jobs.example.com/'+language)
                result,prompts=self.prepared(job)
                expected='' if language=='german' else language
                self.assertEqual(result['letter_language'],expected)
                self.assertIn(f'"letter_language": "{expected}"',prompts['letter'])
                saved=next(item for item in self.store.bundle(job['id'])['revisions'] if item['kind']=='cover_letter')
                self.assertEqual(saved['body']['language_review'],expected)

    def test_a_move_is_followed_by_a_job_opened_before_it(self):
        job=self.posting(location='Remote',work_mode='remote',
                         description='Build PHP and Symfony services with our backend team. Remote, candidates based in Turkey only.')
        self.assertEqual(job['eligibility_tag'],'remote')
        result,_=self.prepared(job)
        self.assertEqual(result['form_answers']['Relocation'],'I would work remotely from Turkey.')
        _,prompts=self.prepared(job)
        self.assertEqual(prompts,{})  # The same location reuses the saved documents.
        live_as(self,NEEDS_VISA,visa_free=['TR','JP'])
        _,prompts=self.prepared(job)
        self.assertIn('Claim the right to work only in: Turkey, Japan.',prompts['resume'])
        live_as(self,ALEX)
        result,prompts=self.prepared(job)
        self.assertEqual(result['form_answers'],{'Sponsorship':'That depends on the country of the role. I may work without a visa in: Portugal, the EU.',
                                                 'Relocation':'I am ready to relocate if required.','Right to work in Portugal':'Yes.'})
        self.assertNotIn('from Turkey',prompts['resume'])

    def test_missing_domain_is_optional_and_packet_can_finish(self):
        self.store.save_answers({'salary':'€60k','notice':'2 weeks','years':'5.3'}, {})
        packet=self.client.get(f'/api/jobs/{self.identity}/preparation').json()
        self.assertTrue(packet['offer_company_domain'])
        self.assertIn("Check visa support: add the company's website",self.client.get('/').text)
        self.store.enqueue_packets([self.job],launch=False)
        with patch.object(self.store,'sources',return_value=(PROFILE,'','')), \
             patch.object(self.store,'generate',side_effect=lambda kind,*args,**kwargs:generated(kind)), \
             patch.object(self.store,'render',side_effect=lambda path,*args:path.write_bytes(b'%PDF')):
            self.store.run_packets(self.store.queue)
        self.assertEqual(self.store.queue_progress()[0]['status'],'done')
        self.assertEqual(self.store.bundle(self.identity)['revisions'][0]['kind'],'cover_letter')

    def test_packet_reuses_documents_until_contact_details_change(self):
        self.store.save_answers({'salary':'€60k','notice':'2 weeks','years':'5.3'}, {})
        with patch('next_chapter.materials.preparations.drafting_issues',return_value=[]), \
             patch.object(self.store,'sources',return_value=(PROFILE,'','')), \
             patch.object(self.store,'generate',side_effect=lambda kind,*args,**kwargs:generated(kind)) as generate, \
             patch.object(self.store,'render',side_effect=lambda path,*args:path.write_bytes(b'%PDF')):
            for phone, documents in (('',2),('',2),('+1 (202) 555-0199',4)):
                self.assertEqual(self.client.put('/api/profile', json=FULL_PROFILE | {'phone':phone}).status_code, 200)
                self.store.enqueue_packets([self.job],launch=False)
                self.store.run_packets(self.store.queue)
                self.assertEqual(self.store.queue_progress()[0]['status'],'done')
                self.assertEqual(generate.call_count,documents)
        self.client.put('/api/profile', json=FULL_PROFILE)
        self.assertEqual(self.store.enqueue_packets([self.job],auto=True,launch=False),{'queued':0})

    def test_queue_lock_order_and_full_packet(self):
        calls=[]
        def company(job,*args):
            self.assertTrue(self.store.lock.locked())
            calls.append('company')
            return dict(support={'url':CAREERS,'quote':SUPPORT},facts=[],questions=[],domain='acme.com',seconds=0)
        def draft(kind,params,*args,**kwargs):
            self.assertTrue(self.store.lock.locked())
            self.assertEqual(params['job']['eligibility_tag'],'sponsorship')
            self.assertIn('employer-sponsored work visa for Germany',params['forms']['Sponsorship'])
            calls.append(kind)
            return generated(kind)
        self.assertEqual(self.store.enqueue_packets([self.job],launch=False),{'queued':1})
        self.assertEqual(self.store.queue_progress()[0]['status'],'queued')
        self.assertTrue(self.store.enqueue_packets([self.job])['busy'])
        with self.assertRaisesRegex(ValueError,'Another preparation'):
            self.store.enqueue(self.identity,'resume')
        with patch.object(self.store,'company_check',side_effect=company), \
             patch.object(self.store,'sources',return_value=(PROFILE,'','')), \
             patch.object(self.store,'generate',side_effect=draft), \
             patch.object(self.store,'render',side_effect=lambda path,*args:path.write_bytes(b'%PDF')):
            self.store.run_packets(self.store.queue)
        self.assertEqual(calls,['company','resume','cover_letter'])
        self.assertFalse(self.store.lock.locked())
        self.assertEqual(self.store.queue_progress()[0]['status'],'needs_info')
        self.assertEqual(len(self.store.bundle(self.identity)['revisions']),2)

    def test_all_jobs_run_in_order_under_one_lock(self):
        self.radar.ingest([dict(title='Backend PHP Engineer',company='Second',url='https://second.com/jobs/1',
                                location='Ankara, Turkey',description='We are hiring a PHP engineer to build and operate secure services for multiple teams.')],'test')
        first, second = self.job, next(job for job in self.radar.jobs() if job['company']=='Second')
        self.store.enqueue_packets([first,second],launch=False)
        observed=[]
        def packet(task, job):
            self.assertTrue(self.store.lock.locked())
            observed.append(job)
        with patch.object(self.store,'run_packet',side_effect=packet):
            self.store.run_packets(self.store.queue)
        self.assertEqual(observed,[first['id'],second['id']])

    def test_layout_overflow_retry_requests_shorter_draft(self):
        with patch.object(self.store,'sources',return_value=(PROFILE,'','')), \
             patch.object(self.store,'generate',return_value=generated()), \
             patch.object(self.store,'render',side_effect=RuntimeError('Content exceeds readable page limit')):
            self.store.enqueue(self.identity,'resume')
            self.store.threads[-1].join(3)
        self.assertEqual(self.store.bundle(self.identity)['tasks'][0]['resume_stage'],'draft_correction')
        with patch.object(self.store,'sources',return_value=(PROFILE,'','')), \
             patch.object(self.store,'generate',return_value=generated()) as draft, \
             patch.object(self.store,'render',side_effect=lambda path,*args:path.write_bytes(b'%PDF')):
            self.store.enqueue(self.identity,'resume')
            self.store.threads[-1].join(3)
        self.assertIn('PDF exceeded',draft.call_args.args[1]['audit_feedback'][0])
        self.assertTrue(draft.call_args.kwargs['repair'])
        self.assertEqual(self.store.bundle(self.identity)['tasks'][0]['status'],'done')

    def test_standalone_form_question_does_not_use_claude_for_missing_input(self):
        with patch.object(self.store,'sources',return_value=(PROFILE,'','')), \
             patch.object(self.store,'generate',return_value=generated()), \
             patch.object(self.store,'render',side_effect=lambda path,*args:path.write_bytes(b'%PDF')):
            self.store.enqueue(self.identity,'resume')
            self.store.threads[-1].join(3)
        with patch.object(self.store,'sources',return_value=(PROFILE,'','')), patch('next_chapter.materials.preparations.codex_json') as model:
            self.store.enqueue(self.identity,'answer','What is your notice period?')
            self.store.threads[-1].join(3)
            latest=self.store.bundle(self.identity)['tasks'][0]
            self.assertEqual(latest['status'],'needs_info')
            self.assertEqual(latest['result']['input_questions'],{'notice':INPUT_QUESTIONS['notice']})
            self.store.save_answers({'notice':'2 weeks'},{})
            self.store.enqueue(self.identity,'answer','What is your notice period?')
            self.store.threads[-1].join(3)
            model.assert_not_called()
        latest=self.store.bundle(self.identity)['revisions'][0]
        self.assertEqual(latest['body']['answer'],'2 weeks')

    def test_a_question_without_a_fixed_answer_goes_to_the_ai_step(self):
        with patch.object(self.store,'sources',return_value=(PROFILE,'','')), \
             patch.object(self.store,'generate',return_value=generated()), \
             patch.object(self.store,'render',side_effect=lambda path,*args:path.write_bytes(b'%PDF')):
            self.store.enqueue(self.identity,'resume')
            self.store.threads[-1].join(3)
        with patch.object(self.store,'sources',return_value=(PROFILE,'','')), patch('next_chapter.materials.preparations.codex_json',side_effect=RuntimeError('Quota')) as model:
            self.store.enqueue(self.identity,'answer','When does your work permit expire?')
            self.store.threads[-1].join(3)
        self.assertIn('Answers about visa sponsorship or the right to work state the fact for the place asked and do not start with Yes or No.',
                      model.call_args.args[0])

    def test_failed_packet_retries_on_later_auto_run(self):
        self.store.enqueue_packets([self.job],launch=False)
        with patch.object(self.store,'company_check',side_effect=RuntimeError('Claude usage limit')):
            self.store.run_packets(self.store.queue)
        self.assertEqual(self.store.queue_progress()[0]['status'],'failed')
        self.assertEqual(self.store.enqueue_packets([self.job],auto=True,launch=False),{'queued':1})

    def test_auto_start_setting_and_queue_route(self):
        self.assertTrue(self.radar.settings()['auto_prepare'])
        with patch.object(self.radar,'today',return_value=[self.job]), \
             patch.object(self.store,'start_thread') as launch, \
             patch.object(self.radar,'evaluate_candidates',return_value=[]), \
             patch.object(self.radar,'check_source',return_value=([],[],'')):
            result=self.radar.run(force=True)
            self.assertEqual(result['preparation'],{'queued':1})
            launch.assert_called_once()
            launch.reset_mock()
            self.assertEqual(self.client.get('/api/jobs/preparation/queue').json()[0]['status'],'queued')
            self.assertEqual(self.client.post('/api/jobs/preparation/queue',json={}).json(),{'busy':True})
            self.assertEqual(self.client.put('/api/jobs/settings',json={'auto_prepare':False}).status_code,200)
            self.assertNotIn('preparation',self.radar.run(force=True))
            launch.assert_not_called()

    def test_quote_repair_and_edits_applied_once(self):
        first=generated()
        first['evidence'][0]['source_quote']='Made up quote'
        second=generated()
        before=second['resume']['experience'][0]['bullets'][0]
        edit=dict(before=before, after='Developed Symfony APIs.')
        audit=dict(approved=True,issues=[],assessment_notes=[],edits=[edit])
        params=dict(job=self.job,context='',question='',phase3=True)
        with patch('next_chapter.materials.preparations.codex_json',side_effect=[first,second,audit]) as model:
            result=self.store.generate('resume',params,PROFILE,'','',candidate_name='Alex Morgan',area=NEEDS_VISA)
        self.assertEqual([call.args[1] for call in model.call_args_list],[SCHEMA,SCHEMA,AUDIT_SCHEMA])
        self.assertIn('Quote exactly',model.call_args_list[1].args[0])
        self.assertEqual(result['resume']['experience'][0]['bullets'],[edit['after']])
        self.assertIsNone(apply_audit_edits(result,'resume',[edit]))
        self.assertIsNone(apply_audit_edits(second,'resume',[edit,edit]))

    def test_conflicting_audit_edits_checked_once(self):
        resume=generated()
        before=resume['resume']['experience'][0]['bullets'][0]
        edit=dict(before=before, after='Developed Symfony APIs.')
        unclear=dict(approved=False,issues=['The sentence needs the edit'],assessment_notes=[],edits=[edit])
        approved=dict(approved=True,issues=[],assessment_notes=[],edits=[])
        params=dict(job=self.job,context='',question='',phase3=True)
        with patch('next_chapter.materials.preparations.codex_json',side_effect=[resume,unclear,approved]) as model:
            result=self.store.generate('resume',params,PROFILE,'','',candidate_name='Alex Morgan',area=NEEDS_VISA)
        self.assertEqual([call.args[1] for call in model.call_args_list],[SCHEMA,AUDIT_SCHEMA,AUDIT_SCHEMA])
        self.assertEqual(result['resume']['experience'][0]['bullets'],[edit['after']])
        with patch('next_chapter.materials.preparations.codex_json',side_effect=[resume,unclear,unclear]) as model:
            result=self.store.generate('resume',params,PROFILE,'','',candidate_name='Alex Morgan',area=NEEDS_VISA)
        self.assertEqual(model.call_count,3)
        self.assertTrue(result['claim_questions'])

    def test_audit_claim_needs_answer_and_decision_reused(self):
        params=dict(job=self.job,context='',question='',phase3=True)
        audit=dict(approved=False,issues=['Claim API platform ownership'],assessment_notes=[],edits=[])
        with patch('next_chapter.materials.preparations.codex_json',side_effect=[generated(),audit]):
            result=self.store.generate('resume',params,PROFILE,'','',candidate_name='Alex Morgan',area=NEEDS_VISA)
        question,=result['claim_questions']
        self.assertEqual(question['key'],'claim:'+hashlib.sha256(b'claim api platform ownership').hexdigest())
        response=self.client.put('/api/jobs/preparation/answers',json={'answers':{'years':'5.3','salary':'€60k','notice':'2 weeks'},
                                  'decisions':{question['key']:{'claim':question['claim'],'decision':'drop'}}})
        self.assertEqual(response.status_code,200)
        prefs=self.store.preferences()
        self.assertEqual(json.loads(prefs[question['key']])['decision'],'drop')
        self.assertEqual(claim_questions([question['claim']],{'claim_decision_keys':list(prefs)})['claim_questions'],[])
        self.assertEqual(answered_form('How many years of experience?',self.job,NEEDS_VISA,prefs)['answer'],'5.3')
        self.assertEqual(self.client.put('/api/jobs/preparation/answers',json={'answers':{'years':'five'}}).status_code,400)


if __name__=='__main__':
    unittest.main()
