"""Editable job-search criteria.

The rules are the defaults below, then what follows from the user's role, then
the user's own file: ``data/search-criteria.json`` (or the path in
JOB_CRITERIA_FILE), which overrides any key. Saving through the API validates
the structure, stores only what the user changed and keeps the previous file as
``data/search-criteria.json.bak``. Unknown keys are rejected so typos are visible.
"""
import copy
import hashlib
import json
import os
import re
import tempfile
import threading
import unicodedata
from pathlib import Path
from types import SimpleNamespace

from next_chapter import ROOT
from next_chapter.jobs.location import COUNTRIES, DATA, DEFAULT as DEFAULT_LOCATION, GROUPS, NOT_SET, either, reach, validate_location

DEFAULT_PATH = ROOT / 'data' / 'search-criteria.json'
SAVING = threading.Lock()  # Two saves at the same moment would both start from the old file, and one would be lost.


def read_content(name):
    return json.loads((ROOT / 'content' / name).read_text(encoding='utf-8'))


# Technology names that are also everyday English words, each in its own spelling: "You react quickly" is not React.
EVERYDAY = {name.casefold(): name for name in read_content('everyday-names.json')}
# General words for a developer's job, by language, also without accents: "DEVELOPPEUR". Always in the same order, because
# the page compares the rules made from them.
JOB_WORDS = list(dict.fromkeys(
    form for words in read_content('job-words.json').values() for word in words
    for form in (word, re.sub('[\u0300-\u036f]', '', unicodedata.normalize('NFKD', word)))))

NO_ROLE = 'Choose your role in Settings first.'

DEFAULTS = {
    'version': 1,
    # What describes one person is empty here and comes from the role, see role_rules.
    # Each stack scores its terms. A stack is "primary" when the title contains
    # one of title_terms or at least primary_min_hits distinct terms in
    # primary_terms appear in the text. A job with no primary stack is capped
    # at no_primary_cap, any other job at the max_score of its stack.
    'stacks': {},
    # Other technologies that add points and never make a job primary.
    'common_terms': {},
    # Optional regex per term when a plain word match is not enough.
    'term_patterns': {},
    # Title patterns add points (the highest match is used).
    'title_points': [],
    'no_primary_cap': 59,
    'missing_description_cap': 59,
    # For a title without a main technology, a role word or a title of the role, whatever its text names.
    'other_title_cap': 74,
    'senior_title_pattern': r'\b(lead|staff|principal|head|manager|director|supervisor|architect)\b',
    'senior_penalty': 15,  # Accepted for compatibility with older criteria files; stretch uses a cap.
    'experience_years': 0,  # 0 is not set: no posting asks for too many years then.
    # Technologies to flag as missing when a job asks for them.
    'gap_terms': [],
    # Titles that are never a fit (internships and similar).
    'exclude_title_pattern': r'\b(intern|internship|entry[- ]level|werkstudent|working student|trainee|apprentice|praktikum|praktikant|stajyer)\b',
    # The same for the seniority and employment type that a source gives.
    'exclude_seniority_pattern': r'\b(intern(?:ship)?|entry[- ]level)\b',
    # Where the user lives, may work and looks for work. location.py holds its rules.
    'location': DEFAULT_LOCATION,
    # The job sources the user switched off, by name. The ones that are on aren't stored, so a new source starts switched on.
    'sources_off': [],
    # The other way round for a source that is off until the user switches it on: LinkedIn and those with no feed for programs.
    'sources_on': [],
    # Sponsorship phrases that only count in postings from the United States.
    'locations': {
        'usa': {
            'sponsorship_yes': [
                r'visa sponsorship (is )?(available|provided|offered|possible)',
                r'(we|company|employer) (can |will |do |does )?(offer |provide )?(visa )?sponsor(ship)?\b(?! not)',
                r'sponsor(s|ing)? (work )?visas?',
                r'(h-?1b|o-?1|tn visa|skilled worker visa)',
                r'visa (support|assistance)',
                r'relocation (and visa|\+ visa|assistance.{0,40}visa)',
            ],
            'sponsorship_no': [
                r'(no|not|unable to|cannot|can.t|will not|won.t|do not|does not|don.t|without)\s+(offer\s+|provide\s+)?(visa\s+)?sponsor',
                r'must (already )?(be|have) (legally )?(authori[sz]ed|eligible|permitted) to work in the (u\.?s\.?|united states)',
                r'(u\.?s\.?|united states) citizens? (only|required)',
                r'(security clearance|clearance required)',
            ],
        },
    },
    "freshness_days": {"check_first": 7, "eligible": 30},
    "company_watchlist": [],
    # Groups p1 to p3 of queries by source. Each source reads the groups in order.
    # The region part comes from the location: {home} is the home country, {home:turkish} the same but only where
    # that is the local language, {europe} is Europe when look_in covers it, {europe:visa} the same but only for a user
    # who may not work there without a visa, {abroad} each single country in look_in.
    'search_queries': {},
    # Relevance prefilter used by feed sources before a job is stored. Nothing is relevant without a role.
    'relevant_pattern': '(?!)',
}

# What a level changes. An empty level, mid and senior use the defaults.
LEVEL_RULES = {
    'junior': {
        'senior_title_pattern': r'\b(senior|sr|lead|staff|principal|head|manager|director|supervisor|architect)\b',
        'exclude_title_pattern': r'\b(intern|internship|werkstudent|working student|trainee|apprentice|praktikum|praktikant|stajyer)\b',
        'exclude_seniority_pattern': r'\bintern(?:ship)?\b',
    },
    'lead': {'senior_title_pattern': r'\b(head|manager|director|supervisor)\b'},
}
# The first five technologies share the stack's points in this proportion, however many of them the user lists.
# With a fitting title a posting that holds them all is an Apply. The first three are the main technologies.
SHARES, STACK_POINTS = (28, 18, 12, 8, 5), 85
# The places where a title is also written apart, together or with a hyphen: "Backend", "Full Stack", "DevOps".
JOINTS = re.compile(r'[\s-]+|(?<=[a-z])(?=[A-Z])|(?i:(?<=back)(?=end)|(?<=front)(?=end)|(?<=full)(?=stack))')

_ALLOWED_TOP = set(DEFAULTS)
# What the user sets on screens of their own. These are no search rules, so restoring the default rules keeps them.
SWITCHES = ('sources_off', 'sources_on')
KEPT = ('location', *SWITCHES)
QUERY_GROUPS = ('p1', 'p2', 'p3')
QUERY_SOURCES = {'linkedin', 'freehire', 'wearedevelopers', 'kariyer'}
REGION_TOKEN = re.compile(r'\{(?:home(?::[a-z]+)?|europe(?::visa)?|abroad)\}')


def whole_word(name, apart=False):
    """A pattern, used without regard to case, that finds a name as a whole word. apart also allows its other spellings."""
    pattern = r'[\s-]?'.join(map(re.escape, JOINTS.split(name))) if apart else re.escape(name)
    before, after = r'(?<!\w)', r'(?!\w|#|\+\+)'
    own, letters = EVERYDAY.get(name.casefold()), len(name) if name.isalpha() else 0
    if own or 0 < letters < 3:
        # Only their own capitals count, and "Go" not in "Go to market".
        spellings = [own] if own else [name.capitalize(), name.upper()] if name.islower() else [name]
        pattern, after = f'(?-i:{either(spellings)})', after + r'(?![\s-]to[\s-]market)'
    if letters == 1:
        # Not "Series C", "C-level", "C-suite", "R&D" or "R and D".
        before, after = before + r'(?<!\bseries\W)', after + r'(?!&|\W(?:level|suite)\b|\s+(?:&|and)\s*D\b)'
    elif not name[:1].isalnum():
        # ".NET" also counts in "ASP.NET" and ".NET8". After a letter it needs a capital: "acme.net" is a web address.
        before, after = r'(?:(?<!\w)|(?<=[^\W\d_])(?-i:(?=\W+[A-Z])))', r'(?![^\W\d]|#|\+\+)'
    return before + pattern + after


def search_title(pattern, title, any_case=False):
    """Search a job title. In a title written in capitals "REACT" is React: the case of a name says nothing there."""
    # Single letters stay out of it, for "REACT DEVELOPER (m/w/d)".
    if any_case or re.sub(r'\b\w\b', '', title).isupper():
        pattern = pattern.replace('(?-i:', '(?:')
    return re.search(pattern, title, re.I)


def found(term, rules, title='', text=''):
    """Whether a job title or a running text names a technology."""
    pattern = rules['term_patterns'].get(term) or whole_word(term)
    return search_title(pattern, title) or re.search(pattern, text, re.I)


def main_technologies(rules):
    return [term for stack in rules['stacks'].values() for term in stack.get('primary_terms', [])]


def either_of(patterns):
    return '|'.join(patterns) or '(?!)'


def role_queries(technologies, titles):
    """Search queries from the first two technologies and titles. A query that misses a word drops out."""
    first, second = [*technologies[:2], '', ''][:2]
    title, other = titles[:2]

    def phrases(*rows):
        return [[' '.join(words), *place] for words, *place in rows if all(words)]

    groups = {
        'p1': {
            'linkedin': phrases(((first, title), '{europe}'), ((first, title), '{europe}', 'remote'),
                                ((first, 'visa sponsorship'), '{europe:visa}'), ((first, title), '{home}'), ((title,), '{home}')),
            'freehire': technologies[:1],
            'wearedevelopers': technologies[:1],
            'kariyer': phrases(((first,), '{home:turkish}'), ((title,), '{home:turkish}')),
        },
        'p2': {
            'linkedin': phrases(((title,), '{europe}', 'remote'), ((other,), '{home}')),
            'freehire': [title],
            'wearedevelopers': [],
            'kariyer': [],
        },
        'p3': {
            'linkedin': phrases(((second, title), '{europe}'), ((second, title), '{europe}', 'remote'), ((second, title), '{home}')),
            'freehire': technologies[1:2],
            'wearedevelopers': technologies[1:2],
            'kariyer': phrases(((second,), '{home:turkish}')),
        },
    }
    listed = set()
    for sources in groups.values():
        for source, items in sources.items():
            sources[source] = []
            for item in items:
                if (key := f'{source} {item}'.casefold()) not in listed:
                    listed.add(key)
                    sources[source].append(item)
    return groups


def role_rules(role, preset, words):
    """The search rules that follow from the role: what the user listed, and the titles and technologies that ship with it."""
    technologies, titles = role['technologies'], preset['titles']
    main, listed = technologies[:3], {name.casefold() for name in technologies}
    shares = SHARES[:len(technologies)]
    points = [round(STACK_POINTS * share / sum(shares)) for share in shares]
    # "Data" alone also starts "Data Entry Clerk", so a role word needs a job word before or after it.
    jobs = either(dict.fromkeys([*(title.rpartition(' ')[2].casefold() for title in titles), *JOB_WORDS]))
    strong = [*map(whole_word, main), *(rf'^(?=.*(?<!\w)(?:{jobs})(?!\w)).*{whole_word(word, apart=True)}' for word in words)]
    phrases = [whole_word(title, apart=True) for title in titles]
    return {
        'stacks': {'main': {'label': ', '.join(main), 'terms': dict(zip(technologies, points)), 'primary_terms': main,
                            'primary_min_hits': 1, 'title_terms': main, 'max_score': 100}},
        'common_terms': dict.fromkeys(technologies[len(SHARES):], 3),
        'title_points': [{'pattern': either_of(strong), 'points': 8}, {'pattern': either_of(phrases), 'points': 4}],
        'relevant_pattern': either_of(strong + phrases),
        'gap_terms': [name for name in preset['technologies'] if listed and name.casefold() not in listed],
        'experience_years': role['years'],
        'search_queries': role_queries(technologies, titles),
        **LEVEL_RULES.get(role['level'], {}),
    }


UNKNOWN = SimpleNamespace(technologies=[], titles=[], words=[], rules={})
_role = UNKNOWN


def use_role(role, preset):
    """Take over the stored role and its entry in the roles file. current() reads its rules again after that."""
    global _role
    if not preset:
        _role = UNKNOWN
        return
    # The words before the last one of the first title, such as "Backend".
    words = list(filter(None, [preset['titles'][0].rpartition(' ')[0]]))
    _role = SimpleNamespace(technologies=role['technologies'], titles=preset['titles'], words=words, rules=role_rules(role, preset, words))


def chosen_role():
    """The technologies, titles and role words in use. All are empty without a role."""
    return _role


def missing():
    """The sentence that says what the user still has to set before a search can run, or nothing."""
    return NOT_SET if not current()['location']['country'] else NO_ROLE if _role is UNKNOWN else ''


def query_groups(source, rules=None):
    """(group, queries) pairs of one source with the region part filled in. Queries for a place outside the location drop out."""
    rules = rules or current()
    configured = rules['search_queries']
    groups = [('p1', configured[source])] if source in configured else [  # Older saved criteria can still override a source.
        (group, configured.get(group, {}).get(source, [])) for group in QUERY_GROUPS]
    return [(group, [query for item in items for query in placed(source, item, rules['location'])]) for group, items in groups]


def queries_for(source, rules=None):
    return [query for _, queries in query_groups(source, rules) for query in queries]


def placed(source, item, area):
    if isinstance(item, str):
        if source != 'freehire':
            return [item]
        return [query for region in ('{europe}', '{home}', '{abroad}') for query in placed(source, [item, region], area)]
    words, region, *mode = item
    home = area['country']
    codes = [region]
    if region.startswith('{'):
        europe = ['eu'] if {'EU', 'EUROPE'}.intersection(area['look_in']) else []
        codes = {'{europe}': europe,
                 '{europe:visa}': [] if GROUPS['EU'] <= reach(area, 'visa_free') else europe,
                 '{abroad}': [code for code in area['look_in'] if code in COUNTRIES and code != home],
                 '{home}': [home] if home else [],
                 '{home:%s}' % COUNTRIES.get(home, {}).get('language'): [home]}.get(region, [])
    if source == 'kariyer':
        return [words for _ in codes]
    if source == 'linkedin' and region.startswith('{'):
        codes = [DATA['groups']['EUROPE']['name'] if code == 'eu' else COUNTRIES[code]['name'] for code in codes]
    return [[words, code, *mode] for code in codes]


def path():
    return Path(os.environ.get('JOB_CRITERIA_FILE') or DEFAULT_PATH)


def merge(base, override):
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        # A user's own terms replace those of the role. Merged, a removed term would come back.
        if isinstance(value, dict) and isinstance(out.get(key), dict) and key not in ('stacks', 'common_terms', 'term_patterns'):
            out[key] = merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def complete(override):
    rules = merge(DEFAULTS | _role.rules, override)
    # Queries saved by group are the whole table. The older form by source only replaces that source.
    if set(QUERY_GROUPS) & (override.get('search_queries') or {}).keys():
        rules['search_queries'] = copy.deepcopy(override['search_queries'])
    # Older files also kept two city keys and the US switches here. The location answers those now.
    phrases = (override.get('locations') or {}).get('usa') or {}
    rules['locations'] = {'usa': {key: phrases.get(key, value) for key, value in DEFAULTS['locations']['usa'].items()}}
    return rules


def read_saved():
    override = json.loads(path().read_text(encoding='utf-8'))
    validate(override)
    return override


def saved():
    """The user's own file: only what it changes."""
    try:
        return read_saved()
    except (ValueError, OSError):
        # A missing or broken file must never stop the matcher; fall back to the defaults and the role.
        return {}


def customized():
    return bool(saved().keys() - set(KEPT))


def load():
    return complete(saved())


_cache = {'key': None, 'value': None}


def current():
    """Criteria with a cheap check for a changed file or role, for per-job evaluation."""
    file, role = path(), _role
    try:
        stat = file.stat()
        key = (str(file), stat.st_mtime_ns, stat.st_size, role)
    except OSError:
        key = (str(file), None, None, role)
    if _cache['key'] != key:
        _cache.update(key=key, value=load())
    return _cache['value']


def revision(criteria=None):
    # Which sources run says nothing about how a job is judged, so a switch must not make every stored ranking out of date.
    rules = {key: value for key, value in (criteria or load()).items() if key not in SWITCHES}
    return hashlib.sha256(json.dumps(rules, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]


def validate(data):
    if not isinstance(data, dict):
        raise ValueError('Criteria must be a JSON object.')
    unknown = set(data) - _ALLOWED_TOP
    if unknown:
        raise ValueError('Unknown criteria keys: ' + ', '.join(sorted(unknown)))
    windows = data.get('freshness_days', {})
    if not isinstance(windows, dict) or set(windows) - {'check_first', 'eligible'} or any(
        type(days) is not int or not 1 <= days <= 60 for days in windows.values()
    ):
        raise ValueError('Freshness windows must be integers from 1 to 60 days.')
    limits = DEFAULTS['freshness_days'] | windows
    if limits['check_first'] > limits['eligible']:
        raise ValueError('The check-first window cannot exceed the eligible window.')
    watchlist = data.get('company_watchlist', [])
    if not isinstance(watchlist,list) or len(watchlist) > 40 or any(
        not isinstance(row,list) or len(row) != 3 or not all(isinstance(value,str) and value.strip() for value in row)
        or row[1] not in ('greenhouse','lever','ashby') or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,79}',row[2])
        for row in watchlist
    ):
        raise ValueError('Company watchlist needs up to 40 [name, ATS, public board slug] entries.')
    for key in ('no_primary_cap', 'missing_description_cap', 'other_title_cap', 'senior_penalty', 'experience_years'):
        if key in data and (type(data[key]) is not int or not 0 <= data[key] <= 100):
            raise ValueError(key + ' must be an integer from 0 to 100.')
    for key in ('relevant_pattern', 'senior_title_pattern', 'exclude_title_pattern', 'exclude_seniority_pattern'):
        if key in data:
            _regex(data[key], key)
    for key, pattern in (data.get('term_patterns') or {}).items():
        _regex(pattern, 'term_patterns.' + key)
    for item in data.get('title_points') or []:
        if not isinstance(item, dict) or type(item.get('points')) is not int:
            raise ValueError('Each title_points entry needs a pattern and integer points.')
        _regex(item.get('pattern'), 'title_points')
    for name, stack in (data.get('stacks') or {}).items():
        if not isinstance(stack, dict) or not isinstance(stack.get('terms'), dict):
            raise ValueError(f'Stack {name} needs a terms object.')
        if any(type(w) is not int for w in stack['terms'].values()):
            raise ValueError(f'Stack {name} term weights must be integers.')
        cap = stack.get('max_score', 100)
        if type(cap) is not int or not 0 <= cap <= 100:
            raise ValueError(f'Stack {name} max_score must be 0 to 100.')
    for term, weight in (data.get('common_terms') or {}).items():
        if type(weight) is not int:
            raise ValueError('common_terms weights must be integers.')
    if 'location' in data:
        validate_location(data['location'])
    # A name this version does not know is fine here: one source that is gone must not make the whole file unreadable.
    for key in SWITCHES:
        names = data.get(key, [])
        if not isinstance(names, list) or len(names) > 40 or not all(isinstance(name, str) and 0 < len(name) <= 80 for name in names):
            raise ValueError(key + ' must be a list of source names.')
    usa = (data.get('locations') or {}).get('usa') or {}
    for key in ('sponsorship_yes', 'sponsorship_no'):
        for pattern in usa.get(key, []):
            _regex(pattern, 'locations.usa.' + key)
    queries = data.get('search_queries', {})
    if not isinstance(queries, dict):
        raise ValueError('Search queries must be an object.')
    for key, value in queries.items():
        if key in QUERY_GROUPS:
            if not isinstance(value, dict):
                raise ValueError(f'Group {key} must map sources to queries.')
            for source, items in value.items():
                validate_queries(source, items)
        else:
            validate_queries(key, value)


def validate_queries(source, items):
    if source not in QUERY_SOURCES:
        raise ValueError('Unknown search_queries source: ' + source)
    if not isinstance(items, list) or len(items) > 12:
        raise ValueError(f'search_queries.{source} must be a list of at most 12 entries.')
    for item in items:
        if source == 'linkedin':
            valid = isinstance(item, list) and (
                len(item) == 2 or (len(item) == 3 and item[2] in ('remote', 'hybrid', 'onsite'))
            ) and all(isinstance(value, str) and value.strip() for value in item) and (
                not item[1].startswith('{') or REGION_TOKEN.fullmatch(item[1]))
        elif source in ('freehire', 'kariyer') and isinstance(item, list):
            valid = len(item) == 2 and all(isinstance(value, str) and value.strip() for value in item) and (
                REGION_TOKEN.fullmatch(item[1]) or source == 'freehire' and (item[1] == 'eu' or item[1] in COUNTRIES))
        else:
            valid = isinstance(item, str) and bool(item.strip())
        if not valid:
            raise ValueError(f'Invalid entry in search_queries.{source}.')


def _regex(pattern, label):
    if not isinstance(pattern, str):
        raise ValueError(label + ' must be a pattern string.')
    try:
        re.compile(pattern, re.I)
    except re.error as exc:
        raise ValueError(f'{label} is not a valid pattern: {exc}') from None


def save(data):
    """Store the user's own changes. The editor sends every rule back, and a stored rule stops following the role."""
    validate(data)
    with SAVING:
        stored = saved()
        data = {key: stored[key] for key in SWITCHES if key in stored} | data
        followed, wanted = complete({}), complete(data)
        data = {key: value for key, value in data.items() if key == 'location' or wanted[key] != followed[key]}
        # Rules saved without a home country, by an older file or a page loaded too early, keep the stored location.
        if not (data.get('location') or {}).get('country') and stored.get('location'):
            data = data | {'location': stored['location']}
        return store(data)


def store(data):
    validate(data)
    if 'location' in data:
        data = data | {'location': validate_location(data['location'])}
    try:
        content = (json.dumps(data, indent=2, ensure_ascii=False) + '\n').encode()
    except UnicodeEncodeError:
        raise ValueError('The criteria hold a character that cannot be saved.') from None
    file = path()
    file.parent.mkdir(parents=True, exist_ok=True)
    if file.exists():
        write_whole(file.with_name(file.name + '.bak'), file.read_bytes())
    write_whole(file, content)
    return complete(data)


def write_whole(file, content):
    """Replace a file only after a complete write, as online_io.write_json does."""
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=file.parent, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(file)
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


def save_location(value):
    return save_key('location', value)


def save_key(key, value, change=None):
    """Store one criterion and leave every other saved one as it is.

    `change` may give more of them from what is stored, in the same write."""
    with SAVING:
        try:
            override = read_saved()
        except FileNotFoundError:
            override = {}
        except (ValueError, OSError):
            raise ValueError('The saved search criteria cannot be read. Reset them in Settings first.') from None
        return store(override | {key: value} | (change(override) if change else {}))[key]
