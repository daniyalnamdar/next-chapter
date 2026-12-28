import json
import os
import re
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient
from next_chapter.jobs import criteria
from next_chapter.jobs import location
from next_chapter.web.app import create_app
from next_chapter.applications.application_review import dimensions
from next_chapter.jobs.job_evaluation import evaluate_with_claude
from next_chapter.jobs.job_gates import LONGEST_SENTENCE, language_gate, split_sentences
from next_chapter.jobs.job_search import JobRadar, active_sources, evaluate, in_europe, normalize, now
from next_chapter.jobs.job_sources import collect, freehire
from next_chapter.jobs.job_supply import remote_scope
from test_role import work_as

ALEX = dict(country='PT', cities=['Lisbon'], other_cities='remote_only', visa_free=['PT', 'EU'], look_in=['EUROPE'],
            languages=['english', 'portuguese'])
# A second person, who needs a visa for Europe.
NEEDS_VISA = dict(country='TR', cities=['Istanbul', 'Izmir'], other_cities='remote_only', visa_free=['TR'], look_in=['EUROPE'],
                  languages=['english', 'turkish'])
CLOCKS = {'PT': timezone.utc, 'TR': timezone(timedelta(hours=3))}


def home(code, **changes):
    """Somebody who lives in a country and says nothing else."""
    return dict(country=code, cities=[], other_cities='remote_only', visa_free=[], look_in=[], languages=['english']) | changes


def judged(person, posting):
    return evaluate(posting, criteria.DEFAULTS | {'location': person})


def at(instant):
    """Hold the computer's clock at one instant, in that instant's own time zone."""
    return patch('next_chapter.jobs.location.local_time', lambda value=None: (value or instant).astimezone(instant.tzinfo))


def live_as(test, person, **changes):
    """Store where the user lives for one test and run the computer's clock on their time."""
    folder = tempfile.TemporaryDirectory()
    test.addCleanup(folder.cleanup)
    clock = CLOCKS[person['country']]
    for context in (patch.dict(os.environ, {'JOB_CRITERIA_FILE': folder.name + '/search-criteria.json'}),
                    patch('next_chapter.jobs.location.local_time', lambda instant=None: (instant or datetime.now()).astimezone(clock))):
        context.start()
        test.addCleanup(context.stop)
    criteria.save({'location': person | changes})


def job(location, description='Build PHP and Symfony services with our backend team.', **fields):
    return normalize(dict(title='PHP Backend Developer', company='Acme Corp', url='https://jobs.example.com/1', location=location,
                          description=description, date=datetime.now(timezone.utc).isoformat()) | fields, 'test')


class AlexTests(unittest.TestCase):
    """Alex Morgan lives in Lisbon and may work anywhere in the EU without a visa."""

    def setUp(self):
        live_as(self, ALEX)

    def check(self, posting, eligible, tag='', reason=''):
        result = evaluate(posting)
        said = result['eligibility_reason'] or ' '.join(result['warnings'])
        self.assertEqual((result['eligible'], result['eligibility_tag']), (eligible, tag), said)
        self.assertIn(reason, said)
        return result

    def test_home_city_other_cities_and_remote(self):
        self.check(job('Lisbon, Portugal', work_mode='hybrid'), True)
        self.check(job('Lisbon', work_mode='onsite'), True)
        self.check(job('Porto, Portugal', work_mode='onsite'), False, '', 'Elsewhere in Portugal without confirmed remote work.')
        self.check(job('Porto, Portugal', work_mode='remote'), True)
        live_as(self, ALEX, other_cities='any')
        self.check(job('Porto, Portugal', work_mode='onsite'), True)

    def test_visa_free_countries_need_no_sponsorship(self):
        for line in ('', ' We do not offer visa sponsorship.', ' You must have the right to work in the EU.'):
            with self.subTest(line=line):
                self.check(job('Berlin, Germany', 'Build PHP services.' + line, work_mode='onsite'), True)
        self.check(job('European Union', work_mode='onsite'), True)

    def test_places_that_need_a_visa_follow_the_sponsorship_rules(self):
        self.check(job('London, United Kingdom', 'Build PHP services. We offer visa sponsorship.'), True, 'sponsorship')
        self.check(job('London, United Kingdom'), True, 'check_first', 'work remotely from Portugal')
        self.check(job('London, United Kingdom', 'Build PHP services. We do not offer visa sponsorship.'), False, 'blocked')

    def test_the_united_states_only_count_when_the_user_looks_there(self):
        new_york = job('New York, NY')
        self.assertEqual(new_york['countries'], ['US'])
        self.check(new_york, False, '', 'Outside the places you look in: United States.')
        live_as(self, ALEX, look_in=['EUROPE', 'US'])
        self.check(new_york, True, 'check_first')
        self.check(job('New York, NY', 'Build PHP services. We sponsor H-1B.'), True, 'sponsorship')
        self.check(job('New York, NY', 'Build PHP services. Security clearance required.'), False, 'blocked')
        # The phrases of the United States say nothing about a posting from another country.
        self.check(job('London, United Kingdom', 'Build PHP services. Security clearance required.'), True, 'check_first')

    def test_remote_scope_is_judged_from_home(self):
        for line, eligible, tag in (('Remote across EMEA.', True, 'remote'), ('Remote, EU only.', True, 'remote'),
                                    ('Remote, open worldwide.', True, 'remote'), ('Remote, Portugal only.', True, 'remote'),
                                    ('Remote, Americas only.', False, 'blocked'), ('Remote, LATAM only.', False, 'blocked'),
                                    ('Remote in the United Kingdom only.', False, 'blocked'),
                                    ('Remote in Europe except Portugal.', False, 'blocked')):
            with self.subTest(line=line):
                self.check(job('Toronto, Canada', 'Build PHP services. ' + line, work_mode='remote'), eligible, tag,
                           'Portugal' if tag else '')

    def test_remote_work_limited_to_another_country(self):
        for place in ('Berlin, Germany', 'Remote', 'Toronto, Canada', 'London, United Kingdom'):
            for line, reason in (('Remote, Germany only.', 'need no visa'), ('Work from anywhere in Germany.', 'need no visa'),
                                 ('Remote. Candidates must already live in Germany.', 'need no visa'),
                                 ('Remote, Germany only. No visa sponsorship.', 'need no visa')):
                with self.subTest(place=place, line=line):
                    self.check(job(place, 'Build PHP services. ' + line, work_mode='remote'), True, '', reason)
            for line, reason in (('Remote, United Kingdom only.', 'outside Portugal'), ('Work from anywhere in Canada.', 'outside Portugal'),
                                 ('Remote. Candidates must already live in the United Kingdom.', 'already live')):
                with self.subTest(place=place, line=line):
                    self.check(job(place, 'Build PHP services. ' + line, work_mode='remote'), False, 'blocked', reason)

    def test_languages_of_the_user(self):
        self.check(job('Berlin, Germany', 'Build PHP services. Fluent German required.'), False, '', 'german')
        self.check(job('Lisbon, Portugal', 'Build PHP services. Fluent Portuguese required.'), True)
        self.assertIn('Preferred language: german.', evaluate(job('Berlin, Germany', 'Build PHP services. German is a plus.'))['warnings'])
        self.assertNotIn('Preferred', ' '.join(evaluate(job('Lisbon', 'Build PHP. Portuguese is a plus.'))['warnings']))

    def test_a_move_judges_the_places_of_a_source_again(self):
        posting = job('Portugal', work_mode='remote', remote_places=['Portugal'], remote_offsets=[], remote_scope='remote')
        self.check(posting, True, 'remote', 'permits remote work from Portugal')
        live_as(self, NEEDS_VISA)
        self.check(posting, False, 'blocked', 'excludes Turkey')

    def test_a_board_that_names_a_place_without_a_visa(self):
        self.assertEqual(remote_scope(['Germany']), 'check_first')
        self.assertEqual(remote_scope(['United Kingdom']), 'blocked')
        self.check(job('Germany', work_mode='remote', remote_places=['Germany'], remote_offsets=[], remote_scope='blocked'), True)

    def test_time_zones_of_a_board_are_compared_with_the_computer(self):
        for label, lisbon, istanbul in (('UTC', 'remote', 'blocked'), ('UTC+3', 'blocked', 'remote'), ('UTC+1', 'check_first', 'check_first')):
            live_as(self, ALEX)
            self.assertEqual(remote_scope([label]), lisbon, label)
            live_as(self, NEEDS_VISA)
            self.assertEqual(remote_scope([label]), istanbul, label)

    def test_places_of_a_remote_board(self):
        for places, scope in ((['Worldwide'], 'remote'), (['EMEA'], 'remote'), (['Europe'], 'remote'), (['Portugal'], 'remote'),
                              (['Brazil', 'LATAM'], 'blocked'), (['Europe except Portugal'], 'blocked'), (['Somewhere'], 'check_first')):
            with self.subTest(places=places):
                self.assertEqual(remote_scope(places), scope)


class PlaceNameTests(unittest.TestCase):
    """A longer name wins over a shorter one inside it. The rest of the location decides a name that two countries share."""

    def test_countries_of_a_location(self):
        for text, codes in (('Porto Alegre, Brazil', 'BR'), ('Porto-Novo, Benin', 'BJ'), ('Porto Ferreira, Brazil', 'BR'), ('Porto, Portugal', 'PT'),
                            ('Tbilisi, Georgia', 'GE'), ('Atlanta, Georgia', 'US'), ('Georgia, USA', 'US'), ('Georgia', 'GE US'),
                            ('Sydney, New South Wales', 'AU'), ('Belfast, Northern Ireland', 'GB'), ('New England', 'US'),
                            ('Dublin, Ohio', 'US'), ('Dublin, OH', 'US'), ('Dublin, Ireland', 'IE'), ('Berlin, DE', 'DE'), ('Madrid, MD', 'ES'),
                            ('London, New York', 'GB US'), ('Lisbon or Austin, TX', 'PT US'), ('Lisbon / Dublin, OH', 'PT US'),
                            # A source may name a place that only remote boards use. It still says which Georgia is meant.
                            ('Memphis or Georgia', 'US'), ('Porto Alegre', 'BR')):
            with self.subTest(text=text):
                self.assertEqual(location.countries_in(text), set(codes.split()))
        self.assertEqual(location.regions_in('South Africa or Asia-Pacific'), {'apac'})
        self.assertEqual(normalize(dict(title='Developer', company='Acme', url='https://jobs.example.com/2', location='Tbilisi, Georgia',
                                        countries=['Georgia']), 'test')['countries'], ['GE'])

    def test_east_london_is_london(self):
        for text in ('East London', 'East London, UK', 'East London, England, United Kingdom'):
            with self.subTest(text=text):
                self.assertEqual(location.countries_in(text), {'GB'})
        self.assertTrue(judged(home('GB', cities=['London']), job('East London', work_mode='onsite'))['eligible'])
        self.assertEqual(judged(NEEDS_VISA, job('East London', work_mode='onsite'))['eligibility_tag'], 'check_first')
        self.assertFalse(judged(home('ZA'), job('East London, UK', work_mode='remote'))['eligible'])

    def test_a_list_keeps_all_its_places(self):
        for text, codes in (('London office, New York office', 'GB US'), ('London HQ, Berlin', 'GB DE'), ('Lisbon Metropolitan Area, Madrid', 'PT ES'),
                            ('Dublin City Centre, London', 'IE GB'), ('London office, Texas office', 'GB US'), ('Lisbon, Spain', 'PT ES')):
            with self.subTest(text=text):
                self.assertEqual(location.countries_in(text), set(codes.split()))
        self.assertTrue(judged(home('GB'), job('London office, New York office', work_mode='remote'))['eligible'])

    def test_a_state_code_after_a_comma(self):
        for text, codes in (('Jordan, MN', 'US'), ('Peru, IL', 'US'), ('Mexico, NY', 'US'), ('Lebanon, NH, USA', 'US'), ('Dublin, OH, United States', 'US'),
                            ('Dublin, OH (Remote)', 'US'), ('Dublin, OH / London', 'US GB'), ('Amman, Jordan', 'JO'), ('Leipzig, DE', 'DE'), ('Haifa, IL', 'IL')):
            with self.subTest(text=text):
                self.assertEqual(location.countries_in(text), set(codes.split()))

    def test_a_state_code_that_is_also_a_local_region(self):
        for place, letters, code in (('Barcelona', 'CT', 'ES'), ('Madrid', 'MD', 'ES'), ('Spain', 'AR GA NC RI', 'ES'), ('Amsterdam', 'NH UT FL', 'NL'), ('Vienna', 'WI', 'AT'),
                                     ('Sydney', 'WA', 'AU'), ('Brazil', 'AL MA MS MT PA SC', 'BR'), ('India', 'AR GA MN OR TN', 'IN'), ('Warsaw', 'MA', 'PL'),
                                     ('Zurich', 'AR NE', 'CH'), ('Italy', 'AL AR CA CO CT ME MI MN MO MS MT OR PA RI VA VT', 'IT')):
            for region in letters.split():
                with self.subTest(place=place, region=region):
                    self.assertEqual(location.countries_in(f'{place}, {region}'), {code})

    def test_a_state_code_counts_whatever_follows_it(self):
        for town in ('Dublin, OH', 'Paris, TX', 'Melbourne, FL', 'Jordan, MN', 'Athens, GA', 'Moscow, ID', 'Austin, TX'):
            for follower in (' or Remote', ', Remote', ' & Remote', ' and Remote', ' (Hybrid)', ' only', ' - Onsite', ' preferred', ' 43017', ' 43017-1234 or Remote'):
                with self.subTest(town=town, follower=follower):
                    self.assertEqual(location.countries_in(town + follower), {'US'})
        self.assertEqual(location.countries_in('Cambridge, MA or London'), {'US', 'GB'})
        self.assertTrue(judged(home('US', cities=['Dublin']), job('Dublin, OH or Remote'))['eligible'])
        self.assertFalse(judged(ALEX, job('Dublin, OH or Remote', work_mode='remote'))['eligible'])

    def test_a_region_between_the_town_and_the_code(self):
        for text, codes in (('Munich, Bavaria, DE', 'DE'), ('Frankfurt, Hesse, DE', 'DE'), ('Bengaluru, Karnataka, IN', 'IN'), ('Hyderabad, Telangana, IN (Remote)', 'IN'),
                            # Neither the town nor the region is known, so the letters are the country's own code.
                            ('Springvale, Westmark, DE', 'DE'), ('Remote, Springvale, Westmark, IN', 'IN'),
                            # A known town, a state, a county or no region at all leaves the state code as it is.
                            ('Boston, Suffolk, MA', 'US'), ('Denver, Colorado, CO', 'US'), ('Springvale, Greene County, IN', 'IN US'), ('Remote, Springvale, CO', 'CO IT US'),
                            ('Dover, DE', 'US'), ('Wilmington, DE', 'US'), ('Indianapolis, IN', 'US'), ('Munich, Bavaria, DE or Dover, DE', 'DE US'),
                            ('Lisbon, Wilmington, DE', 'PT US'), ('New York, NY, Springvale, DE', 'DE US')):
            with self.subTest(text=text):
                self.assertEqual(location.countries_in(text), set(codes.split()))
        self.assertFalse(judged(home('US'), job('Munich, Bavaria, DE', work_mode='remote'))['eligible'])

    def test_a_code_that_two_countries_use(self):
        for text, codes in (('Toronto, ON, CA', 'CA'), ('Toronto, CA', 'CA'), ('Vancouver, BC, CA', 'CA'), ('Calgary, AB, CA (Remote)', 'CA'), ('Ontario, CA', 'CA US'), ('London, Ontario, CA', 'CA'),
                            ('Perth, WA', 'AU'), ('Seattle, WA', 'US'), ('Milano, MI', 'IT'), ('Detroit, MI', 'US'), ('Florianópolis, SC', 'BR'), ('Charleston, SC', 'US'),
                            ('Bogota, CO', 'CO'), ('Denver, CO', 'US'), ('Buenos Aires, AR', 'AR'), ('Little Rock, AR', 'US'), ('Bengaluru, IN', 'IN'),
                            # Nobody knows this town, so each country that uses the letters counts. A ZIP code tells which one it is.
                            ('Springvale, CO', 'CO IT US'), ('Springvale, CO 80203', 'US'), ('Springvale, SC, Brazil', 'BR'), ('Springvale, NY', 'US')):
            with self.subTest(text=text):
                self.assertEqual(location.countries_in(text), set(codes.split()))
        for code, city, place in (('CA', 'Toronto', 'Toronto, ON, CA'), ('AU', 'Perth', 'Perth, WA'), ('IT', 'Milano', 'Milano, MI'), ('BR', 'Florianópolis', 'Florianópolis, SC'),
                                  ('CO', 'Bogota', 'Bogota, CO')):
            for mode in ('remote', 'onsite'):
                with self.subTest(home=code, place=place, mode=mode):
                    self.assertTrue(judged(home(code, cities=[city]), job(place, work_mode=mode))['eligible'])
                    self.assertFalse(judged(home('US'), job(place, work_mode=mode))['eligible'])

    def test_the_country_field_of_a_source_wins_over_the_location(self):
        for place, given, countries in (('Tbilisi', 'Georgia', ['GE']), ('Remote', 'Georgia', ['GE']), ('Lisbon', 'Germany', ['DE']),
                                        ('Lisbon', 'pt', ['PT']), ('Lisbon', '', ['PT'])):
            with self.subTest(place=place, given=given):
                self.assertEqual(job(place, countries=[given])['countries'], countries)

    def test_a_longer_name_is_not_the_home_country(self):
        for code, place, line, tag in (('GB', 'Sydney, New South Wales', '', ''), ('GB', 'New England', '', ''), ('IE', 'Remote, Northern Ireland only', '', 'blocked'),
                                  ('MX', 'Remote, New Mexico residents only', '', ''), ('JE', 'New Jersey', '', ''), ('GE', 'Atlanta, Georgia', '', ''),
                                  ('NG', 'Remote', 'Remote, South Africa only.', 'blocked'), ('MX', 'Remote', 'Remote, open to candidates in New Mexico.', ''),
                                  ('GE', 'Atlanta, GA', 'Remote, open to candidates in Georgia.', '')):
            with self.subTest(home=code, place=place, line=line):
                result = judged(home(code), job(place, 'Build PHP services. ' + line, work_mode='remote'))
                self.assertEqual((result['eligible'], result['eligibility_tag']), (False, tag))
        for code, place in (('GB', 'Remote, Wales'), ('IE', 'Remote, Ireland only'), ('MX', 'Remote, Mexico only'), ('GE', 'Tbilisi, Georgia')):
            with self.subTest(home=code, place=place):
                self.assertTrue(judged(home(code), job(place, work_mode='remote'))['eligible'])

    def test_a_town_with_the_name_of_a_home_city(self):
        for person in (ALEX, home('PT', other_cities='any'), home('PT', cities=['Porto'])):
            for place in ('Porto Alegre, Brazil', 'Porto-Novo, Benin'):
                for mode in ('remote', 'onsite'):
                    with self.subTest(person=person, place=place, mode=mode):
                        self.assertFalse(judged(person, job(place, work_mode=mode))['eligible'])
        georgia = job('Tbilisi, Georgia', work_mode='onsite')
        self.assertFalse(judged(ALEX | {'look_in': ['US']}, georgia)['eligible'])
        self.assertTrue(judged(home('GE', cities=['Tbilisi']), georgia)['eligible'])

    def test_a_name_on_a_remote_board(self):
        for code, places, scope in (('GE', ['Atlanta', 'Georgia'], 'blocked'), ('US', ['Tbilisi', 'Georgia'], 'check_first'),
                                    ('US', ['Atlanta', 'Georgia'], 'remote'), ('GE', ['Georgia'], 'remote'),
                                    ('PT', ['Worldwide except EU'], 'blocked'), ('GB', ['Worldwide except New England'], 'remote')):
            with self.subTest(home=code, places=places):
                self.assertEqual(remote_scope(places, home(code)), scope)


class RightToWorkTests(unittest.TestCase):
    def test_a_requirement_that_the_user_meets(self):
        for person, line in ((home('US'), 'Applicants must be authorized to work in the United States.'), (home('US'), 'You must be authorized to work in the US.'),
                             (home('DE'), 'You must have the right to work in Germany.'), (home('GB'), 'You must have the right to work in the UK.'),
                             (home('TR'), 'You must have the right to work in Turkey.'), (home('US'), 'US citizens only.'), (ALEX, 'You must have the right to work in Spain.'),
                             (ALEX, 'You must have the right to work in the UK or the EU.'), (ALEX, 'EU citizenship required.'),
                             (ALEX, 'You must have the right to work in Europe.')):
            with self.subTest(home=person['country'], line=line):
                self.assertNotEqual(judged(person, job('Remote', line + ' Remote worldwide.', work_mode='remote'))['eligibility_tag'], 'blocked')

    def test_a_requirement_that_the_user_does_not_meet(self):
        for person, line in ((home('US'), 'You must have the right to work in the UK.'), (home('PT'), 'EU citizenship required.'),
                             (ALEX, 'You live in Portugal and must have the right to work in the UK.'), (ALEX, 'You must have the right to work.')):
            with self.subTest(home=person['country'], line=line):
                self.assertEqual(judged(person, job('Remote', line + ' Remote worldwide.', work_mode='remote'))['eligibility_tag'], 'blocked')

    def test_a_met_requirement_answers_a_sponsorship_refusal(self):
        for person, line in ((home('US'), 'You must be authorized to work in the United States without visa sponsorship.'),
                             (home('US'), 'You must be authorized to work in the US. We do not offer visa sponsorship.'),
                             (home('US'), 'US citizens or green card holders only. No visa sponsorship.'),
                             (home('US'), 'We cannot consider candidates who are not authorized to work in the US. No visa sponsorship.'),
                             (home('DE'), 'You must have the right to work in Germany. We do not offer visa sponsorship.'),
                             (home('DE'), 'Right to work in Germany. We do not offer visa sponsorship.'),
                             (home('GB', visa_free=['IE']), 'You must have the right to work in Ireland. We do not offer visa sponsorship.'),
                             (ALEX, 'You must have the right to work in Germany. We do not offer visa sponsorship.')):
            with self.subTest(home=person['country'], line=line):
                result = judged(person, job('Remote', line, work_mode='remote'))
                self.assertTrue(result['eligible'], result['eligibility_reason'])
                self.assertIn(result['eligibility_tag'], ('', 'remote'))
        self.assertIn('right to work that you have', result['eligibility_reason'])

    def test_a_sponsorship_refusal_still_blocks_everyone_else(self):
        for person, place, line in ((ALEX, 'Remote', 'You must be authorized to work in the United States without visa sponsorship.'),
                                    (home('US', look_in=['DE']), 'Berlin, Germany', 'You must be authorized to work in the US. We do not offer visa sponsorship.'),
                                    (NEEDS_VISA, 'Remote', 'You must have the right to work in Germany. We do not offer visa sponsorship.'),
                                    (NEEDS_VISA, 'Berlin, Germany', 'We do not offer visa sponsorship.')):
            with self.subTest(home=person['country'], place=place, line=line):
                self.assertEqual(judged(person, job(place, line, work_mode='remote'))['eligibility_tag'], 'blocked')

    def test_a_requirement_in_other_words(self):
        for line in ('Eligibility to work in {} is required.', 'Proof of eligibility to work in {} is required.', 'You need to have permission to work in {}.',
                     'Only candidates with the right to live and work in {} will be considered.', 'Applicants must have unrestricted work rights in {}.',
                     'You must be eligible to work in {}.', 'You are legally permitted to work in {}.', 'Applicants are entitled to live and work in {}.',
                     'You must hold valid work authorisation for {}.', 'A work permit for {} is mandatory.', 'Do you have the right to work in {}? Then apply.'):
            for refusal in ('We do not sponsor visas.', 'Visa sponsorship is not something we can offer.'):
                for person, name in ((ALEX, 'the EU'), (ALEX, 'the European Union'), (home('DE'), 'Germany'), (home('US'), 'the United States'), (home('GB'), 'the UK'),
                                     (ALEX, 'Germany'), (home('GB', visa_free=['IE']), 'Ireland')):
                    with self.subTest(home=person['country'], line=line, name=name, refusal=refusal):
                        result = judged(person, job('Remote', f'{line.format(name)} {refusal}', work_mode='remote'))
                        self.assertTrue(result['eligible'], result['eligibility_reason'])
                        self.assertIn(result['eligibility_tag'], ('', 'remote'))
                with self.subTest(line=line, refusal=refusal):
                    self.assertEqual(judged(NEEDS_VISA, job('Berlin, Germany', f'{line.format("Germany")} {refusal}'))['eligibility_tag'], 'blocked')
        # Without a word about sponsorship, a demand that the user does not meet blocks too.
        for line in ('Proof of eligibility to work in Germany is required.', 'You must already be permitted to work in Germany.', 'You need to be entitled to work in Germany.',
                     'Applicants must have unrestricted work rights in Germany.'):
            with self.subTest(line=line):
                self.assertEqual(judged(NEEDS_VISA, job('Berlin, Germany', line))['eligibility_tag'], 'blocked')
        for line in ('No visa sponsorship needed for EU citizens.', 'Visa sponsorship is not required for EU citizens.', 'EU citizens need no sponsorship.'):
            with self.subTest(line=line):
                self.assertEqual(judged(NEEDS_VISA, job('Berlin, Germany', line))['eligibility_tag'], 'check_first')

    def test_a_refusal_on_a_remote_posting_that_names_no_country(self):
        for person, name in ((home('US'), 'US'), (home('DE'), 'Germany'), (ALEX, 'Portugal'), (NEEDS_VISA, 'Turkey')):
            for place in ('Remote', 'Remote - Worldwide'):
                for line, tag in (('We do not offer visa sponsorship.', 'check_first'), ('We are unable to sponsor visas at this time.', 'check_first'),
                                  (f'We are unable to sponsor visas for this {name} role.', 'remote'), (f'Our role is based in {name}. We do not sponsor visas.', 'remote'),
                                  (f'We cannot offer visa sponsorship, but remote work from {name} is welcome.', 'remote')):
                    for mode in ('remote', ''):
                        with self.subTest(home=name, place=place, line=line, mode=mode):
                            result = judged(person, job(place, line, work_mode=mode))
                            self.assertEqual((result['eligible'], result['eligibility_tag']), (True, tag))
                            if tag == 'check_first':
                                self.assertIn('offers no visa sponsorship', result['eligibility_reason'])

    def test_a_visa_refusal_in_other_words(self):
        for line in ('We do not currently offer visa sponsorship.', 'Visa sponsorship: no.', 'Sponsorship is not available for this role.', 'We are in no position to sponsor visas.',
                     'We won’t be able to sponsor your visa.', 'Please be aware we cannot take on visa sponsorship.', 'This role does not come with visa sponsorship.', 'Neither relocation nor visa support is offered.',
                     'Candidates who need sponsorship cannot be considered.', 'We cannot consider applicants who require visa sponsorship.'):
            with self.subTest(line=line):
                self.assertEqual(judged(NEEDS_VISA, job('Berlin, Germany', line))['eligibility_tag'], 'blocked')
        for line in ('Visa sponsorship is not a problem.', 'Visa sponsorship is available, relocation is not.', 'We sponsor visas for candidates who are not in the EU.',
                     'If you do not have a work permit we will sponsor your visa.', 'We do not offer relocation but we do sponsor visas.', 'No German needed. We offer visa sponsorship.'):
            with self.subTest(line=line):
                self.assertEqual(judged(NEEDS_VISA, job('Berlin, Germany', line))['eligibility_tag'], 'sponsorship')

    def test_citizens_of_the_home_country(self):
        self.assertEqual(judged(ALEX, job('Toronto, Canada', 'Remote role. Open to citizens of Portugal.', work_mode='remote'))['eligibility_tag'], 'remote')

    def test_a_job_for_the_home_country_alone_needs_no_sponsorship(self):
        posting = job('Remote', 'Remote, US only. We do not offer visa sponsorship.', work_mode='remote')
        self.assertEqual(judged(home('US'), posting)['eligibility_tag'], 'remote')
        self.assertEqual(judged(ALEX, posting)['eligibility_tag'], 'blocked')


class ExclusionTests(unittest.TestCase):
    def test_an_explicit_exclusion_closes_the_posting(self):
        for person, name in ((ALEX, 'Portugal'), (NEEDS_VISA, 'Turkey')):
            for line in ('Remote worldwide except {}.', 'We cannot hire in {}. Remote worldwide.', 'Remote worldwide, excluding candidates based in {}.',
                         'Remote worldwide. We are not currently hiring in Spain or {}.', 'Remote worldwide, but candidates in {} are not eligible.',
                         'Remote worldwide, excluding Cuba, Iran, North Korea and {}.', 'This role is not available in {}. Remote.',
                         'Remote. {} is excluded.', 'Remote worldwide. {} is not eligible.', 'Remote, anywhere but {}.', 'Remote worldwide, except those based in {}.',
                         'Remote worldwide, excluding any applicants from {}.', 'Remote worldwide, apart from {}.', 'Remote worldwide, other than {}.',
                         'Remote worldwide ({} excluded).', 'Remote worldwide, excl. {}.', 'Excl. {}', 'Applications from {} will not be considered.',
                         'Remote work from {} is not available.', 'This role is not open to remote candidates in {}.', 'We aren’t hiring in {}.',
                         'Candidates in {}, Spain and Malta are not eligible.', 'Excluded countries: Cuba, {}.', 'Except for {}, we are hiring worldwide.',
                         'You are not eligible if you live in {}.', 'We are a small team and we hire remotely everywhere except {}.',
                         'This backend role is open to candidates worldwide, except {}.'):
                for place in ('Worldwide', 'Anywhere', 'EMEA', 'Remote'):
                    with self.subTest(home=name, place=place, line=line):
                        result = judged(person, job(place, line.format(name), work_mode='remote'))
                        self.assertEqual((result['eligible'], result['eligibility_tag']), (False, 'blocked'))
        for line in ('Remote worldwide, excluding the EU/EMEA.', 'Remote worldwide except the EU.', 'We do not hire in EMEA. Remote worldwide.'):
            with self.subTest(line=line):
                self.assertFalse(judged(ALEX, job('Worldwide', line, work_mode='remote'))['eligible'])

    def test_wording_that_does_not_shut_the_user_out(self):
        for line in ('Remote worldwide except the US.', 'We cannot hire outside Portugal. Remote.', 'Candidates outside Portugal are not eligible. Remote.',
                     'Remote worldwide. We cannot hire candidates without a work permit in Portugal.', 'Remote worldwide. Salary 50k excluding bonus, in Portugal.',
                     'Remote worldwide. Private health insurance (except Portugal).', 'Remote. Not only open to candidates in Portugal.',
                     'We do not exclude applicants from Portugal.', 'We never exclude candidates based in Portugal.', 'Remote worldwide, not excluding Portugal.',
                     'All countries follow our calendar, excluding Portugal public holidays.', 'We offer private health cover in every country except Portugal.',
                     'Remote worldwide, with private health cover in every country except Portugal.', 'Visa sponsorship for this role is not available in Portugal.',
                     'Candidates who are not based in Portugal will not be considered.', 'If you are not based in the EU, you are not eligible.',
                     'Remote worldwide.\nPrivate health insurance.\nExcept Portugal.', 'You do not need to live in Portugal.', 'Candidates in Portugal are welcome, but we cannot hire in Spain.', 'Remote in Portugal, Spain is not eligible.',
                     'We hire remotely in the EU, not in Switzerland.', 'Remote in the EU. No exceptions for candidates outside the EU.',
                     'We welcome Portuguese developers, no degree needed.', 'We hire remotely, no matter if you live in Portugal or Spain.',
                     'There is no need for candidates to leave Portugal.'):
            with self.subTest(line=line):
                self.assertEqual(judged(ALEX, job('Worldwide', line, work_mode='remote'))['eligibility_tag'], 'remote')

    def test_wording_that_the_rules_cannot_place_is_left_to_the_user(self):
        for person, name in ((ALEX, 'Portugal'), (NEEDS_VISA, 'Turkey')):
            for line in ('Except for {} residents, work is paid in US dollars.', 'We do not have a legal entity in {}.',
                         'We cannot hire in {} without a local contract.', 'We cannot hire employees in {} but contractors are welcome.',
                         'We cannot hire in Spain, candidates in {} are welcome.', 'Candidates get a laptop everywhere except {}.', 'Our app is not available in {}.',
                         'We hire in all countries, {} being the exception.', 'Remote worldwide with health cover, except {}.', 'If we cannot hire in {}, we use a partner.',
                         'We cannot hire in {}, unless you have a company.', 'We cannot hire in Spain, {} is open.', 'We do not hire anywhere except {}.',
                         'Our shops are open everywhere except {}.', 'This is not available in {}.',
                         'Candidates from {} are not eligible for a bonus.', 'Is {} excluded? Ask us.'):
                for source in ({}, dict(remote_places=['Worldwide'], remote_offsets=[], remote_scope='remote')):
                    with self.subTest(home=name, line=line, source=source):
                        posting = job('Worldwide', line.format(name), work_mode='remote', **source) | {'company_sponsorship': {'quote': 'We offer visa sponsorship.'}}
                        result = judged(person, posting)
                        self.assertEqual((result['eligible'], result['eligibility_tag']), (True, 'check_first'))
                        self.assertEqual(result['eligibility_reason'], f'Read the posting first: its wording may exclude candidates in {name}.')
        # Europe may or may not mean Turkey, so nobody is promised anything.
        self.assertEqual(judged(NEEDS_VISA, job('Worldwide', 'Remote worldwide except Europe.', work_mode='remote'))['eligibility_tag'], 'check_first')
        # The sentence counts where the location names no country, and it never opens a job that names another one.
        for place, eligible in (('Remote', True), ('Toronto, Canada', False)):
            with self.subTest(place=place):
                self.assertEqual(judged(ALEX, job(place, 'Build PHP services. We do not have staff in Portugal.', work_mode='remote'))['eligible'], eligible)

    def test_an_exclusion_of_remote_work_leaves_a_job_on_site_open(self):
        for mode in ('hybrid', 'onsite', ''):
            for support, tag in ((' Visa sponsorship is available.', 'sponsorship'), ('', 'check_first'), (' We do not offer visa sponsorship.', 'blocked')):
                with self.subTest(mode=mode, support=support):
                    posting = job('Berlin, Germany', 'Fully remote work is not available in Turkey.' + support, work_mode=mode)
                    self.assertEqual(judged(NEEDS_VISA, posting)['eligibility_tag'], tag)

    def test_an_exclusion_of_people_closes_a_job_in_every_work_mode(self):
        for person, name, people in ((ALEX, 'Portugal', 'Portuguese'), (NEEDS_VISA, 'Turkey', 'Turkish')):
            for line in ('Applicants from {} will not be considered.', 'We do not accept applications from {}.', 'We cannot hire in {}.', '{}-based applicants are not eligible.',
                         'No applicants from {}, please.', 'If you are based in {}, unfortunately we cannot proceed with your application.', 'Not available to residents of {}.',
                         'We are not set up to employ people in {}.', 'We can hire anywhere outside of {}.', 'Applicants from {} need not apply.', 'If you live in {}, you are not eligible.',
                         'Open to candidates outside {}.', 'Open to non-{} candidates only.', 'Candidates in {} are excluded.', 'Applicants from {} will be excluded.',
                         'Applications from {} are automatically rejected.', 'Candidates in {} are not eligible due to local law.', 'Candidates in {} are not eligible at this time.', 'We have paused hiring in {}.', 'We’ve paused hiring in {}.',
                         'Are you based in {}? Unfortunately we cannot hire you.', 'We cannot hire in:\n- Cuba\n- {}',
                         'We cannot hire <> residents.', '<> residents cannot be hired.', 'We are unable to consider <> candidates.', '<> nationals are not eligible.',
                         'We do not hire <> citizens.', 'Candidates holding a <> passport cannot be considered.', 'Persons of <> nationality are not eligible.',
                         'Holders of <> citizenship are not eligible.', 'If you are <>, please do not apply.', '<>, Iranian and Cuban candidates will not be considered.',
                         'This vacancy is closed to applicants living in {}.', 'We hire globally, with the exclusion of {}.', 'We hire everywhere in Europe bar {}.',
                         'Candidates holding only <> citizenship will not be considered.',
                         '{}, Cuba and Iran residents cannot apply.', 'We are not looking at <> CVs.', 'Remote role. Not open to residents of {}.', 'No <> or Cuban applicants.'):
                for place in ('Berlin, Germany', 'Remote - Worldwide'):
                    for mode in ('remote', 'hybrid', 'onsite', ''):
                        with self.subTest(home=name, line=line, place=place, mode=mode):
                            text = line.format(name).replace('<>', people)
                            result = judged(person, job(place, text, work_mode=mode))
                            self.assertEqual((result['eligible'], result['eligibility_tag']), (False, 'blocked'))
                            self.assertEqual(result['eligibility_reason'], f'The posting excludes candidates in {name}.')
                            result = judged(person, job(place, 'Visa sponsorship is available. ' + text, work_mode=mode))
                            self.assertEqual((result['eligible'], result['eligibility_tag']), (True, 'check_first'))
                            self.assertIn(f'The posting excludes candidates in {name}.', result['eligibility_reason'])

    def test_an_exclusion_of_the_role_closes_remote_work(self):
        for line in ('We do not offer this role in Turkey.', 'Restricted countries: Turkey.', 'Work from anywhere, save for Turkey.'):
            for mode, tag in (('remote', 'blocked'), ('hybrid', 'check_first'), ('onsite', 'check_first')):
                with self.subTest(line=line, mode=mode):
                    result = judged(NEEDS_VISA, job('Berlin, Germany', line, work_mode=mode))
                    self.assertEqual(result['eligibility_tag'], tag)
                    self.assertIn('Turkey', result['eligibility_reason'])
                    self.assertEqual(judged(NEEDS_VISA, job('Berlin, Germany', 'Visa sponsorship is available. ' + line, work_mode=mode))['eligibility_tag'], 'check_first')

    def test_a_posting_that_calls_itself_remote(self):
        for line in ('This is a fully remote role.', '100% remote.', 'Remote worldwide.', 'You will work remotely.'):
            with self.subTest(line=line):
                self.assertEqual(judged(NEEDS_VISA, job('Berlin, Germany', line + ' You cannot work remotely from Turkey.'))['eligibility_tag'], 'blocked')
        for line in ('Two remote days per week.', 'This is not a remote role.', 'Hybrid, partly remote.'):
            with self.subTest(line=line):
                posting = job('Berlin, Germany', line + ' You cannot work remotely from Turkey. Visa sponsorship is available.')
                self.assertEqual(judged(NEEDS_VISA, posting)['eligibility_tag'], 'sponsorship')

    def test_unclear_wording_in_every_work_mode(self):
        for person, name, line in ((ALEX, 'Portugal', 'We do not have a legal entity in Portugal.'), (ALEX, 'Portugal', 'Unfortunately, Portuguese applicants wait longer.'),
                                   (NEEDS_VISA, 'Turkey', 'We do not have a legal entity in Turkey.'), (NEEDS_VISA, 'Turkey', 'Turkish applicants may not get an answer.'),
                                   (NEEDS_VISA, 'Turkey', 'We have customers in Turkey. Sadly, we cannot hire there.'),
                                   (NEEDS_VISA, 'Turkey', 'You are not allowed to work in Turkey for us.'),
                                   (NEEDS_VISA, 'Turkey', 'Our payroll partner does not cover Turkey.')):
            for mode in ('remote', 'hybrid', 'onsite', ''):
                with self.subTest(line=line, mode=mode):
                    result = judged(person, job('Berlin, Germany', 'Visa sponsorship is available. ' + line, work_mode=mode))
                    self.assertEqual((result['eligible'], result['eligibility_tag']), (True, 'check_first'))
                    self.assertEqual(result['eligibility_reason'], f'Read the posting first: its wording may exclude candidates in {name}.')

    def test_hiring_in_other_places_only(self):
        for line, inside in (('We are unable to hire outside the United States.', 'US'), ('We can only hire in the United States.', 'US'), ('Applicants outside the United States will not be considered.', 'US'),
                             ('We only employ full-time people in the United Kingdom.', 'GB'), ('Only candidates based in the UK can apply.', 'GB'), ('This role is open only to residents of the UK or the US.', 'GB US'),
                             ('We hire exclusively in the UK.', 'GB'), ('Candidates not based in the US are not eligible.', 'US'), ('Only UK residents will be considered.', 'GB'),
                             ('Our contracts only allow us to employ people in the UK.', 'GB'), ('Hiring is limited to people in the US.', 'US'), ('No hires outside of the US, sorry.', 'US'), ('We cannot hire outside the US in this role.', 'US')):
            for place in ('Remote', 'Remote - Worldwide', 'Remote, EMEA'):
                for code in ('TR', 'PT', 'US', 'GB'):
                    with self.subTest(home=code, line=line, place=place):
                        person = {'TR': NEEDS_VISA, 'PT': ALEX}.get(code) or home(code, look_in=['EUROPE'])
                        result = judged(person, job(place, 'Work from anywhere! ' + line, work_mode='remote'))
                        self.assertEqual(result['eligibility_tag'] == 'blocked', code not in inside.split())
                        if code not in inside.split():
                            offered = judged(person, job(place, 'We sponsor your visa. ' + line, work_mode='remote'))
                            self.assertEqual((offered['eligible'], offered['eligibility_tag']), (True, 'check_first'))
        # The user could live there without a visa, or the sentence goes on: the user reads it.
        for person, line in ((ALEX, 'Applicants outside Germany will not be considered.'), (NEEDS_VISA, 'We can only hire in Germany, unless you work as a contractor.'), (NEEDS_VISA, 'We can only hire in Europe.'),
                             # Wording that the rule does not fully understand never blocks.
                             (NEEDS_VISA, 'Do not think we only hire in the US.'), (NEEDS_VISA, 'We used to hire only in the UK.'), (NEEDS_VISA, 'We have never had trouble hiring outside the US.'),
                             (NEEDS_VISA, 'We only accept applications in the US market.')):
            with self.subTest(line=line):
                self.assertEqual(judged(person, job('Remote - Europe', line, work_mode='remote'))['eligibility_tag'], 'check_first')
        # These sentences keep nobody out, and a job on site hires where it is.
        for line in ('We can only hire in Germany, Turkey or Spain.', 'We do not travel outside Germany.', 'Health insurance is only available for employees in Germany.', 'We only have offices in Germany.', 'Our shop is only available in Germany.',
                     'We do not only hire in the US.', 'Do not hesitate to apply if you live outside the UK.', 'We do not care whether candidates live outside the UK.', 'We sit outside the US and do not hire agencies.',
                     'The only people in the US are our two founders.'):
            with self.subTest(line=line):
                self.assertEqual(judged(NEEDS_VISA, job('Remote - Worldwide', line, work_mode='remote'))['eligibility_tag'], 'remote')
        self.assertEqual(judged(ALEX, job('Berlin, Germany', 'We can only hire in Germany.', work_mode='hybrid'))['eligibility_tag'], '')
        self.assertEqual(judged(NEEDS_VISA, job('Berlin, Germany', 'We can only hire in Germany.', work_mode='hybrid'))['eligibility_tag'], 'check_first')
        self.assertEqual(judged(NEEDS_VISA, job('Berlin, Germany', 'We can only hire in Germany. We sponsor your visa. Remote from anywhere for 30 days.', work_mode='hybrid'))['eligibility_tag'], 'sponsorship')

    def test_a_limit_on_something_else_than_hiring(self):
        for line in ('The 401k is available only to US employees.', 'The company car is only available to employees in Germany.', 'Lunch vouchers are limited to staff working in France.',
                     'The on-call rota is limited to engineers in the US.', 'Production deploys are restricted to developers in the US.', 'Our applications are only available in Germany.', 'We only accept payments in the US.',
                     'Visa sponsorship is only available to candidates in Germany.', 'The gym is open only to employees in Germany.', 'Our job board is only available in Germany.',
                     # The same with "based in", which an older rule reads.
                     'You do not need to be located in the US.', 'Our customers are exclusively based in the US.', 'Health insurance is only offered to staff based in the UK.', 'On-call is limited to engineers based in the US.',
                     'Private healthcare is offered only to employees based in the Netherlands.', 'The annual offsite is limited to employees based in Germany.', 'Our investors are based in the US.', 'Our parent company is based in the US.', 'Most customers are based in the US.',
                     'We are not based in the US, so there is no US tax form.', 'Not based in the US? Not a problem.', 'It is not a problem if you are not based in the US.'):
            for person in (NEEDS_VISA, home('IN', look_in=['EUROPE'])):
                with self.subTest(line=line, home=person['country']):
                    self.assertEqual(judged(person, job('Remote - Worldwide', line, work_mode='remote'))['eligibility_tag'], 'remote')
        for line in ('Candidates must be based in the US.', 'You will be based in the US and get health insurance.', 'This position is based in the US, with a pension.', 'We recruit staff based in the US.', 'We only hire employees in the US.', 'We hire only people based in the US.', 'Remote work is limited to employees based in the US.',
                     'You need to be located in the US.', 'We only accept applications from the US.', 'Please do not apply if you are not based in the US.', 'We only work with contractors in the US.', 'The role is only available in the US.'):
            with self.subTest(line=line):
                self.assertEqual(judged(NEEDS_VISA, job('Remote - Worldwide', line, work_mode='remote'))['eligibility_tag'], 'blocked')

    def test_a_language_is_not_a_people(self):
        for line in ('Fluent Portuguese is not required.', 'We cannot hire candidates without Portuguese skills.', 'Portuguese speakers are welcome, no degree needed.',
                     'Our founders are Portuguese speakers, we do not mind your accent.', 'You do not need Portuguese citizenship.'):
            with self.subTest(line=line):
                self.assertEqual(judged(ALEX, job('Remote - Europe', line, work_mode='remote'))['eligibility_tag'], 'remote')

    def test_a_limit_on_remote_work_inside_the_country_of_the_job(self):
        limit = 'Two days per week remote within Germany only.'
        for mode in ('hybrid', 'onsite', ''):
            with self.subTest(mode=mode):
                self.assertEqual(judged(NEEDS_VISA, job('Berlin, Germany', 'We will sponsor your visa. ' + limit, work_mode=mode))['eligibility_tag'], 'sponsorship')
                self.assertEqual(judged(NEEDS_VISA, job('Berlin, Germany', limit, work_mode=mode))['eligibility_tag'], 'blocked')
        self.assertEqual(judged(NEEDS_VISA, job('Berlin, Germany', 'We will sponsor your visa. ' + limit, work_mode='remote'))['eligibility_tag'], 'check_first')

    def test_an_exclusion_in_the_title(self):
        posting = job('Berlin, Germany', work_mode='remote', title='PHP Developer (remote, excluding Portugal)')
        self.assertEqual(judged(ALEX, posting)['eligibility_tag'], 'blocked')

    def test_an_exclusion_in_the_location(self):
        for place in ('Worldwide except Portugal', 'Remote (excl. Portugal)', 'Europe, other than Portugal'):
            with self.subTest(place=place):
                self.assertEqual(judged(ALEX, job(place, work_mode='remote'))['eligibility_tag'], 'blocked')


class OfferTests(unittest.TestCase):
    """A wrong block hides a job for good, so no rule blocks a posting that also offers help with a visa, a permit or a move."""

    def test_an_offer_answers_every_blocking_rule(self):
        rules = (('We do not sponsor visas for interns.', 'check_first'), ('Sponsorship is not available for family members.', 'check_first'), ('We are not sponsoring any conferences this year.', 'check_first'),
                 ('A valid work permit for Germany is required.', 'sponsorship'), ('EU citizenship required.', 'sponsorship'), ('Remote two days per week within Germany only.', 'sponsorship'),
                 ('You must already live in Germany.', 'check_first'), ('We do not hire in Turkey.', 'check_first'), ('Applicants from Turkey will not be considered.', 'check_first'))
        for rule, tag in rules:
            with self.subTest(rule=rule):
                self.assertEqual(judged(NEEDS_VISA, job('Berlin, Germany', rule, work_mode='hybrid'))['eligibility_tag'], 'blocked')
            filler = ' Build PHP services with a small team. We offer 30 days of holiday.\nYou own your features.\n'
            for text in (f'We sponsor your visa. {rule}', f'{rule} We sponsor your visa.', f'We sponsor your visa.{filler * 4}{rule}', f'{rule}{filler * 4}We sponsor your visa.'):
                with self.subTest(text=text):
                    result = judged(NEEDS_VISA, job('Berlin, Germany', text, work_mode='hybrid'))
                    self.assertEqual((result['eligible'], result['eligibility_tag']), (True, tag))
        american = NEEDS_VISA | {'look_in': ['US']}
        for line in ('Must be authorized to work in the United States.', 'US citizens only.'):
            with self.subTest(line=line):
                self.assertEqual(judged(american, job('Austin, TX', line))['eligibility_tag'], 'blocked')
                self.assertEqual(judged(american, job('Austin, TX', line + ' We sponsor your visa.'))['eligibility_tag'], 'check_first')
        # The location field of a source blocks through the same rule, and so does an exclusion where no visa is needed.
        board = dict(work_mode='remote', remote_places=['Germany'], remote_offsets=[], remote_scope='blocked')
        self.assertEqual(judged(NEEDS_VISA, job('Berlin, Germany', **board))['eligibility_tag'], 'blocked')
        result = judged(NEEDS_VISA, job('Berlin, Germany', 'We sponsor your visa and help you move.', **board))
        self.assertEqual((result['eligible'], result['eligibility_tag']), (True, 'check_first'))
        for line, tag in (('We cannot hire in Portugal.', 'blocked'), ('We cannot hire in Portugal, but we help you move to Berlin.', 'check_first')):
            with self.subTest(line=line):
                self.assertEqual(judged(ALEX, job('Berlin, Germany', line, work_mode='onsite'))['eligibility_tag'], tag)
        # A posting without a country has nowhere else to go than Check first.
        result = judged(NEEDS_VISA, job('Remote', 'We cannot hire in Turkey. Relocation support is available.', work_mode='remote'))
        self.assertEqual((result['eligible'], result['eligibility_tag']), (True, 'check_first'))

    def test_what_counts_as_an_offer(self):
        needs = 'You will need a work permit for Germany.'
        for line in ('Visa sponsorship: yes.', 'Visa support at no cost to you.', 'Is visa sponsorship available? Yes.', 'Work permit support included.', 'Your visa is fully paid.',
                     'If you do not have one, we will get you a Blue Card.', 'We hire abroad and will sponsor your visa.', 'We take care of the visa paperwork at no cost.'):
            with self.subTest(line=line):
                self.assertEqual(judged(NEEDS_VISA, job('Berlin, Germany', f'{needs} {line}'))['eligibility_tag'], 'sponsorship')
        for line in ('Relocation package provided.', 'We will relocate you.', 'Visa, flights and the first month of rent are covered.', 'We sponsor visas for senior roles.', 'We sponsor visas for our Madrid office.',
                     # The visa is named in the sentence before, so this is no clear promise.
                     'We will help you obtain it.', 'This is something we arrange for you.', 'It is arranged by our HR team.', 'We will gladly support you with it.', 'Our lawyers file the application.',
                     'We are happy to help.', 'We may be able to sponsor your visa.', 'Visa costs? On us.', 'The company bears the cost of your visa.',
                     'Moving to Berlin? Our relocation team has your back.', 'You will get help with your residence permit.', 'We cover flights, visa fees and a flat.', 'Let us worry about your visa.', 'We are a licensed visa sponsor and have never had an application refused.'):
            with self.subTest(line=line):
                self.assertIn(judged(NEEDS_VISA, job('Berlin, Germany', f'{needs} {line}'))['eligibility_tag'], ('check_first', 'sponsorship'))
        for line in ('Only candidates with a right to work in Germany, or those we can relocate, should apply.', 'We support your work permit application, so no existing right to work in Germany is required.',
                     'Non-EU candidates need a work permit, which we will arrange.', 'Permission to work in Germany is necessary before your start date; we will support you.'):
            with self.subTest(line=line):
                self.assertIn(judged(NEEDS_VISA, job('Berlin, Germany', line))['eligibility_tag'], ('check_first', 'sponsorship'))
        for line in ('We offer 30 days of holiday and a budget for training.', 'What we offer:\n- Health insurance', 'We help companies with their shops.', 'We are moving to a new office.',
                     'Our team supports payments with Visa and Mastercard.', 'We provide equal opportunities regardless of immigration status.', 'We process applications quickly and get back to you.',
                     'We can only offer contracts to people with a valid work permit.', 'We expect you to arrange your own visa.', 'You must provide proof of your work permit.', 'We cannot help with permits.',
                     'We offer no relocation support.', 'A work permit is not something we can arrange.', 'Relocation is not covered.', 'We offer contracts without visa support.',
                     'Do you need visa sponsorship?', 'Visa sponsorship? Unfortunately not.', 'Relocation: no.', 'We ask for a copy of your work permit before we make an offer.',
                     'Do you have a work permit? Then we want to meet you.', 'We are open to people with a work permit.', 'We expect you to obtain a work permit.', 'How we support you:\n- Mentoring', 'You are responsible for your own visa.', 'Neither relocation nor visa support is offered.'):
            for text in (f'{needs} {line}', f'{line}\n{needs}', f'We do not sponsor visas. {line}'):
                with self.subTest(text=text):
                    self.assertEqual(judged(NEEDS_VISA, job('Berlin, Germany', text))['eligibility_tag'], 'blocked')

        # Help after a refusal is about something else, and the field of a source counts as an offer.
        self.assertEqual(judged(NEEDS_VISA, job('Berlin, Germany', 'We do not sponsor visas. We gladly support you.'))['eligibility_tag'], 'blocked')
        for field in ('visa_sponsorship', 'relocation_support'):
            with self.subTest(field=field):
                self.assertEqual(judged(NEEDS_VISA, job('Berlin, Germany', needs, **{field: True}))['eligibility_tag'], 'check_first')

    def test_any_mention_of_help_keeps_a_job_open(self):
        mentions = (
            # Who it is for and when it applies.
            'Visa sponsorship is available if required.', 'Relocation support if needed.', 'Visa assistance for candidates who require it.', 'Relocation package for candidates who have to move.',
            'We welcome applicants who need sponsorship.', 'If you need a visa, tell us early.', 'You may need a visa. We know how that works.', 'Those who need a visa should contact us first.',
            'Even if you do not have a visa, please apply.', 'Whether or not you hold a visa, we want to talk to you.', 'People with or without a work permit can apply.', 'Candidates without a work permit are welcome.',
            'Work permit required (visa support for people who do not have one).', 'We cannot sponsor student visas. Visa sponsorship is available if required.',
            # Lists and headings.
            'Perks\n- Relocation\n- Gym', 'What you get:\n• Full relocation and visa', '✔ Visa: yes\n✔ Relocation: yes', 'Benefits include: Blue Card, relocation, equipment.', 'Perks: no dress code, relocation, lunch.',
            'Perks: own laptop, relocation, gym.', 'All you need is PHP: visa, flights and a flat are covered.', 'German is not required, relocation to Berlin.', 'International candidates\nOur mobility team guides you.',
            # Facts about the role and the process.
            'This role qualifies for a Skilled Worker visa.', 'The role is Blue Card eligible.', 'Visa process fully managed.', 'Work permit processing is part of the onboarding.', 'We hold a sponsor licence.',
            'We need to apply for your work permit, which takes six weeks.', 'International applicants are welcome and visas are no obstacle.', 'The visa will not be a problem.', 'No visa? No problem.',
            'We pay for your flight and your first month of rent.', 'We have helped 40 people move to Germany.', 'We will get you here.', 'New joiners moving from abroad get a hotel.', 'You would have to move; we pay for it.', 'We cannot employ you in Turkey and offer relocation to Berlin.',
            'The visa process must not scare you.', 'We do not sponsor every visa, only the Blue Card.', 'Visa sponsorship only for senior candidates.', 'Relocation is not a must.', 'Would you like to move to Germany?')
        for rule in ('You must have the right to work in Germany.', 'A valid work permit is required.', 'We do not hire in Turkey.', 'We do not sponsor visas for interns.'):
            self.assertEqual(judged(NEEDS_VISA, job('Berlin, Germany', rule))['eligibility_tag'], 'blocked')
            for line in mentions:
                for text in (f'{rule}\n{line}', f'{line}\n{rule}'):
                    with self.subTest(text=text):
                        result = judged(NEEDS_VISA, job('Berlin, Germany', text))
                        self.assertIn(result['eligibility_tag'], ('check_first', 'sponsorship'))
                        self.assertTrue(result['eligible'])

    def test_an_offer_in_the_title(self):
        for title, tag in (('PHP Developer (Visa Sponsorship)', 'check_first'), ('PHP Developer - Relocation to Berlin', 'check_first'), ('PHP Developer | Visa + Relocation Support', 'check_first'),
                           ('PHP Developer (no visa sponsorship)', 'blocked'), ('PHP Developer (valid work permit required)', 'blocked')):
            for mode in ('remote', 'hybrid', 'onsite', ''):
                with self.subTest(title=title, mode=mode):
                    self.assertEqual(judged(NEEDS_VISA, job('Berlin, Germany', 'A valid work permit is required.', title=title, work_mode=mode))['eligibility_tag'], tag)

    def test_a_refusal_and_a_demand_are_no_help(self):
        for line in ('We are unable to offer visa sponsorship, relocation assistance or remote work.', 'No visa, relocation or housing support.', 'We do not relocate candidates.', 'Unfortunately, relocation is not possible.',
                     'If you require sponsorship, we will not be able to proceed.', 'Should you need a visa, you are responsible for it yourself.', 'Applicants without a visa cannot be considered.',
                     'Please note that this role does not come with visa sponsorship.', 'You must have: a valid visa, a residence permit, German at B2.', 'You need a work permit, a visa or an EU passport.',
                     'Work permit: required. Relocation: none.', 'EU work permit only.', 'Do you need a visa? Then this job is not for you.', 'Relocation? Sorry, no.', 'Visa sponsorship? Not at this time.', 'If you have a valid work permit, please apply.', 'Visa sponsorship? We cannot offer that.', 'You must be willing to relocate to Berlin.', 'We cannot hire candidates who need a visa.', 'Only applicants with a visa get a reply.',
                     'Your own visa is needed.', 'We ask for a copy of your residence permit.', 'We sponsor local meetups and your gym.', 'You will move our shop to a new platform.'):
            for rule in ('You must have the right to work in Germany.', 'We do not hire in Turkey.'):
                for text in (f'{rule}\n{line}', f'{line}\n{rule}'):
                    with self.subTest(text=text):
                        self.assertEqual(judged(NEEDS_VISA, job('Berlin, Germany', text))['eligibility_tag'], 'blocked')

    def test_what_the_employer_provides_you_with_is_no_demand(self):
        for rule in ('You must have the right to work in Germany.', 'A valid work permit is required.'):
            for verb in ('provide', 'offer', 'support', 'help', 'assist'):
                for thing, tag in (('visa sponsorship', 'sponsorship'), ('a work permit', 'sponsorship'), ('relocation', 'check_first')):
                    line = f'We will {verb} you with {thing}.'
                    for text in (f'{rule} {line}', f'{line} {rule}'):
                        with self.subTest(text=text):
                            self.assertEqual(judged(NEEDS_VISA, job('Berlin, Germany', text))['eligibility_tag'], tag)
        # Nobody is named as the employer in the first two, so another rule reads these.
        for line, tag in (('Acme provides you with visa sponsorship.', 'sponsorship'), ('Happy to provide you with a work permit.', 'sponsorship'),
                          ('We will help you with the move to our office in Berlin.', 'check_first')):
            with self.subTest(line=line):
                self.assertEqual(judged(NEEDS_VISA, job('Berlin, Germany', f'You must have the right to work in Germany. {line}'))['eligibility_tag'], tag)
        for line in ('We welcome candidates with a valid work permit.', 'This job is for those with a work permit.', 'This job is for those of you with a work permit.', 'You have a valid visa.', 'You must have a visa.',
                     'We offer contracts to those of you with a work permit.', 'We provide you with contracts for people with a work permit.', 'We will not provide you with visa sponsorship.',
                     # Without a verb of help before "you" the employer gives nothing.
                     'This job is open to you with a work permit.', 'You with a work permit may apply.', 'We can relocate you with a work permit.', 'This support engineer role is open to you with a work permit.',
                     # "To you with" is no offer, whether the word before it is a verb or a noun.
                     'We offer help to you with a work permit.', 'Our offer to you with a work permit is a fixed-term contract.', 'We provide onboarding support to you with a work permit.',
                     'We only offer onboarding support to you with a work permit. We cannot help you obtain one.', 'Can you accept our offer to you with a work permit?',
                     'We offer onboarding support to you with a work permit and help desk support to you with a residence card.'):
            with self.subTest(line=line):
                self.assertEqual(judged(NEEDS_VISA, job('Berlin, Germany', f'You must have the right to work in Germany. {line}'))['eligibility_tag'], 'blocked')
        titled = job('Berlin, Germany', 'You must have the right to work in Germany.', title='Job offer to you with a work permit')
        self.assertEqual(judged(NEEDS_VISA, titled)['eligibility_tag'], 'blocked')

    def test_help_for_others_is_no_sponsorship(self):
        for line in ('We build software that helps companies handle work permits.', 'You will help users with their visa applications.', 'Our clients provide visa services to travellers.',
                     'We process applications from permit holders first.', 'Sponsorship of open source is something we do; visas are not.', 'We sponsor local meetups and pay conference fees.'):
            for rule in ('You must have the right to work in Germany.', 'A valid work permit is required.'):
                with self.subTest(line=line, rule=rule):
                    self.assertIn(judged(NEEDS_VISA, job('Berlin, Germany', f'{rule} {line}'))['eligibility_tag'], ('check_first', 'blocked'))

    def test_what_a_source_says_does_not_replace_check_first(self):
        text = 'We cannot hire in Turkey. Relocation support is available.'
        board = job('Remote - Worldwide', text, work_mode='remote', remote_places=['Turkey'], remote_offsets=[], remote_scope='remote')
        self.assertEqual(judged(NEEDS_VISA, board)['eligibility_tag'], 'check_first')
        company = job('Berlin, Germany', text) | {'company_sponsorship': {'quote': 'We offer visa sponsorship.'}}
        self.assertEqual(judged(NEEDS_VISA, company)['eligibility_tag'], 'check_first')

    def test_a_vague_offer_is_no_promise(self):
        for line in ('We sponsor visas for senior roles.', 'We sponsor visas for our Madrid office.', 'We may be able to sponsor your visa.', 'Relocation package provided.', 'You need the right to work in Germany, and we help you get it.'):
            with self.subTest(line=line):
                self.assertEqual(judged(NEEDS_VISA, job('Berlin, Germany', 'A work permit for Germany is required. ' + line))['eligibility_tag'], 'check_first')

    def test_wording_that_asks_for_nothing(self):
        for line in ('Some colleagues have a work permit for Germany.', 'You do not need to have a work permit for Germany.'):
            with self.subTest(line=line):
                self.assertEqual(judged(NEEDS_VISA, job('Berlin, Germany', line))['eligibility_tag'], 'check_first')
        refused = job('Berlin, Germany') | {'company_sponsorship': {'quote': 'We do not offer visa sponsorship.'}}
        self.assertEqual(judged(NEEDS_VISA, refused)['eligibility_tag'], 'check_first')


class RemoteWordingTests(unittest.TestCase):
    def test_when_a_posting_without_a_work_mode_is_remote(self):
        role = ' We do not offer this role in Turkey.'
        self.assertEqual(judged(NEEDS_VISA, job('EMEA', 'You join our remote team.' + role))['eligibility_tag'], 'blocked')
        self.assertEqual(judged(NEEDS_VISA, job('Berlin, Germany', 'You work remotely on two days.' + role))['eligibility_tag'], 'check_first')

    def test_a_role_at_home(self):
        self.assertEqual(judged(ALEX, job('Remote', 'This is a Portugal role.', work_mode='remote'))['eligibility_tag'], 'remote')
        self.assertEqual(judged(ALEX, job('Remote - Worldwide', 'Open to candidates outside the EU.', work_mode='remote'))['eligibility_tag'], 'check_first')
        # A job at home names home for many reasons.
        self.assertEqual(judged(NEEDS_VISA, job('Istanbul, Turkey', 'Unfortunately, Turkish applicants wait longer.', work_mode='onsite'))['eligibility_tag'], '')

    def test_a_text_without_sentence_ends_is_cut(self):
        text = 'we do not hire people who live outside Turkey ' * 400
        pieces = split_sentences(text)
        self.assertLessEqual(max(map(len, pieces)), LONGEST_SENTENCE)
        self.assertEqual(' '.join(pieces).split(), text.split())
        self.assertEqual(split_sentences('One. Two!\nThree'), ['One.', 'Two!', 'Three'])


class LanguageNameTests(unittest.TestCase):
    def test_other_names_of_a_language_count(self):
        for name, wanted in (('mandarin', 'Mandarin'), ('mandarin', 'Chinese'), ('chinese', 'Mandarin'), ('farsi', 'Farsi'), ('farsi', 'Persian'), ('persian', 'Farsi')):
            with self.subTest(name=name, wanted=wanted):
                self.assertEqual(language_gate(f'Fluent {wanted} required.', ['english', name]), ([], []))
        self.assertEqual(language_gate('Fluent Mandarin required.', ['english', 'farsi']), (['chinese'], []))

    def test_warnings_about_languages(self):
        hint = 'Verify the working language for this posting.'
        self.assertIn(hint, judged(ALEX, job('Berlin, Germany', 'PHP, Erfahrung mit Symfony.'))['warnings'])
        self.assertNotIn(hint, judged(ALEX | {'languages': ['german']}, job('Berlin, Germany', 'PHP, Erfahrung mit Symfony.'))['warnings'])
        self.assertNotIn(hint, judged(ALEX | {'languages': ['deutsch']}, job('Berlin, Germany', 'PHP, Erfahrung mit Symfony.'))['warnings'])
        # A job that is closed for another reason still says which language it asks for.
        self.assertIn('Required language outside the search criteria: german.',
                      judged(ALEX, job('Toronto, Canada', 'Build PHP services. Fluent German required.'))['warnings'])


class SponsorshipLabelTests(unittest.TestCase):
    def test_the_employers_own_site_helps_only_someone_who_needs_a_visa(self):
        # The time zone is unsure, so the posting is Check first for both people.
        posting = job('Berlin, Germany', work_mode='remote', remote_scope='check_first', remote_timezone_uncertain=True)
        posting['company_sponsorship'] = {'quote': 'We offer visa sponsorship.'}
        self.assertEqual(judged(ALEX, posting)['eligibility_tag'], 'check_first')
        self.assertEqual(judged(NEEDS_VISA, posting)['eligibility_tag'], 'sponsorship')
        plain = job('Berlin, Germany') | {'company_sponsorship': posting['company_sponsorship']}
        self.assertEqual(judged(ALEX, plain)['eligibility_tag'], '')
        self.assertEqual(judged(NEEDS_VISA, plain)['eligibility_tag'], 'sponsorship')


class ApplicationRegionTests(unittest.TestCase):
    def test_regions_follow_the_location(self):
        application = dict(role='PHP Developer', source='test')
        for posting, area, region, eligibility in (
            (dict(countries=['PT']), ALEX, 'Portugal', 'Portugal'), (dict(countries=['DE']), ALEX, 'Europe', 'No visa needed'),
            (dict(countries=['US']), ALEX, 'Other', 'Unknown'),
            (dict(countries=['US']), ALEX | {'look_in': ['US']}, 'United States', 'Unknown'),
            (dict(countries=['TR']), NEEDS_VISA, 'Turkey', 'Turkey'),
            (dict(countries=['CA'], eligibility_tag='remote'), ALEX, 'International remote', 'remote'),
        ):
            with self.subTest(posting=posting, home=area['country']):
                found = dimensions(application, posting, area)
                self.assertEqual((found['region'], found['eligibility']), (region, eligibility))


class NeedsVisaTests(unittest.TestCase):
    def test_every_reason_names_the_stored_home(self):
        live_as(self, NEEDS_VISA)
        result = evaluate(job('Berlin, Germany'))
        self.assertEqual((result['eligible'], result['eligibility_tag']), (True, 'check_first'))
        self.assertIn('Turkey', result['eligibility_reason'])
        self.assertTrue(evaluate(job('Izmir, Türkiye', work_mode='onsite'))['eligible'])
        self.assertFalse(evaluate(job('Ankara, Turkey', work_mode='onsite'))['eligible'])


class CountriesFileTests(unittest.TestCase):
    def test_entries(self):
        entries = json.loads((Path(__file__).resolve().parents[1] / 'content' / 'countries.json').read_text(encoding='utf-8'))['countries']
        codes = [entry['code'] for entry in entries]
        self.assertEqual(len(codes), len(set(codes)))
        self.assertGreaterEqual(len(codes), 249)
        regions = {'eu', 'eea', 'europe', 'emea', 'mena', 'africa', 'asia', 'apac', 'oceania', 'americas', 'north-america', 'latam'}
        for entry in entries:
            with self.subTest(code=entry['code']):
                self.assertRegex(entry['code'], r'^[A-Z]{2}$')
                self.assertTrue(entry['name'].strip())
                self.assertTrue(entry['regions'])
                self.assertTrue(entry['people'] and all(word.strip() for word in entry['people']))
                self.assertLessEqual({*entry['regions'], *entry.get('partly', [])}, regions)

    def test_known_memberships(self):
        for region, inside, outside in (('eu', 'PT DE', 'GB TR CH NO'), ('europe', 'GB TR PT', 'US AE'), ('emea', 'TR AE PT', 'US JP'),
                                        ('north-america', 'US CA', 'BR'), ('americas', 'US BR', 'PT'), ('latam', 'BR MX', 'US'),
                                        ('apac', 'JP AU', 'DE')):
            with self.subTest(region=region):
                self.assertLessEqual(set(inside.split()), location.members(region))
                self.assertFalse(set(outside.split()) & location.members(region))

    def test_places_in_a_text(self):
        for text, codes in (('Lisbon', {'PT'}), ('Türkiye', {'TR'}), ('Austin, TX 78701', {'US'}), ('US or UK', {'US', 'GB'}),
                            ('join us in Berlin', {'DE'}), ('Remote', set())):
            with self.subTest(text=text):
                self.assertEqual(location.countries_in(text), codes)

    def test_in_europe(self):
        for place, answer in (('Porto, Portugal', True), ('London, UK', True), ('Remote, EMEA', True), ('Boston, MA', False), ('Remote', False)):
            with self.subTest(place=place):
                self.assertEqual(in_europe(job(place)), answer)


class QueryTests(unittest.TestCase):
    def setUp(self):
        work_as(self)

    def test_the_region_comes_from_the_location(self):
        live_as(self, ALEX)
        linkedin = {place for _, place, *_ in criteria.queries_for('linkedin')}
        self.assertEqual(linkedin, {'Portugal', 'Europe'})
        self.assertEqual({code for _, code in criteria.queries_for('freehire')}, {'PT', 'eu'})
        self.assertEqual(criteria.queries_for('kariyer'), [])
        live_as(self, ALEX, look_in=['GB'])
        self.assertEqual({place for _, place, *_ in criteria.queries_for('linkedin')}, {'Portugal'})
        self.assertIn(['PHP', 'GB'], criteria.queries_for('freehire'))
        live_as(self, NEEDS_VISA)
        self.assertEqual(criteria.queries_for('kariyer'), ['Symfony', 'Backend Developer', 'PHP'])

    def asked(self, person, queries=None):
        """The query and place of every freehire search."""
        live_as(self, person)
        if queries:
            criteria.save({'search_queries': {'freehire': queries}})
        urls = []
        with patch('next_chapter.jobs.job_sources.fetch', side_effect=lambda url: urls.append(parse_qs(urlsplit(url).query)) or '{"data": []}'):
            freehire(7)
        return [(url['q'][0], (url.get('countries') or url['regions'])[0]) for url in urls]

    def test_single_countries_never_push_out_the_home_queries(self):
        asked = self.asked(ALEX | {'look_in': ['DE', 'NL', 'FR', 'IE', 'ES', 'GB']})
        self.assertEqual(asked[:3], [('Symfony', 'PT'), ('Backend Developer', 'PT'), ('PHP', 'PT')])
        self.assertEqual(len(asked), 6)
        asked = self.asked(ALEX | {'look_in': ['GB', 'EUROPE', 'US']}, ['PHP', 'Python'])
        self.assertEqual(set(asked[:4]), {('PHP', 'PT'), ('PHP', 'eu'), ('Python', 'PT'), ('Python', 'eu')})

    def test_a_fixed_place_outside_the_location_is_not_asked(self):
        self.assertEqual(self.asked(ALEX, [['PHP', 'JP'], ['PHP', 'PT']]), [('PHP', 'PT')])

    def test_a_broad_facet_is_no_proof_of_a_job_at_home(self):
        live_as(self, ALEX)
        posting = dict(title='PHP Developer', company='Acme', url='https://jobs.example.com/3', countries=['DE', 'PT'], description='Build PHP services.')
        for place, countries in (('Berlin', ['DE']), ('Lisbon or Berlin', ['DE', 'PT']), ('EMEA', ['DE', 'PT'])):
            with self.subTest(place=place), patch('next_chapter.jobs.job_sources.fetch', return_value=json.dumps({'data': [posting | {'location': place}]})):
                self.assertEqual(freehire(7)[0][0]['countries'], countries)

    def test_relocate_opens_only_places_of_the_location(self):
        page = ''.join(f'<a href="/{place}/city/acme/php-developer-{number}">PHP developer</a>' for number, place in enumerate(('germany', 'japan', 'portugal'), 100))
        for person, opened in ((ALEX, {'germany', 'portugal'}), (home('JP'), {'japan'})):
            live_as(self, ALEX, **person)
            urls = []
            with self.subTest(home=person['country']), patch('next_chapter.jobs.job_sources.fetch', side_effect=lambda url: page if 'search' in url else urls.append(url) or ''):
                collect('Relocate.me', {})
                self.assertEqual({urlsplit(url).path.split('/')[1] for url in urls}, opened)

    def test_the_prompt_names_home_and_the_places(self):
        live_as(self, ALEX, look_in=['EUROPE', 'US'])
        with patch('next_chapter.jobs.job_evaluation.codex_json', return_value={'jobs': []}) as ask:
            evaluate_with_claude('Profile', [job('Berlin, Germany') | {'id': 1}], Path('.'))
        prompt = ' '.join(ask.call_args.args[0].split())
        self.assertIn('Never infer permission to work from Portugal.', prompt)
        self.assertIn('targeting of Portugal or Europe or United States', prompt)
        self.assertIn('remote-from-Portugal', prompt)

    def test_a_wrong_region_token_is_refused(self):
        with self.assertRaises(ValueError):
            criteria.validate({'search_queries': {'linkedin': [['PHP', '{nowhere}']]}})


class LocationApiTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.file = self.root / 'search-criteria.json'
        environment = patch.dict(os.environ, {'JOB_CRITERIA_FILE': str(self.file)})
        environment.start()
        self.addCleanup(environment.stop)
        self.app = create_app(self.root / 'tracker.db')
        work_as(self)
        self.client = TestClient(self.app, base_url='http://localhost', follow_redirects=False)
        self.radar = self.app.state.job_radar

    def test_nothing_saved_yet(self):
        self.assertEqual(self.client.get('/api/location').json(), dict(
            country='', cities=[], other_cities='remote_only', visa_free=[], look_in=[], languages=['english']))
        self.assertFalse(self.file.exists())

    def test_a_good_save_keeps_the_other_criteria(self):
        self.client.put('/api/jobs/criteria', json={'experience_years': 7})
        response = self.client.put('/api/location', json=ALEX)
        self.assertEqual((response.status_code, response.json()), (200, ALEX))
        self.assertEqual(self.client.get('/api/location').json(), ALEX)
        payload = self.client.get('/api/jobs/criteria').json()
        self.assertEqual((payload['criteria']['experience_years'], payload['criteria']['location']), (7, ALEX))
        # Saving or resetting the rules never forgets where the user lives.
        self.client.put('/api/jobs/criteria', json={'experience_years': 6})
        self.assertEqual(self.client.get('/api/location').json(), ALEX)
        self.client.post('/api/jobs/criteria/reset', json={})
        self.assertEqual(self.client.get('/api/location').json(), ALEX)
        self.assertFalse(self.client.get('/api/jobs/criteria').json()['custom'])

    def test_a_save_judges_stored_jobs_again(self):
        self.client.put('/api/location', json=ALEX)
        self.radar.ingest([job('Berlin, Germany')], 'test')
        self.assertEqual(self.radar.jobs()[0]['eligibility_tag'], '')
        self.client.put('/api/location', json=NEEDS_VISA)
        self.assertEqual(self.radar.jobs()[0]['eligibility_tag'], 'check_first')

    def test_each_rule_is_checked_on_both_routes(self):
        self.client.put('/api/location', json=ALEX)
        broken = dict(country=('pt', 'XX', 'Portugal', None, 5, ['PT']),
                      cities=('Lisbon', ['x'] * 11, ['x' * 61], [''], [5]),
                      other_cities=('sometimes', '', None, ['any']),
                      visa_free=('EU', ['pt'], ['XX'], ['ASIA'], [5], ['PT'] * 41),
                      look_in=('EUROPE', ['eu'], ['XX'], [None], ['PT'] * 41),
                      languages=('english', [], ['English'], ['x'] * 9, [5], ['en1']))
        for field, values in broken.items():
            for value in values:
                for route, body in (('/api/location', ALEX | {field: value}), ('/api/jobs/criteria', {'location': ALEX | {field: value}})):
                    with self.subTest(field=field, value=value, route=route):
                        response = self.client.put(route, json=body)
                        self.assertEqual(response.status_code, 400)
                        self.assertRegex(response.json()['error'], rf'^{field}\b.*\.$')
        self.assertEqual(self.client.get('/api/location').json(), ALEX)

    def test_the_whole_object_with_known_fields_only(self):
        for body, word in ((ALEX | {'planet': 'Mars'}, 'planet'), ({'country': 'PT'}, 'cities'), ([], 'location'), ('PT', 'location')):
            with self.subTest(body=body):
                response = self.client.put('/api/location', json=body)
                self.assertEqual(response.status_code, 400)
                self.assertIn(word, response.json()['error'])

    def test_an_older_file_keeps_working(self):
        self.file.write_text(json.dumps({'experience_years': 9, 'locations': {
            'home_cities': ['lisbon'], 'other_cities': ['porto'], 'usa': {'enabled': True, 'require_visa_sponsorship': True}},
            'search_queries': {'freehire': [['PHP', 'eu'], 'Django']}}), encoding='utf-8')
        rules = criteria.current()
        self.assertEqual((rules['experience_years'], rules['location']['country']), (9, ''))
        self.assertEqual(rules['locations'], criteria.DEFAULTS['locations'])
        self.assertEqual(self.client.put('/api/location', json=ALEX).status_code, 200)
        self.assertEqual(criteria.current()['experience_years'], 9)
        self.assertEqual(criteria.queries_for('freehire'), [['PHP', 'eu'], ['Django', 'eu'], ['Django', 'PT']])

    def test_a_broken_criteria_file_is_never_replaced(self):
        self.file.write_text('{"experience_years": 9,}', encoding='utf-8')
        self.assertEqual(self.client.put('/api/location', json=ALEX).status_code, 400)
        self.assertEqual(self.file.read_text(encoding='utf-8'), '{"experience_years": 9,}')
        self.client.post('/api/jobs/criteria/reset', json={})
        self.assertEqual(self.client.put('/api/location', json=ALEX).status_code, 200)

    def test_a_city_pasted_from_a_web_page(self):
        response = self.client.put('/api/location', json=ALEX | {'cities': ['New\u00a0York', 'علی\u200cآباد']})
        self.assertEqual((response.status_code, response.json()['cities']), (200, ['New York', 'علی\u200cآباد']))
        for city in ('\u00a0', '\u200c', 'Lisbon\u200b', 'Lisbon\u202e'):
            with self.subTest(city=city):
                self.assertEqual(self.client.put('/api/location', json=ALEX | {'cities': [city]}).status_code, 400)

    def test_text_that_cannot_be_saved_never_empties_the_file(self):
        self.client.put('/api/jobs/criteria', json={'experience_years': 9})
        self.client.put('/api/location', json=ALEX)
        before = self.file.read_bytes()
        for field, value in (('cities', ['\ud800']), ('cities', ['Lis\nbon']), ('cities', ['Lisbon\t']), ('cities', ['Lisbon\x00']),
                             ('languages', ['\ud800']), ('languages', ['eng\nlish']), ('languages', ['english\n']), ('languages', ['english\t'])):
            for route, body in (('/api/location', ALEX | {field: value}), ('/api/jobs/criteria', {'location': ALEX | {field: value}})):
                with self.subTest(value=value, route=route):
                    response = self.client.put(route, content=json.dumps(body), headers={'Content-Type': 'application/json'})
                    self.assertEqual(response.status_code, 400)
                    self.assertRegex(response.json()['error'], rf'^{field}\b.*\.$')
                    self.assertEqual(self.file.read_bytes(), before)
        response = self.client.put('/api/jobs/criteria', content=json.dumps({'gap_terms': ['\ud800']}), headers={'Content-Type': 'application/json'})
        self.assertEqual((response.status_code, response.json()['error']), (400, 'The criteria hold a character that cannot be saved.'))
        self.assertEqual(self.file.read_bytes(), before)

    def test_a_write_that_stops_halfway_leaves_the_old_file(self):
        self.client.put('/api/location', json=ALEX)
        self.client.put('/api/jobs/criteria', json={'experience_years': 9})
        before, names = self.file.read_bytes(), {path.name for path in self.root.iterdir()}
        # The first write is the backup, the second one the file itself.
        for writes in ([OSError('disk full')], [None, OSError('disk full')]):
            with self.subTest(writes=len(writes)), patch('next_chapter.jobs.criteria.os.fsync', side_effect=writes) as sync, self.assertRaises(OSError):
                criteria.save({'experience_years': 8})
            self.assertEqual(sync.call_count, len(writes))
            self.assertEqual((self.file.read_bytes(), {path.name for path in self.root.iterdir()}), (before, names))

    def test_a_page_loaded_before_the_location_keeps_it(self):
        early = self.client.get('/api/jobs/criteria').json()['criteria']
        self.client.put('/api/location', json=ALEX)
        response = self.client.put('/api/jobs/criteria', json=early | {'experience_years': 8})
        self.assertEqual(response.json()['criteria']['location'], ALEX)
        rules = criteria.current()
        self.assertEqual((rules['experience_years'], rules['location']), (8, ALEX))
        # Only the location's own route takes the home country away.
        self.assertEqual(self.client.put('/api/location', json=criteria.DEFAULTS['location']).status_code, 200)
        self.assertEqual(criteria.current()['location']['country'], '')

    def test_no_home_country_stops_before_anything_starts(self):
        sentence = 'Set where you live in Settings first.'
        with patch('next_chapter.jobs.job_sources.fetch', side_effect=AssertionError('downloaded')), patch.object(
            JobRadar, 'check_source', side_effect=AssertionError('checked a source')) as check, patch(
            'next_chapter.jobs.job_search.evaluate_with_claude', side_effect=AssertionError('called the AI')) as ai:
            result = self.radar.run(force=True)
            self.assertEqual((result['errors'], result['checked_sources']), ([sentence], []))
            with self.assertRaisesRegex(RuntimeError, re.escape(sentence)):
                self.radar.evaluate_candidates()
            response = self.client.post('/api/jobs/search', json={})
            self.assertEqual((response.status_code, response.json()['error']), (400, sentence))
            check.assert_not_called()
            ai.assert_not_called()
        self.assertIsNone(self.radar.settings()['last_run_day'])
        self.assertEqual(self.client.get('/api/jobs/status').json()['run_error'], sentence)
        self.assertEqual(evaluate(job('Berlin, Germany'))['warnings'][0], sentence)
        self.client.put('/api/location', json=ALEX)
        self.assertEqual(self.client.get('/api/jobs/status').json()['run_error'], '')

    def test_a_national_site_runs_only_for_users_who_look_there(self):
        self.client.put('/api/sources', json={'off': [], 'opt_in': ['Kariyer.net']})
        for person, changes, runs in ((ALEX, dict(look_in=['EU']), False), (ALEX, dict(look_in=['TR']), True), (NEEDS_VISA, dict(look_in=[]), True)):
            with self.subTest(person=person['country'], changes=changes):
                self.client.put('/api/location', json=person | changes)
                with patch.object(JobRadar, 'check_source', return_value=([], [], '')) as check:
                    self.radar.run(force=True, evaluate_ai=False)
                self.assertEqual('Kariyer.net' in {call.args[0] for call in check.call_args_list}, runs)
                self.assertEqual('Kariyer.net' in active_sources(), runs)
                row = next(row for row in self.client.get('/api/jobs/status').json()['sources'] if row['source'] == 'Kariyer.net')
                self.assertEqual((bool(row['enabled']), row['places']), (runs, 'Turkey'))

    def test_every_source_says_which_places_it_serves(self):
        self.client.put('/api/location', json=ALEX)
        for row in self.client.get('/api/jobs/status').json()['sources']:
            with self.subTest(source=row['source']):
                self.assertTrue(row['places'])

    def test_freehire_asks_for_the_places_of_the_location(self):
        self.client.put('/api/location', json=ALEX)
        asked = []
        with patch('next_chapter.jobs.job_sources.fetch', side_effect=lambda url, *args, **kwargs: asked.append(url) or '{"data": []}'):
            try:
                list(freehire(30)[0])
            except RuntimeError:
                pass
        self.assertTrue(asked)
        self.assertFalse([url for url in asked if re.search(r'\btr\b', url, re.I)])


class ClockTests(unittest.TestCase):
    def test_the_computer_clock_decides_the_day(self):
        late = datetime(2026, 7, 14, 23, 30, tzinfo=timezone(timedelta(hours=-3)))
        with at(late):
            self.assertEqual(location.local_time().date().isoformat(), '2026-07-14')
            self.assertEqual(location.local_time(datetime(2026, 7, 15, 3, 30, tzinfo=timezone.utc)).date().isoformat(), '2026-07-15')
        self.assertIsNotNone(location.local_time().tzinfo)

    def test_the_daily_run_follows_the_computer_clock(self):
        zone = timezone(timedelta(hours=-3))
        with tempfile.TemporaryDirectory() as folder:
            radar = create_app(Path(folder) / 'tracker.db').state.job_radar
            for clock, due in (((6, 30), False), ((7, 30), True)):
                with self.subTest(clock=clock), at(datetime(2026, 7, 14, *clock, tzinfo=zone)):
                    self.assertTrue(now().startswith('2026-07-14T0') and now().endswith('-03:00'), now())
                    self.assertEqual(radar.daily_due(), due)
