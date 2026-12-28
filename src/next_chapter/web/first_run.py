"""Whether the user has finished the set-up page, which of its parts are missing, and what a role brings."""
import json

from fastapi import Depends, Request

from next_chapter import connect
from next_chapter.jobs import criteria
from next_chapter.daily import daily
from next_chapter import prep
from next_chapter.jobs.role import preset, read_role
from next_chapter.materials.user_profile import check_fields
from next_chapter.web.answers import answer, json_body, query, refused


def stored_finished(conn):
    """True or False as it was decided, or None before the main page asked for the first time."""
    row = conn.execute("SELECT value FROM preferences WHERE key='setup_finished'").fetchone()
    return json.loads(row[0]) if row else None


def read_setup(conn, career):
    """Reads local files and the database only: the main page waits for this answer."""
    sheet = career / 'profile.md'
    parts = {'cv': sheet.is_file() and bool(sheet.read_bytes().strip()),
             'role': bool(read_role(conn)['role']),
             'where': bool(criteria.current()['location']['country'])}
    if stored_finished(conn) is None:
        # Decided once: an installation that was in use before this page existed has every part and no row.
        with conn:
            conn.execute("INSERT OR IGNORE INTO preferences (key, value) VALUES ('setup_finished', ?)",
                         (json.dumps(all(parts.values())),))
    return {'finished': stored_finished(conn)} | parts


def save_setup(conn, value):
    check_fields(value, ('finished',), 'Set-up')
    if type(value['finished']) is not bool:
        raise ValueError('finished must be true or false.')
    with conn:
        conn.execute("INSERT OR REPLACE INTO preferences (key, value) VALUES ('setup_finished', ?)",
                     (json.dumps(value['finished']),))


def role_preview(role_id, shared):
    """What the role alone brings in News, Connect and Prep. It reads the content files and nothing else."""
    entry = preset(role_id)
    if entry is None:
        raise ValueError('role must be one of the roles on the page.')
    role = {'role': role_id, 'technologies': []}
    _, feeds, _ = daily.news_sources(shared.news_cache.sources_path)
    news = [feed['topic'] for feed in daily.choose_sources(feeds, role, daily.FEED_LIMIT, daily.GENERAL_FEEDS, daily.AI_FEEDS)]
    people = []
    if content := shared.connect_content:
        leads = (content['roles']['general'] | content['roles'].get(role_id, {}))['manager_terms']
        people = [name.strip('" ') for name in leads.strip('()').split(' OR ')]
        people = [name[:1].upper() + name[1:] for name in people] + entry['titles'][:2] + [content['audiences']['recruiter']['label']]
    try:
        curriculum, _ = prep.load_curriculum(prep.CURRICULUM_PATH)
        tracks = [curriculum['tracks'][track]['name'] for track in prep.role_track_ids(curriculum, role)]
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):  # Prep reports a broken file at start.
        tracks = []
    return {'news': list(dict.fromkeys(news)), 'connect': list(dict.fromkeys(people)), 'prep': tracks}


def register_first_run(app, db):
    radar = app.state.job_radar

    def set_up_is_open():
        with radar.connect() as conn:  # The daily run has a thread of its own and no request.
            return stored_finished(conn) is False

    radar.on_hold = set_up_is_open

    @app.get('/api/setup')
    @app.put('/api/setup')
    def setup(request: Request, conn=Depends(db)):
        if request.method == 'PUT':
            try:
                save_setup(conn, json_body(request))
            except ValueError as error:
                return refused(str(error), 400)
        return answer(read_setup(conn, app.state.preparations.career))

    @app.get('/api/role/preview')
    def preview_of_role(request: Request):
        try:
            return answer(role_preview(query(request, 'role'), app.state))
        except ValueError as error:
            return refused(str(error), 400)
