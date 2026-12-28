"""The LinkedIn reader: the one exception to the source rules of job_sources.py, so all of it is here.

LinkedIn's terms forbid reading its pages by program, and its robots file refuses every program it does not list.
So this reader presents itself as a browser and does not ask the robots file. In exchange it is off until the user
switches it on, never signs in, makes a small fixed number of requests a day and stops for the day at the first refusal.

The page format is the one the open-source reader JobSpy expects.
"""
import html
import json
import re
import string
import time
import urllib.request
from datetime import date
from html.parser import HTMLParser
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import quote, unquote, urlencode, urljoin, urlsplit

from next_chapter.jobs import criteria as criteria_config
from next_chapter.jobs import location as location_config
from next_chapter.jobs.job_sources import RELEVANT, description_text, download, text

SEARCHES_PER_RUN = 6
PAGES_PER_RUN = 15
RUNS_PER_DAY = 2
SECONDS_BETWEEN = 10
BLANK_PAGES = 3  # This many job pages in a row without a description are a sign-in wall that answers 200.

SEARCH = 'https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search'
JOB = 'https://www.linkedin.com/jobs/view/'
HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'en-US,en;q=0.9',
}
NOTICE = ("LinkedIn's terms do not allow programs to read its pages. Switched on, the app reads a few public job pages "
          'a day without signing in. LinkedIn can refuse it at any time; the app then waits until the next day.')
REFUSED_STATUS = (401, 403, 429)  # And every status from 500 up: each 5xx, and LinkedIn's own 999.
REFUSED_PATHS = ('/authwall', '/login', '/signup', '/uas/', '/checkpoint')
STATE = 'linkedin_day'  # The key in job_monitor_settings: the local day, its runs and why LinkedIn refused.


def searches():
    """The user's LinkedIn searches, P1 first, for the links the user opens and for the reader."""
    for group, queries in criteria_config.query_groups('linkedin'):
        for keywords, location, *mode in queries:
            params = {'keywords': keywords, 'location': location, 'f_TPR': 'r604800', 'sortBy': 'DD'}
            if mode:
                params['f_WT'] = {'onsite': 1, 'remote': 2, 'hybrid': 3}[mode[0]]
            yield group, keywords, location, mode[0] if mode else '', params


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """urllib follows no redirect. It comes back as an HTTPError that says where it leads."""
    def redirect_request(self, *args):
        return None


def is_job_page(url):
    """A job page on LinkedIn itself or on one of its country hosts."""
    parts = urlsplit(url)
    return (parts.scheme == 'https' and re.fullmatch(r'(www|[a-z]{2})\.linkedin\.com', parts.netloc) is not None
            and parts.path.startswith('/jobs/view/') and '..' not in unquote(parts.path))


def redirect_target(url, exc):
    """Where a redirect leads, as a full address, or '' for an answer that is no redirect."""
    location = (exc.headers or {}).get('Location') or ''
    if not (300 <= exc.code < 400 and location):
        return ''
    # Headers arrive as Latin-1, and an address may only hold ASCII.
    return urljoin(url, quote(location, safe=string.punctuation, encoding='iso-8859-1'))


def request(url):
    """The only function that opens a connection to LinkedIn. No cookie, sign-in, proxy or retry."""
    parts = urlsplit(url)
    search = (parts.scheme, parts.netloc, parts.path) == urlsplit(SEARCH)[:3]
    if not (search or is_job_page(url)):
        raise ValueError('The LinkedIn reader asks only for its two addresses.')
    return download(url, headers=HEADERS, handlers=(urllib.request.ProxyHandler({}), NoRedirect()))


class Parts(HTMLParser):
    """The elements the reader wants, in page order, each as [name, attributes, pieces of its inner markup]."""
    WANTED = {'title': ('h3', 'base-search-card__title'), 'company': ('h4', 'base-search-card__subtitle'),
              'location': ('span', 'job-search-card__location'), 'description': ('div', 'show-more-less-html__markup'),
              'label': ('h3', 'description__job-criteria-subheader'), 'value': ('span', 'description__job-criteria-text')}

    def __init__(self, body):
        super().__init__()
        self.found, self.tag, self.depth = [], '', 0  # `tag` and `depth` follow the element that is being read.
        self.feed(body)
        self.close()

    def handle_starttag(self, tag, attrs):
        if self.depth:
            self.depth += tag == self.tag
            self.found[-1][2].append(self.get_starttag_text())
            return
        attrs = dict(attrs)
        classes = (attrs.get('class') or '').split()
        if 'base-search-card' in classes:
            self.found.append(['card', attrs, []])
        elif tag == 'time':
            self.found.append(['date', attrs, []])
        else:
            for name, (wanted, css) in self.WANTED.items():
                if tag == wanted and css in classes:
                    self.found.append([name, attrs, []])
                    self.tag, self.depth = tag, 1

    def handle_data(self, data):
        if self.depth:
            # Escaped again, so that text that looks like a tag stays text for the cleaning that follows.
            self.found[-1][2].append(html.escape(data, quote=False))

    def handle_endtag(self, tag):
        if self.depth:
            self.depth -= tag == self.tag
            if self.depth:
                self.found[-1][2].append(f'</{tag}>')


def cards(body):
    """The job cards of a search answer. A card that lacks a part is kept here and skipped by the reader."""
    found = []
    for name, attrs, pieces in Parts(body).found:
        if name == 'card':
            urn = re.fullmatch(r'urn:li:jobPosting:([0-9]+)', attrs.get('data-entity-urn') or '')
            found.append({'id': urn[1] if urn else ''})
        elif found and name == 'date':
            found[-1].setdefault('date', attrs.get('datetime') or '')
        elif found and name in ('title', 'company', 'location'):
            found[-1].setdefault(name, text(''.join(pieces)))
    return found


def job_page(body):
    """The description and the facts of a job page."""
    page, label = {'description': '', 'facts': {}}, ''
    for name, _, pieces in Parts(body).found:
        markup = ''.join(pieces)
        if name == 'description':
            page['description'] = page['description'] or markup
        elif name == 'label':
            label = text(markup)
        elif name == 'value' and label:
            page['facts'][label], label = text(markup), ''
    return page


def refusal(exc, search):
    """Why an HTTP answer is a refusal, or '' when it is not one."""
    if exc.code in REFUSED_STATUS or exc.code >= 500:
        return f'status {exc.code}'
    if urlsplit(redirect_target(JOB, exc)).path.startswith(REFUSED_PATHS):
        return 'it asked to sign in'
    # Any other redirect of a job page is a closed job. A search has to answer with cards.
    return f'status {exc.code} instead of a search result' if search else ''


def save(conn, state):
    conn.execute('INSERT OR REPLACE INTO job_monitor_settings VALUES (?,?)', (STATE, json.dumps(state)))


def local_today():
    return location_config.local_time().date().isoformat()


def new_day(today, runs=0):
    return {'day': today, 'runs': runs, 'refused': ''}


def day_state(conn, today):
    """The stored day, moved on only to a later one. None for a stored row that is not valid."""
    row = conn.execute('SELECT value FROM job_monitor_settings WHERE key=?', (STATE,)).fetchone()
    if not row:
        return new_day(today)
    try:
        state = json.loads(row['value'])
        date.fromisoformat(state['day'])
        if type(state['runs']) is not int or state['runs'] < 0 or not isinstance(state['refused'], str):
            return None
    except (ValueError, TypeError, KeyError):
        return None
    return new_day(today) if state['day'] < today else state


def start_run(connect):
    """Count this run against the local day. Returns the day's state, or why nothing is asked any more."""
    today = local_today()
    with connect() as conn:
        conn.execute('BEGIN IMMEDIATE')
        state = day_state(conn, today)
        if state is None:  # What it counted is unknown, so today is used up.
            save(conn, new_day(today, RUNS_PER_DAY))
            return None, "Not asked: the day's count could not be read, so today counts as used up. It asks again tomorrow."
        if state['day'] > today:
            return None, f"Not asked: LinkedIn was last read on {state['day']}, later than today by this computer's clock."
        if state['refused']:
            raise RuntimeError(f"LinkedIn refused earlier today ({state['refused']}). The app asks again tomorrow.")
        if state['runs'] >= RUNS_PER_DAY:
            return None, f'Not asked: the app reads LinkedIn at most {RUNS_PER_DAY} times a day. It asks again tomorrow.'
        state['runs'] += 1
        save(conn, state)
    return state, ''


def note_day(connect, refused=''):
    """Write what happened on the day it happened: a request that ran past midnight, or a refusal."""
    today = local_today()
    with connect() as conn:
        conn.execute('BEGIN IMMEDIATE')
        state = day_state(conn, today) or new_day(today, RUNS_PER_DAY)
        if refused:
            state['refused'] = refused
        elif state['runs']:
            return
        else:
            state['runs'] = 1  # The run that crossed midnight is one of the new day's runs.
        save(conn, state)


class Stopped(Exception):
    """No further request in this run, and no refusal."""


def read(connect, cache):
    """One run, answered as every source answers: the rows, the errors and what was covered."""
    queries = [params for *_, params in searches()][:SEARCHES_PER_RUN]
    if not queries:
        return [], [], 'No LinkedIn search for your places.'
    state, stop = start_run(connect)
    if stop:
        return [], [], stop
    rows, errors, seen, refused, lost, blank = [], [], set(), '', '', 0
    asked = {'searches': 0, 'pages': 0, 'closed': 0}

    def ask(url, kind):
        time.sleep(SECONDS_BETWEEN)  # Also before the first one: the last run may have just ended.
        # Both are looked at after the pause, right before the request.
        rules = criteria_config.current()
        if 'LinkedIn' not in rules['sources_on'] or 'LinkedIn' in rules['sources_off']:
            raise Stopped('It was switched off, so the app stopped.')
        if local_today() != state['day']:
            raise Stopped('The day changed, so the app stopped this run.')
        asked[kind] += 1
        try:
            return request(url)
        finally:
            if local_today() != state['day']:
                note_day(connect)

    def ask_job(url):
        """A job page, after at most one redirect to another address of a job page. That one counts as a page too."""
        try:
            return ask(url, 'pages')
        except HTTPError as exc:
            where = redirect_target(url, exc)
            if not is_job_page(where) or asked['pages'] >= PAGES_PER_RUN:
                raise
            return ask(where, 'pages')

    stopped = ''
    try:
        for params in queries:
            try:
                body = ask(SEARCH + '?' + urlencode(params | {'start': 0}), 'searches')
                found = cards(body)
                if not found and not re.fullmatch(r'<!DOCTYPE html>\s*<!---->', body.strip()):
                    refused = 'an answer without jobs that is not its empty page'
            except HTTPError as exc:
                found, refused = [], refusal(exc, search=True)
            except (OSError, HTTPException) as exc:  # A timeout or a lost connection.
                found, lost = [], f'{type(exc).__name__}: {str(exc)[:90]}'
            except ValueError as exc:
                found = []
                errors.append(f'{type(exc).__name__}: {str(exc)[:90]}')
            for card in found:
                job_id, title = card['id'], card.get('title')
                if not (job_id and title and card.get('company') and card.get('location')) or job_id in seen:
                    continue
                seen.add(job_id)
                if not RELEVANT.search(title):
                    continue
                url = JOB + job_id
                stored = cache.get(url)
                if stored and stored.get('description'):
                    rows.append(dict(stored, url=url, id=job_id, date=stored.get('published_at', '')))
                    continue
                if asked['pages'] >= PAGES_PER_RUN:
                    continue
                try:
                    page = job_page(ask_job(url))
                except HTTPError as exc:
                    if refused := refusal(exc, search=False):
                        break
                    asked['closed'] += 1
                    continue
                except (OSError, HTTPException) as exc:
                    lost = f'{type(exc).__name__}: {str(exc)[:90]}'
                    break
                except ValueError as exc:
                    errors.append(f'{type(exc).__name__}: {str(exc)[:90]}')
                    continue
                if not description_text(page['description']):
                    asked['closed'] += 1
                    blank += 1
                    if blank == BLANK_PAGES:
                        refused = 'job pages could not be read'
                        break
                    continue
                blank = 0
                rows.append(dict(id=job_id, url=url, title=title, company=card['company'], location=card['location'],
                                 description=page['description'], date=card.get('date', ''),
                                 seniority=page['facts'].get('Seniority level', ''),
                                 employment_type=page['facts'].get('Employment type', '')))
            if refused:
                note_day(connect, refused)
                # First, because the source's line shows the first two errors only.
                errors.insert(0, f'LinkedIn refused ({refused}), so the app stopped. It asks again tomorrow.')
                break
            if lost:
                errors.insert(0, f'LinkedIn could not be reached ({lost}), so the app stopped this run.')
                break
    except Stopped as exc:
        stopped = str(exc)
    if not rows and errors:
        raise RuntimeError('; '.join(errors[:2]))
    coverage = f"Asked {asked['searches']} searches and {asked['pages']} job pages without signing in."
    if asked['closed']:
        coverage += f" {asked['closed']} of the pages were closed or had no description."
    if stopped:
        coverage += ' ' + stopped
    return rows, errors, coverage
