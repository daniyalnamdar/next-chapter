"""Local job application tracker. Run with python -m next_chapter."""
import os
import re
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path
from stat import S_ISREG
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.datastructures import URL
from starlette.middleware import Middleware
from starlette.middleware.exceptions import ExceptionMiddleware
from starlette.routing import Match
from starlette.staticfiles import StaticFiles
from next_chapter import ROOT
from next_chapter.daily.daily import NewsCache
from next_chapter.applications.tracking import init_tracking, register_tracking
from next_chapter.daily.online_reading import ReadingCache
from next_chapter.calendar_connection import CalendarConnection
from next_chapter.jobs.job_search import register_jobs
from next_chapter.jobs.location import register_location
from next_chapter.materials.preparations import register_preparations
from next_chapter.materials.fact_sheet import register_fact_sheet
from next_chapter.web.answers import ERRORS, Guards, answer, json_body, one_range, query, refused, server_error
from next_chapter.web.first_run import register_first_run
from next_chapter.connect import register_connect
from next_chapter.jobs.role import hand_over, read_role, register_role
from next_chapter.applications.application_workflow import INTERVIEW_STAGES, register_application_workflow
from next_chapter.applications.application_review import register_application_review
from next_chapter.prep import register_prep
from next_chapter.materials.user_profile import read_profile, save_profile
from next_chapter.materials.writing_rules import read_rules, save_rules
from next_chapter.ai import providers

HERE = Path(__file__).parent
STATUSES = ('Applied', 'Screening', 'Interview', 'Offer', 'Rejected', 'No response')
FIELDS = ('company', 'role', 'job_url', 'date_applied', 'status', 'last_contact_date', 'note')
REJECTION_FIELDS = ('rejection_stage', 'rejection_reason')
REJECTION_STAGES = ('', 'unknown', 'cv_screen', 'after_interview')


def init_applications(conn):
    conn.execute('BEGIN IMMEDIATE')
    conn.execute('''CREATE TABLE IF NOT EXISTS applications (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        company TEXT NOT NULL, role TEXT NOT NULL, job_url TEXT NOT NULL DEFAULT '',
        date_applied TEXT NOT NULL, status TEXT NOT NULL,
        last_contact_date TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )''')
    columns = {row[1] for row in conn.execute('PRAGMA table_info(applications)')}
    for column in (*REJECTION_FIELDS,'source'):
        if column not in columns:
            conn.execute(f"ALTER TABLE applications ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")


def create_app(database=None, calendar_path=None):
    # The pages /docs and /redoc stay off: they load scripts from another site. And '/api/profile/' is an unknown address, not another name for '/api/profile'.
    app = FastAPI(title='Next Chapter', docs_url=None, redoc_url=None, openapi_url='/openapi.json', redirect_slashes=False, exception_handlers=ERRORS, middleware=[
        # A crash is answered here, because FastAPI's own place for that lies outside the guards.
        Middleware(Guards), Middleware(ExceptionMiddleware, handlers={Exception: server_error})])
    db_path = Path(database or ROOT / 'data' / 'tracker.sqlite3').resolve()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    news = NewsCache(db_path.parent / 'news-cache.json')
    app.state.news_cache = news
    reading = ReadingCache(db_path.parent / 'reading-cache.json')
    app.state.reading_cache = reading
    calendar_path = calendar_path or ROOT / 'data' / 'calendar-data.json'
    connection = CalendarConnection(db_path.parent / 'calendar-settings.json', calendar_path)
    app.state.calendar_connection = connection
    with sqlite3.connect(db_path) as conn:
        init_applications(conn)
        init_tracking(conn)
        hand_over(conn)

    def db():
        # FastAPI may open, use and close the connection of one request on different threads, one after the other.
        with closing(sqlite3.connect(db_path, timeout=10, check_same_thread=False)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute('PRAGMA foreign_keys = ON')
            yield conn

    register_prep(app, db)

    @app.get('/api/profile')
    @app.put('/api/profile')
    def profile(request: Request, conn=Depends(db)):
        if request.method == 'GET':
            return answer(read_profile(conn))
        try:
            return answer(save_profile(conn, json_body(request)))
        except ValueError as error:
            return refused(str(error), 400)

    @app.get('/api/writing-rules')
    @app.put('/api/writing-rules')
    def writing_rules(request: Request, conn=Depends(db)):
        if request.method == 'GET':
            return answer(read_rules(conn))
        try:
            return answer(save_rules(conn, json_body(request)))
        except ValueError as error:
            return refused(str(error), 400)

    def validate(payload):
        if not isinstance(payload, dict):
            raise ValueError('Expected an application object.')
        data = {}
        for key in FIELDS + tuple(key for key in REJECTION_FIELDS if key in payload):
            value = payload.get(key, '')
            if not isinstance(value, str):
                raise ValueError(f'{key.replace("_", " ").capitalize()} must be text.')
            data[key] = value.strip()
            if len(data[key]) > (20000 if key in ('note', 'rejection_reason') else 2048):
                raise ValueError(f'{key.replace("_", " ").capitalize()} is too long.')
        if not data['company'] or not data['role']:
            raise ValueError('Company and role are required.')
        if data['status'] not in STATUSES:
            raise ValueError('Choose a valid application status.')
        if data.get('rejection_stage', '') not in REJECTION_STAGES:
            raise ValueError('Choose a valid rejection stage.')
        for key in ('date_applied', 'last_contact_date'):
            value = data[key]
            if key == 'last_contact_date' and not value:
                continue
            try:
                parsed = date.fromisoformat(value)
                if parsed.isoformat() != value or parsed > date.today():
                    raise ValueError()
            except ValueError:
                raise ValueError(f'{key.replace("_", " ").capitalize()} must be a valid date, today or earlier.') from None
        if data['job_url']:
            try:
                url = urlsplit(data['job_url'])
                if url.scheme not in ('http', 'https') or not url.hostname or any(c.isspace() for c in data['job_url']):
                    raise ValueError()
            except ValueError:
                raise ValueError('Job posting link must be a valid http:// or https:// URL.') from None
        return data

    def serialize(row):
        result = dict(row)
        if result['status'] == 'Rejected' and not result['rejection_stage']:
            result['rejection_stage'] = 'unknown'
        preparation = getattr(app.state, 'preparations', None)
        if preparation:
            result['materials'] = preparation.summary(result['id'])
        result['days_since_last_contact'] = ((date.today() - date.fromisoformat(result['last_contact_date'])).days
                                             if result['last_contact_date'] else None)
        return result

    @app.get('/', include_in_schema=False)
    def index(conn=Depends(db)):
        setting = conn.execute("SELECT value FROM preferences WHERE key='theme'").fetchone()
        dark = not setting or setting['value'] != 'light'
        page = (HERE / 'templates' / 'index.html').read_text(encoding='utf-8')
        for name, value in (('theme', 'dark' if dark else 'light'), ('is_dark', 'true' if dark else 'false'),
                            ('other_mode', 'Light mode' if dark else 'Dark mode')):
            page = page.replace('{{ ' + name + ' }}', value)
        return HTMLResponse(page.removesuffix('\n'))

    static = StaticFiles(directory=HERE / 'static')

    # The folder is flat, so a name has no slash, and '/static//app.js' goes on to without_a_route.
    @app.get('/static/{name}', include_in_schema=False)
    def static_file(name, request: Request):
        if name.startswith('.') or name not in os.listdir(static.directory):
            raise HTTPException(404)
        file = static.directory / name
        stat = file.lstat()  # of the entry itself: a link is no regular file, so none can lead out of the folder
        if not S_ISREG(stat.st_mode):
            raise HTTPException(404)
        if 'range' in request.headers and not one_range(request.headers['range'], stat.st_size):
            raise HTTPException(416)
        # Not static.get_response: it asks for a second thread, and 40 requests at once would wait for each other forever.
        return static.file_response(file, stat, request.scope)

    def verse_on(conn):
        # Off until the user switches it on in Settings.
        return bool(conn.execute("SELECT 1 FROM preferences WHERE key='persian_verse' AND value='true'").fetchone())

    @app.get('/api/preferences/verse')
    @app.put('/api/preferences/verse')
    def verse_preference(request: Request, conn=Depends(db)):
        if request.method == 'PUT':
            payload = json_body(request)
            if not isinstance(payload, dict) or type(payload.get('on')) is not bool:
                return refused('Choose on or off.', 400)
            with conn:
                conn.execute("INSERT OR REPLACE INTO preferences (key, value) VALUES ('persian_verse', ?)",
                             ('true' if payload['on'] else 'false',))
        return answer({'on': verse_on(conn)})

    @app.get('/api/daily')
    def daily(conn=Depends(db)):
        return answer(reading.get(verse=verse_on(conn)))

    @app.post('/api/daily/refresh')
    def refresh_daily(conn=Depends(db)):
        return answer(reading.get(force=True, verse=verse_on(conn)))

    @app.get('/api/calendar/connection')
    def calendar_connection_status():
        return answer(connection.status())

    @app.put('/api/calendar/connection')
    def configure_calendar(request: Request):
        payload = json_body(request)
        if not isinstance(payload, dict):
            return refused('Provide a Google Calendar private feed URL.', 400)
        try:
            return answer(connection.configure(payload.get('url')))
        except ValueError as error:
            return refused(str(error), 400)
        except OSError:
            return refused('Could not save the calendar connection. Check the data folder permissions.', 503)

    @app.get('/api/news')
    def headlines(conn=Depends(db)):
        return answer(news.get(lambda: read_role(conn)))

    @app.post('/api/news/refresh')
    def refresh_headlines(conn=Depends(db)):
        return answer(news.get(lambda: read_role(conn), force=True))

    @app.get('/api/applications')
    def list_applications(request: Request, conn=Depends(db)):
        sort = query(request, 'sort', 'date_applied')
        direction = query(request, 'direction', 'desc').lower()
        allowed = {'company', 'role', 'date_applied', 'status', 'last_contact_date', 'days_since_last_contact'}
        status = query(request, 'status')
        if sort not in allowed or direction not in ('asc', 'desc') or (status and status not in STATUSES):
            return refused('Invalid sort or status filter.', 400)
        clauses, values = [], []
        if status:
            clauses.append('status = ?')
            values.append(status)
        text = query(request, 'q').strip()
        if text:
            clauses.append('(instr(lower(company), lower(?)) > 0 OR instr(lower(role), lower(?)) > 0 OR instr(lower(note), lower(?)) > 0 OR instr(lower(rejection_reason), lower(?)) > 0)')
            values.extend([text] * 4)
        where = ' WHERE ' + ' AND '.join(clauses) if clauses else ''
        column = sort
        if sort == 'days_since_last_contact':
            column = 'last_contact_date'
            direction = 'desc' if direction == 'asc' else 'asc'
        null_last = "(last_contact_date = '') ASC, " if column == 'last_contact_date' else ''
        rows = conn.execute(f'SELECT * FROM applications{where} ORDER BY {null_last}{column} COLLATE NOCASE {direction}, id DESC', values).fetchall()
        return answer([serialize(row) for row in rows])

    @app.post('/api/applications')
    def add_application(request: Request, conn=Depends(db)):
        try:
            data = validate(json_body(request))
        except ValueError as error:
            return refused(str(error), 400)
        with conn:
            cursor = conn.execute(f'INSERT INTO applications ({", ".join(data)}) VALUES ({", ".join("?" for _ in data)})',
                                  list(data.values()))
        if data['status'] in INTERVIEW_STAGES:
            app.state.application_workflow.enqueue_pack(cursor.lastrowid)
        return answer(serialize(conn.execute('SELECT * FROM applications WHERE id = ?', (cursor.lastrowid,)).fetchone()), 201)

    @app.put('/api/applications/{application_id:int}')
    def edit_application(application_id, request: Request, conn=Depends(db)):
        try:
            data = validate(json_body(request))
        except ValueError as error:
            return refused(str(error), 400)
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            previous=conn.execute('SELECT status FROM applications WHERE id=?',(application_id,)).fetchone()
            cursor = conn.execute(f'UPDATE applications SET {", ".join(key + " = ?" for key in data)}, updated_at = CURRENT_TIMESTAMP WHERE id = ?',
                                  [*data.values(), application_id])
        if not cursor.rowcount:
            return refused('Application not found. Reload the page and try again.', 404)
        if data['status'] in INTERVIEW_STAGES and previous['status']!=data['status']:
            app.state.application_workflow.enqueue_pack(application_id)
        return answer(serialize(conn.execute('SELECT * FROM applications WHERE id = ?', (application_id,)).fetchone()))

    register_tracking(app, db, calendar_path)
    register_jobs(app, db_path)
    register_location(app, db)
    register_preparations(app, db_path)
    register_fact_sheet(app)
    register_connect(app, db)
    register_role(app, db)
    register_first_run(app, db)
    register_application_workflow(app)
    register_application_review(app, db)
    providers.register(app)

    def without_a_route(scope, receive, send):
        # '/api//profile' leads to '/api/profile'.
        merged = scope | {'path': re.sub('/{2,}', '/', scope['path'])}
        if any(route.matches(merged)[0] != Match.NONE for route in app.routes):
            return RedirectResponse(URL(scope=merged), 308)(scope, receive, send)
        return app.router.not_found(scope, receive, send)

    app.router.default = without_a_route
    return app
