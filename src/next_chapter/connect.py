"""Company suggestions, outreach drafts and contact reminders for Connect."""
import json
import re
from collections import Counter
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from fastapi import Depends, HTTPException, Request

from next_chapter import ROOT
from next_chapter.applications.application_import import company_key
from next_chapter.jobs import location as location_config
from next_chapter.jobs.job_search import takeability_tier
from next_chapter.materials.preparation_research import outreach_draft_title
from next_chapter.jobs.role import preset, presets, read_role
from next_chapter.materials.user_profile import check_fields, clean_text, read_profile
from next_chapter.web.answers import LOGGER, answer, json_body, refused

CONTENT_PATH = ROOT / 'content' / 'connect.json'
UNAVAILABLE = 'Connect is unavailable: its content file could not be read.'
GROUPS = {'applied': 'You applied', 'fit': 'Roles you can take', 'stack': 'In your tech'}
AUDIENCES = ('recruiter', 'manager', 'engineer')
STAGES = ('invited', 'connected', 'messaged', 'replied', 'closed')
ACTIONS = {'accepted': 'connected', 'not_yet': 'invited', 'message_sent': 'messaged',
           'follow_up_sent': 'messaged', 'replied': 'replied'}
DUE_ORDER = {'message': 0, 'follow_up': 1, 'accepted': 2}
LEGAL_FORMS = set('llc inc ltd limited gmbh ag uab as ab bv nv sa sas srl oy aps plc corp aş şti tic san ve '
                  'ticaret anonim şirketi sanayi kg co mbh corporation sp z oo &'.split())
SEPARATOR = r' (?:\||-|–|—) '
SEARCH_VALUES = ('tech', 'tech_terms', 'engineer_terms', 'manager_terms', 'country')
NOTE_LIMIT = 300
PITCH_LIMIT = 200
HANGING = ',;:،؛、，；：-‐‑‒–—―－'
CLOSERS = '"\'“”„‘’«»‹›)]}」』】》〉）］'
SENTENCE_ENDS = '.!?…‽؟۔。．｡！？।॥։።፧។៕။\u037e'
JOB_FIELDS = """id, json_extract(data,'$.company') AS company,
    json_extract(data,'$.title') AS title, json_extract(data,'$.eligibility_tag') AS eligibility_tag"""


def without_brackets(text, pattern):
    while re.search(pattern, text):
        text = re.sub(pattern, ' ', text)
    return ' '.join(text.split())


def search_name(company):
    name = without_brackets(company, r'\([^()]*\)')
    words = re.split(SEPARATOR, name, maxsplit=1)[0].split()
    while words and words[-1].replace('.', '').casefold().replace('\u0307', '') in LEGAL_FORMS:
        words.pop()
    return ' '.join(words) or company


def message_role(title):
    title = without_brackets(outreach_draft_title(title), r'\([^()]*\)|\[[^\[\]]*\]')
    return re.split(SEPARATOR + r'|,', title, maxsplit=1)[0].strip()


def when(day, today):
    elapsed = (today - date.fromisoformat(day)).days
    if elapsed == 0:
        return 'today'
    if elapsed == 1:
        return 'yesterday'
    return f'{elapsed} days ago'


def search_links(terms, kind='people'):
    path = 'people' if kind == 'people' else 'content'
    links = {'linkedin': f'https://www.linkedin.com/search/results/{path}/?' + urlencode({'keywords': terms})}
    if kind == 'people':
        links['google'] = 'https://www.google.com/search?' + urlencode({'q': f'site:linkedin.com/in {terms}'})
    return links


def company_searches(content, company, reason):
    results = []
    for audience in content['audience_order'][reason]:
        entry = content['audiences'][audience]
        results.append(dict(audience=audience, label=entry['label'],
                            **search_links(f'"{company}" {entry["terms"]}'.strip())))
    return results


def any_of(terms):
    return '(' + ' OR '.join(f'"{term}"' for term in terms) + ')' if terms else ''


def full_sentence(text):
    """The user's line as a sentence of its own, or nothing when it holds no letter or digit."""
    marks, closers = re.escape(HANGING), re.escape(CLOSERS)
    text = text.rstrip(HANGING + ' ')
    smiley = re.search(rf'[:;]-?[)\]][{closers} ]*$', text)
    if not smiley:
        text = re.sub(rf'[{marks} ]*[{marks}]( *[{closers}]+)$', r'\1', text)
    if not any(map(str.isalnum, text)):
        return ''
    return text if smiley or text.rstrip(CLOSERS + ' ')[-1] in SENTENCE_ENDS else text + '.'


def read_pitch(conn):
    row = conn.execute("SELECT value FROM preferences WHERE key='connect_pitch'").fetchone()
    return json.loads(row[0]) if row else ''


def save_pitch(conn, value):
    check_fields(value, ('pitch',), 'Connect pitch')
    pitch = clean_text(value['pitch'], 'pitch', PITCH_LIMIT)
    if not pitch.isprintable():
        raise ValueError('pitch must not contain line breaks, tabs or hidden characters.')
    with conn:
        conn.execute("INSERT OR REPLACE INTO preferences (key, value) VALUES ('connect_pitch', ?)",
                     (json.dumps(pitch, ensure_ascii=False),))
    return pitch


def for_user(conn, content):
    """The content with the user's role, technologies, place and pitch filled in."""
    role, profile = read_role(conn), read_profile(conn)
    texts = content['roles']['general'] | content['roles'].get(role['role'], {})
    first = role['technologies'][:2]
    titles = (preset(role['role']) or {'titles': []})['titles'][:2]
    city, country = (' '.join(profile[key].split()) for key in ('city', 'country'))
    place = ', '.join(filter(None, (city, country)))
    tech = ' and '.join(first)
    values = dict(tech=tech, tech_terms=any_of(first), engineer_terms=any_of(first + titles),
                  manager_terms=texts['manager_terms'], country=country)
    known = {name.casefold() for name in role['technologies']}
    return content | dict(
        technologies=role['technologies'],
        about=texts['about' if tech else 'about_plain'].format(tech=tech),
        pitch=full_sentence(read_pitch(conn)),
        location={tag: text.format(place=place)
                  for tag, text in content['location']['with_place' if place else 'without_place'].items()},
        audiences={key: entry | {'terms': entry['terms'].format(**values)} for key, entry in content['audiences'].items()},
        searches=[entry | {key: entry[key].format(**values) for key in ('label', 'terms')} for entry in content['searches']
                  if all(values[name] for name in re.findall(r'\{(\w+)\}', entry['label'] + entry['terms']))],
        companies=[entry for entry in content['companies']
                   if known & {name.casefold() for name in entry.get('technologies', [])}])


def load_content(path):
    """The content file. A file that could fail later is refused here, with the key at fault in the message."""
    content = json.loads(Path(path).read_text(encoding='utf-8'))
    place = ''

    def value(*keys):
        nonlocal place
        place = ''.join(f'[{key}]' if isinstance(key, int) else f'.{key}' for key in keys).lstrip('.')
        node = content
        for key in keys:
            node = node[key]
        return node

    def check(condition):
        if not condition:
            raise ValueError

    def rows(key):
        check(isinstance(value(key), list))
        return range(len(value(key)))

    def strings(*keys):
        check(isinstance(value(*keys), list))
        for item in value(*keys):
            check(isinstance(item, str) and item.strip())

    def text(*keys, names=(), empty=False, greeted=False):
        """A text whose only braces are plain placeholders with these names, so filling it cannot fail later."""
        found = value(*keys)
        check(isinstance(found, str) and (empty or found.strip()))
        found.encode()  # Half a character would fail later, in a search link.
        if greeted:
            # The greeting stands first and nowhere else, so fill_name never reads braces in the user's or a company's text.
            greeting = re.match(r'\{(hi|thanks)\} (?=\S)', found)
            check(greeting)
            found, names = found[greeting.end():], ('company', 'role', *names)
        used = re.findall(r'\{(\w+)\}', found)
        check(found.count('{') == found.count('}') == len(used) and set(used) <= set(names))

    try:
        check(value('version') == 1)
        check(type(value('weekly_goal')) is int and value('weekly_goal') >= 5)
        strings('role_words')
        strings('skip_companies')
        check(sorted(entry['id'] for entry in value('audiences')) == sorted(AUDIENCES))
        for number in rows('audiences'):
            text('audiences', number, 'label')
            text('audiences', number, 'role')
            text('audiences', number, 'terms', names=SEARCH_VALUES)
        for role in ('general', *value('roles')):
            check(isinstance(value('roles', role), dict))
            for key in ('about', 'about_plain', 'manager_terms'):
                if role == 'general' or key in content['roles'][role]:
                    text('roles', role, key, names=('tech',) if key == 'about' else (), empty=key == 'about_plain')
        for reason in GROUPS:
            check(isinstance(value('audience_order', reason), list) and sorted(value('audience_order', reason)) == sorted(AUDIENCES))
            for audience in AUDIENCES:
                text('notes', reason, audience, names=('about',), greeted=True)
                text('messages', reason, audience, names=('about', 'pitch', 'location'), greeted=True)
            text('follow_ups', reason, greeted=True)
        tags = ('default', 'remote', 'sponsorship')
        for key, names in (('with_place', ('place',)), ('without_place', ())):
            check(set(value('location', key)) <= set(tags))
            for tag in tags:
                text('location', key, tag, names=names, empty=True)
        for number in rows('searches'):
            check(value('searches', number, 'kind') in ('people', 'posts'))
            text('searches', number, 'label', names=SEARCH_VALUES)
            text('searches', number, 'terms', names=SEARCH_VALUES)
        for number in rows('companies'):
            text('companies', number, 'name')
            text('companies', number, 'why')
            if 'technologies' in value('companies', number):
                strings('companies', number, 'technologies')
    except (ValueError, KeyError, TypeError, IndexError, AttributeError) as error:
        raise ValueError(f'{place} in {Path(path).name} is missing or not valid.') from error
    return content | {'audiences': {entry['id']: entry for entry in content['audiences']}}


def format_draft(template, **values):
    return ' '.join(template.format(hi='{hi}', thanks='{thanks}', **values).split())


def fill_name(text, name):
    first = name.split()[0] if name.split() else ''
    greetings = {'hi': f'Hi {first},' if first else 'Hi,',
                 'thanks': f'Thanks for connecting, {first}.' if first else 'Thanks for connecting.'}
    return re.sub(r'^\{(hi|thanks)\}', lambda match: greetings[match[1]], text)


def prepared_message(conn, reason, job_id, application_id):
    row = conn.execute("""
        SELECT json_extract(r.body,'$.outreach_message') AS message
        FROM preparation_bundles b JOIN preparation_revisions r ON b.id=r.bundle_id
        WHERE (b.job_id=? OR b.application_id=?) AND r.kind='resume'
        AND EXISTS(SELECT 1 FROM preparation_tasks t WHERE t.revision_id=r.id AND t.status='done')
        ORDER BY r.id DESC LIMIT 1
    """, (job_id, application_id if reason == 'applied' else None)).fetchone()
    message = row['message'] if row else None
    if not isinstance(message, str) or not message.strip() or re.search(r'\byears?\b', message, re.I):
        return ''
    message = re.sub(r'^(?:Hello|Hi there|Hi),\s*', '', message.strip(), count=1, flags=re.I)
    if reason == 'applied':
        message = re.sub(r"\bI(?:['’]m| am) applying\b", 'I applied', message)
    return f'{{thanks}} {message}' if message else ''


def drafts_for(content, reason, audience, company, role, tag, tailored):
    values = dict(company=company, role=role or 'open', about=content['about'], pitch=content['pitch'],
                  location=content['location'].get(tag, content['location']['default']))
    note, short_note = (format_draft(content['notes'][reason][audience], **values | {'about': about})
                        for about in (content['about'], ''))
    return {
        # The page measures again with the contact's name in place.
        'note': note if len(fill_name(note, '')) <= NOTE_LIMIT else short_note,
        'short_note': short_note,
        'message': tailored or format_draft(content['messages'][reason][audience], **values),
        'follow_up': format_draft(content['follow_ups'][reason], **values),
    }


def linked_job(conn, job_id, application_id):
    if job_id is not None:
        job = conn.execute(f'SELECT {JOB_FIELDS} FROM discovered_jobs WHERE id=?', (job_id,)).fetchone()
        if job:
            return job
    if application_id is not None:
        return conn.execute(f'SELECT {JOB_FIELDS} FROM discovered_jobs WHERE application_id=? ORDER BY id DESC LIMIT 1',
                            (application_id,)).fetchone()
    return None


def contact_details(row):
    return {
        'company': row['application_company'] or '',
        'audience': 'recruiter',
        'reason': 'applied' if row['application_id'] is not None else 'stack',
        'stage': 'invited', 'stage_date': row['day'],
        'next_check': (date.fromisoformat(row['day']) + timedelta(days=7)).isoformat(),
        'follow_ups': 0, 'profile_url': '', 'message': '', 'follow_up': '', 'note': '', 'job_id': None,
    } | json.loads(row['details'])


def person(conn, content, row, details, today):
    message, follow_up = details['message'], details['follow_up']
    if not message or not follow_up:
        job = linked_job(conn, details['job_id'], row['application_id'])
        reason = details['reason']
        title = (job['title'] if job else '') or row['application_role'] or ''
        tailored = prepared_message(conn, reason, job['id'] if job else details['job_id'], row['application_id']) if not message else ''
        drafts = drafts_for(content, reason, details['audience'],
                            search_name(details['company']) or 'your company',
                            message_role(title), job['eligibility_tag'] if job else '', tailored)
        message = message or fill_name(drafts['message'], row['name'])
        follow_up = follow_up or fill_name(drafts['follow_up'], row['name'])
    due = None
    if details['next_check'] and details['next_check'] <= today.isoformat():
        due = {'connected': 'message', 'invited': 'accepted'}.get(details['stage'])
        if details['stage'] == 'messaged' and details['follow_ups'] == 0:
            due = 'follow_up'
    fields = ('company', 'audience', 'reason', 'stage', 'stage_date', 'next_check', 'follow_ups', 'profile_url', 'note')
    return ({key: details[key] for key in fields}
            | dict(id=row['id'], name=row['name'], date=row['day'], application_id=row['application_id'],
                   message=message, follow_up=follow_up, due=due))


def set_stage(details, stage, today, action=None):
    if action == 'not_yet':
        details['next_check'] = (today + timedelta(days=7)).isoformat()
        return
    if action == 'follow_up_sent':
        details.update(next_check='', follow_ups=1)
        return
    details.update(stage=stage, stage_date=today.isoformat(), next_check='')
    if stage in ('invited', 'messaged'):
        details.update(next_check=(today + timedelta(days=7)).isoformat(), follow_ups=0)
    elif stage == 'connected':
        details['next_check'] = today.isoformat()


def technology_pattern(name, role_words):
    """The name as a whole term. After one or two letters a hyphen makes another word, as in "Go-to-market" and
    "Objective-C", unless a job word follows, as in "Go-Entwickler"."""
    before, after = r'\w&', r'[\w+#&]'
    if len(name) <= 2:
        job = location_config.either(map(str.casefold, role_words))
        before, after = r'\w&-', rf'{after}|-(?=\w)(?![\w-]*(?:{job}))'
    return re.compile(rf'(?<![{before}]){re.escape(name.casefold())}(?!{after})')


def stack_jobs(conn, content):
    patterns = {name: technology_pattern(name, content['role_words']) for name in content['technologies']}

    def named_in(text):
        return [name for name, pattern in patterns.items() if pattern.search(text.casefold())]

    rows = conn.execute(f"""
        SELECT {JOB_FIELDS}, json_extract(data,'$.skills') AS skills,
               julianday(first_seen) AS seen
        FROM discovered_jobs
        WHERE application_id IS NULL AND disposition IN ('new','saved')
          AND json_extract(data,'$.eligible')=1
          AND coalesce(json_extract(data,'$.eligibility_tag'),'') IN ('','remote','sponsorship')
          AND coalesce(json_extract(data,'$.evaluation.band'),'') <> 'Skip'
    """)
    matches = []
    for row in rows:
        title = row['title'] or ''
        words = title_words = named_in(title)
        if any(word.casefold() in title.casefold() for word in content['role_words']):
            skills = json.loads(row['skills'] or '[]')
            if isinstance(skills, list):
                words = named_in('\n'.join((title, *map(str, skills))))
        if words:
            matches.append((bool(title_words), row['seen'] or 0, row['id'], dict(row), words))
    return [(row, words) for _, _, _, row, words in sorted(matches, reverse=True)]


class ConnectPage:
    def __init__(self, conn, content, today):
        self.conn = conn
        self.content = content
        self.today = today

    def target(self, reason, company, title, line, job, contacted, application_id=None):
        job_id = job['id'] if job else None
        tailored = prepared_message(self.conn, reason, job_id, application_id)
        role = message_role(title)
        tag = job['eligibility_tag'] if job else ''
        return dict(company=company, title=title, role=role, reason=reason, line=line,
                    application_id=application_id, job_id=job_id, contacted=contacted,
                    tailored=bool(tailored), searches=company_searches(self.content, company, reason),
                    drafts={audience: drafts_for(self.content, reason, audience, company, role, tag, tailored)
                            for audience in AUDIENCES})

    def groups(self, people, radar):
        conn, today = self.conn, self.today
        counts = Counter(company_key(search_name(person['company'])) for person in people)
        previously_contacted = {company_key(search_name(person['company'])) for person in people
                                if person['date'] < today.isoformat()}
        seen = {row['company'] for row in conn.execute('SELECT company FROM connect_skips WHERE until>?', (today.isoformat(),))}
        skip_names = [name.casefold() for name in self.content['skip_companies']]

        def add(group, name, title, line, job=None, application_id=None):
            company = search_name(name)
            key = company_key(company)
            if (not key or key in seen or any(skip in name.casefold() for skip in skip_names)
                    or (group['id'] != 'applied' and key in previously_contacted)):
                return
            seen.add(key)
            group['total'] += 1
            if len(group['targets']) < 12:
                if group['id'] == 'applied':
                    job = linked_job(conn, None, application_id)
                    title = (job['title'] if job else '') or title
                group['targets'].append(self.target(group['id'], company, title, line, job, counts[key], application_id))

        groups = {key: dict(id=key, label=label, total=0, targets=[]) for key, label in GROUPS.items()}
        applications = conn.execute("""
            SELECT id, company, role, status, date_applied FROM applications
            WHERE status IN ('Applied','Screening','Interview') AND date_applied BETWEEN ? AND ?
            ORDER BY date_applied DESC, id DESC
        """, ((today - timedelta(days=30)).isoformat(), today.isoformat())).fetchall()
        applications.sort(key=lambda row: counts[company_key(search_name(row['company']))])
        for row in applications:
            ending = ', no reply yet' if row['status'] == 'Applied' else f" · {row['status']}"
            line = f"{row['role']} · you applied {when(row['date_applied'], today)}{ending}"
            add(groups['applied'], row['company'], row['role'], line, application_id=row['id'])
        instant = datetime.combine(today, location_config.local_time().timetz())
        for job in radar.ranked_jobs(instant):
            if takeability_tier(job) <= 1 and job['evaluation']['band'] in ('Apply', 'Apply with gaps'):
                add(groups['fit'], job['company'], job['title'], f"{job['title']} · open role that fits you", job)
        for job, words in stack_jobs(conn, self.content):
            add(groups['stack'], job['company'] or '', job['title'], f"{job['title']} · hires for {', '.join(words)}", job)
        return list(groups.values())


CONTACTS = """SELECT a.*, p.company AS application_company, p.role AS application_role
              FROM activities a LEFT JOIN applications p ON p.id=a.application_id
              WHERE a.kind='networking'"""


def required_text(payload, key):
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip() or len(value) > 200:
        raise ValueError(f'{key.capitalize()} is required and must be at most 200 characters.')
    return value.strip()


def choice(payload, key, allowed):
    value = payload.get(key)
    if value not in allowed:
        raise ValueError(f'Choose a valid {key}.')
    return value


def validate_contact(payload, create=False):
    values = {}
    for key in ('name', 'company'):
        if create or key in payload:
            values[key] = required_text(payload, key)
    if create or 'audience' in payload:
        values['audience'] = choice(payload, 'audience', AUDIENCES)
    for key in ('message', 'follow_up', 'note'):
        if key in payload:
            value = payload[key]
            if not isinstance(value, str) or len(value) > 5000:
                raise ValueError(f'{key.replace("_", " ").capitalize()} must be text of at most 5,000 characters.')
            values[key] = value
    if 'profile_url' in payload:
        value = payload['profile_url']
        if not isinstance(value, str) or len(value) > 2048:
            raise ValueError('Profile link must be text of at most 2,048 characters.')
        value = value.strip()
        try:
            parsed = urlsplit(value)
            valid = parsed.scheme in ('http', 'https') and parsed.hostname
        except ValueError:
            valid = False
        if value and not valid:
            raise ValueError('Profile link must start with https:// or http:// and include a host.')
        values['profile_url'] = value
    return values


def register_connect(app, db, *, content_path=None, today=lambda: location_config.local_time().date()):
    try:
        content = load_content(content_path or CONTENT_PATH)
    except (OSError, ValueError) as error:
        LOGGER.warning('Could not load Connect content: %s', error)
        content = None
    app.state.connect_content = content

    with contextmanager(db)() as conn, conn:
        conn.execute('CREATE TABLE IF NOT EXISTS connect_skips (company TEXT PRIMARY KEY, until TEXT NOT NULL)')

    def check_connect_content():
        try:
            if content and presets():
                return
        except RuntimeError as error:
            LOGGER.warning('Could not load Connect content: %s', error)
        raise HTTPException(503, UNAVAILABLE)

    checked = [Depends(check_connect_content)]  # on every route below, and it runs before anything else there

    def request_object(request):
        payload = json_body(request)
        if not isinstance(payload, dict):
            raise ValueError('Send a Connect object.')
        return payload

    @app.get('/api/connect', dependencies=checked)
    def connect_page(conn=Depends(db)):
        day = today()
        mine = for_user(conn, content)
        page = ConnectPage(conn, mine, day)
        people = [person(conn, mine, row, contact_details(row), day) for row in conn.execute(CONTACTS)]
        people.sort(key=lambda entry: (entry['stage_date'], entry['id']), reverse=True)
        due = sorted((entry for entry in people if entry['due']),
                     key=lambda entry: (DUE_ORDER[entry['due']], entry['next_check'], entry['id']))
        monday = (day - timedelta(days=day.weekday())).isoformat()
        goal = content['weekly_goal']
        week = dict(sent=sum(monday <= entry['date'] <= day.isoformat() for entry in people),
                    today=sum(entry['date'] == day.isoformat() for entry in people), goal=goal, daily=goal // 5)
        audiences = [{key: entry[key] for key in ('id', 'label', 'role')} for entry in mine['audiences'].values()]
        searches = [dict(label=entry['label'], **search_links(entry['terms'], entry['kind'])) for entry in mine['searches']]
        companies = [entry | {'searches': company_searches(mine, entry['name'], 'stack')} for entry in mine['companies']]
        return answer(dict(week=week, due=due, people=people, groups=page.groups(people, app.state.job_radar),
                           audiences=audiences, searches=searches, companies=companies, pitch=read_pitch(conn)))

    @app.put('/api/connect/pitch', dependencies=checked)
    def change_pitch(request: Request, conn=Depends(db)):
        try:
            return answer(dict(pitch=save_pitch(conn, json_body(request))))
        except ValueError as error:
            return refused(str(error), 400)

    @app.post('/api/connect/people', dependencies=checked)
    def add_person(request: Request, conn=Depends(db)):
        day = today()
        try:
            payload = request_object(request)
            values = validate_contact(payload, create=True)
            reason = choice({'reason': payload.get('reason', 'stack')}, 'reason', tuple(GROUPS))
            application_id = payload.get('application_id')
            job_id = payload.get('job_id')
            with conn:
                conn.execute('BEGIN IMMEDIATE')
                if application_id is not None and (type(application_id) is not int or not 0 < application_id < 2**63 or not conn.execute(
                        'SELECT 1 FROM applications WHERE id=?', (application_id,)).fetchone()):
                    raise ValueError('Choose an existing application.')
                if job_id is not None and (type(job_id) is not int or not -(2**63) <= job_id < 2**63):
                    raise ValueError('Job id must be an integer.')
                name = values.pop('name')
                details = dict(profile_url='', message='', follow_up='', note='') | values
                details.update(platform='LinkedIn', reason=reason, job_id=job_id)
                set_stage(details, 'invited', day)
                cursor = conn.execute("INSERT INTO activities (kind,name,day,application_id,details) VALUES ('networking',?,?,?,?)",
                                      (name, day.isoformat(), application_id, json.dumps(details, ensure_ascii=False)))
                row = conn.execute(CONTACTS + ' AND a.id=?', (cursor.lastrowid,)).fetchone()
                result = person(conn, for_user(conn, content), row, details, day)
        except ValueError as error:
            return refused(str(error), 400)
        return answer(result, 201)

    @app.put('/api/connect/people/{activity_id:int}', dependencies=checked)
    @app.post('/api/connect/people/{activity_id:int}/action', dependencies=checked)
    def change_person(activity_id, request: Request, conn=Depends(db)):
        day = today()
        try:
            with conn:
                conn.execute('BEGIN IMMEDIATE')
                row = conn.execute(CONTACTS + ' AND a.id=?', (activity_id,)).fetchone()
                if row is None:
                    return refused('Contact not found.', 404)
                payload = request_object(request)
                details = contact_details(row)
                name = row['name']
                if request.method == 'POST':
                    action = choice(payload, 'action', tuple(ACTIONS))
                    set_stage(details, ACTIONS[action], day, action)
                else:
                    values = validate_contact(payload)
                    name = values.pop('name', name)
                    details.update(values)
                    if 'stage' in payload:
                        stage = choice(payload, 'stage', STAGES)
                        if stage != details['stage']:
                            set_stage(details, stage, day)
                conn.execute('UPDATE activities SET name=?, details=? WHERE id=?',
                             (name, json.dumps(details, ensure_ascii=False), activity_id))
                result = person(conn, for_user(conn, content), dict(row) | {'name': name}, details, day)
        except ValueError as error:
            return refused(str(error), 400)
        return answer(result)

    @app.post('/api/connect/skips', dependencies=checked)
    def skip_company(request: Request, conn=Depends(db)):
        try:
            company = company_key(search_name(required_text(request_object(request), 'company')))
        except ValueError as error:
            return refused(str(error), 400)
        until = (today() + timedelta(days=30)).isoformat()
        with conn:
            conn.execute('INSERT INTO connect_skips VALUES (?,?) ON CONFLICT(company) DO UPDATE SET until=excluded.until',
                         (company, until))
        return answer(dict(company=company, until=until))
