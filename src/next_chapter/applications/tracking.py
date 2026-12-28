"""Calendar reconciliation, activity logs and computed weekly reports."""
import hashlib
import json
import re
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Depends, Request

from next_chapter.web.answers import answer, json_body, query, refused


def init_tracking(connection):
    connection.executescript('''
        CREATE TABLE IF NOT EXISTS tasks (
            key TEXT PRIMARY KEY, day TEXT NOT NULL, title TEXT NOT NULL,
            start TEXT NOT NULL, end TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
            category TEXT NOT NULL DEFAULT '', done INTEGER NOT NULL DEFAULT 0,
            note TEXT NOT NULL DEFAULT '', active INTEGER NOT NULL DEFAULT 1
        );
        CREATE INDEX IF NOT EXISTS tasks_day ON tasks(day);
        CREATE TABLE IF NOT EXISTS activities (
            id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL,
            name TEXT NOT NULL, day TEXT NOT NULL,
            application_id INTEGER REFERENCES applications(id),
            details TEXT NOT NULL DEFAULT '{}'
        );
        CREATE INDEX IF NOT EXISTS activities_day ON activities(day);
        CREATE TABLE IF NOT EXISTS daily_notes (
            day TEXT PRIMARY KEY, text TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS preferences (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS note_migrations (source TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS note_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT NOT NULL,
            text TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0,
            deleted INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS note_items_day ON note_items(day);
    ''')
    columns = {row[1] for row in connection.execute('PRAGMA table_info(tasks)')}
    if 'all_day' not in columns:
        connection.execute('ALTER TABLE tasks ADD COLUMN all_day INTEGER NOT NULL DEFAULT 0')
    if 'source' not in columns:
        connection.execute("ALTER TABLE tasks ADD COLUMN source TEXT NOT NULL DEFAULT 'calendar'")
    if 'done' not in {row[1] for row in connection.execute('PRAGMA table_info(daily_notes)')}:
        connection.execute('ALTER TABLE daily_notes ADD COLUMN done INTEGER NOT NULL DEFAULT 0')
    # Preserve original records for recovery, but expose only the unified daily journal.
    legacy = [('task:'+key, day, title+': '+note) for key,day,title,note in connection.execute("SELECT key,day,title,note FROM tasks WHERE trim(note) <> ''")]
    legacy += [('activity:'+str(identifier), day, name) for identifier,day,name in connection.execute("SELECT id,day,name FROM activities WHERE kind='note'")]
    for source, day, text in legacy:
        if connection.execute('SELECT 1 FROM note_migrations WHERE source=?', (source,)).fetchone():
            continue
        existing = connection.execute('SELECT text FROM daily_notes WHERE day=?', (day,)).fetchone()
        combined = (existing[0]+'\n\n' if existing and existing[0] else '') + text
        connection.execute('INSERT INTO daily_notes(day,text) VALUES (?,?) ON CONFLICT(day) DO UPDATE SET text=excluded.text', (day,combined))
        connection.execute('INSERT INTO note_migrations(source) VALUES (?)', (source,))
    for day, text in connection.execute("SELECT day,text FROM daily_notes WHERE trim(text) <> ''").fetchall():
        source = 'daily-items:' + day
        if not connection.execute('SELECT 1 FROM note_migrations WHERE source=?', (source,)).fetchone():
            connection.execute('INSERT INTO note_items(day,text) VALUES (?,?)', (day,text))
            connection.execute('INSERT INTO note_migrations(source) VALUES (?)', (source,))


def iso_date(value):
    if not isinstance(value, str):
        raise ValueError('Use a date in YYYY-MM-DD format.')
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() != value:
            raise ValueError()
        return parsed
    except ValueError:
        raise ValueError('Use a valid date in YYYY-MM-DD format.') from None


def event_time(value):
    if not isinstance(value, str) or not value:
        raise ValueError('Every calendar event needs a start and end.')
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    return parsed.astimezone() if parsed.tzinfo else parsed


def normalize_events(events):
    if not isinstance(events, list) or len(events) > 5000:
        raise ValueError('Calendar data must be an array with at most 5,000 events.')
    normalized = []
    identities = Counter()
    for event in events:
        if not isinstance(event, dict) or not isinstance(event.get('title'), str) or not event['title'].strip():
            raise ValueError('Every calendar event needs a title.')
        title = event['title'].strip()
        start, end = event_time(event.get('start')), event_time(event.get('end'))
        if end.replace(tzinfo=None) < start.replace(tzinfo=None):
            raise ValueError('Calendar end must not precede start.')
        day = start.date().isoformat()
        identifier = event.get('id')
        if identifier and not isinstance(identifier, str):
            raise ValueError('Calendar event IDs must be strings.')
        identity = 'id:' + identifier if identifier else 'title:' + day + ':' + title
        identities[identity] += 1
        category = str(event.get('category', '')).lower()
        if not category and re.search(r'\b(gym|workout|fitness)\b|باشگاه|ورزش', title, re.IGNORECASE):
            category = 'gym'
        normalized.append(dict(identity=identity, day=day, title=title, start=start.isoformat(), end=end.isoformat(),
                               description=str(event.get('description', ''))[:20000], category=category[:100], all_day=bool(event.get('all_day', False))))
    seen = set()
    for item in normalized:
        identity = item.pop('identity')
        if identity.startswith('id:') and identities[identity] > 1:
            raise ValueError('Duplicate calendar IDs. Export each occurrence with its own stable ID.')
        # Repeated titles without IDs need their scheduled start to distinguish them.
        if identities[identity] > 1:
            identity += ':' + item['start']
        item['key'] = hashlib.sha256(identity.encode()).hexdigest()[:32]
        if item['key'] in seen:
            raise ValueError('Duplicate calendar events; export each event once.')
        seen.add(item['key'])
    return normalized


def task_row(row):
    return dict(row) | {'done': bool(row['done'])}


def sync_calendar(connection, path):
    path = Path(path)
    try:
        if path.stat().st_size > 4_000_000:
            raise ValueError('Calendar file is too large (maximum 4 MB).')
        events = normalize_events(json.loads(path.read_text(encoding='utf-8')))
        modified = datetime.fromtimestamp(path.stat().st_mtime).astimezone()
    except FileNotFoundError:
        return {'warning': 'No saved calendar yet. Connect Google Calendar above, then Refresh. A local calendar-data.json export is also supported.', 'updated_at': None}
    except (OSError, ValueError, TypeError) as error:
        return {'warning': f'Calendar could not be read. Saved tasks are kept. {error}', 'updated_at': None}
    today = date.today().isoformat()
    with connection:
        # Moving the export window must not remove historical task snapshots.
        connection.execute("UPDATE tasks SET active = 0 WHERE day >= ? AND source = 'calendar'", (today,))
        for event in events:
            connection.execute('''INSERT INTO tasks (key, day, title, start, end, description, category, all_day)
                VALUES (:key, :day, :title, :start, :end, :description, :category, :all_day)
                ON CONFLICT(key) DO UPDATE SET day=excluded.day, title=excluded.title,
                start=excluded.start, end=excluded.end, description=excluded.description,
                category=excluded.category, all_day=excluded.all_day, active=1''', event)
    stale = modified.date() < date.today()
    return {'warning': 'This calendar export is from an earlier day. Export again for the latest schedule.' if stale else None,
            'updated_at': modified.isoformat(), 'stale': stale}


def register_tracking(app, db, calendar_path):
    @app.get('/api/daily-notes/{day}/items')
    @app.post('/api/daily-notes/{day}/items')
    @app.patch('/api/daily-notes/{day}/items/{item_id:int}')
    @app.delete('/api/daily-notes/{day}/items/{item_id:int}')
    def note_items(day, request: Request, connection=Depends(db)):
        item_id = request.path_params.get('item_id')  # Not a parameter: with a default it would also take '?item_id='.
        try:
            iso_date(day)
        except ValueError as error:
            return refused(str(error), 400)
        if request.method == 'GET':
            rows = connection.execute('SELECT id,day,text,done FROM note_items WHERE day=? AND deleted=0 ORDER BY id', (day,)).fetchall()
            return answer(dict(items=[dict(row) | {'done':bool(row['done'])} for row in rows]))
        payload = json_body(request)
        if request.method == 'POST':
            if not isinstance(payload, dict) or not isinstance(payload.get('text'), str) or not payload['text'].strip() or len(payload['text']) > 200000:
                return refused('Enter a note (maximum 200,000 characters).', 400)
            with connection:
                item_id = connection.execute('INSERT INTO note_items(day,text) VALUES (?,?)', (day,payload['text'].strip())).lastrowid
        else:
            row = connection.execute('SELECT id FROM note_items WHERE id=? AND day=? AND deleted=0', (item_id,day)).fetchone()
            if not row:
                return refused('Note item not found for this date.', 404)
            if request.method == 'DELETE':
                with connection:
                    connection.execute('UPDATE note_items SET deleted=1 WHERE id=?', (item_id,))
                return answer(dict(deleted=True))
            if not isinstance(payload, dict) or set(payload) != {'done'} or not isinstance(payload['done'],bool):
                return refused('Provide done: true or false.', 400)
            with connection:
                connection.execute('UPDATE note_items SET done=? WHERE id=?', (payload['done'],item_id))
        row = connection.execute('SELECT id,day,text,done FROM note_items WHERE id=?', (item_id,)).fetchone()
        return answer(dict(row) | {'done':bool(row['done'])}, 201 if request.method=='POST' else 200)

    @app.get('/api/tasks/week')
    def week_tasks(request: Request, connection=Depends(db)):
        try:
            selected = iso_date(query(request,'date',date.today().isoformat()))
            start = selected-timedelta(days=selected.weekday())
            end = start+timedelta(days=6)
        except (ValueError,OverflowError) as error:
            return refused(str(error), 400)
        rows = connection.execute('SELECT * FROM tasks WHERE active=1 AND day BETWEEN ? AND ? ORDER BY start,title', (start.isoformat(),end.isoformat())).fetchall()
        return answer(dict(start=start.isoformat(),end=end.isoformat(),tasks=[task_row(row) for row in rows]))

    @app.put('/api/preferences/theme')
    def set_theme(request: Request, connection=Depends(db)):
        payload = json_body(request)
        if not isinstance(payload, dict) or payload.get('theme') not in ('light', 'dark'):
            return refused('Choose light or dark.', 400)
        with connection:
            connection.execute("INSERT INTO preferences(key,value) VALUES ('theme',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (payload['theme'],))
        return answer(dict(theme=payload['theme']))

    @app.get('/api/daily-notes/{day}')
    @app.put('/api/daily-notes/{day}')
    def daily_note(day, request: Request, connection=Depends(db)):
        try:
            iso_date(day)
        except ValueError as error:
            return refused(str(error), 400)
        if request.method == 'PUT':
            payload = json_body(request)
            if not isinstance(payload, dict) or not payload or set(payload)-{'text','done'}:
                return refused('Provide text and/or done.', 400)
            if 'text' in payload and (not isinstance(payload['text'], str) or len(payload['text']) > 200000):
                return refused('Notes must be text under 200,000 characters.', 400)
            if 'done' in payload and not isinstance(payload['done'], bool):
                return refused('Done must be true or false.', 400)
            with connection:
                connection.execute('INSERT OR IGNORE INTO daily_notes(day) VALUES (?)', (day,))
                for key in payload:
                    connection.execute('UPDATE daily_notes SET '+key+'=? WHERE day=?', (payload[key],day))
        row = connection.execute('SELECT text,done FROM daily_notes WHERE day=?', (day,)).fetchone()
        return answer(dict(date=day, text=row['text'] if row else '', done=bool(row['done']) if row else False))

    @app.post('/api/tasks/gym')
    def log_gym(connection=Depends(db)):
        today = date.today().isoformat()
        with connection:
            row = connection.execute("SELECT * FROM tasks WHERE active=1 AND day=? AND category='gym' ORDER BY done, start LIMIT 1", (today,)).fetchone()
            if row:
                key = row['key']
                connection.execute('UPDATE tasks SET done=1 WHERE key=?', (key,))
            else:
                key = 'manual-gym-' + today
                now = datetime.now().astimezone().isoformat()
                connection.execute("INSERT INTO tasks (key,day,title,start,end,category,done,source) VALUES (?,?,'Gym session',?,?,'gym',1,'manual')", (key,today,now,now))
        return answer(task_row(connection.execute('SELECT * FROM tasks WHERE key=?', (key,)).fetchone()))

    @app.get('/api/tasks')
    def tasks(request: Request, connection=Depends(db)):
        try:
            day = iso_date(query(request, 'date', date.today().isoformat())).isoformat()
        except ValueError as error:
            return refused(str(error), 400)
        rows = connection.execute('SELECT * FROM tasks WHERE active = 1 AND day = ? ORDER BY start, title', (day,)).fetchall()
        return answer(dict(date=day, tasks=[task_row(row) for row in rows]))

    @app.post('/api/calendar/refresh')
    def refresh_calendar(request: Request, connection=Depends(db)):
        payload = json_body(request)
        if not isinstance(payload, dict) or not isinstance(payload.get('force', True), bool):
            return refused('Provide a JSON object with optional force: true or false.', 400)
        online = app.state.calendar_connection.refresh(force=payload.get('force', True))
        result = sync_calendar(connection, calendar_path)
        if online.get('warning'):
            result['warning'] = online['warning']
        result.update(connected=online.get('connected', False), last_synced=online.get('last_synced'), synced=online.get('synced', False))
        rows = connection.execute('SELECT * FROM tasks WHERE active = 1 AND day = ? ORDER BY start, title', (date.today().isoformat(),)).fetchall()
        return answer(result | {'tasks': [task_row(row) for row in rows], 'date': date.today().isoformat()})

    @app.patch('/api/tasks/{key}')
    def update_task(key, request: Request, connection=Depends(db)):
        payload = json_body(request)
        if not isinstance(payload, dict) or set(payload) != {'done'}:
            return refused('Provide done. Write notes in the daily Notes card.', 400)
        if 'done' in payload and not isinstance(payload['done'], bool):
            return refused('Done must be true or false.', 400)
        with connection:
            cursor = connection.execute('UPDATE tasks SET '+', '.join(k+' = ?' for k in payload)+' WHERE key = ? AND active = 1', list(payload.values())+[key])
        if not cursor.rowcount:
            return refused('Task is no longer scheduled. Refresh your calendar.', 404)
        return answer(task_row(connection.execute('SELECT * FROM tasks WHERE key = ?', (key,)).fetchone()))

    def activity_row(row):
        result = dict(row)
        details = json.loads(result.pop('details'))
        result['date'] = result.pop('day')
        return result | details

    @app.get('/api/activities')
    def activities(request: Request, connection=Depends(db)):
        kind = query(request, 'kind')
        if kind and kind not in ('networking', 'interview', 'leetcode', 'system_design'):
            return refused('Unknown activity type.', 400)
        select = '''SELECT a.*, p.company, p.role FROM activities a
                    LEFT JOIN applications p ON p.id = a.application_id'''
        rows = connection.execute(select + (' WHERE a.kind = ?' if kind else " WHERE a.kind <> 'note'") + ' ORDER BY a.day DESC, a.id DESC', (kind,) if kind else ()).fetchall()
        days = {row[0] for row in connection.execute("SELECT DISTINCT day FROM activities WHERE kind IN ('leetcode','system_design')")}
        cursor = date.today()
        if cursor.isoformat() not in days:
            cursor -= timedelta(days=1)
        streak = 0
        while cursor.isoformat() in days:
            streak += 1
            cursor -= timedelta(days=1)
        return answer(dict(items=[activity_row(row) for row in rows], streak=streak))

    def validate_activity(payload, connection):
        if not isinstance(payload, dict):
            raise ValueError('Expected an activity object.')
        kind = payload.get('kind')
        if kind not in ('networking', 'interview', 'leetcode', 'system_design'):
            raise ValueError('Choose a valid activity type.')
        name = payload.get('name', '')
        if not isinstance(name, str) or not name.strip() or len(name) > 500:
            raise ValueError('A name or topic is required (maximum 500 characters).')
        day = iso_date(payload.get('date'))
        if day > date.today() and kind != 'interview':
            raise ValueError('Logged activities must be dated today or earlier.')
        application_id = payload.get('application_id') if kind in ('interview', 'networking') else None
        if (kind == 'interview' or application_id is not None) and (type(application_id) is not int or not connection.execute('SELECT id FROM applications WHERE id = ?', (application_id,)).fetchone()):
            raise ValueError('Choose an existing application for this entry.')
        details = {}
        for field in ('platform', 'note', 'notes', 'reflection', 'topic', 'difficulty', 'time'):
            value = payload.get(field, '')
            if not isinstance(value, str) or len(value) > 20000:
                raise ValueError(f'{field.capitalize()} must be text under 20,000 characters.')
            details[field] = value.strip()
        for field in ('problem_url', 'solution_url', 'resource_url'):
            value = payload.get(field, '')
            if not isinstance(value, str) or len(value) > 2048:
                raise ValueError('Links must be text under 2,048 characters.')
            value = value.strip()
            parsed = urlsplit(value)
            if value and (parsed.scheme not in ('http', 'https') or not parsed.netloc):
                raise ValueError('Links must start with https:// or http:// and include a host.')
            details[field] = value
        if details['time'] and not re.fullmatch(r'([01]\d|2[0-3]):[0-5]\d', details['time']):
            raise ValueError('Use a valid interview time.')
        if kind == 'leetcode':
            if details['difficulty'] not in ('', 'Easy', 'Medium', 'Hard'):
                raise ValueError('Choose Easy, Medium or Hard, or leave difficulty blank.')
            if not isinstance(payload.get('needs_review', False), bool):
                raise ValueError('Needs review must be true or false.')
            details['needs_review'] = payload.get('needs_review', False)
        if kind == 'system_design':
            confidence = payload.get('confidence')
            if confidence is not None and (type(confidence) is not int or not 1 <= confidence <= 5):
                raise ValueError('Confidence must be a number from 1 to 5.')
            details['confidence'] = confidence
        return kind, name.strip(), day.isoformat(), application_id, json.dumps(details, ensure_ascii=False)

    @app.post('/api/activities')
    @app.put('/api/activities/{activity_id:int}')
    def save_activity(request: Request, connection=Depends(db)):
        activity_id = request.path_params.get('activity_id')  # Not a parameter: '?activity_id=' would then overwrite an entry.
        try:
            values = validate_activity(json_body(request), connection)
        except ValueError as error:
            return refused(str(error), 400)
        with connection:
            if activity_id is None:
                cursor = connection.execute('INSERT INTO activities (kind,name,day,application_id,details) VALUES (?,?,?,?,?)', values)
                activity_id = cursor.lastrowid
                status = 201
            else:
                connection.execute('BEGIN IMMEDIATE')
                existing = connection.execute('SELECT kind, details FROM activities WHERE id = ?', (activity_id,)).fetchone()
                if not existing:
                    return refused('Activity not found.', 404)
                if existing['kind'] != values[0]:
                    return refused('Activity type cannot be changed.', 400)
                details = json.loads(existing['details']) | json.loads(values[-1])
                connection.execute('UPDATE activities SET kind=?,name=?,day=?,application_id=?,details=? WHERE id=?',
                                   (*values[:-1], json.dumps(details, ensure_ascii=False), activity_id))
                status = 200
        return answer(activity_row(connection.execute('SELECT * FROM activities WHERE id = ?', (activity_id,)).fetchone()), status)

    @app.get('/api/reports/weekly')
    def weekly_report(request: Request, connection=Depends(db)):
        try:
            selected = iso_date(query(request, 'week', date.today().isoformat()))
            monday = selected - timedelta(days=selected.weekday())
            sunday = monday + timedelta(days=6)
            first_week = monday - timedelta(weeks=7)
        except (ValueError, OverflowError) as error:
            return refused(str(error), 400)
        start, end = monday.isoformat(), sunday.isoformat()
        application_count = connection.execute('SELECT COUNT(*) FROM applications WHERE date_applied BETWEEN ? AND ?', (start,end)).fetchone()[0]
        logs = connection.execute('SELECT * FROM activities WHERE day BETWEEN ? AND ?', (start,end)).fetchall()
        tasks = connection.execute('SELECT * FROM tasks WHERE active=1 AND day BETWEEN ? AND ?', (start,end)).fetchall()
        counts = Counter(row['kind'] for row in logs if row['day'] <= date.today().isoformat())
        metrics = {'applications': application_count, 'networking': counts['networking'], 'interviews': counts['interview'],
                   'leetcode': counts['leetcode'], 'system_design': counts['system_design'],
                   'gym_done': sum(row['done'] for row in tasks if row['category']=='gym'),
                   'gym_scheduled': sum(row['category']=='gym' for row in tasks),
                   'tasks_done': sum(row['done'] for row in tasks), 'tasks_scheduled': len(tasks)}
        topics = Counter(json.loads(row['details']).get('topic') or 'Uncategorized' for row in logs if row['kind']=='leetcode')
        days = []
        for offset in range(7):
            day = (monday+timedelta(days=offset)).isoformat()
            scheduled = [row for row in tasks if row['day']==day]
            days.append(dict(date=day, done=sum(row['done'] for row in scheduled), scheduled=len(scheduled)))
        all_dates = connection.execute('''SELECT date_applied AS day FROM applications UNION SELECT day FROM activities
                                          UNION SELECT day FROM tasks WHERE active=1''').fetchall()
        weeks = sorted({(date.fromisoformat(row['day'])-timedelta(days=date.fromisoformat(row['day']).weekday())).isoformat() for row in all_dates}, reverse=True)
        today = date.today().isoformat()
        trend = [
            dict(start=(first_week + timedelta(weeks=offset)).isoformat(), applications=0, invites=0,
                 interviews=0, practice_days=0, tasks_done=0, tasks_scheduled=0)
            for offset in range(8)
        ]
        practice_days = []
        reviews = 0
        for row in connection.execute("""
            SELECT date_applied AS day, 'applications' AS metric, COUNT(*) AS count, 0 AS done
                FROM applications WHERE date_applied BETWEEN :first AND :end GROUP BY date_applied
            UNION ALL
            SELECT day, 'invites', COUNT(*), 0
                FROM activities WHERE kind='networking' AND day BETWEEN :first AND :end GROUP BY day
            UNION ALL
            SELECT day, 'interviews', COUNT(*), 0
                FROM activities WHERE kind='interview' AND day BETWEEN :first AND :end AND day <= :today GROUP BY day
            UNION ALL
            SELECT day, 'practice_days', COUNT(*), 0
                FROM prep_reviews WHERE day BETWEEN :first AND :end GROUP BY day
            UNION ALL
            SELECT day, 'tasks_scheduled', COUNT(*), SUM(done)
                FROM tasks WHERE active=1 AND day BETWEEN :first AND :end GROUP BY day
        """, dict(first=first_week.isoformat(), end=end, today=today)):
            offset = (date.fromisoformat(row['day']) - first_week).days // 7
            week = trend[offset]
            if row['metric'] == 'practice_days':
                week['practice_days'] += 1
                if row['day'] >= start:
                    practice_days.append(row['day'])
                    reviews += row['count']
            else:
                week[row['metric']] += row['count']
                week['tasks_done'] += row['done']

        progress = connection.execute("""
            SELECT COUNT(*) AS learned_total, COUNT(CASE WHEN mastered=1 THEN 1 END) AS mastered_total,
                   COUNT(CASE WHEN learned_on BETWEEN ? AND ? THEN 1 END) AS new_lessons
            FROM prep_progress
        """, (start, end)).fetchone()
        interviews_total = connection.execute(
            "SELECT COUNT(*) FROM activities WHERE kind='interview' AND day <= ?", (today,)
        ).fetchone()[0]
        connect_goal = (getattr(app.state, 'connect_content', None) or {}).get('weekly_goal')
        goals = dict(applications=10, invites=15 if connect_goal is None else connect_goal, practice_days=5)
        return answer(dict(start=start, end=end, metrics=metrics, leetcode_topics=dict(topics), days=days, weeks=weeks,
                           completion_rate=round(metrics['tasks_done']/len(tasks)*100) if tasks else 0,
                           goals=goals, trend=trend, practice=dict(progress) | dict(days=sorted(practice_days), reviews=reviews),
                           interviews_total=interviews_total))
