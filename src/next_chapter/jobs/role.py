"""The user's role and technologies, stored in the local preferences table."""
import json
from copy import deepcopy
from functools import lru_cache

from fastapi import Depends, Request

from next_chapter import ROOT
from next_chapter.jobs import criteria
from next_chapter.materials.user_profile import check_fields, clean_text
from next_chapter.web.answers import answer, json_body, refused

CONTENT_PATH = ROOT / 'content' / 'roles.json'
FIELDS = ('role', 'technologies', 'years', 'level')
LEVELS = ('', 'junior', 'mid', 'senior', 'lead')
PRESET_TEXTS = {'id': 40, 'label': 40, 'summary': 90}
PRESET_LISTS = {'titles': (4, 8), 'technologies': (12, 20)}
# Offered for every role. It is no part of a role's technologies, so one the user did not pick is never a gap.
AI_TECHNOLOGIES = criteria.read_content('ai-technologies.json')


def clean_line(value, field, limit):
    value = clean_text(value, field, limit)
    if not value or not value.isprintable():
        raise ValueError(f'{field} must not be empty or contain line breaks, tabs or hidden characters.')
    return value


def clean_entries(values, field):
    if not isinstance(values, list):
        raise ValueError(f'{field} must be a list.')
    entries = {}
    for value in values:
        value = clean_line(value, f'Each entry in {field}', 40)
        entries.setdefault(value.casefold(), value)
    return list(entries.values())


def check_presets(roles):
    if not isinstance(roles, list) or not roles:
        raise ValueError('The file must be a list of roles.')
    checked = {}
    for number, role in enumerate(roles, 1):
        name = f'Role {number}'
        check_fields(role, (*PRESET_TEXTS, *PRESET_LISTS), name)
        entry = {field: clean_line(role[field], f'{name} {field}', limit) for field, limit in PRESET_TEXTS.items()}
        for field, (least, most) in PRESET_LISTS.items():
            entry[field] = clean_entries(role[field], f'{name} {field}')
            if not least <= len(role[field]) <= most or len(entry[field]) != len(role[field]):
                raise ValueError(f'{name} {field} must have {least} to {most} different entries.')
        if entry['id'] in checked:
            raise ValueError(f'{name} id repeats an earlier role.')
        checked[entry['id']] = entry
    return checked


@lru_cache(maxsize=1)
def presets():
    # RuntimeError, so that a broken file is never answered as a mistake in the user's input.
    try:
        return check_presets(json.loads(CONTENT_PATH.read_text(encoding='utf-8')))
    except (OSError, ValueError) as error:
        raise RuntimeError(f'content/roles.json is broken. {error}') from error


def preset(role_id):
    """The role's entry in the content file, or None for an empty or unknown id."""
    return deepcopy(presets().get(role_id))


def read_role(conn):
    """The stored object as GET /api/role answers it, with every field present."""
    row = conn.execute("SELECT value FROM preferences WHERE key='role'").fetchone()
    return json.loads(row[0]) if row else {'role': '', 'technologies': [], 'years': 0, 'level': ''}


def save_role(conn, role):
    role = validate_role(role)
    with conn:
        conn.execute("INSERT OR REPLACE INTO preferences (key, value) VALUES ('role', ?)",
                     (json.dumps(role, ensure_ascii=False),))
    hand_over(conn)
    return role


def hand_over(conn):
    """Give the stored role to the search rules, at start and after every save."""
    role = read_role(conn)
    try:
        entry = preset(role['role'])
    except RuntimeError:  # A broken roles file must not stop the app. Prep reports it at start.
        entry = None
    criteria.use_role(role, entry)


def validate_role(value):
    check_fields(value, FIELDS, 'Role')
    if value['role'] not in ('', *presets()):
        raise ValueError(f'role must be empty or one of these: {", ".join(presets())}.')
    technologies = clean_entries(value['technologies'], 'technologies')
    if len(technologies) > 30:
        raise ValueError('technologies must have at most 30 entries.')
    if type(value['years']) is not int or not 0 <= value['years'] <= 60:
        raise ValueError('years must be a whole number from 0 to 60.')
    if value['level'] not in LEVELS:
        raise ValueError('level must be empty, junior, mid, senior or lead.')
    return {'role': value['role'], 'technologies': technologies, 'years': value['years'], 'level': value['level']}


def register_role(app, db):
    @app.get('/api/role')
    @app.put('/api/role')
    def role(request: Request, conn=Depends(db)):
        if request.method == 'GET':
            return answer(read_role(conn))
        try:
            saved = save_role(conn, json_body(request))
        except ValueError as error:
            return refused(str(error), 400)
        app.state.job_radar.rescore_all()
        return answer(saved)

    @app.get('/api/role/presets')
    def role_presets():
        return answer(list(presets().values()))

    @app.get('/api/role/ai-technologies')
    def ai_technologies():
        return answer(AI_TECHNOLOGIES)
