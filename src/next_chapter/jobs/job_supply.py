"""Public remote-board and employer ATS records."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import re
from urllib.error import HTTPError
from urllib.parse import urlencode

from next_chapter.jobs import criteria
from next_chapter.jobs import location as location_config
from next_chapter.jobs.job_sources import RELEVANT, attempt, fetch, text
from next_chapter.jobs.location import (COUNTRIES, DATA, REGION_WORDS, countries_in, either, members, names, one_word, owners, reach,
                                        region_holds)


ATS_ENDPOINTS = {
    'greenhouse': 'https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true',
    'lever': 'https://api.lever.co/v0/postings/{slug}?mode=json',
    'ashby': 'https://api.ashbyhq.com/posting-api/job-board/{slug}',
}
REMOTE_SOURCES = ('Himalayas', 'Remote OK')
# A remote board's own location field: country codes and names, states and the larger cities.
LABELS = {code.lower(): {code} for code in COUNTRIES} | owners('states', 'remote_places')
NAMED_ZONES = DATA['time_zones']
ZONE = rf'(?:{either(NAMED_ZONES)})'
OFFSET = r'(?:utc|gmt)?\s*([+-]\d{1,2})(?::([0-5]\d))?'


def home_offset():
    return location_config.local_time().utcoffset().total_seconds() / 3600


def timezone_scope(label):
    def offset(hours, minutes):
        return int(hours) + (int(minutes or 0)/60) * (-1 if hours.startswith('-') else 1)

    match = re.fullmatch(rf'({ZONE})\s*(?:\+/-|±)\s*(\d{{1,2}})(?:\s*hours?)?', label)
    if match:
        center = NAMED_ZONES[match[1]]
        low, high = center - int(match[2]), center + int(match[2])
    elif match := re.fullmatch(OFFSET + r'\s*(?:to|[-–])\s*' + OFFSET, label):
        low, high = sorted((offset(*match.group(1,2)), offset(*match.group(3,4))))
    elif match := re.fullmatch(OFFSET, label):
        low = high = offset(*match.groups())
    elif label in NAMED_ZONES:
        low = high = NAMED_ZONES[label]
    else:
        return 'check_first'
    if low < -12 or high > 14:
        return 'check_first'
    home = home_offset()
    if low <= home <= high:
        return 'remote'
    return 'blocked' if high < home - 2 or low > home + 2 else 'check_first'


def offsets_scope(offsets):
    if not offsets:
        return 'remote'
    if not isinstance(offsets, list):
        return 'check_first'
    home = home_offset()
    valid = [offset for offset in offsets if type(offset) in (int,float) and -12 <= offset <= 14]
    if home in valid:
        return 'remote'
    if len(valid) == len(offsets) and all(abs(offset-home)>2 for offset in valid):
        return 'blocked'
    return 'check_first'


def epoch_date(value, scale=1):
    if type(value) not in (float, int) or value <= 0:
        return ''
    try:
        return datetime.fromtimestamp(value / scale, timezone.utc).isoformat()
    except (ValueError, OSError, OverflowError):
        return ''


def label_holds(label, area, named=frozenset()):
    """Whether a remote board's place holds the home country. None means that the label does not settle it.

    A name that two countries share is decided by the countries that all labels together name.
    """
    label = re.sub(r'\s+(?:except|excluding)\b.+', '', label)
    if re.fullmatch(r'world[- ]?wide|anywhere(?: in the world)?|global', label):
        return True
    codes = LABELS.get(label)
    if label in REGION_WORDS:
        holds, codes = region_holds(REGION_WORDS[label], area['country']), members(REGION_WORDS[label])
    else:
        codes = codes and (codes & named or codes)
        holds = area['country'] in codes if codes else None
    return None if holds is False and codes & reach(area, 'visa_free') else holds


def remote_scope(locations, area=None):
    """Turn an explicit source geography into a remote gate input."""
    area = area or criteria.current()['location']
    labels = [re.sub(r'^[\W_]+','',item.strip().casefold()) for item in locations if isinstance(item, str) and item.strip()]
    if not labels:
        return 'check_first'
    own = either(one_word(place) for place in names(area['country']) | {area['country'].lower() or 'home'}
                 | {word for word, region in REGION_WORDS.items() if region_holds(region, area['country'])})
    if re.search(rf'\b(?:except|excluding|not in)\b.{{0,24}}\b(?:{own})\b', one_word(', '.join(labels))):
        return 'blocked'
    zones = [label for label in labels if re.match(rf'{ZONE}\b', label)]
    places = [re.sub(r'[\s-]+only$', '', re.sub(r'^remote\s*[-–:]\s*','',label)) for label in labels if label not in zones]
    zone_results = {timezone_scope(zone) for zone in zones}
    zone_result = next((value for value in ('remote','check_first','blocked') if value in zone_results),'check_first')
    named = countries_in(', '.join(places))
    held = [label_holds(place, area, named) for place in places]
    if True in held:
        return zone_result if zones else 'remote'
    if held and None not in held:
        return 'blocked'
    return 'check_first' if places else zone_result


def source_scope(places, offsets=None, area=None):
    """The remote gate inputs from the place and time-zone fields that a source keeps apart from the description."""
    scope, hours = remote_scope(places, area), offsets_scope(offsets)
    if hours == 'blocked' or scope == 'remote':
        scope = hours
    named_zone = any(re.search(rf'\b{ZONE}\b', label, re.I) for label in places if isinstance(label, str))
    return dict(remote_scope=scope, remote_timezone_uncertain=bool(offsets and hours == 'check_first') or scope == 'check_first' and named_zone)


def parse_remote(source, payload):
    if source == 'Himalayas':
        rows = []
        for job in payload['jobs']:
            places = job.get('locationRestrictions')
            places = ['Worldwide'] if places == [] else places if isinstance(places, list) else []
            zones = job.get('timezoneRestrictions') or []
            levels = job.get('seniority') or []
            rows.append(dict(title=job.get('title'), company=job.get('companyName'), url=job.get('applicationLink'),
                             location=', '.join(places) or 'Remote',
                             description=job.get('description'), date=epoch_date(job.get('pubDate')),
                             date_approximate=True, expires_at=epoch_date(job.get('expiryDate')), work_mode='remote',
                             employment_type=job.get('employmentType'), seniority=' / '.join(levels) if isinstance(levels,list) else levels,
                             remote_places=places, remote_offsets=zones, **source_scope(places, zones)))
        return rows
    rows = []
    for job in payload:
        if not job.get('position'):  # Remote OK includes a metadata record.
            continue
        location = job.get('location') or ''
        places = [part for part in re.split(r'[,;|]|(?<!\+)/', location) if part.strip()]
        rows.append(dict(title=job['position'], company=job.get('company'), url=job.get('url'), location=location,
                         description=job.get('description'), date=job.get('date') or epoch_date(job.get('epoch')),
                         work_mode='remote', skills=job.get('tags'), remote_places=places, **source_scope(places)))
    return rows


def remote_jobs(source):
    if source == 'Himalayas':
        base, role = 'https://himalayas.app/jobs/api/search?', criteria.chosen_role()
        urls = [base + urlencode(dict(q=term, country=criteria.current()['location']['country'], sort='recent', ai_training='hide'))
                for term in dict.fromkeys((*role.technologies[:1], *role.words[:1], *role.technologies[1:2]))]
    else:
        urls = ['https://remoteok.com/api?tag=dev']
    rows, errors = [], []
    for url in urls:
        try:
            rows.extend(parse_remote(source, json.loads(fetch(url))))
        except (HTTPError, OSError, ValueError, KeyError, TypeError) as exc:
            errors.append(str(exc)[:150])
            if isinstance(exc, HTTPError) and exc.code in (403, 429):
                break
    if errors and not rows:
        raise RuntimeError('; '.join(errors[:2]))
    return [row for row in rows if RELEVANT.search(row.get('title') or '')], errors, 'Public remote board with structured location evidence.'


def fits_role(title, description):
    """Whether a watched company's job is one for the user: by a main technology, or by the kind of title that asks for one."""
    rules = criteria.current()
    main = criteria.main_technologies(rules)

    def names_one(**where):
        return any(criteria.found(term, rules, **where) for term in main)

    return bool(names_one(title=title) or RELEVANT.search(title) and (not main or names_one(text=text(text(description)))))


def parse_ats(provider, company, payload):
    rows = []
    metadata = payload.get('company') if isinstance(payload, dict) else None
    website = metadata.get('website') if isinstance(metadata, dict) else None
    for job in (payload if provider == 'lever' else payload['jobs']):
        if provider == 'greenhouse':
            published = job.get('first_published') or job.get('firstPublishedAt') or job.get('created_at')
            updated = job.get('updated_at')
            row = dict(title=job.get('title'), url=job.get('absolute_url'), description=job.get('content'),
                       location=(job.get('location') or {}).get('name'))
        elif provider == 'lever':
            categories = job.get('categories') or {}
            published = epoch_date(job.get('createdAt'), 1000) or job.get('publishedAt')
            updated = epoch_date(job.get('updatedAt'), 1000)
            row = dict(title=job.get('text'), url=job.get('hostedUrl') or job.get('applyUrl'),
                       location='; '.join(dict.fromkeys(filter(None,[categories.get('location'), *(categories.get('allLocations') or [])]))),
                       countries=[job['country']] if job.get('country') and len(categories.get('allLocations') or []) < 2 else [],
                       description='\n'.join(filter(None, [job.get('descriptionPlain') or job.get('description'),
                                                           *(item.get('content') for item in job.get('lists',[])),
                                                           job.get('additionalPlain') or job.get('additional')])),
                       work_mode=job.get('workplaceType'), employment_type=categories.get('commitment'))
        else:
            if job.get('isListed') is False:
                continue
            address = job.get('address') or {}
            postal = address.get('postalAddress') or {}
            published = job.get('firstPublishedAt') or job.get('publishedAt')
            updated = job.get('updatedAt')
            row = dict(title=job.get('title'), url=job.get('jobUrl') or job.get('applyUrl'),
                       location=job.get('location') or postal.get('addressLocality'),
                       countries=[postal['addressCountry']] if postal.get('addressCountry') else [],
                       work_mode='remote' if job.get('isRemote') else job.get('workplaceType'),
                       description=job.get('descriptionPlain') or job.get('descriptionHtml'),
                       employment_type=job.get('employmentType'))
        if row.get('url') and row.get('description') and fits_role(row.get('title') or '',row['description']):
            if not row.get('work_mode') and re.search(r'\b(?:remote|home[ -]based)\b', row.get('location') or '', re.I):
                row['work_mode'] = 'remote'
            rows.append(dict(company=company, id=job.get('id'), date=published or updated or '',
                             date_approximate=not published and bool(updated), ats_company_website=website, **row))
    return rows


def watchlist():
    entries = criteria.current()['company_watchlist']

    def board(entry):
        company, provider, slug = entry
        payload = json.loads(fetch(ATS_ENDPOINTS[provider].format(slug=slug)))
        return parse_ats(provider, company, payload)

    rows, errors = [], []
    with ThreadPoolExecutor(max_workers=3) as pool:
        for (company, _, _), outcome in zip(entries, pool.map(lambda entry: attempt(board, entry), entries)):
            if isinstance(outcome, Exception):
                errors.append(f'{company}: {str(outcome)[:120]}')
            else:
                rows.extend(outcome)
    if entries and len(errors) == len(entries):
        raise RuntimeError('; '.join(errors[:2]))
    return rows, errors, (f'{len(entries)-len(errors)}/{len(entries)} public company boards responded.' if entries
                          else 'Your company watchlist is empty.')
