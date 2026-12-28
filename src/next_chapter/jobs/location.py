"""Where the user lives and may work, and the countries file that gives those places a meaning."""
import json
import re
import unicodedata
from datetime import datetime

from fastapi import Request

from next_chapter import ROOT
from next_chapter.materials.user_profile import check_fields, clean_text
from next_chapter.web.answers import answer, json_body, refused

DATA = json.loads((ROOT / 'content' / 'countries.json').read_text(encoding='utf-8'))
COUNTRIES = {entry['code']: entry for entry in DATA['countries']}
GROUPS = {key: {code for code, entry in COUNTRIES.items() if set(entry['regions']) & set(group['regions'])} | set(group['countries'])
          for key, group in DATA['groups'].items()}
REGION_WORDS = {
    'eu': 'eu', 'european union': 'eu', 'eea': 'eea', 'european economic area': 'eea', 'europe': 'europe',
    'emea': 'emea', 'mena': 'mena', 'middle east': 'mena', 'africa': 'africa', 'asia': 'asia',
    'apac': 'apac', 'asia pacific': 'apac', 'asia-pacific': 'apac', 'oceania': 'oceania',
    'americas': 'americas', 'the americas': 'americas', 'north america': 'north-america',
    'latam': 'latam', 'latin america': 'latam', 'south america': 'latam',
}
DEFAULT = {'country': '', 'cities': [], 'other_cities': 'remote_only', 'visa_free': [], 'look_in': [], 'languages': ['english']}
NOT_SET = 'Set where you live in Settings first.'


def local_time(instant=None):
    """The computer's own clock and time zone: now, or a given instant."""
    return (instant or datetime.now()).astimezone()


def folded(text):
    return text.casefold().replace('i\u0307', 'i')


def either(words):
    """One pattern for any of the words, longest first, so a longer name is never read as a shorter one.

    Words that begin alike share their beginning, because a plain list of thousands of names is slow to search for.
    """
    tree = {}
    for word in sorted(words):
        node = tree
        for letter in word:
            node = node.setdefault(letter, {})
        node[''] = {}

    def written(node):
        branches = '|'.join(re.escape(letter) + written(rest) for letter, rest in node.items() if letter)
        return f'(?:{branches})' + '?' * ('' in node) if branches else ''

    return written(tree) or r'(?!)'


def names(code):
    entry = COUNTRIES.get(code)
    return {folded(name) for name in (entry['name'], *entry['names'])} if entry else set()


def country_name(code):
    return COUNTRIES[code]['name'] if code in COUNTRIES else 'your country'


def owners(*fields):
    """Country codes by lower-case place name, for the country names and the given lists of places."""
    found = {}
    for code, entry in COUNTRIES.items():
        for name in names(code) | {folded(place) for field in fields for place in entry.get(field, [])}:
            found.setdefault(name, set()).add(code)
    return found


NAMES = owners()
LOCATION_PLACES = owners('states', 'cities')
ALL_PLACES = owners('states', 'cities', 'remote_places')
CITIES = {folded(city) for entry in COUNTRIES.values() for city in entry.get('cities', [])}
LOCATION_PATTERN = re.compile(rf'(?<!\w)(?:{either(LOCATION_PLACES)})(?!\w)')
PLACE_PATTERN = re.compile(rf'(?<!\w)(?:{either({*ALL_PLACES, *REGION_WORDS})})(?!\w)', re.I)
# "Dublin, OH" and "Perth, WA": the state codes that a location may write after a town, and every country that uses the same letters.
STATE_CODE = re.compile(rf',\s*({either({letters for entry in COUNTRIES.values() for letters in entry.get("state_codes", [])})})(?!\w)')
# What may follow a state code: ", CA" or ", Canada".
COUNTRY_AFTER = re.compile(rf'\s*,\s*([A-Z]{{2,3}}(?!\w)|(?i:{either(NAMES)})(?!\w))')
CODES = {}
for _code, _entry in COUNTRIES.items():
    for _letters in (_code, *_entry.get('state_codes', []), *_entry.get('region_codes', [])):
        CODES.setdefault(_letters, set()).add(_code)
TOWNS = owners('states', 'cities', 'remote_places', 'towns')
STATES = owners('states')
TOWN_PATTERN = re.compile(rf'(?<!\w)(?:{either(TOWNS)})(?!\w)')
POSTCODES = {code: re.compile(rf'\s+{entry["postcode"]}(?![\w-])') for code, entry in COUNTRIES.items() if 'postcode' in entry}
# An abbreviation such as "US" is a country and "us" is not, so abbreviations are read before the case is dropped.
ABBREVIATIONS = {name: entry['name'].lower() for entry in COUNTRIES.values()
                 for name in (*entry['names'], *entry.get('exact_names', [])) if name.isupper()}
ABBREVIATION_PATTERN = re.compile(rf'(?<!\w)(?:{either(ABBREVIATIONS)})(?!\w)')


# "Turkish residents" and "you are Turkish" name Turkey, and "fluent Turkish" is a language. So the word for a people counts next to a word for persons.
PERSONS = ('residents? nationals? citizens? candidates? applicants? applications? people persons? individuals? folks passports? developers? engineers? '
           'contractors? freelancers? employees? workers? professionals? specialists? programmers? talent graduates? hires? profiles? resumes? cvs? nationality citizenship').replace(' ', '|')
PEOPLES = {}
for _code, _entry in COUNTRIES.items():
    for _word in _entry['people']:
        PEOPLES.setdefault(folded(_word), set()).add(_code)
REGION_PEOPLES = {'european': 'europe', 'african': 'africa', 'asian': 'asia', 'latin american': 'latam', 'south american': 'latam',
                  'north american': 'north-america', 'middle eastern': 'mena'}
_PEOPLE = either({*PEOPLES, *REGION_PEOPLES})
PEOPLE_PATTERN = re.compile(
    rf'(?<!\w)(?:(?<=\bare )({_PEOPLE})(?!\w|\s+(?!or\b|and\b|cannot\b|can\b|are\b|will\b|may\b|do\b|need\b|please\b|we\b)\w)|({_PEOPLE})(?:s(?!\w)|(?=(?:(?:\s*[,/]\s*|\s*,?\s+(?:and|or)\s+)(?:{_PEOPLE})){{0,9}}[\s-]+'
    rf'(?:(?!speaking|language|skills|level|native|fluent)[\w.+#-]+[\s-]+)?(?:{PERSONS})(?!\w))))', re.I)


def spelled_out(text):
    return ABBREVIATION_PATTERN.sub(lambda match: ABBREVIATIONS[match[0]], text)


def one_word(text, countries=()):
    """The text with each place name as one word, so that a longer name never reads as a shorter one inside it.

    A name that two countries share becomes the one that the given countries hold.
    """
    def joined(match):
        name = folded(match[0])
        shared = ALL_PLACES.get(name, set())
        owner = shared & set(countries) if len(shared) > 1 else set()
        if owner and not any(name in names(code) for code in owner):
            name = country_name(min(owner))
        return re.sub(r'\W+', '_', match[0] if name == folded(match[0]) else name)

    return PEOPLE_PATTERN.sub(lambda match: people_word(match[1] or match[2]), PLACE_PATTERN.sub(joined, text))


def people_word(name):
    return re.sub(r'\W+', '_', folded(name)) + '_people'


PLACES = {one_word(name): codes for name, codes in LOCATION_PLACES.items()} | {people_word(name): codes for name, codes in PEOPLES.items()}
REGIONS = {one_word(word): region for word, region in REGION_WORDS.items()} | {people_word(name): region for name, region in REGION_PEOPLES.items()}
REGION_PATTERN = re.compile(rf'(?<!\w)(?:{either(REGIONS)})(?!\w)')


def state_codes_in(spelled):
    """For each state code after a comma: where its town starts, where the code stands, and the countries that it can mean."""
    found = []
    for match in STATE_CODE.finditer(spelled):
        # "Munich, Bavaria, DE": the parts before the code, back to the last code or the last break in the list.
        start = found[-1][1] if found else 0
        *earlier, town = re.split(r'[;/|()&\n]|\b(?:or|OR|and|AND)\b|\s[-–—]\s', spelled[start:match.start()])[-1].split(',')
        earlier = [part for part in earlier if part.strip() and not re.search(r'\b(?:remote|hybrid|on-?site|office)\b', part, re.I)]
        places, *before = [TOWN_PATTERN.findall(folded(part)) for part in (town, *reversed(earlier))]
        after = COUNTRY_AFTER.match(spelled, match.end())
        # "London, Ontario, CA" names a province in full, and "Ontario, CA" may be a town.
        province = STATES.get(folded(town.strip()), set()) if earlier else set()
        # The town says most, then the parts before it, a country after the code ("Toronto, ON, CA") and a state before it.
        hints = [province or TOWNS.get(folded(f'{places[-1]}, {match[1]}')) or TOWNS[places[-1]] if places else set(),
                 *(TOWNS[names[-1]] for names in before if names),
                 CODES.get(after[1]) or NAMES.get(folded(after[1]), set()) if after else set(),
                 found[-1][2] if found and start == match.start() else CODES.get(town.strip(), set())]
        countries = CODES[match[1]]
        for hint in hints:
            countries = countries & hint or countries
        for code, postcode in POSTCODES.items():
            if len(countries) > 1 and code in countries and postcode.match(spelled, match.end()):
                countries = {code}
        # An unknown region between a town and the code is no state, so the code is the country's own.
        if earlier and town.strip() and not places and match[1] in countries and not re.search(r'\b(?:county|parish|borough)\b', town, re.I):
            countries = {match[1]}
        found.append((match.start() - len(town), match.end(), countries))
    return found


def countries_in(text):
    """Codes of the countries a posting's location names, by country, state or city."""
    spelled = spelled_out(text)
    states = [(len(folded(spelled[:start])), len(folded(spelled[:end])), codes) for start, end, codes in state_codes_in(spelled)]
    text = folded(spelled)
    found = [(*match.span(), match[0], LOCATION_PLACES[match[0]]) for match in LOCATION_PATTERN.finditer(text)]
    kept = []
    for place, after in zip(found, [*found[1:], None]):
        start, end, name, codes = place
        # A state right after the comma tells which town is meant, as in "Dublin, Ohio" and "Jordan, MN".
        named = after and name in CITIES and after[2] not in NAMES.keys() | CITIES and not text[end:after[0]].strip(', ') and not codes & after[3]
        if not named and not any(first <= start < last and not codes & meant for first, last, meant in states):
            kept.append(codes)
    certain = {code for codes in kept if len(codes) == 1 for code in codes}
    certain = certain or {code for name in PLACE_PATTERN.findall(text) if len(ALL_PLACES.get(name, ())) == 1 for code in ALL_PLACES[name]}
    return set().union(*(codes & certain or codes for codes in kept), *(meant for *_, meant in states))


def regions_in(text):
    return {REGIONS[word] for word in REGION_PATTERN.findall(folded(one_word(text)))}


def members(region):
    return {code for code, entry in COUNTRIES.items() if region in entry['regions']}


def region_holds(region, code):
    """Whether a region holds the country. None means a posting that names the region may not mean this country."""
    entry = COUNTRIES.get(code, {})
    return None if region in entry.get('partly', []) else region in entry.get('regions', [])


def reach(area, *lists):
    """Every country code that the home country and the given lists of the location cover."""
    return {area['country']}.union(*(GROUPS.get(entry, {entry}) for key in lists for entry in area[key])) - {''}


def validate_location(value):
    check_fields(value, DEFAULT, 'location')
    if value['country'] != '' and (not isinstance(value['country'], str) or value['country'] not in COUNTRIES):
        raise ValueError('country must be a two-letter country code in capitals, or empty.')
    if not isinstance(value['cities'], list) or len(value['cities']) > 10:
        raise ValueError('cities must be a list of up to 10 cities.')
    # Web pages put no-break spaces into names, and Persian names need the zero-width non-joiner.
    cities = [re.sub('[\u00a0\u202f]', ' ', city) if isinstance(city, str) else city for city in value['cities']]
    if any(isinstance(city, str) and not city.replace('\u200c', '').isprintable() for city in cities):
        raise ValueError('cities must not contain line breaks, tabs or hidden characters.')
    cities = [clean_text(city, 'cities item', 60) for city in cities]
    if not all(city.strip('\u200c ') for city in cities):
        raise ValueError('cities must not hold an empty name.')
    if value['other_cities'] not in ('remote_only', 'any'):
        raise ValueError('other_cities must be remote_only or any.')
    for field in ('visa_free', 'look_in'):
        entries = value[field]
        if not isinstance(entries, list) or len(entries) > 40:
            raise ValueError(f'{field} must be a list of up to 40 places.')
        for entry in entries:
            if not isinstance(entry, str) or entry not in COUNTRIES.keys() | GROUPS.keys():
                raise ValueError(f'{field} must hold two-letter country codes in capitals, EU or EUROPE.')
    languages = value['languages']
    if not isinstance(languages, list) or not 1 <= len(languages) <= 8 or not all(
        isinstance(name, str) and len(name) <= 40 and re.fullmatch(r'[a-z]+(?: [a-z]+)*', name) for name in languages
    ):
        raise ValueError('languages must be a list of 1 to 8 lower-case English language names.')
    return {**value, 'cities': cities}


def register_location(app, db):
    from next_chapter.jobs import criteria  # The criteria hold the location, so they import this module first.
    from next_chapter.jobs.job_gates import LANGUAGES, NATIVE_NAMES  # The same goes for the rules that read a posting's languages.

    @app.get('/api/location')
    def get_location():
        return answer(criteria.current()['location'])

    @app.get('/api/location/options')
    def location_options():
        countries = [dict(code=code, name=entry['name']) for code, entry in COUNTRIES.items()]
        # A posting can only ask for a language that the posting rules know, so no other one is worth offering.
        languages = [name for name in LANGUAGES.pattern[3:-3].split('|') if name not in NATIVE_NAMES]
        return answer(dict(countries=sorted(countries, key=lambda country: unicodedata.normalize('NFKD', country['name'])),
                           groups=[dict(code=code, name=DATA['groups'][code]['name'], countries=sorted(codes)) for code, codes in GROUPS.items()],
                           languages=sorted(languages)))

    @app.put('/api/location')
    def put_location(request: Request):
        try:
            saved = criteria.save_location(json_body(request))
        except ValueError as exc:
            return refused(str(exc), 400)
        app.state.job_radar.rescore_all()
        return answer(saved)
