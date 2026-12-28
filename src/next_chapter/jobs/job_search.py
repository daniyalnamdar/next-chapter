"""Job inbox and monitor built around MadsLorentzen/ai-job-search portal CLIs.

Vacancies are not applications. Results remain in the local tracker.
"""
import hashlib
import html
import json
import os
import re
import sqlite3
import threading
import unicodedata
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import Request
from next_chapter import ROOT
from next_chapter.jobs.job_sources import NATIONAL_SITES, collect, description_text, freehire, recent
from next_chapter.jobs import linkedin_reader
from next_chapter.jobs.job_supply import REMOTE_SOURCES, remote_jobs, remote_scope, source_scope, watchlist
from next_chapter.jobs.job_gates import (EXCLUDED, GATES_VERSION, NO_SPONSOR, READ_FIRST, excluded_by_location, hints_other_language, language_gate,
                                         mentions_visa_support, required_years, shut_out, sponsorship, unless_offered)
from next_chapter.jobs.job_evaluation import band, evaluate_with_claude, posting_revision
from next_chapter.jobs.location import (COUNTRIES, NAMES, NOT_SET, countries_in, country_name, either, folded, members, reach, region_holds,
                                        regions_in)
from next_chapter.materials.user_profile import check_fields
from next_chapter.jobs import criteria as criteria_config
from next_chapter.jobs import location as location_config
from next_chapter.web.answers import answer, json_body, refused

CAREER = Path(os.environ.get('JOB_CAREER_WORKSPACE', str(ROOT / 'data' / 'workspace')))
UTC = timezone.utc
# Every source with a plain note of the places it serves.
SOURCES = {
    'freehire': 'Your home country and the places you look in',
    **{site: country_name(code) for site, code in NATIONAL_SITES.items()},
    'Arbeitnow': 'Europe, employers that sponsor visas',
    'Relocate.me': 'The places you look in, employers that help with relocation',
    'WeAreDevelopers': 'Worldwide, mostly Europe',
    'Landing.jobs': 'Europe',
    **{board: 'Remote jobs worldwide' for board in REMOTE_SOURCES},
    'Company career pages': 'Wherever the companies on your watchlist hire',
    'LinkedIn': 'The places of your LinkedIn searches',
}
# The sources that are off until the user switches them on, each with the sentence that is shown under it.
OPT_IN = {
    'Kariyer.net': ('Kariyer.net offers no feed for programs and its terms give no permission for them. Switched on, the app reads '
                    'up to 4 of its search pages and up to 8 job pages in a search.'),
    'Relocate.me': ('Relocate.me offers no feed for programs and its terms say nothing about them. Switched on, the app reads '
                    'one of its search pages and up to 4 job pages in a search.'),
    'Landing.jobs': ("Landing.jobs' terms do not allow programs to read its pages. Switched on, the app reads its public job list "
                     'once in a search and up to 8 job pages, where its robots file allows.'),
    'LinkedIn': linkedin_reader.NOTICE,
}
POSTING_FIELDS = ('seniority', 'employment_type', 'visa_sponsorship', 'relocation_support',
                  'remote_countries', 'remote_scope', 'remote_timezone_uncertain', 'remote_places', 'remote_offsets', 'expires_at', 'application_url', 'ats_company_website', 'company_sponsorship')


def now():
    return location_config.local_time().isoformat()


def timestamp(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)
    except (TypeError, ValueError):
        return None


def local_day(value):
    instant = timestamp(value)
    return location_config.local_time(instant).date() if instant else None


def available_sources():
    """The sources this user can have: a site that serves one country is there only when that country is home or looked in."""
    area = criteria_config.current()['location']
    return [source for source in SOURCES if source not in NATIONAL_SITES or NATIONAL_SITES[source] in reach(area, 'look_in')]


def switched_on(source, rules):
    # sources_off wins: a stored sources_on could name one of these before it meant anything.
    return source not in rules['sources_off'] and (source not in OPT_IN or source in rules['sources_on'])


def active_sources():
    rules = criteria_config.current()
    return [source for source in available_sources() if switched_on(source, rules)]


def source_notice(source):
    return {'notice': OPT_IN[source]} if source in OPT_IN else {}


def takeability_tier(job):
    return {'': 0, 'remote': 0, 'sponsorship': 1, 'check_first': 2}.get(job['eligibility_tag'], 3)


def publication_order(job):
    return timestamp(job['published_at']) or datetime.min.replace(tzinfo=UTC)


def ranked_order(job):
    entry = job['evaluation']
    return (entry['band'] in ('Apply', 'Apply with gaps'), -takeability_tier(job), entry['score'], publication_order(job))


def clean(value):
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]*>', ' ', str(value or '')))).strip()


def canonical(value):
    p = urlsplit(str(value or '').strip())
    if p.scheme not in ('http', 'https') or not p.hostname or p.username or p.password:
        raise ValueError('Job URL must be an HTTP(S) link without credentials.')
    query = [(k, v) for k, v in parse_qsl(p.query) if not k.lower().startswith('utm_') and k.lower() not in {'trk','trackingid','ref','source'}]
    if p.hostname in ('linkedin.com','www.linkedin.com') or p.hostname.endswith('.linkedin.com'):
        match = re.search(r'/jobs/view/(?:[^/]*-)?(\d+)/?$',p.path)
        if match:
            return 'https://www.linkedin.com/jobs/view/'+match[1]
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip('/'), urlencode(query), ''))


def normalize(raw, source):
    if not isinstance(raw, dict):
        raise ValueError('Each job must be an object.')
    title, company = clean(raw.get('title') or raw.get('role')), clean(raw.get('company'))
    if not title or not company:
        raise ValueError('Job title and company are required.')
    description = description_text(raw.get('description'))
    supplied_url = raw.get('url') or raw.get('job_url')
    url = canonical(supplied_url)
    countries = raw.get('countries') or []
    if isinstance(countries, str):
        countries = [countries]
    location = clean(raw.get('location'))
    countries = {code for c in countries if c for code in NAMES.get(folded(str(c).strip()), {str(c).strip().upper()})}
    countries = countries or countries_in(location)
    mode = clean(raw.get('work_mode') or raw.get('work_model')).lower()
    if mode not in {'remote','hybrid','onsite'}:
        mode = 'remote' if re.search(r'\b(fully remote|100% remote|remote)\b', location.lower()) else 'unknown'
    job = dict(title=title, company=company, url=url, location=location, countries=sorted(set(countries)), work_mode=mode,
               description=description, source=source, source_id=str(raw.get('id') or ''), published_at=str(raw.get('date') or raw.get('published_at') or ''),
               skills=raw.get('skills') if isinstance(raw.get('skills'), list) else [], active=raw.get('active', True) is not False)
    for key, value in {
        'seniority': clean(raw.get('seniority')),
        'employment_type': clean(raw.get('employment_type') or raw.get('employmentType')),
        'visa_sponsorship': raw.get('visa_sponsorship'),
        'relocation_support': raw.get('relocation_support'),
    }.items():
        if value in ('', None) or (key in ('visa_sponsorship', 'relocation_support') and type(value) is not bool):
            continue
        job[key] = value
    if isinstance(raw.get('remote_countries'), list):
        job['remote_countries'] = sorted({code.upper() for code in raw['remote_countries']
                                         if isinstance(code, str) and re.fullmatch('[A-Za-z]{2}', code)})
    if raw.get('remote_scope') in ('remote', 'blocked', 'check_first') and mode == 'remote':
        job['remote_scope'] = raw['remote_scope']
        # What the source said, so that the scope can be judged again when the user moves.
        for key in ('remote_places', 'remote_offsets'):
            if isinstance(raw.get(key), list):
                job[key] = raw[key][:300]
    if type(raw.get('remote_timezone_uncertain')) is bool:
        job['remote_timezone_uncertain'] = raw['remote_timezone_uncertain']
    if timestamp(raw.get('expires_at')):
        job['expires_at'] = str(raw['expires_at'])
    if source == 'Himalayas' and urlsplit(url).hostname == 'himalayas.app':
        job['application_url'] = str(supplied_url).strip()
    if source == 'Company career pages' and isinstance(raw.get('ats_company_website'), str):
        job['ats_company_website'] = raw['ats_company_website'][:300]
    if raw.get('date_approximate') is True:
        job['date_approximate'] = True
    if raw.get('date_basis') == 'captured':
        job['date_basis'] = 'captured'
    # Company/title/location identity catches the same vacancy across boards;
    # URLs provide a second identity and distinct locations remain distinct.
    identity = '|'.join(clean(job[k]).casefold() for k in ('company','title','location'))
    job['fingerprint'] = hashlib.sha256(identity.encode()).hexdigest()
    return job


def in_europe(job):
    if job['countries']:
        return any(region_holds('europe', code) for code in job['countries'])
    return bool(re.search(r'\b(europe|european union|eu|eea|emea)\b', job['location'], re.I))


def capped_score(score, result):
    if not result['eligible']:
        return 0
    return min(score, 74) if result.get('eligibility_tag') == 'check_first' or result.get('level_tag') == 'stretch' else score


def evaluate(job, rules=None):
    rules = rules or criteria_config.current()
    text = (job['title'] + ' ' + job['description'] + ' ' + ' '.join(map(str, job['skills']))).casefold()
    area = rules['location']
    home, name = area['country'], country_name(area['country'])
    free, look = reach(area, 'visa_free'), reach(area, 'look_in') - {home}
    judged = source_scope(job['remote_places'], job.get('remote_offsets'), area) if 'remote_places' in job else {}
    job = job | judged
    scope, remote = job.get('remote_scope'), job['work_mode'] == 'remote'
    in_home_city = bool(re.search(rf"(?<!\w)(?:{either(map(folded, area['cities']))})(?!\w)", folded(job['location'])))
    countries = set(job['countries']) or ({home} if in_home_city else set())
    abroad = countries - {home}
    named = [members(region) for region in regions_in(job['location'])] if not countries else []
    at_home = home in countries and (in_home_city or remote or area['other_cities'] == 'any') and not (remote and excluded_by_location(job, home, free))
    visa_free = at_home or bool(abroad & free) or any(region <= free for region in named)
    looked_in = bool(abroad & look) or any(region & look for region in named)
    warnings, gaps, evidence = [], [], []
    eligible, reason = True, ''
    tag, eligibility_reason, speaks_to_home = '', '', False
    if scope or (remote and not at_home) or (looked_in and not visa_free):
        us_only = 'US' in countries and not abroad & look - {'US'}
        tag, eligibility_reason, speaks_to_home = sponsorship(job, area, not visa_free, rules['locations']['usa'] if us_only else {})
        visa_free = visa_free or bool(eligibility_reason and not tag)  # Limited to a place without a visa.
        remote_countries = job.get('remote_countries')
        if tag == 'remote' and remote_countries and home not in remote_countries:
            tag, eligibility_reason = ('', '') if visa_free else ('check_first', (
                f'The posting mentions cross-border remote work, but the source country list omits {name}. Confirm with the employer.'))
    elif home:
        # An exclusion also counts where no visa question comes up. A job at home names home for many other reasons.
        kept_out = shut_out(job, home, free)
        if kept_out == 'closed':
            tag, eligibility_reason = 'blocked', EXCLUDED.format(name)
        elif kept_out == 'unclear' and not (at_home and not abroad):
            tag, eligibility_reason = 'check_first', READ_FIRST.format(name)
    if scope == 'blocked':
        tag, eligibility_reason = 'blocked', f'The source location or time-zone restriction excludes {name}.'
    offered = False
    if tag == 'blocked':
        # The one way to a blocked label, for every rule above.
        tag, eligibility_reason = unless_offered(job, eligibility_reason)
        offered = tag != 'blocked'
    ask_first = offered or eligibility_reason in (READ_FIRST.format(name), NO_SPONSOR.format(name))
    if scope == 'check_first' and tag != 'blocked' and job.get('remote_timezone_uncertain'):
        tag, eligibility_reason = 'check_first', f'Confirm that the posting’s time-zone requirements permit work from {name}.'
    elif scope == 'remote' and tag != 'blocked' and not ask_first:
        tag, eligibility_reason = 'remote', f'The source location field permits remote work from {name}.'
    company_support = job.get('company_sponsorship')
    if tag == 'check_first' and not visa_free and not ask_first and company_support and mentions_visa_support(company_support.get('quote', '')):
        tag, eligibility_reason = 'sponsorship', 'The employer’s own site states visa, work-permit or Blue Card support. Confirm it applies to this role.'
    seniority = job.get('seniority') or ''
    employment = job.get('employment_type') or ''
    if not home:
        eligible, reason, tag, eligibility_reason = False, NOT_SET, '', ''
    elif not job['active']:
        eligible, reason = False, 'Listing marked inactive.'
    elif any(rules.get(key) and re.search(rules[key], value, re.I) for key, value in (
            ('exclude_title_pattern', job['title']), ('exclude_seniority_pattern', seniority + ' ' + employment))):
        eligible, reason = False, 'Internship or entry-level role.'
    elif tag == 'blocked':
        eligible, reason = False, eligibility_reason
    elif visa_free or looked_in or scope or tag == 'remote' or ask_first and speaks_to_home or offered and not countries:
        if countries - free - look:
            warnings.append('Multiple-country listing: verify that a location open to you is available.')
    else:
        eligible, tag, eligibility_reason = False, '', ''
        if home in countries:
            reason = f'Elsewhere in {name} without confirmed remote work.'
        elif countries:
            reason = f"Outside the places you look in: {', '.join(sorted(COUNTRIES.get(code, {}).get('name', code) for code in countries))}."
        else:
            reason = 'The posting names no location in the places you look in.'
    if home in countries and remote:
        warnings.append(f'Verify remote work is permitted from {name}.')
    required, preferred = language_gate(job['description'], area['languages'])
    if required:
        language_reason = 'Required language outside the search criteria: ' + ', '.join(required) + '.'
        if eligible:
            eligible, reason = False, language_reason
        else:
            warnings.append(language_reason)
    if preferred:
        warnings.append('Preferred language: ' + ', '.join(preferred) + '.')

    stacks, common = rules['stacks'].values(), rules['common_terms']
    years = required_years(job['description'], [*(term for stack in stacks for term in stack['terms']), *common])
    experience = rules['experience_years']
    stretch = []
    if years is not None and experience and years > experience + 1:
        stretch.append(f'Posting requires {years} years of experience. Your configured experience is {experience} years.')
    title_pattern = rules.get('senior_title_pattern')
    title_match = re.search(title_pattern, job['title'], re.I) if title_pattern else None
    if title_match:
        stretch.append(f'Title includes {title_match[0]}.')
    if re.search(r'\b(director|executive)\b', seniority, re.I):
        stretch.append(f'Posted seniority: {seniority}.')

    # Not the lower-case text above: a name such as "Go" is known by its capital.
    posting = ' '.join((job['title'], job['description'], *map(str, job['skills'])))

    # A source's tag is the name itself, so there "react" does count.
    tags = {str(skill).casefold() for skill in job['skills']}

    def found(term):
        return term.casefold() in tags or criteria_config.found(term, rules, job['title'], posting)

    fitting_title = bool(criteria_config.search_title(rules['relevant_pattern'], job['title']))
    score = max([item['points'] for item in rules['title_points'] if criteria_config.search_title(item['pattern'], job['title'])] or [0])
    primary_caps = []
    for stack in stacks:
        for term, weight in stack['terms'].items():
            if found(term):
                score += weight
                evidence.append(term)
        in_title = any(criteria_config.found(term, rules, job['title']) for term in stack.get('title_terms', []))
        fitting_title = fitting_title or in_title
        hits = sum(1 for term in stack.get('primary_terms', []) if found(term))
        if in_title or hits >= stack.get('primary_min_hits', 1):
            primary_caps.append(stack.get('max_score', 100))
    for term, weight in common.items():
        if found(term):
            score += weight
            evidence.append(term)
    for skill in rules['gap_terms']:
        if found(skill):
            gaps.append(skill + ': not in your technologies')
    if hints_other_language(text, area['languages']):
        warnings.append('Verify the working language for this posting.')
    if not job['description']:
        warnings.append('Full description unavailable; ranking is incomplete.')
        score = min(score, rules['missing_description_cap'])
    if not fitting_title:
        score = min(score, rules['other_title_cap'])
    if primary_caps:
        score = min(score, max(primary_caps))
    else:
        score = min(score, rules['no_primary_cap'])
        main = criteria_config.main_technologies(rules)
        gaps.append(f"None of your main technologies found: {', '.join(main)}." if main
                    else 'You listed no technologies, so only the title was scored.')
    if not criteria_config.chosen_role().titles:
        score, gaps = 0, [criteria_config.NO_ROLE]
    if not eligible:
        warnings.insert(0, reason)
    result = dict(eligible=eligible, eligibility_tag=tag, eligibility_reason=eligibility_reason,
                  level_tag='stretch' if stretch else '', level_reason=' '.join(stretch), required_years=years,
                  evidence=evidence, gaps=gaps, warnings=list(dict.fromkeys(warnings)), ranking_method='rules: provisional triage')
    return judged | result | {'score': capped_score(max(0, min(100, score)), result)}


def keep_ranking(prior, update):
    if prior.get('ranking_method', '').startswith(('Codex', 'Claude', 'AI')):
        ai_score = prior.get('ai_score', prior['score'])
        update.update(score=capped_score(ai_score, update), ai_score=ai_score, ranking_method=prior['ranking_method'],
                      evidence=prior['evidence'], gaps=prior['gaps'],
                      warnings=list(dict.fromkeys(update['warnings'] + prior['warnings'])))


def normalized_title(value):
    return ' '.join(re.findall(r'\w+', unicodedata.normalize('NFKC', value).casefold()))


def description_shingles(value):
    words = re.findall(r'\w+', value.casefold())
    return set(zip(words, words[1:], words[2:])) if len(words) >= 30 else set()


def near_duplicate(job, other, shingles):
    if not shingles or not other['description']:
        return False
    locations = set(job['countries']), set(other['countries'])
    if {job.get('remote_scope'), other.get('remote_scope')} == {'remote','blocked'}:
        return False
    if job['work_mode'] != 'remote' or other['work_mode'] != 'remote':
        if all(locations) and not locations[0].intersection(locations[1]):
            return False  # Same template for offices in different countries.
        if job['location'] and other['location'] and normalized_title(job['location']) != normalized_title(other['location']):
            return False  # Preserve distinct office locations, even within one country.
    other_shingles = description_shingles(other['description'])
    return len(shingles & other_shingles) >= .80 * len(shingles | other_shingles)


def distinct_jobs(ordered_jobs):
    by_title = defaultdict(list)
    for job in ordered_jobs:
        peers = by_title[normalized_title(job['title'])]
        shingles = description_shingles(job['description']) if peers else None
        if not peers or not any(near_duplicate(job, peer, shingles) for peer in peers):
            peers.append(job)
            yield job


class JobRadar:
    def __init__(self, database):
        self.path = Path(database)
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.thread = None
        self.last_result = None
        self.prepare_today = None
        self.on_hold = None
        with self.connect() as conn:
            conn.executescript('''
                CREATE TABLE IF NOT EXISTS discovered_jobs (
                    id INTEGER PRIMARY KEY, fingerprint TEXT UNIQUE NOT NULL, url TEXT UNIQUE NOT NULL,
                    data TEXT NOT NULL, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL,
                    disposition TEXT NOT NULL DEFAULT 'new', application_id INTEGER);
                CREATE TABLE IF NOT EXISTS job_source_health (
                    source TEXT PRIMARY KEY, checked_at TEXT, status TEXT NOT NULL, detail TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS job_monitor_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS job_source_schedule (
                    source TEXT PRIMARY KEY, last_success_at TEXT, failures INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS job_url_aliases (
                    url TEXT PRIMARY KEY, job_id INTEGER NOT NULL);
            ''')
            version = conn.execute("SELECT value FROM job_monitor_settings WHERE key='gates_version'").fetchone()
        if not version or version['value'] != str(GATES_VERSION):
            self.rescore_all(gates_version=GATES_VERSION)

    def connect(self):
        conn = sqlite3.connect(self.path, timeout=15)
        conn.row_factory = sqlite3.Row
        return conn

    def settings(self):
        with self.connect() as conn:
            values = {r['key']:json.loads(r['value']) for r in conn.execute('SELECT * FROM job_monitor_settings')}
        defaults = dict(enabled=True, daily_time='07:00', max_age_days=7, evaluation_limit=20, today_limit=10, auto_prepare=True, last_run_day=None)
        return defaults | {key: values[key] for key in defaults.keys() & values.keys()}

    def health(self, source, status, detail):
        with self.connect() as conn:
            conn.execute('INSERT OR REPLACE INTO job_source_health VALUES (?,?,?,?)', (source,now(),status,detail[:1000]))
            if status in ('ok', 'partial', 'imported'):
                conn.execute('INSERT OR REPLACE INTO job_source_schedule(source,last_success_at,failures) VALUES (?,?,0)', (source,now()))

    def ingest(self, raws, source, instant=None, public_source=False):
        added, updated, invalid = 0, 0, 0
        rules = criteria_config.current()
        revision = criteria_config.revision(rules)
        profile_revision = hashlib.sha256(''.join((CAREER/n).read_text() if (CAREER/n).exists() else '' for n in ('profile.md','preferences.md')).encode()+revision.encode()).hexdigest()
        with self.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            titles = defaultdict(list)
            for row in conn.execute("SELECT id,json_extract(data, '$.title') AS title FROM discovered_jobs"):
                if row['title']:
                    titles[normalized_title(row['title'])].append(row['id'])
            for raw in raws:
                try:
                    if not public_source and isinstance(raw, dict) and 'ats_company_website' in raw:
                        raw = {key:value for key,value in raw.items() if key != 'ats_company_website'}
                    job = normalize(raw, source)
                except (ValueError, TypeError):
                    invalid += 1
                    continue
                job['profile_revision'] = profile_revision
                job['criteria_revision'] = revision
                observed_url=job['url']
                old = conn.execute('SELECT * FROM discovered_jobs WHERE fingerprint=? OR url=? OR id=(SELECT job_id FROM job_url_aliases WHERE url=?)', (job['fingerprint'],observed_url,observed_url)).fetchone()
                key = normalized_title(job['title'])
                if not old and key in titles and job['description']:
                    shingles = description_shingles(job['description'])
                    for old_id in titles[key]:
                        candidate = conn.execute("SELECT * FROM discovered_jobs WHERE id=?", (old_id,)).fetchone()
                        if near_duplicate(job, json.loads(candidate['data']), shingles):
                            old = candidate
                            break
                if old:
                    prior = json.loads(old['data'])
                    job['sources'] = sorted(set(prior.get('sources',[prior['source']]) + [source]))
                    # Preserve every observed canonical URL for cross-source identity.
                    links = dict(prior.get('source_urls', {prior['source']:prior['url']}))
                    links[source] = job['url']
                    job['source_urls'] = links
                    # Public feed attribution includes using its supplied application link.
                    job['url'] = next((links[name] for name in ('Himalayas','Remote OK','Company career pages','Manual','LinkedIn') if name in links), prior['url'])
                    if not job['description'] and prior.get('description'):
                        job['description'] = prior['description']
                    for key in POSTING_FIELDS:
                        if key in prior:
                            job.setdefault(key, prior[key])
                    if prior.get('description') != job.get('description'):
                        job.pop('company_sponsorship', None)
                    job.update(evaluate(job, rules))
                    job['rule_score'] = job['score']
                    if 'evaluation' in prior:
                        job['evaluation'] = prior['evaluation']
                    if all(prior.get(k) == job.get(k) for k in (
                        'description', 'skills', 'profile_revision', 'title', 'location', 'work_mode', 'countries', 'active', *POSTING_FIELDS
                    )):
                        keep_ranking(prior, job)
                    observations = [entry for entry in (prior, job) if timestamp(entry.get('published_at'))]
                    if observations:
                        date_source = min(observations, key=lambda entry: (bool(entry.get('date_approximate')), timestamp(entry['published_at'])))
                        date_fields = {name: date_source[name] for name in ('published_at','date_approximate','date_basis') if name in date_source}
                        for name in ('date_approximate','date_basis'):
                            job.pop(name, None)
                        job.update(date_fields)
                    if instant and timestamp(job['published_at']) and not self.fresh(job, instant, rules=rules):
                        continue
                    conn.execute('UPDATE discovered_jobs SET data=?,last_seen=? WHERE id=?', (json.dumps(job),now(),old['id']))
                    conn.execute('INSERT OR IGNORE INTO job_url_aliases VALUES (?,?)',(observed_url,old['id']))
                    updated += 1
                else:
                    job.update(evaluate(job, rules))
                    job['rule_score'] = job['score']
                    if instant and timestamp(job['published_at']) and not self.fresh(job, instant, rules=rules):
                        continue
                    job['sources'] = [source]
                    job['source_urls'] = {source:job['url']}
                    cursor=conn.execute('INSERT INTO discovered_jobs(fingerprint,url,data,first_seen,last_seen) VALUES(?,?,?,?,?)', (job['fingerprint'],job['url'],json.dumps(job),now(),now()))
                    conn.execute('INSERT OR IGNORE INTO job_url_aliases VALUES (?,?)',(observed_url,cursor.lastrowid))
                    titles[key].append(cursor.lastrowid)
                    added += 1
        return dict(added=added, updated=updated, invalid=invalid)

    def rescore_all(self, *, gates_version=None):
        """Re-apply the current criteria to stored jobs without any network or AI use.

        Existing AI evidence is retained and its score is subject to current gates.
        Dispositions, dates and application links are never touched.
        """
        rules = criteria_config.current()
        revision = criteria_config.revision(rules)
        changed = 0
        with self.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            if gates_version is not None:
                version = conn.execute("SELECT value FROM job_monitor_settings WHERE key='gates_version'").fetchone()
                if version and version['value'] == str(gates_version):
                    return dict(rescored=0, changed=0, revision=revision)
            rows = conn.execute('SELECT id,data FROM discovered_jobs').fetchall()
            for row in rows:
                job = json.loads(row['data'])
                if not job.get('countries'):
                    try:
                        job['countries'] = normalize(dict(title=job['title'],company=job['company'],location=job.get('location',''),url=job['url']),job.get('source','')).get('countries',[])
                    except (ValueError, TypeError):
                        pass
                update = evaluate(job, rules)
                update['rule_score'] = update['score']
                keep_ranking(job, update)
                update['criteria_revision'] = revision
                if gates_version is not None and (entry := job.get('evaluation')):
                    revised = job | update
                    prior_gates = {key: job.get(key) for key in ('eligibility_tag', 'eligibility_reason')}
                    # Preserve the evaluation only if its other posting inputs still match.
                    if entry['posting_revision'] == posting_revision(revised | prior_gates):
                        update['evaluation'] = entry | {'posting_revision': posting_revision(revised)}
                if any(job.get(k) != v for k,v in update.items()):
                    job.update(update)
                    conn.execute('UPDATE discovered_jobs SET data=? WHERE id=?', (json.dumps(job), row['id']))
                    changed += 1
            if gates_version is not None:
                conn.execute("INSERT OR REPLACE INTO job_monitor_settings VALUES ('gates_version',?)", (str(gates_version),))
        return dict(rescored=len(rows), changed=changed, revision=revision)

    def jobs(self, evaluated=False, *, found_since=None, include_published=False):
        conditions = ["json_type(data,'$.evaluation') = 'object'"] if evaluated else []
        params = []
        if found_since is not None:
            condition = 'julianday(first_seen)>=julianday(?)'
            params.append(found_since)
            if include_published:
                condition += " OR julianday(json_extract(data,'$.published_at'))>=julianday(?)"
                params.append(found_since)
            conditions.append(f'({condition})')
        where = ' WHERE ' + ' AND '.join(conditions) if conditions else ''
        with self.connect() as conn:
            rows = conn.execute('SELECT * FROM discovered_jobs' + where + ' ORDER BY julianday(first_seen) DESC', params).fetchall()
        jobs = [json.loads(r['data']) | {k:r[k] for k in ('id','first_seen','last_seen','disposition','application_id')} for r in rows]
        revision = self.evaluation_revision()[1] if any(j.get('evaluation') for j in jobs) else None
        rules = criteria_config.current()
        for job in jobs:
            job['freshness_days'] = self.window_days(job, rules)
            if entry := job.get('evaluation'):
                entry['stale'] = entry['revision'] != revision or entry['posting_revision'] != posting_revision(job)
        return jobs

    @staticmethod
    def window_days(job, rules):
        windows = rules['freshness_days']
        long_window = job['eligibility_tag'] in ('remote','sponsorship') or not job['eligibility_tag'] and job['eligible']
        return windows['eligible' if long_window else 'check_first']

    def fresh(self, job, instant=None, days=None, rules=None):
        published = timestamp(job['published_at'])
        instant = instant or location_config.local_time()
        expiry = timestamp(job.get('expires_at'))
        if expiry and expiry <= instant:
            return False
        days = days or self.window_days(job, rules or criteria_config.current())
        return published is not None and instant-timedelta(days=days) <= published <= instant+timedelta(minutes=5)

    def evaluation_revision(self):
        path = CAREER / 'profile.md'
        profile = path.read_text(encoding='utf-8') if path.is_file() else ''
        revision = hashlib.sha256((criteria_config.revision(criteria_config.current()) + profile).encode()).hexdigest()
        return profile, revision

    def evaluate_candidates(self, instant=None, limit=None, job_id=None):
        if missing := criteria_config.missing():
            raise RuntimeError(missing)
        instant = instant or location_config.local_time()
        limit = limit or self.settings()['evaluation_limit']
        profile, revision = self.evaluation_revision()
        rules = criteria_config.current()
        criteria_revision = criteria_config.revision(rules)
        jobs = self.jobs()
        if any(job.get('criteria_revision') != criteria_revision and job['disposition'] in ('new','saved')
               and self.fresh(job, instant, rules=rules) for job in jobs):
            self.rescore_all()
            jobs = self.jobs()
        candidates = []
        for job in jobs:
            if job_id is not None and job['id'] != job_id:
                continue
            if job['disposition'] not in ('new', 'saved') or job['application_id'] or not job['eligible'] or (
                not self.fresh(job, instant, rules=rules) or not job['description']
            ):
                continue
            entry = job.get('evaluation')
            if entry and not entry['stale']:
                continue
            if 'rule_score' not in job:
                job['rule_score'] = job['score'] if job['ranking_method'].startswith('rules') else evaluate(job)['score']
            candidates.append(job)
        ordered = sorted(candidates, key=lambda j: (local_day(j['first_seen']) or date.min, -takeability_tier(j),
                                                   j['rule_score'], j['eligibility_tag'] != 'check_first', publication_order(j)),
                         reverse=True)
        selected = list(distinct_jobs(ordered))[:limit]
        if not selected:
            return []
        if not profile.strip():
            raise RuntimeError('Verified profile missing; job evaluation was skipped.')
        results = evaluate_with_claude(profile, selected, CAREER)
        if not results:
            raise RuntimeError('Claude returned no valid evaluations; queued jobs can be retried.')
        if self.evaluation_revision()[1] != revision:
            raise RuntimeError('Profile or criteria changed during the evaluation; retry to use the current inputs.')
        updated = []
        with self.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            for submitted in selected:
                identity = submitted['id']
                if identity not in results:
                    continue
                row = conn.execute('SELECT data,disposition,application_id FROM discovered_jobs WHERE id=?', (identity,)).fetchone()
                if not row or row['disposition'] not in ('new','saved') or row['application_id']:
                    continue
                job = json.loads(row['data'])
                posting = posting_revision(job)
                if not job['eligible'] or posting != posting_revision(submitted):
                    continue
                score = capped_score(results[identity]['score'], job)
                job['evaluation'] = results[identity] | dict(score=score, band=band(score), evaluated_at=now(),
                                                             revision=revision, posting_revision=posting)
                conn.execute('UPDATE discovered_jobs SET data=? WHERE id=?', (json.dumps(job), identity))
                updated.append(dict(id=identity, **job['evaluation']))
        return updated

    def ranked_jobs(self, instant):
        rules = criteria_config.current()
        candidates = [job for job in self.jobs(evaluated=True) if job['eligible'] and not job['application_id']
                      and job['disposition'] in ('new', 'saved') and self.fresh(job, instant, rules=rules)
                      and job.get('evaluation') and not job['evaluation']['stale'] and job['evaluation']['band'] != 'Skip']
        return sorted(candidates, key=ranked_order, reverse=True)

    def today(self):
        return list(distinct_jobs(self.ranked_jobs(location_config.local_time())))[:self.settings()['today_limit']]

    def recent_discoveries(self, days, *, include_published=False, ranked_only=False):
        today = location_config.local_time().date()
        first_day = today - timedelta(days=days - 1)
        # One day of margin covers every time zone. The exact local day is checked below.
        cutoff = (first_day - timedelta(days=1)).isoformat()
        rows = []
        for job in self.jobs(evaluated=ranked_only, found_since=cutoff, include_published=include_published):
            if not job['eligible'] or job['application_id'] or job['disposition'] not in ('new', 'saved'):
                continue
            entry = job.get('evaluation')
            if entry and entry['band'] == 'Skip':
                continue
            if ranked_only and (not entry or entry['stale']):
                continue
            found = local_day(job['first_seen'])
            if not (found and first_day <= found <= today) and not (
                include_published and local_day(job['published_at']) == today
            ):
                continue
            rows.append(job | {'found_day': found.isoformat() if found else None})

        def order(job):
            evaluation = job.get('evaluation')
            ranked = bool(evaluation and not evaluation['stale'])
            fit = ranked_order(job) if ranked else (job.get('rule_score', job['score']), publication_order(job))
            return ('' if include_published else job['found_day'], ranked, fit)

        return list(distinct_jobs(sorted(rows, key=order, reverse=True)))

    def new_today(self):
        return self.recent_discoveries(1, include_published=True)

    def week(self):
        return self.recent_discoveries(7, ranked_only=True)

    def evaluate_manual(self, identity):
        with self.lock:
            try:
                self.evaluate_candidates(job_id=identity)
            except Exception as exc:
                self.health('AI evaluation', 'error', str(exc)[:300])

    def daily_due(self, instant=None, startup=False):
        if self.on_hold and self.on_hold():
            return False
        local = location_config.local_time(instant)
        settings = self.settings()
        return (settings["enabled"] and settings["last_run_day"] != local.date().isoformat()
                and (startup or local.strftime("%H:%M") >= settings["daily_time"]))

    def check_source(self, source, cache, days):
        if source == "freehire":
            return freehire(days)
        if source in REMOTE_SOURCES:
            return remote_jobs(source)
        if source == "Company career pages":
            return watchlist()
        if source == "LinkedIn":
            return linkedin_reader.read(self.connect, cache)
        return collect(source, cache, days)

    def run(self, force=False, evaluate_ai=True, instant=None):
        if not self.lock.acquire(blocking=False):
            return dict(busy=True)
        instant = instant or location_config.local_time()
        day = location_config.local_time(instant).date().isoformat()
        result = dict(started_at=now(), added=0, updated=0, invalid=0, evaluated=0, errors=[], sources={})
        try:
            if missing := criteria_config.missing():
                result['errors'].append(missing)
                return result | dict(checked_sources=[])
            if not force and self.settings()["last_run_day"] == day:
                return dict(skipped=True, checked_sources=[])
            cache = {url: job for job in self.jobs() for url in {job["url"], *job.get("source_urls", {}).values()}}
            days = criteria_config.current()['freshness_days']['eligible']
            result["checked_sources"] = sources = active_sources()
            with ThreadPoolExecutor(max_workers=4) as pool:
                pending = {pool.submit(self.check_source, source, cache, days): source for source in sources}
                for future in as_completed(pending):
                    source = pending[future]
                    try:
                        rows, errors, coverage = future.result()
                        rows = list(rows)
                        source_result = dict(fetched=len(rows), described=sum(bool(clean(row.get("description"))) for row in rows),
                                             dated=sum(timestamp(row.get("date") or row.get("published_at")) is not None for row in rows))
                        counts = self.ingest(recent(rows, days, instant), source, instant, public_source=True)
                        result["sources"][source] = source_result | counts | {"errors": errors}
                        for key in counts:
                            result[key] += counts[key]
                        state = "partial" if errors or counts["invalid"] else "ok"
                        self.health(source, state, f"{counts['added']} new; {counts['updated']} refreshed; {counts['invalid']} invalid. {coverage}"
                                    + (" Issues: " + "; ".join(errors[:2]) if errors else ""))
                        if errors:
                            result["errors"].append(source + ": partial coverage.")
                    except Exception as exc:
                        self.health(source, "blocked", str(exc)[:350])
                        result["sources"][source] = dict(fetched=0, described=0, dated=0, errors=[str(exc)[:200]])
                        result["errors"].append(source + ": " + str(exc)[:200])
            evaluation_ok = False
            if evaluate_ai:
                try:
                    result["evaluated"] = len(self.evaluate_candidates(instant))
                    self.health("AI evaluation", "ok", f"Evaluated {result['evaluated']} vacancies with Claude Sonnet.")
                    evaluation_ok = True

                except Exception as exc:
                    self.health("AI evaluation", "error", str(exc)[:300])
                    result["errors"].append("AI evaluation unavailable. Stored evaluations were retained.")
            if evaluation_ok and self.prepare_today and self.settings()['auto_prepare']:
                try:
                    result['preparation'] = self.prepare_today()
                except (LookupError, sqlite3.Error) as exc:
                    result['errors'].append('Preparation queue could not start: '+str(exc)[:180])
            with self.connect() as conn:
                conn.execute("INSERT OR REPLACE INTO job_monitor_settings VALUES (?,?)", ("last_run_day", json.dumps(day)))
            result["finished_at"] = now()
            self.last_result = result
            return result
        finally:
            self.lock.release()

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.stop.clear()

        def worker():
            startup = True
            while not self.stop.is_set():
                self.wake.clear()
                if self.daily_due(startup=startup):
                    try:
                        self.run()
                    except Exception:
                        self.health("Monitor", "error", "Daily run failed; it can be retried.")
                        self.wake.wait(30)
                startup = False
                self.wake.wait(30)

        self.thread = threading.Thread(target=worker, name="job-radar", daemon=True)
        self.thread.start()


def register_jobs(app, database):
    radar = JobRadar(database)
    app.state.job_radar = radar

    @app.get('/api/jobs')
    def jobs():
        rows = radar.jobs()
        rows.sort(key=lambda j:(timestamp(j['published_at']) or datetime.min.replace(tzinfo=UTC),timestamp(j['first_seen'])),reverse=True)
        return answer(rows)

    def ranked_response(rows):
        summaries = app.state.preparations.shortlist_summary([job['id'] for job in rows])
        return answer([job | {'preparation': summaries[job['id']]} for job in rows])

    @app.get('/api/jobs/today')
    def today():
        return ranked_response(radar.today())

    @app.get('/api/jobs/new-today')
    def new_today():
        return ranked_response(radar.new_today())

    @app.get('/api/jobs/week')
    def week():
        return ranked_response(radar.week())

    @app.get('/api/jobs/linkedin-searches')
    def linkedin_searches():
        return answer([dict(group=group.upper(), keywords=keywords, location=location, work_mode=mode,
                            url='https://www.linkedin.com/jobs/search/?' + urlencode(params))
                       for group, keywords, location, mode, params in linkedin_reader.searches()])

    @app.post('/api/jobs/manual')
    def manual(request: Request):
        payload = json_body(request)
        limits = {'url':2048, 'description':60000, 'title':300, 'company':300,
                  'location':300, 'date':40, 'work_mode':20}
        if not isinstance(payload, dict) or any(
            not isinstance(payload.get(key,''), str) or len(payload.get(key,'')) > size for key,size in limits.items()
        ):
            return refused('The job fields must be text within the form limits.',400)
        fields = {key: payload.get(key,'').strip() for key in limits}
        if not fields['description']:
            return refused('Paste the job description.',400)
        labels = {'title': r'title|job title|pozisyon|iş ilanı', 'company': r'company|employer|şirket|firma',
                  'location': r'location|lokasyon|konum'}
        for key, names in labels.items():
            if not fields[key]:
                match = re.search(r'^[^\S\n]*(?:' + names + r'):[^\S\n]*(.+)$', fields['description'], re.I | re.M)
                if match:
                    fields[key] = match[1].strip()[:limits[key]]
        missing = [key for key in labels if not fields[key]]
        if missing:
            return refused('Add the ' + ', '.join(missing) + ' for an accurate eligibility check.',400)
        try:
            fields['url'] = canonical(fields['url'])
        except ValueError as exc:
            return refused(str(exc),400)
        if fields['date'] and (not timestamp(fields['date']) or timestamp(fields['date']) > location_config.local_time()+timedelta(minutes=5)):
            return refused('Use a valid publication date, today or earlier.',400)
        if fields['work_mode'] not in ('','remote','hybrid','onsite'):
            return refused('Choose a valid work arrangement.',400)
        if not fields['date']:
            fields.update(date=now(), date_approximate=True, date_basis='captured')
        location = fields['location']
        if remote_scope([location]) == 'remote' and (fields['work_mode'] == 'remote' or (
            not fields['work_mode'] and re.search(r'\b(worldwide|anywhere|emea|global)\b', location, re.I)
        )):
            fields.update(work_mode='remote', remote_scope='remote', remote_places=[location])
        if radar.ingest([fields], 'Manual')['invalid']:
            return refused('Enter a valid title, employer and job link.',400)
        with radar.connect() as conn:
            conn.execute("UPDATE discovered_jobs SET disposition='saved' WHERE disposition='new' AND id=(SELECT job_id FROM job_url_aliases WHERE url=?)",
                         (fields['url'],))
            row = conn.execute('SELECT * FROM discovered_jobs WHERE id=(SELECT job_id FROM job_url_aliases WHERE url=?)',
                               (fields['url'],)).fetchone()
        job = json.loads(row['data'])
        job.update({key:row[key] for key in ('id','first_seen','last_seen','disposition','application_id')})
        job['freshness_days'] = radar.window_days(job, criteria_config.current())
        entry = job.get('evaluation')
        if entry:
            entry['stale'] = entry['revision'] != radar.evaluation_revision()[1] or entry['posting_revision'] != posting_revision(job)
        queued = not criteria_config.missing() and job['eligible'] and row['disposition'] in ('new','saved') and radar.fresh(job)
        queued = queued and (not entry or entry['stale'])
        if queued:
            threading.Thread(target=radar.evaluate_manual,args=(row['id'],),daemon=True).start()
        return answer(dict(id=row['id'], job=job, queued=queued, eligible=job['eligible'], warnings=job['warnings']),201)

    @app.get('/api/jobs/status')
    def status():
        with radar.connect() as conn:
            health = {r['source']:dict(r) for r in conn.execute(
                'SELECT h.*,s.last_success_at FROM job_source_health h LEFT JOIN job_source_schedule s USING(source)'
            )}
        active, rules = active_sources(), criteria_config.current()
        coverage = [health.get(source,dict(source=source,status='pending',detail='Not read yet.',checked_at=None))
                    | dict(enabled=source in active,places=places) | source_notice(source) for source,places in SOURCES.items()]
        for entry in coverage:
            if not entry['enabled']:
                entry.update(status='pending',detail='Runs only when you live or look for work there.' if switched_on(entry['source'], rules)
                             else 'Switched off in Settings.')
        coverage += [entry | {'enabled': False} for source,entry in health.items() if source not in SOURCES]
        return answer(dict(settings=radar.settings(),freshness_days=criteria_config.current()['freshness_days'],
                           sources=coverage,worker_running=bool(radar.thread and radar.thread.is_alive()),
                           searching=radar.lock.locked(),last_result=radar.last_result,
                           waiting_for_setup=bool(radar.on_hold and radar.on_hold()),
                           run_error=criteria_config.missing()))

    @app.get('/api/sources')
    def get_sources():
        rules, available = criteria_config.current(), available_sources()
        return answer(dict(sources=[dict(name=source,places=places,on=switched_on(source, rules),available=source in available)
                                     | source_notice(source) for source,places in SOURCES.items()],
                           watchlist=len(rules['company_watchlist'])))

    @app.put('/api/sources')
    def put_sources(request: Request):
        payload = json_body(request)
        try:
            # An opt-in source changes only when it is named: `opt_in` turns it on, `off` turns it off. Otherwise it stays
            # as stored, so a page that has not seen a newer switch cannot undo it.
            if isinstance(payload, dict):
                payload = {'opt_in': []} | payload
            check_fields(payload, ('off', 'opt_in'), 'Sources')
            for field, names in payload.items():
                if not isinstance(names,list) or not all(isinstance(source,str) for source in names):
                    raise ValueError(field + ' must be a list of source names.')
                for source in names:
                    if source not in SOURCES:
                        raise ValueError(f'{field} names {source[:100]!r}, which is not a job source.')
            off, on = payload['off'], payload['opt_in']
            criteria_config.save_key('sources_off', [source for source in SOURCES if source in off and source not in OPT_IN],
                                     lambda stored: {'sources_on': [source for source in OPT_IN if source not in off and (
                                         source in on or source in stored.get('sources_on', []) and source not in stored.get('sources_off', []))]})
        except ValueError as exc:
            return refused(str(exc),400)
        return get_sources()

    @app.post('/api/jobs/visit')
    def visit():
        with radar.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute("SELECT value FROM job_monitor_settings WHERE key='last_visit'").fetchone()
            previous = json.loads(row['value']) if row else None
            conn.execute("INSERT OR REPLACE INTO job_monitor_settings VALUES ('last_visit',?)", (json.dumps(now()),))
        return answer(dict(previous_visit=previous))

    @app.put('/api/jobs/settings')
    def settings(request: Request):
        payload = json_body(request)
        if not isinstance(payload,dict):
            return refused('Expected settings object.',400)
        ranges = {'max_age_days':(1,7), 'evaluation_limit':(1,40), 'today_limit':(1,30)}
        for key,value in payload.items():
            if key in ('enabled', 'auto_prepare'):
                valid = type(value) is bool
            elif key == 'daily_time':
                valid = isinstance(value, str) and re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]', value)
            else:
                valid = key in ranges and type(value) is int and ranges[key][0]<=value<=ranges[key][1]
            if not valid:
                return refused('Invalid monitor setting: '+key,400)
        with radar.connect() as conn:
            for key,value in payload.items():
                conn.execute('INSERT OR REPLACE INTO job_monitor_settings VALUES (?,?)',(key,json.dumps(value)))
        radar.wake.set()
        return answer(radar.settings())

    @app.get('/api/jobs/criteria')
    def get_criteria():
        rules = criteria_config.current()
        return answer(dict(criteria=rules, revision=criteria_config.revision(rules), custom=criteria_config.customized(), file=criteria_config.path().name))

    @app.put('/api/jobs/criteria')
    def put_criteria(request: Request):
        payload = json_body(request)
        try:
            saved = criteria_config.save(payload)
        except ValueError as exc:
            return refused(str(exc),400)
        return answer(dict(criteria=saved, custom=criteria_config.customized(), **radar.rescore_all()))

    @app.post('/api/jobs/criteria/reset')
    def reset_criteria():
        file = criteria_config.path()
        with criteria_config.SAVING:
            kept = {key: value for key, value in criteria_config.saved().items() if key in criteria_config.KEPT}
            if file.exists():
                file.replace(file.with_name(file.name + '.bak'))
            if kept:
                criteria_config.store(kept)  # The defaults are search rules. They don't know where the user lives.
        rules = criteria_config.load()
        return answer(dict(criteria=rules, custom=False, **radar.rescore_all()))

    @app.post('/api/jobs/rescore')
    def rescore():
        return answer(radar.rescore_all())

    @app.post('/api/jobs/search')
    def search():
        if missing := criteria_config.missing():
            return refused(missing,400)
        if radar.lock.locked():
            return answer(dict(busy=True),202)
        threading.Thread(target=radar.run,kwargs={'force':True},daemon=True).start()
        return answer(dict(started=True),202)

    @app.post('/api/jobs/import')
    def import_jobs(request: Request):
        payload = json_body(request)
        if not isinstance(payload,dict) or not isinstance(payload.get('jobs'),list) or len(payload['jobs'])>200:
            return refused('Provide {source, jobs: [...]} with at most 200 jobs.',400)
        source = clean(payload.get('source') or 'manual import')[:100]
        result = radar.ingest(payload['jobs'],source)
        radar.health(source,'imported',str(result))
        return answer(result)

    @app.patch('/api/jobs/{job_id:int}')
    def disposition(job_id, request: Request):
        payload = json_body(request)
        if not isinstance(payload,dict) or payload.get('disposition') not in ('new','saved','ignored'):
            return refused('Choose new, saved, or ignored.',400)
        with radar.connect() as conn:
            cursor = conn.execute("UPDATE discovered_jobs SET disposition=? WHERE id=? AND disposition!='applied'",(payload['disposition'],job_id))
        return answer(dict(ok=True)) if cursor.rowcount else refused('Job not found.',404)

    @app.post('/api/jobs/{job_id:int}/applied')
    def applied(job_id, request: Request):
        payload = json_body(request)
        value = payload.get('date_applied') if isinstance(payload,dict) else None
        today = location_config.local_time().date()
        try:
            applied_date = date.fromisoformat(value)
            if applied_date>today:
                raise ValueError()
        except (ValueError,TypeError):
            return refused('Confirm the date you actually submitted the application (today or earlier).',400)
        with radar.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute('SELECT * FROM discovered_jobs WHERE id=?',(job_id,)).fetchone()
            if not row:
                return refused('Job not found.',404)
            job = json.loads(row['data'])
            existing = conn.execute('SELECT id FROM applications WHERE job_url=?',(job['url'],)).fetchone()
            application_id = row['application_id'] or (existing['id'] if existing else None)
            if not application_id:
                cursor = conn.execute("INSERT INTO applications(company,role,job_url,date_applied,status,note) VALUES(?,?,?,?,'Applied',?)",(job['company'],job['title'],job['url'],value,'Discovered through '+job['source']+'; submission confirmed by user.'))
                application_id = cursor.lastrowid
            conn.execute("UPDATE discovered_jobs SET disposition='applied',application_id=? WHERE id=?",(application_id,job_id))
            preparation = getattr(app.state, 'preparations', None)
            if preparation:
                preparation.attach(conn,job_id,application_id)
        return answer(dict(application_id=application_id))

